"""Build, sign, manifest, and verify Tier 1 app payloads and release metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import runtime_config
from core import ed25519
from core.updater import (
    _safe_extract_zip,
    _ssl_context,
    _validate_extracted_payload,
    _verify_ed25519_hex,
    app_payload_signing_message,
    installer_signing_message,
    parse_manifest,
)
from core.version import APP_VERSION, GITHUB_REPO, RUNTIME_ABI, parse_version

STATIC_PAYLOAD_FILES = (
    "app.py",
    "web/index.html",
    "prompts/PROMPT_BUAT_REKAP_EXCEL.md",
    "templates/template_ukp.xlsx",
    "templates/contoh_fiktif_ukp.xlsx",
    "data/icd10_portal.csv",
    "LICENSE",
)

INSTALLER_PATTERNS = {
    "windows-x64": "PIDI-UKP-Autofill-{version}-Windows-x64-Setup.exe",
    "macos-arm64": "PIDI-UKP-Autofill-{version}-macOS-arm64.dmg",
    "macos-x86_64": "PIDI-UKP-Autofill-{version}-macOS-x86_64.dmg",
}


def collect_payload_files(root: Path = ROOT) -> list[tuple[Path, str]]:
    """Return sorted (source_path, posix_arcname) pairs for app_bundle and payload zip."""
    items: list[tuple[Path, str]] = []
    for rel in STATIC_PAYLOAD_FILES:
        src = root / rel
        if not src.is_file():
            raise FileNotFoundError(f"File wajib tidak ditemukan: {src}")
        items.append((src, rel))
    core_dir = root / "core"
    for py_file in sorted(core_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        arcname = py_file.relative_to(root).as_posix()
        items.append((py_file, arcname))
    items.sort(key=lambda pair: pair[1])
    return items


def _sha256_file(path: Path) -> tuple[int, str]:
    hasher = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            size += len(chunk)
            hasher.update(chunk)
    return size, hasher.hexdigest()


def _load_private_seed(key_file: str | None, key_env: str | None, allow_unsigned: bool) -> bytes | None:
    raw = ""
    if key_file:
        raw = Path(key_file).read_text(encoding="utf-8").strip()
    elif key_env:
        raw = os.environ.get(key_env, "").strip()
    if not raw:
        if allow_unsigned:
            return None
        raise SystemExit(
            "Private key Ed25519 tidak ditemukan. Atur UPDATE_SIGNING_PRIVATE_KEY atau gunakan --private-key-file."
        )
    if not re.fullmatch(r"[0-9a-fA-F]{64}", raw):
        raise SystemExit("Private key Ed25519 harus berupa 64 karakter hex (32 byte seed).")
    return bytes.fromhex(raw)


def _check_key_matches_config(seed: bytes, allow_mismatch: bool = False) -> None:
    derived_pub = ed25519.public_key_from_seed(seed).hex()
    configured = runtime_config.UPDATE_PUBLIC_KEY.strip().lower()
    if configured and derived_pub != configured and not allow_mismatch:
        raise SystemExit(
            f"Public key dari private key ({derived_pub[:12]}...) tidak cocok dengan runtime_config.UPDATE_PUBLIC_KEY ({configured[:12]}...)."
        )


def _cmd_generate_keys(args: argparse.Namespace) -> int:
    out_path = Path(args.private_out).expanduser().resolve()
    repo_root = ROOT.resolve()
    if out_path == repo_root or repo_root in out_path.parents:
        raise SystemExit("Private key TIDAK boleh disimpan di dalam repository Git pidi-ukp-autofill.")

    seed, pub = ed25519.generate_keypair()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(out_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(seed.hex() + "\n")
    os.chmod(out_path, 0o600)

    if args.update_config:
        cfg_path = ROOT / "runtime_config.py"
        text = cfg_path.read_text(encoding="utf-8")
        new_text, count = re.subn(
            r"""^UPDATE_PUBLIC_KEY\s*=\s*["'][^"']*["']""",
            f'UPDATE_PUBLIC_KEY = "{pub.hex()}"',
            text,
            flags=re.MULTILINE,
        )
        if count != 1:
            raise SystemExit("Gagal memperbarui UPDATE_PUBLIC_KEY di runtime_config.py.")
        cfg_path.write_text(new_text, encoding="utf-8")

    print(f"Private key disimpan (0600): {out_path}")
    print(f"Public key (hex): {pub.hex()}")
    return 0


def _build_zip(output_zip: Path) -> None:
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for src, arcname in collect_payload_files(ROOT):
            info = zipfile.ZipInfo(filename=arcname, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, src.read_bytes())


def _cmd_build_payload(args: argparse.Namespace) -> int:
    version = args.version.strip()
    parse_version(version)
    if version != APP_VERSION:
        raise SystemExit(
            f"Versi argumen ({version}) tidak cocok dengan core/version.py APP_VERSION ({APP_VERSION})."
        )

    seed = _load_private_seed(args.private_key_file, args.private_key_env, args.allow_unsigned)
    if seed is not None:
        _check_key_matches_config(seed)

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"pidi-app-{version}.zip"
    zip_path = out_dir / zip_name
    _build_zip(zip_path)
    size, sha256_hex = _sha256_file(zip_path)

    sig_hex = ""
    if seed is not None:
        msg = app_payload_signing_message(version, RUNTIME_ABI, sha256_hex, size)
        sig_hex = ed25519.sign(seed, msg).hex()

    meta = {
        "version": version,
        "min_runtime": RUNTIME_ABI,
        "filename": zip_name,
        "url": f"https://github.com/{GITHUB_REPO}/releases/download/v{version}/{zip_name}",
        "size": size,
        "sha256": sha256_hex,
        "sig_ed25519": sig_hex,
    }
    meta_path = out_dir / f"pidi-app-{version}.meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Payload: {zip_path} ({size} bytes)")
    print(f"SHA-256: {sha256_hex}")
    print(f"Metadata: {meta_path}")
    return 0


def _read_notes(notes_file: str | None) -> list[str]:
    if not notes_file:
        return []
    path = Path(notes_file)
    if not path.is_file():
        return []
    notes: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip().lstrip("-*•").strip()
        if line:
            notes.append(line)
        if len(notes) >= 8:
            break
    return notes


def _fetch_previous_installers(url: str, target_version: str, seed: bytes | None) -> dict:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PIDI-Release-Builder/1"})
        with urllib.request.urlopen(req, context=_ssl_context(), timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        prev = parse_manifest(raw)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f"Peringatan: tidak bisa memuat installers dari manifest sebelumnya ({exc}).", file=sys.stderr)
        return {}

    prev_version = prev["version"]
    configured_pub = runtime_config.UPDATE_PUBLIC_KEY.strip()
    carried: dict[str, dict] = {}
    for platform_key, entry in prev.get("installers", {}).items():
        if not isinstance(entry, dict):
            continue
        inst_url = str(entry.get("url", "")).strip()
        size = entry.get("size")
        sha256_hex = str(entry.get("sha256", "")).strip().lower()
        if (
            not inst_url
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size <= 0
            or not re.fullmatch(r"[0-9a-f]{64}", sha256_hex)
        ):
            print(f"Peringatan: entri installer sebelumnya tidak valid ({platform_key}).", file=sys.stderr)
            continue
        if configured_pub:
            prev_msg = installer_signing_message(prev_version, platform_key, sha256_hex, size)
            if not _verify_ed25519_hex(configured_pub, prev_msg, str(entry.get("sig_ed25519", ""))):
                print(
                    f"Peringatan: tanda tangan installer sebelumnya tidak valid ({platform_key}), dilewati.",
                    file=sys.stderr,
                )
                continue
        sig_hex = ""
        if seed is not None:
            new_msg = installer_signing_message(target_version, platform_key, sha256_hex, size)
            sig_hex = ed25519.sign(seed, new_msg).hex()
        carried[platform_key] = {
            "url": inst_url,
            "size": size,
            "sha256": sha256_hex,
            "sig_ed25519": sig_hex,
        }
    return carried


def _cmd_build_manifest(args: argparse.Namespace) -> int:
    version = args.version.strip()
    parse_version(version)
    meta = json.loads(Path(args.payload_meta).read_text(encoding="utf-8"))
    if meta.get("version") != version:
        raise SystemExit(f"Metadata payload ({meta.get('version')}) tidak cocok dengan versi ({version}).")

    seed = _load_private_seed(args.private_key_file, args.private_key_env, args.allow_unsigned)
    if seed is not None:
        _check_key_matches_config(seed)

    installers: dict[str, dict] = {}
    sha_lines: list[str] = [f"{meta['sha256']}  {meta['filename']}"]
    installers_dir = Path(args.installers_dir) if args.installers_dir else None
    if installers_dir and installers_dir.is_dir():
        for platform_key, pattern in INSTALLER_PATTERNS.items():
            target_name = pattern.format(version=version)
            matches = [p for p in installers_dir.rglob(target_name) if p.is_file()]
            if not matches:
                continue
            inst_path = matches[0]
            size, sha256_hex = _sha256_file(inst_path)
            sig_hex = ""
            if seed is not None:
                msg = installer_signing_message(version, platform_key, sha256_hex, size)
                sig_hex = ed25519.sign(seed, msg).hex()
            installers[platform_key] = {
                "url": f"https://github.com/{GITHUB_REPO}/releases/download/v{version}/{target_name}",
                "size": size,
                "sha256": sha256_hex,
                "sig_ed25519": sig_hex,
            }
            sha_lines.append(f"{sha256_hex}  {target_name}")

    if not installers and args.previous_manifest_url:
        installers = _fetch_previous_installers(args.previous_manifest_url, version, seed)

    notes = _read_notes(args.notes_file) or ["Pembaruan dan perbaikan stabilitas."]
    manifest = {
        "schema_version": 1,
        "version": version,
        "released_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notes": notes,
        "min_runtime": int(meta.get("min_runtime", RUNTIME_ABI)),
        "release_url": f"https://github.com/{GITHUB_REPO}/releases/tag/v{version}",
        "app_payload": {
            "url": meta["url"],
            "size": int(meta["size"]),
            "sha256": meta["sha256"],
            "sig_ed25519": meta.get("sig_ed25519", ""),
        },
        "installers": installers,
    }
    parse_manifest(manifest)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Manifest: {out_path}")

    if args.sha256_out:
        sha_path = Path(args.sha256_out)
        sha_path.parent.mkdir(parents=True, exist_ok=True)
        sha_path.write_text("\n".join(sha_lines) + "\n", encoding="utf-8")
        print(f"SHA256SUMS: {sha_path}")
    return 0


def _cmd_verify_manifest(args: argparse.Namespace) -> int:
    import tempfile

    manifest = parse_manifest(json.loads(Path(args.manifest).read_text(encoding="utf-8")))
    payload = manifest.get("app_payload")
    if not isinstance(payload, dict):
        raise SystemExit("Manifest tidak memiliki bagian app_payload.")
    zip_path = Path(args.payload)
    size, sha256_hex = _sha256_file(zip_path)
    if size != int(payload["size"]):
        raise SystemExit(f"Ukuran payload tidak cocok: {size} != {payload['size']}")
    if sha256_hex.lower() != str(payload["sha256"]).lower():
        raise SystemExit("Checksum SHA-256 payload tidak cocok.")

    pub_hex = (args.public_key_hex or runtime_config.UPDATE_PUBLIC_KEY).strip()
    if not pub_hex:
        raise SystemExit("Public key belum dikonfigurasi.")
    msg = app_payload_signing_message(manifest["version"], manifest["min_runtime"], sha256_hex, size)
    if not _verify_ed25519_hex(pub_hex, msg, str(payload.get("sig_ed25519", ""))):
        raise SystemExit("Verifikasi tanda tangan Ed25519 GAGAL.")

    with tempfile.TemporaryDirectory(prefix="pidi-verify-") as tmp_dir:
        target = Path(tmp_dir) / "extracted"
        _safe_extract_zip(zip_path, target)
        _validate_extracted_payload(target, manifest["version"])

    print(f"OK: manifest & payload v{manifest['version']} terverifikasi (SHA-256 + Ed25519 + sintaks).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate-keys", help="Buat keypair Ed25519 baru di luar repo Git")
    p_gen.add_argument("--private-out", required=True)
    p_gen.add_argument("--update-config", action="store_true")
    p_gen.set_defaults(func=_cmd_generate_keys)

    p_pay = sub.add_parser("build-payload", help="Kemas dan tandatangani pidi-app-<version>.zip")
    p_pay.add_argument("--version", default=APP_VERSION)
    p_pay.add_argument("--output", required=True)
    p_pay.add_argument("--private-key-env", default="UPDATE_SIGNING_PRIVATE_KEY")
    p_pay.add_argument("--private-key-file", default=None)
    p_pay.add_argument("--allow-unsigned", action="store_true")
    p_pay.set_defaults(func=_cmd_build_payload)

    p_man = sub.add_parser("build-manifest", help="Buat update-manifest.json dan SHA256SUMS.txt")
    p_man.add_argument("--version", default=APP_VERSION)
    p_man.add_argument("--payload-meta", required=True)
    p_man.add_argument("--installers-dir", default=None)
    p_man.add_argument("--output", required=True)
    p_man.add_argument("--sha256-out", default=None)
    p_man.add_argument("--notes-file", default=None)
    p_man.add_argument("--previous-manifest-url", default=None)
    p_man.add_argument("--private-key-env", default="UPDATE_SIGNING_PRIVATE_KEY")
    p_man.add_argument("--private-key-file", default=None)
    p_man.add_argument("--allow-unsigned", action="store_true")
    p_man.set_defaults(func=_cmd_build_manifest)

    p_ver = sub.add_parser("verify-manifest", help="Verifikasi manifest dan payload zip")
    p_ver.add_argument("--manifest", required=True)
    p_ver.add_argument("--payload", required=True)
    p_ver.add_argument("--public-key-hex", default=None)
    p_ver.set_defaults(func=_cmd_verify_manifest)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
