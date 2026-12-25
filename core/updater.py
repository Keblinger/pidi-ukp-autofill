"""Two-tier automatic update engine for PIDI UKP Autofill.

Tier 1 (app payload, ~300 KB): silently downloaded, verified (SHA-256 + Ed25519),
syntax-checked, and staged under DATA_DIR/updates/releases/<version>/ in the
background so it activates automatically on the next launch (or optional restart).

Tier 2 (full installer, when manifest.min_runtime > RUNTIME_ABI): notified in the
UI and only downloaded when the user explicitly clicks update.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import py_compile
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

import runtime_config
from core import ed25519
from core.version import (
    ALLOWED_UPDATE_HOSTS,
    MANIFEST_URL,
    RELEASES_URL,
    parse_version,
)

STATE_FILENAME = "state.json"
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_PAYLOAD_BYTES = 50 * 1024 * 1024
MAX_EXTRACTED_BYTES = 100 * 1024 * 1024
MAX_INSTALLER_BYTES = 1024 * 1024 * 1024
DEFAULT_CHECK_INTERVAL = 0
REQUEST_TIMEOUT = 15
DOWNLOAD_TIMEOUT = 60
USER_AGENT = "PIDI-UKP-Autofill-Updater/1"

REQUIRED_PAYLOAD_FILES = (
    "app.py",
    "core/version.py",
    "web/index.html",
    "prompts/PROMPT_BUAT_REKAP_EXCEL.md",
    "templates/template_ukp.xlsx",
    "templates/contoh_fiktif_ukp.xlsx",
    "data/icd10_portal.csv",
)

_APP_VERSION_RE = re.compile(r"""^APP_VERSION\s*=\s*["'](\d+\.\d+\.\d+)["']""", re.MULTILINE)


def app_payload_signing_message(version: str, min_runtime: int, sha256_hex: str, size: int) -> bytes:
    """Canonical bytes signed for a Tier 1 app payload archive."""
    return (
        f"pidi-ukp-autofill:app-payload:v1\n{version}\n{int(min_runtime)}\n{sha256_hex.lower()}\n{int(size)}\n"
    ).encode("utf-8")


def installer_signing_message(version: str, platform_key: str, sha256_hex: str, size: int) -> bytes:
    """Canonical bytes signed for a Tier 2 full installer."""
    return (
        f"pidi-ukp-autofill:installer:v1\n{version}\n{platform_key}\n{sha256_hex.lower()}\n{int(size)}\n"
    ).encode("utf-8")


def _ssl_context() -> ssl.SSLContext:
    """Build a strict TLS context that also works inside frozen macOS bundles."""
    try:
        import certifi  # type: ignore[import-not-found]

        cafile = certifi.where()
        if cafile and Path(cafile).is_file():
            return ssl.create_default_context(cafile=cafile)
    except Exception:
        pass
    if sys.platform == "darwin":
        mac_ca = Path("/etc/ssl/cert.pem")
        if mac_ca.is_file():
            return ssl.create_default_context(cafile=str(mac_ca))
    return ssl.create_default_context()


def _is_loopback_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in ("127.0.0.1", "localhost")
    except ValueError:
        return False


def _validate_url(url: str, allow_loopback: bool = False) -> None:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("URL pembaruan kosong.")
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if allow_loopback and parsed.scheme in ("http", "https") and host in ("127.0.0.1", "localhost"):
        return
    if parsed.scheme != "https":
        raise ValueError(f"URL pembaruan wajib HTTPS: {url}")
    if host not in ALLOWED_UPDATE_HOSTS:
        raise ValueError(f"Host pembaruan tidak diizinkan: {host or '<kosong>'}")


def _build_opener(allow_loopback: bool) -> urllib.request.OpenerDirector:
    class _ValidatedRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
            resolved = urllib.parse.urljoin(req.full_url, newurl)
            _validate_url(resolved, allow_loopback=allow_loopback)
            return super().redirect_request(req, fp, code, msg, headers, resolved)

    context = _ssl_context()
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context),
        _ValidatedRedirectHandler(),
    )


