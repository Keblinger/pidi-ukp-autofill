"""Tests for Ed25519 verification, Tier 1/2 auto-update staging, rollback, endpoints, and packaging CLI."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app as web_app
import launcher
import runtime_config
from core import ed25519
from core.updater import (
    UpdateManager,
    _validate_url,
    app_payload_signing_message,
    load_state,
    mark_boot_healthy,
    save_state,
    stage_app_payload,
)
from core.version import APP_VERSION, parse_version

_PKG_CLI_SPEC = importlib.util.spec_from_file_location(
    "pidi_package_app_payload", ROOT_DIR / "packaging" / "package_app_payload.py"
)
assert _PKG_CLI_SPEC and _PKG_CLI_SPEC.loader
pkg_cli = importlib.util.module_from_spec(_PKG_CLI_SPEC)
_PKG_CLI_SPEC.loader.exec_module(pkg_cli)


def _make_payload_zip(
    path: Path,
    version: str,
    *,
    app_py: str = 'def main(argv=None):\n    return 0\n',
    extra_entries: dict[str, bytes] | None = None,
    symlink_name: str | None = None,
) -> tuple[int, str]:
    files: dict[str, bytes] = {
        "app.py": app_py.encode("utf-8"),
        "core/__init__.py": b"",
        "core/version.py": f'APP_VERSION = "{version}"\n'.encode("utf-8"),
        "web/index.html": b"<!doctype html><title>PIDI UKP Autofill</title>",
        "prompts/PROMPT_BUAT_REKAP_EXCEL.md": b"prompt",
        "templates/template_ukp.xlsx": b"xlsx",
        "templates/contoh_fiktif_ukp.xlsx": b"xlsx",
        "data/icd10_portal.csv": b"code,name\nA00,Cholera\n",
    }
    if extra_entries:
        files.update(extra_entries)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(files.items()):
            zf.writestr(name, data)
        if symlink_name:
            info = zipfile.ZipInfo(symlink_name)
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, b"/etc/passwd")
    raw = path.read_bytes()
    return len(raw), hashlib.sha256(raw).hexdigest()


class _FakeResponse:
    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = BytesIO(data)
        self.headers = headers or {"Content-Length": str(len(data))}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args) -> None:
        return None


class TestEd25519(unittest.TestCase):
    def test_rfc8032_vectors_1_to_3(self) -> None:
        # RFC 8032 Section 7.1 Test Vectors 1, 2, 3
        vectors = [
            (
                "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
                "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
                "",
                "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
                "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
            ),
            (
                "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
                "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
                "72",
                "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
                "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
            ),
            (
                "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
                "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
                "af82",
                "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
                "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
            ),
        ]
        for seed_hex, pub_hex, msg_hex, sig_hex in vectors:
            seed = bytes.fromhex(seed_hex)
            pub = bytes.fromhex(pub_hex)
            msg = bytes.fromhex(msg_hex)
            sig = bytes.fromhex(sig_hex)
            self.assertEqual(ed25519.public_key_from_seed(seed), pub)
            self.assertEqual(ed25519.sign(seed, msg), sig)
            self.assertTrue(ed25519.verify(pub, msg, sig))
            self.assertFalse(ed25519.verify(pub, msg + b"\x00", sig))
            tampered = bytearray(sig)
            tampered[0] ^= 0x01
            self.assertFalse(ed25519.verify(pub, msg, bytes(tampered)))

    def test_generate_and_invalid_inputs(self) -> None:
        seed, pub = ed25519.generate_keypair()
        sig = ed25519.sign(seed, b"hello")
        self.assertTrue(ed25519.verify(pub, b"hello", sig))
        self.assertFalse(ed25519.verify(b"short", b"hello", sig))
        self.assertFalse(ed25519.verify(pub, b"hello", b"short"))
        self.assertFalse(ed25519.verify(bytes(32), b"hello", b"\xff" * 64))


class TestUpdaterSecurityAndStaging(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.updates = self.root / "updates"
        self.seed, self.pub = ed25519.generate_keypair()
        self.pub_hex = self.pub.hex()

    def _mock_opener(self, routes: dict[str, bytes]):
        class _Opener:
            def open(self, req, timeout=15):  # noqa: ARG002
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if url not in routes:
                    raise FileNotFoundError(url)
                return _FakeResponse(routes[url])

        return _Opener()

    def test_semver_and_url_validation(self) -> None:
        self.assertLess(parse_version("1.1.0"), parse_version("1.1.1"))
        self.assertLess(parse_version("1.1.9"), parse_version("1.2.0"))
        with self.assertRaises(ValueError):
            parse_version("v1.1.0")
        _validate_url("https://github.com/Keblinger/pidi-ukp-autofill/releases/latest/download/update-manifest.json")
        _validate_url("https://objects.githubusercontent.com/abc/payload.zip")
        _validate_url("https://release-assets.githubusercontent.com/abc/payload.zip")
        with self.assertRaises(ValueError):
            _validate_url("http://github.com/Keblinger/pidi-ukp-autofill/a")
        with self.assertRaises(ValueError):
            _validate_url("https://evil.example.com/payload.zip")
        _validate_url("http://127.0.0.1:8000/manifest.json", allow_loopback=True)
        with self.assertRaises(ValueError):
            _validate_url("http://127.0.0.1:8000/manifest.json", allow_loopback=False)

    def test_stage_rejects_bad_hash_signature_replay_zipslip_symlink_and_syntax(self) -> None:
        zip_path = self.root / "p.zip"
        size, sha = _make_payload_zip(zip_path, "1.1.1")
        url = "https://github.com/Keblinger/pidi-ukp-autofill/releases/download/v1.1.1/pidi-app-1.1.1.zip"
        valid_sig = ed25519.sign(self.seed, app_payload_signing_message("1.1.1", 1, sha, size)).hex()

        with patch("core.updater._build_opener", return_value=self._mock_opener({url: zip_path.read_bytes()})):
            # Bad SHA-256
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                stage_app_payload(
                    updates_dir=self.updates, current_version="1.1.0", version="1.1.1",
                    min_runtime=1, url=url, expected_size=size, expected_sha256="0" * 64,
                    sig_ed25519=valid_sig, public_key_hex=self.pub_hex,
                )
            # Bad Ed25519 signature
            with self.assertRaisesRegex(ValueError, "Ed25519"):
                stage_app_payload(
                    updates_dir=self.updates, current_version="1.1.0", version="1.1.1",
                    min_runtime=1, url=url, expected_size=size, expected_sha256=sha,
                    sig_ed25519="00" * 64, public_key_hex=self.pub_hex,
                )
            # Replay signature signed for 1.1.0 presented as 1.1.1
            replay_sig = ed25519.sign(self.seed, app_payload_signing_message("1.1.0", 1, sha, size)).hex()
            with self.assertRaisesRegex(ValueError, "Ed25519"):
                stage_app_payload(
                    updates_dir=self.updates, current_version="1.1.0", version="1.1.1",
                    min_runtime=1, url=url, expected_size=size, expected_sha256=sha,
                    sig_ed25519=replay_sig, public_key_hex=self.pub_hex,
                )

        # Zip-slip
        bad_zip = self.root / "slip.zip"
        bs, bsha = _make_payload_zip(bad_zip, "1.1.1", extra_entries={"../escape.py": b"x=1"})
        bsig = ed25519.sign(self.seed, app_payload_signing_message("1.1.1", 1, bsha, bs)).hex()
        with patch("core.updater._build_opener", return_value=self._mock_opener({url: bad_zip.read_bytes()})):
            with self.assertRaisesRegex(ValueError, "zip-slip"):
                stage_app_payload(
                    updates_dir=self.updates, current_version="1.1.0", version="1.1.1",
                    min_runtime=1, url=url, expected_size=bs, expected_sha256=bsha,
                    sig_ed25519=bsig, public_key_hex=self.pub_hex,
                )

        # Symlink inside zip
        sym_zip = self.root / "sym.zip"
        ss, ssha = _make_payload_zip(sym_zip, "1.1.1", symlink_name="core/evil_link")
        ssig = ed25519.sign(self.seed, app_payload_signing_message("1.1.1", 1, ssha, ss)).hex()
        with patch("core.updater._build_opener", return_value=self._mock_opener({url: sym_zip.read_bytes()})):
            with self.assertRaisesRegex(ValueError, "Symlink"):
                stage_app_payload(
                    updates_dir=self.updates, current_version="1.1.0", version="1.1.1",
                    min_runtime=1, url=url, expected_size=ss, expected_sha256=ssha,
                    sig_ed25519=ssig, public_key_hex=self.pub_hex,
                )

        # Syntax error in extracted .py
        syn_zip = self.root / "syn.zip"
        xs, xsha = _make_payload_zip(syn_zip, "1.1.1", app_py="def broken(:\n    pass\n")
        xsig = ed25519.sign(self.seed, app_payload_signing_message("1.1.1", 1, xsha, xs)).hex()
        with patch("core.updater._build_opener", return_value=self._mock_opener({url: syn_zip.read_bytes()})):
            with self.assertRaisesRegex(ValueError, "sintaks"):
                stage_app_payload(
                    updates_dir=self.updates, current_version="1.1.0", version="1.1.1",
                    min_runtime=1, url=url, expected_size=xs, expected_sha256=xsha,
                    sig_ed25519=xsig, public_key_hex=self.pub_hex,
                )
        self.assertFalse((self.updates / "releases" / "1.1.1").exists())

    def test_redirect_to_untrusted_host_rejected(self) -> None:
        from core.updater import _build_opener
        import urllib.request

        opener = _build_opener(allow_loopback=False)
        req = urllib.request.Request("https://github.com/Keblinger/pidi-ukp-autofill/releases/latest/download/a.json")
        handler = next(h for h in opener.handlers if h.__class__.__name__ == "_ValidatedRedirectHandler")
        with self.assertRaisesRegex(ValueError, "Host pembaruan"):
            handler.redirect_request(req, None, 302, "Found", {}, "https://attacker.example/x.zip")

    def test_silent_auto_stage_and_tier2_routing(self) -> None:
        zip_path = self.root / "1.1.1.zip"
        size, sha = _make_payload_zip(zip_path, "1.1.1")
        payload_url = "https://github.com/Keblinger/pidi-ukp-autofill/releases/download/v1.1.1/pidi-app-1.1.1.zip"
        manifest_url = "https://github.com/Keblinger/pidi-ukp-autofill/releases/latest/download/update-manifest.json"
        sig = ed25519.sign(self.seed, app_payload_signing_message("1.1.1", 1, sha, size)).hex()
        manifest = {
            "schema_version": 1,
            "version": "1.1.1",
            "notes": ["Perbaikan selector"],
            "min_runtime": 1,
            "app_payload": {"url": payload_url, "size": size, "sha256": sha, "sig_ed25519": sig},
            "installers": {},
        }
        routes = {
            manifest_url: json.dumps(manifest).encode("utf-8"),
            payload_url: zip_path.read_bytes(),
        }
        with (
            patch.object(runtime_config, "UPDATE_PUBLIC_KEY", self.pub_hex),
            patch("core.updater._build_opener", return_value=self._mock_opener(routes)),
        ):
            mgr = UpdateManager(
                updates_dir=self.updates, current_version="1.1.0", runtime_abi=1,
                frozen=True, manifest_url=manifest_url,
            )
            st = mgr.check_and_stage(force=False)
            self.assertEqual(st["state"], "staged")
            self.assertEqual(st["staged_version"], "1.1.1")
            self.assertTrue((self.updates / "releases" / "1.1.1" / "app.py").is_file())
            self.assertEqual(load_state(self.updates)["status"], "staged")

        # Next launch activates 1.1.1 as pending_verify -> healthy
        bundled = self.root / "bundled"
        (bundled / "core").mkdir(parents=True)
        (bundled / "app.py").write_text("def main(argv=None):\n    return 0\n", encoding="utf-8")
        (bundled / "core" / "version.py").write_text('APP_VERSION = "1.1.0"\n', encoding="utf-8")
        chosen_dir, chosen_ver = launcher.select_app_dir(self.updates, bundled, 1)
        self.assertEqual(chosen_ver, "1.1.1")
        self.assertEqual(chosen_dir, self.updates / "releases" / "1.1.1")
        self.assertEqual(load_state(self.updates)["status"], "pending_verify")
        self.assertEqual(load_state(self.updates)["boot_attempts"], 1)
        mark_boot_healthy(self.updates, "1.1.1")
        self.assertEqual(load_state(self.updates)["status"], "healthy")
        self.assertEqual(load_state(self.updates)["boot_attempts"], 0)

        # Tier 2 routing when min_runtime > RUNTIME_ABI (does not auto-download)
        tier2_manifest = {
            "schema_version": 1,
            "version": "1.2.0",
            "notes": ["Upgrade Chromium"],
            "min_runtime": 2,
            "app_payload": None,
            "installers": {
                "macos-arm64": {
                    "url": "https://github.com/Keblinger/pidi-ukp-autofill/releases/download/v1.2.0/PIDI-UKP-Autofill-1.2.0-macOS-arm64.dmg",
                    "size": 389000000,
                    "sha256": "a" * 64,
                },
                "windows-x64": {
                    "url": "https://github.com/Keblinger/pidi-ukp-autofill/releases/download/v1.2.0/PIDI-UKP-Autofill-1.2.0-Windows-x64-Setup.exe",
                    "size": 388000000,
                    "sha256": "b" * 64,
                },
            },
        }
        with (
            patch.object(runtime_config, "UPDATE_PUBLIC_KEY", self.pub_hex),
            patch("core.updater._build_opener", return_value=self._mock_opener({manifest_url: json.dumps(tier2_manifest).encode("utf-8")})),
        ):
            mgr2 = UpdateManager(
                updates_dir=self.updates, current_version="1.1.1", runtime_abi=1,
                frozen=True, manifest_url=manifest_url,
            )
            st2 = mgr2.check_and_stage(force=True)
            self.assertEqual(st2["state"], "installer_available")
            self.assertEqual(st2["tier"], "installer")
            self.assertEqual(st2["latest_version"], "1.2.0")

    def test_auto_check_runs_on_every_launch_without_interval_throttle(self) -> None:
        manifest_url = "https://github.com/Keblinger/pidi-ukp-autofill/releases/latest/download/update-manifest.json"
        manifest = {
            "schema_version": 1,
            "version": "1.1.0",
            "notes": [],
            "min_runtime": 1,
            "app_payload": None,
            "installers": {},
        }
        calls = 0

        class _CountingOpener:
            def open(self, req, timeout=15):  # noqa: ARG002
                nonlocal calls
                calls += 1
                return _FakeResponse(json.dumps(manifest).encode("utf-8"))

        with (
            patch.object(runtime_config, "UPDATE_PUBLIC_KEY", self.pub_hex),
            patch("core.updater._build_opener", return_value=_CountingOpener()),
        ):
            mgr = UpdateManager(
                updates_dir=self.updates,
                current_version="1.1.0",
                runtime_abi=1,
                frozen=True,
                manifest_url=manifest_url,
            )
            st1 = mgr.check_and_stage(force=False)
            st2 = mgr.check_and_stage(force=False)

        self.assertEqual(st1["state"], "up_to_date")
        self.assertEqual(st2["state"], "up_to_date")
        self.assertEqual(calls, 2)

    def test_launcher_auto_rollback_on_exception_and_crash_loop(self) -> None:
        bundled = self.root / "bundled"
        (bundled / "core").mkdir(parents=True)
        (bundled / "app.py").write_text("def main(argv=None):\n    return 42\n", encoding="utf-8")
        (bundled / "core" / "version.py").write_text('APP_VERSION = "1.1.0"\n', encoding="utf-8")

        bad_rel = self.updates / "releases" / "1.1.1"
        (bad_rel / "core").mkdir(parents=True)
        (bad_rel / "app.py").write_text("def main(argv=None):\n    raise RuntimeError('boom')\n", encoding="utf-8")
        (bad_rel / "core" / "version.py").write_text('APP_VERSION = "1.1.1"\n', encoding="utf-8")
        save_state(
            self.updates,
            {
                "active_version": "1.1.1",
                "active_min_runtime": 1,
                "previous_version": None,
                "status": "staged",
                "boot_attempts": 0,
                "bad_versions": [],
                "last_checked": 0.0,
            },
        )
        orig_path = list(sys.path)
        saved_modules = {
            name: mod
            for name, mod in sys.modules.items()
            if name == "app" or name == "core" or name.startswith("core.")
        }
        try:
            rc = launcher.run_with_rollback([], self.updates, bundled, 1, logs_dir=self.root / "logs")
            self.assertEqual(rc, 42)
        finally:
            sys.path[:] = orig_path
            launcher._purge_app_modules()
            sys.modules.update(saved_modules)
        st = load_state(self.updates)
        self.assertIsNone(st["active_version"])
        self.assertIn("1.1.1", st["bad_versions"])
        self.assertTrue((self.root / "logs" / "updater_rollback.log").is_file())

        # Hard crash-loop (boot_attempts >= 2 while pending_verify)
        save_state(
            self.updates,
            {
                "active_version": "1.1.2",
                "active_min_runtime": 1,
                "previous_version": None,
                "status": "pending_verify",
                "boot_attempts": 2,
                "bad_versions": [],
                "last_checked": 0.0,
            },
        )
        chosen_dir, chosen_ver = launcher.select_app_dir(self.updates, bundled, 1)
        self.assertIsNone(chosen_ver)
        self.assertEqual(chosen_dir, bundled)
        self.assertIn("1.1.2", load_state(self.updates)["bad_versions"])


class TestUpdateEndpointsAndCLI(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mgr = UpdateManager(
            updates_dir=self.root / "updates",
            current_version=APP_VERSION,
            runtime_abi=1,
            frozen=True,
            public_key_hex="00" * 32,
        )
        self.patches = patch.multiple(
            web_app,
            UPDATE_MANAGER=self.mgr,
            FROZEN=True,
            STATE=dict(session=web_app._empty_session(), run=web_app._empty_run(), stop_event=None),
            _DESKTOP_CONTROLS={"request_restart": None, "request_exit": None},
        )
        self.patches.start()
        self.addCleanup(self.patches.stop)

    def _make_handler(self, path: str, headers: dict[str, str] | None = None) -> web_app.AppHandler:
        handler = object.__new__(web_app.AppHandler)
        handler.path = path
        handler.headers = headers or {}
        handler._send_json = Mock()
        return handler

    def test_status_csrf_and_busy_guards(self) -> None:
        h_get = self._make_handler("/api/update/status")
        h_get.do_GET()
        self.assertEqual(h_get._send_json.call_args.args[0], 200)
        self.assertEqual(h_get._send_json.call_args.args[1]["current_version"], APP_VERSION)

        for route in ("/api/update/check", "/api/update/restart", "/api/update/install-runtime"):
            h_csrf = self._make_handler(route, {"Sec-Fetch-Site": "cross-site"})
            h_csrf.do_POST()
            self.assertEqual(h_csrf._send_json.call_args.args[0], 403)

        web_app.STATE["run"]["running"] = True
        for route in ("/api/update/restart", "/api/update/install-runtime"):
            h_busy = self._make_handler(route)
            h_busy.do_POST()
            self.assertEqual(h_busy._send_json.call_args.args[0], 409)
        web_app.STATE["run"]["running"] = False

        with web_app.ACTION_LOCK:
            h_locked = self._make_handler("/api/update/restart")
            h_locked.do_POST()
            self.assertEqual(h_locked._send_json.call_args.args[0], 409)

        # Restart succeeds when staged + desktop callback available
        restart_cb = Mock()
        web_app._DESKTOP_CONTROLS["request_restart"] = restart_cb
        with self.mgr._lock:
            self.mgr._status.update(state="staged", staged_version="1.1.1")
        h_restart = self._make_handler("/api/update/restart")
        h_restart.do_POST()
        self.assertEqual(h_restart._send_json.call_args.args[0], 200)
        self.assertTrue(h_restart._send_json.call_args.args[1]["restarting"])
        restart_cb.assert_called_once()

    def test_packaging_cli_roundtrip_with_temp_key(self) -> None:
        seed, pub = ed25519.generate_keypair()
        key_file = self.root / "signing.key"
        key_file.write_text(seed.hex(), encoding="utf-8")
        out_dir = self.root / "out"
        notes_file = self.root / "notes.txt"
        notes_file.write_text("Perbaikan A\nPerbaikan B\n", encoding="utf-8")
        with patch.object(runtime_config, "UPDATE_PUBLIC_KEY", pub.hex()):
            self.assertEqual(
                pkg_cli.main(
                    [
                        "build-payload", "--version", APP_VERSION, "--output", str(out_dir),
                        "--private-key-file", str(key_file),
                    ]
                ),
                0,
            )
            meta_path = out_dir / f"pidi-app-{APP_VERSION}.meta.json"
            zip_path = out_dir / f"pidi-app-{APP_VERSION}.zip"
            manifest_path = out_dir / "update-manifest.json"
            sha_path = out_dir / "SHA256SUMS.txt"
            self.assertEqual(
                pkg_cli.main(
                    [
                        "build-manifest", "--version", APP_VERSION,
                        "--payload-meta", str(meta_path),
                        "--notes-file", str(notes_file),
                        "--output", str(manifest_path),
                        "--sha256-out", str(sha_path),
                        "--private-key-file", str(key_file),
                    ]
                ),
                0,
            )
            self.assertEqual(
                pkg_cli.main(
                    [
                        "verify-manifest", "--manifest", str(manifest_path),
                        "--payload", str(zip_path),
                    ]
                ),
                0,
            )
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["notes"], ["Perbaikan A", "Perbaikan B"])
            self.assertTrue(sha_path.is_file())


if __name__ == "__main__":
    unittest.main()