def current_platform_key() -> str | None:
    machine = platform.machine().lower()
    if sys.platform == "win32" and machine in ("amd64", "x86_64"):
        return "windows-x64"
    if sys.platform == "darwin":
        if machine == "arm64":
            return "macos-arm64"
        if machine == "x86_64":
            return "macos-x86_64"
    return None


def default_state() -> dict[str, Any]:
    return {
        "active_version": None,
        "active_min_runtime": 1,
        "previous_version": None,
        "status": "healthy",
        "boot_attempts": 0,
        "bad_versions": [],
        "last_checked": 0.0,
    }


def load_state(updates_dir: Path) -> dict[str, Any]:
    state = default_state()
    path = updates_dir / STATE_FILENAME
    if not path.is_file():
        return state
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if not isinstance(raw, dict):
        return state
    state.update(
        active_version=raw.get("active_version") if isinstance(raw.get("active_version"), str) else None,
        active_min_runtime=int(raw.get("active_min_runtime", 1)) if isinstance(raw.get("active_min_runtime", 1), int) else 1,
        previous_version=raw.get("previous_version") if isinstance(raw.get("previous_version"), str) else None,
        status=raw.get("status") if raw.get("status") in ("healthy", "staged", "pending_verify") else "healthy",
        boot_attempts=int(raw.get("boot_attempts", 0)) if isinstance(raw.get("boot_attempts", 0), int) else 0,
        bad_versions=[v for v in raw.get("bad_versions", []) if isinstance(v, str)]
        if isinstance(raw.get("bad_versions"), list)
        else [],
        last_checked=float(raw.get("last_checked", 0.0))
        if isinstance(raw.get("last_checked", 0.0), (int, float))
        else 0.0,
    )
    return state


def save_state(updates_dir: Path, state: dict[str, Any]) -> None:
    updates_dir.mkdir(parents=True, exist_ok=True)
    target = updates_dir / STATE_FILENAME
    fd, tmp_name = tempfile.mkstemp(dir=updates_dir, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def mark_boot_healthy(updates_dir: Path, running_version: str) -> None:
    state = load_state(updates_dir)
    if state.get("active_version") == running_version and state.get("status") == "pending_verify":
        state["status"] = "healthy"
        state["boot_attempts"] = 0
        save_state(updates_dir, state)


def _read_payload_version(version_file: Path) -> str:
    text = version_file.read_text(encoding="utf-8")
    match = _APP_VERSION_RE.search(text)
    if not match:
        raise ValueError("APP_VERSION tidak ditemukan di core/version.py.")
    return match.group(1)


def _verify_ed25519_hex(public_key_hex: str, message: bytes, signature_hex: str) -> bool:
    try:
        pub = bytes.fromhex((public_key_hex or "").strip())
        sig = bytes.fromhex((signature_hex or "").strip())
    except ValueError:
        return False
    return ed25519.verify(pub, message, sig)


def _download_file(
    url: str,
    dest: Path,
    max_bytes: int,
    allow_loopback: bool = False,
    expected_size: int | None = None,
    timeout: int = DOWNLOAD_TIMEOUT,
    progress_cb: Callable[[int, int], None] | None = None,
) -> tuple[int, str]:
    _validate_url(url, allow_loopback=allow_loopback)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    opener = _build_opener(allow_loopback=allow_loopback)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    hasher = hashlib.sha256()
    total_read = 0
    try:
        with opener.open(req, timeout=timeout) as resp:
            header_len = resp.headers.get("Content-Length")
            known_total = expected_size or (int(header_len) if header_len and header_len.isdigit() else 0)
            if known_total > max_bytes:
                raise ValueError("Ukuran file pembaruan melebihi batas aman.")
            with part.open("wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total_read += len(chunk)
                    if total_read > max_bytes:
                        raise ValueError("Ukuran unduhan melebihi batas aman.")
                    out.write(chunk)
                    hasher.update(chunk)
                    if progress_cb:
                        progress_cb(total_read, known_total)
        os.replace(part, dest)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return total_read, hasher.hexdigest()


def _safe_extract_zip(archive_path: Path, target_dir: Path, max_extracted_bytes: int = MAX_EXTRACTED_BYTES) -> None:
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True)
    root_resolved = target_dir.resolve()
    total_uncompressed = 0

    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            raw_name = info.filename
            if "\\" in raw_name or "\x00" in raw_name:
                raise ValueError(f"Nama file arsip tidak valid: {raw_name!r}")
            posix = PurePosixPath(raw_name)
            if posix.is_absolute() or ".." in posix.parts:
                raise ValueError(f"Path arsip tidak aman (zip-slip): {raw_name!r}")
            if raw_name.startswith("/") or (len(raw_name) >= 2 and raw_name[1] == ":"):
                raise ValueError(f"Path absolut tidak diizinkan dalam arsip: {raw_name!r}")
            file_mode = (info.external_attr >> 16) & 0o170000
            if file_mode == 0o120000:
                raise ValueError(f"Symlink tidak diizinkan dalam arsip: {raw_name!r}")
            if info.is_dir():
                dir_path = (root_resolved / Path(*posix.parts)).resolve()
                if dir_path != root_resolved and root_resolved not in dir_path.parents:
                    raise ValueError(f"Direktori arsip keluar batas: {raw_name!r}")
                dir_path.mkdir(parents=True, exist_ok=True)
                continue
            if not posix.parts:
                continue
            dest = (root_resolved / Path(*posix.parts)).resolve()
            if root_resolved not in dest.parents:
                raise ValueError(f"File arsip keluar batas: {raw_name!r}")
            total_uncompressed += info.file_size
            if total_uncompressed > max_extracted_bytes:
                raise ValueError("Ukuran hasil ekstraksi melebihi batas aman.")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, dest.open("wb") as out:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)


def _validate_extracted_payload(payload_dir: Path, expected_version: str) -> None:
    for rel in REQUIRED_PAYLOAD_FILES:
        file_path = payload_dir / rel
        if not file_path.is_file() or file_path.stat().st_size == 0:
            raise ValueError(f"File wajib tidak ditemukan di paket pembaruan: {rel}")

    found_version = _read_payload_version(payload_dir / "core" / "version.py")
    if found_version != expected_version:
        raise ValueError(f"Versi di dalam paket ({found_version}) tidak cocok dengan manifest ({expected_version}).")

    with tempfile.TemporaryDirectory(prefix="pidi-pycompile-") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for idx, py_file in enumerate(sorted(payload_dir.rglob("*.py"))):
            cfile = tmp_root / f"check_{idx}.pyc"
            try:
                py_compile.compile(str(py_file), cfile=str(cfile), doraise=True)
            except py_compile.PyCompileError as exc:
                raise ValueError(f"Kesalahan sintaks Python pada {py_file.name}: {exc}") from exc


def prune_old_releases(releases_dir: Path, keep_versions: set[str]) -> None:
    if not releases_dir.is_dir():
        return
    for entry in releases_dir.iterdir():
        if entry.name.endswith(".tmp"):
            shutil.rmtree(entry, ignore_errors=True)
            continue
        if entry.is_dir() and entry.name not in keep_versions:
            shutil.rmtree(entry, ignore_errors=True)


def stage_app_payload(
    *,
    updates_dir: Path,
    current_version: str,
    version: str,
    min_runtime: int,
    url: str,
    expected_size: int,
    expected_sha256: str,
    sig_ed25519: str,
    public_key_hex: str,
    allow_loopback: bool = False,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Download, verify SHA-256 + Ed25519, syntax-check, and atomically stage Tier 1 payload."""
    parse_version(version)
    parse_version(current_version)
    if not isinstance(expected_size, int) or expected_size <= 0 or expected_size > MAX_PAYLOAD_BYTES:
        raise ValueError("Ukuran paket aplikasi tidak valid.")
    sha_norm = (expected_sha256 or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha_norm):
        raise ValueError("Checksum SHA-256 paket aplikasi tidak valid.")
    if not public_key_hex or not re.fullmatch(r"[0-9a-fA-F]{64}", public_key_hex.strip()):
        raise ValueError("Kunci publik verifikasi pembaruan belum dikonfigurasi.")

    cache_dir = updates_dir / "cache"
    releases_dir = updates_dir / "releases"
    releases_dir.mkdir(parents=True, exist_ok=True)
    archive_path = cache_dir / f"pidi-app-{version}.zip"
    tmp_dir = releases_dir / f"{version}.tmp"
    final_dir = releases_dir / version

    try:
        actual_size, actual_sha256 = _download_file(
            url=url,
            dest=archive_path,
            max_bytes=MAX_PAYLOAD_BYTES,
            allow_loopback=allow_loopback,
            expected_size=expected_size,
            progress_cb=progress_cb,
        )
        if actual_size != expected_size:
            raise ValueError(f"Ukuran file tidak sesuai ({actual_size} != {expected_size}).")
        if actual_sha256.lower() != sha_norm:
            raise ValueError("Checksum SHA-256 paket pembaruan tidak cocok.")
        message = app_payload_signing_message(version, min_runtime, actual_sha256, actual_size)
        if not _verify_ed25519_hex(public_key_hex, message, sig_ed25519):
            raise ValueError("Tanda tangan digital Ed25519 paket pembaruan tidak valid.")

        _safe_extract_zip(archive_path, tmp_dir)
        _validate_extracted_payload(tmp_dir, version)

        backup_dir = None
        if final_dir.exists():
            backup_dir = releases_dir / f"{version}.old.tmp"
            if backup_dir.exists():
                shutil.rmtree(backup_dir)
            os.replace(final_dir, backup_dir)
        try:
            os.replace(tmp_dir, final_dir)
        except Exception:
            if backup_dir and backup_dir.exists():
                os.replace(backup_dir, final_dir)
            raise
        if backup_dir and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        archive_path.unlink(missing_ok=True)
        raise

    archive_path.unlink(missing_ok=True)

    state = load_state(updates_dir)
    prev = state.get("active_version")
    if prev and prev != version and state.get("status") == "healthy" and prev not in state["bad_versions"]:
        state["previous_version"] = prev
    elif current_version != version:
        state["previous_version"] = current_version
    state["active_version"] = version
    state["active_min_runtime"] = int(min_runtime)
    state["status"] = "staged"
    state["boot_attempts"] = 0
    save_state(updates_dir, state)

    keep = {current_version, version}
    if state.get("previous_version"):
        keep.add(state["previous_version"])
    prune_old_releases(releases_dir, keep)
    return final_dir


def parse_manifest(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize update-manifest.json."""
    if not isinstance(raw, dict):
        raise ValueError("Format manifest pembaruan tidak valid.")
    if raw.get("schema_version") != 1:
        raise ValueError(f"Versi skema manifest tidak didukung: {raw.get('schema_version')!r}")
    version = str(raw.get("version", "")).strip()
    parse_version(version)
    min_runtime = raw.get("min_runtime", 1)
    if not isinstance(min_runtime, int) or min_runtime < 1:
        raise ValueError("Nilai min_runtime pada manifest tidak valid.")
    notes_raw = raw.get("notes", [])
    if isinstance(notes_raw, list):
        notes = [str(item).strip() for item in notes_raw if str(item).strip()][:8]
    else:
        notes = []
    app_payload = raw.get("app_payload")
    if app_payload is not None and not isinstance(app_payload, dict):
        raise ValueError("Bagian app_payload pada manifest tidak valid.")
    installers = raw.get("installers", {})
    if not isinstance(installers, dict):
        installers = {}
    return {
        "schema_version": 1,
        "version": version,
        "released_at": str(raw.get("released_at", "")).strip(),
        "notes": notes,
        "min_runtime": min_runtime,
        "release_url": str(raw.get("release_url", "")).strip() or RELEASES_URL,
        "app_payload": app_payload,
        "installers": installers,
    }


def _find_macos_app_bundle() -> Path | None:
    exe = Path(sys.executable).resolve()
    for parent in exe.parents:
        if parent.suffix == ".app":
            return parent
    return None


def _launch_macos_installer(dmg_path: Path, updates_dir: Path, request_exit_cb: Callable[[], None] | None) -> dict[str, Any]:
    bundle = _find_macos_app_bundle()
    bundle_str = str(bundle) if bundle else ""
    can_swap = (
        bundle is not None
        and "/Volumes/" not in bundle_str
        and "AppTranslocation" not in bundle_str
        and os.access(bundle.parent, os.W_OK)
    )
    if can_swap and bundle is not None:
        script_path = updates_dir / "cache" / "apply_macos_update.sh"
        script_path.parent.mkdir(parents=True, exist_ok=True)
        mount_dir = updates_dir / "cache" / "mnt_update"
        backup_app = bundle.with_name(bundle.name + ".bak")
        pid = os.getpid()
        script = "\n".join(
            [
                "#!/bin/sh",
                "set -e",
                f"PID={pid}",
                f"DMG={shlex.quote(str(dmg_path))}",
                f"MNT={shlex.quote(str(mount_dir))}",
                f"APP={shlex.quote(str(bundle))}",
                f"BAK={shlex.quote(str(backup_app))}",
                f"APP_NAME={shlex.quote(bundle.name)}",
                "i=0",
                "while kill -0 \"$PID\" 2>/dev/null && [ $i -lt 60 ]; do",
                "  sleep 0.5",
                "  i=$((i + 1))",
                "done",
                "mkdir -p \"$MNT\"",
                "cleanup() { hdiutil detach \"$MNT\" -quiet 2>/dev/null || true; rmdir \"$MNT\" 2>/dev/null || true; }",
                "trap cleanup EXIT",
                "hdiutil attach \"$DMG\" -nobrowse -quiet -mountpoint \"$MNT\"",
                "SRC=\"$MNT/$APP_NAME\"",
                "[ -d \"$SRC\" ]",
                "codesign --verify --strict \"$SRC\"",
                "rm -rf \"$BAK\"",
                "mv \"$APP\" \"$BAK\"",
                "if ditto \"$SRC\" \"$APP\"; then",
                "  rm -rf \"$BAK\"",
                "  open \"$APP\"",
                "else",
                "  rm -rf \"$APP\"",
                "  mv \"$BAK\" \"$APP\"",
                "  open \"$APP\"",
                "  exit 1",
                "fi",
                "",
            ]
        )
        script_path.write_text(script, encoding="utf-8")
        os.chmod(script_path, 0o700)
        subprocess.Popen(
            ["/bin/sh", str(script_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        if request_exit_cb:
            request_exit_cb()
        return {"auto_swap": True, "opened_dmg": False, "message": "Memasang pembaruan dan membuka ulang aplikasi..."}

    subprocess.Popen(["open", str(dmg_path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {
        "auto_swap": False,
        "opened_dmg": True,
        "message": "Installer .dmg sudah dibuka. Seret PIDI UKP Autofill ke folder Applications untuk memperbarui.",
    }


def _launch_windows_installer(setup_path: Path, request_exit_cb: Callable[[], None] | None) -> dict[str, Any]:
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [
            str(setup_path),
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            "/CLOSEAPPLICATIONS",
            "/AUTOSTART",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )
    if request_exit_cb:
        request_exit_cb()
    return {"auto_swap": True, "opened_dmg": False, "message": "Memasang pembaruan di latar belakang..."}


class UpdateManager:
    """Thread-safe coordinator for silent background Tier 1 staging and Tier 2 installs."""

    def __init__(
        self,
        *,
        updates_dir: Path,
        current_version: str,
        runtime_abi: int,
        frozen: bool,
        manifest_url: str | None = None,
        public_key_hex: str | None = None,
        check_interval: float = DEFAULT_CHECK_INTERVAL,
    ) -> None:
        self.updates_dir = Path(updates_dir)
        self.current_version = current_version
        self.runtime_abi = runtime_abi
        self.frozen = frozen
        env_manifest = os.environ.get("PIDI_UPDATE_MANIFEST_URL", "").strip()
        self.manifest_url = (manifest_url or env_manifest or MANIFEST_URL).strip()
        self._allow_loopback = _is_loopback_url(self.manifest_url)
        # Frozen builds always pin the immutable key compiled into runtime_config.
        self.public_key_hex = runtime_config.UPDATE_PUBLIC_KEY if frozen else (
            public_key_hex if public_key_hex is not None else runtime_config.UPDATE_PUBLIC_KEY
        )
        self.check_interval = check_interval
        self._lock = threading.Lock()
        self._installer_meta: dict[str, Any] | None = None
        self._status: dict[str, Any] = {
            "current_version": current_version,
            "runtime_abi": runtime_abi,
            "frozen": frozen,
            "state": "idle",
            "latest_version": None,
            "staged_version": None,
            "tier": None,
            "notes": [],
            "download_bytes": 0,
            "progress_pct": 0,
            "release_url": RELEASES_URL,
            "error": None,
            "message": None,
            "checked_at": None,
        }
        self._hydrate_staged_state()

    def _hydrate_staged_state(self) -> None:
        state = load_state(self.updates_dir)
        staged = state.get("active_version")
        if (
            staged
            and state.get("status") == "staged"
            and staged not in state.get("bad_versions", [])
            and (self.updates_dir / "releases" / staged / "app.py").is_file()
        ):
            try:
                if parse_version(staged) > parse_version(self.current_version):
                    self._status.update(
                        state="staged",
                        latest_version=staged,
                        staged_version=staged,
                        tier="app",
                    )
            except ValueError:
                pass
        if state.get("last_checked"):
            self._status["checked_at"] = state["last_checked"]

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {**self._status, "notes": list(self._status["notes"])}

    def mark_boot_healthy(self) -> None:
        mark_boot_healthy(self.updates_dir, self.current_version)

    def _fetch_manifest(self) -> dict[str, Any]:
        _validate_url(self.manifest_url, allow_loopback=self._allow_loopback)
        opener = _build_opener(allow_loopback=self._allow_loopback)
        req = urllib.request.Request(
            self.manifest_url,
            headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"},
        )
        with opener.open(req, timeout=REQUEST_TIMEOUT) as resp:
            raw_bytes = resp.read(MAX_MANIFEST_BYTES + 1)
        if len(raw_bytes) > MAX_MANIFEST_BYTES:
            raise ValueError("Ukuran manifest pembaruan melebihi batas aman.")
        data = json.loads(raw_bytes.decode("utf-8"))
        return parse_manifest(data)

    def _set_progress(self, received: int, total: int) -> None:
        pct = int(received * 100 / total) if total > 0 else 0
        with self._lock:
            self._status["progress_pct"] = max(0, min(100, pct))

    def check_and_stage(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._status["state"] in ("checking", "downloading", "installer_downloading"):
                return {**self._status, "notes": list(self._status["notes"])}
            prev_snapshot = {**self._status, "notes": list(self._status["notes"])}
            now = time.time()
            state = load_state(self.updates_dir)
            last_checked = float(state.get("last_checked", 0.0))
            if not force and self.check_interval > 0 and last_checked > 0 and 0 <= (now - last_checked) < self.check_interval:
                return prev_snapshot
            self._status.update(state="checking", error=None, message=None)

        try:
            manifest = self._fetch_manifest()
        except Exception as exc:
            with self._lock:
                if force:
                    self._status.update(state="error", error=f"Gagal memeriksa pembaruan: {exc}")
                elif prev_snapshot.get("staged_version"):
                    self._status.update(prev_snapshot)
                else:
                    self._status.update(state="idle", error=None)
                return {**self._status, "notes": list(self._status["notes"])}

        checked_ts = time.time()
        state = load_state(self.updates_dir)
        state["last_checked"] = checked_ts
        save_state(self.updates_dir, state)

        latest = manifest["version"]
        bad_versions = set(state.get("bad_versions", []))
        staged_ver = prev_snapshot.get("staged_version")
        staged_exists = bool(staged_ver and (self.updates_dir / "releases" / staged_ver / "app.py").is_file())
        current_tuple = parse_version(self.current_version)
        latest_tuple = parse_version(latest)

        if latest in bad_versions or latest_tuple <= current_tuple:
            with self._lock:
                if staged_exists and staged_ver and parse_version(staged_ver) > current_tuple:
                    self._status.update(
                        state="staged",
                        latest_version=staged_ver,
                        staged_version=staged_ver,
                        tier="app",
                        checked_at=checked_ts,
                        error=None,
                    )
                else:
                    self._status.update(
                        state="up_to_date",
                        latest_version=self.current_version,
                        tier=None,
                        notes=[],
                        download_bytes=0,
                        progress_pct=0,
                        release_url=manifest["release_url"],
                        checked_at=checked_ts,
                        error=None,
                    )
                return {**self._status, "notes": list(self._status["notes"])}

        if manifest["min_runtime"] > self.runtime_abi:
            plat = current_platform_key()
            installer = manifest["installers"].get(plat) if plat else None
            size = int(installer.get("size", 0)) if isinstance(installer, dict) else 0
            with self._lock:
                self._installer_meta = (
                    {**installer, "version": latest, "platform_key": plat}
                    if isinstance(installer, dict) and installer.get("url")
                    else None
                )
                self._status.update(
                    state="installer_available",
                    latest_version=latest,
                    tier="installer",
                    notes=manifest["notes"],
                    download_bytes=size,
                    progress_pct=0,
                    release_url=manifest["release_url"],
                    checked_at=checked_ts,
                    error=None,
                )
                return {**self._status, "notes": list(self._status["notes"])}

        # Tier 1: compatible app payload (~300 KB)
        if staged_exists and staged_ver and parse_version(staged_ver) >= latest_tuple:
            with self._lock:
                self._status.update(
                    state="staged",
                    latest_version=staged_ver,
                    staged_version=staged_ver,
                    tier="app",
                    notes=manifest["notes"] or self._status["notes"],
                    release_url=manifest["release_url"],
                    checked_at=checked_ts,
                    error=None,
                )
                return {**self._status, "notes": list(self._status["notes"])}

        payload = manifest.get("app_payload")
        if not self.frozen:
            size = int(payload.get("size", 0)) if isinstance(payload, dict) else 0
            with self._lock:
                self._status.update(
                    state="available_source",
                    latest_version=latest,
                    tier="app",
                    notes=manifest["notes"],
                    download_bytes=size,
                    progress_pct=0,
                    release_url=manifest["release_url"],
                    checked_at=checked_ts,
                    error=None,
                )
                return {**self._status, "notes": list(self._status["notes"])}

        if not isinstance(payload, dict) or not payload.get("url"):
            with self._lock:
                self._status.update(
                    state="error" if force else ("staged" if staged_exists else "idle"),
                    checked_at=checked_ts,
                    error="Manifest belum menyertakan paket pembaruan aplikasi." if force else None,
                )
                return {**self._status, "notes": list(self._status["notes"])}

        with self._lock:
            self._status.update(
                state="downloading",
                latest_version=latest,
                tier="app",
                notes=manifest["notes"],
                download_bytes=int(payload.get("size", 0)),
                progress_pct=0,
                release_url=manifest["release_url"],
                checked_at=checked_ts,
                error=None,
            )

        try:
            stage_app_payload(
                updates_dir=self.updates_dir,
                current_version=self.current_version,
                version=latest,
                min_runtime=manifest["min_runtime"],
                url=str(payload["url"]),
                expected_size=int(payload["size"]),
                expected_sha256=str(payload["sha256"]),
                sig_ed25519=str(payload.get("sig_ed25519", "")),
                public_key_hex=self.public_key_hex,
                allow_loopback=self._allow_loopback,
                progress_cb=self._set_progress,
            )
        except Exception as exc:
            with self._lock:
                if force:
                    self._status.update(
                        state="error",
                        error=f"Gagal mengunduh pembaruan v{latest}: {exc}",
                        progress_pct=0,
                    )
                elif staged_exists:
                    self._status.update(prev_snapshot, checked_at=checked_ts)
                else:
                    self._status.update(state="idle", progress_pct=0, checked_at=checked_ts, error=None)
                return {**self._status, "notes": list(self._status["notes"])}

        with self._lock:
            self._status.update(
                state="staged",
                latest_version=latest,
                staged_version=latest,
                tier="app",
                notes=manifest["notes"],
                download_bytes=int(payload.get("size", 0)),
                progress_pct=100,
                release_url=manifest["release_url"],
                checked_at=checked_ts,
                error=None,
                message=f"Pembaruan v{latest} siap diterapkan saat aplikasi dibuka berikutnya.",
            )
            return {**self._status, "notes": list(self._status["notes"])}

    def start_check_async(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            busy = self._status["state"] in ("checking", "downloading", "installer_downloading")
            snapshot = {**self._status, "notes": list(self._status["notes"])}
        if not busy:
            threading.Thread(target=self.check_and_stage, kwargs={"force": force}, daemon=True).start()
        return snapshot

    def download_and_launch_installer(self, request_exit_cb: Callable[[], None] | None = None) -> dict[str, Any]:
        with self._lock:
            if not self.frozen:
                raise RuntimeError("Pembaruan installer otomatis hanya tersedia pada aplikasi terpasang.")
            meta = dict(self._installer_meta) if self._installer_meta else None
            if not meta:
                raise RuntimeError("Installer untuk sistem operasi ini belum tersedia.")
            if self._status["state"] == "installer_downloading":
                return {**self._status, "notes": list(self._status["notes"])}
            self._status.update(state="installer_downloading", progress_pct=0, error=None, message=None)

        version = str(meta["version"])
        platform_key = str(meta["platform_key"])
        url = str(meta["url"])
        expected_size = int(meta.get("size", 0))
        expected_sha256 = str(meta.get("sha256", "")).strip().lower()
        sig_ed25519 = str(meta.get("sig_ed25519", "")).strip()
        ext = ".exe" if platform_key == "windows-x64" else ".dmg"
        dest = self.updates_dir / "cache" / f"PIDI-UKP-Autofill-{version}-{platform_key}{ext}"

        try:
            if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                raise ValueError("Checksum SHA-256 installer tidak valid.")
            actual_size, actual_sha256 = _download_file(
                url=url,
                dest=dest,
                max_bytes=MAX_INSTALLER_BYTES,
                allow_loopback=self._allow_loopback,
                expected_size=expected_size or None,
                timeout=120,
                progress_cb=self._set_progress,
            )
            if expected_size and actual_size != expected_size:
                raise ValueError(f"Ukuran installer tidak sesuai ({actual_size} != {expected_size}).")
            if actual_sha256.lower() != expected_sha256:
                raise ValueError("Checksum SHA-256 installer tidak cocok.")
            if self.public_key_hex:
                msg = installer_signing_message(version, platform_key, actual_sha256, actual_size)
                if not _verify_ed25519_hex(self.public_key_hex, msg, sig_ed25519):
                    raise ValueError("Tanda tangan digital Ed25519 installer tidak valid.")

            if platform_key == "windows-x64":
                result = _launch_windows_installer(dest, request_exit_cb)
            else:
                result = _launch_macos_installer(dest, self.updates_dir, request_exit_cb)
        except Exception as exc:
            dest.unlink(missing_ok=True)
            with self._lock:
                self._status.update(
                    state="installer_available",
                    progress_pct=0,
                    error=f"Gagal mengunduh installer v{version}: {exc}",
                )
                return {**self._status, "notes": list(self._status["notes"])}

        with self._lock:
            self._status.update(
                state="installer_ready",
                progress_pct=100,
                error=None,
                message=result["message"],
            )
            return {**self._status, "notes": list(self._status["notes"]), **result}

    def start_installer_update(self, request_exit_cb: Callable[[], None] | None = None) -> dict[str, Any]:
        with self._lock:
            if not self.frozen:
                raise RuntimeError("Pembaruan installer otomatis hanya tersedia pada aplikasi terpasang.")
            if not self._installer_meta:
                raise RuntimeError("Installer untuk sistem operasi ini belum tersedia.")
            if self._status["state"] == "installer_downloading":
                return {**self._status, "notes": list(self._status["notes"])}
            snapshot = {**self._status, "notes": list(self._status["notes"])}
        threading.Thread(
            target=self.download_and_launch_installer,
            kwargs={"request_exit_cb": request_exit_cb},
            daemon=True,
        ).start()
        return snapshot
