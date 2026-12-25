"""Unit tests for automatic dev->main release resolution and installer re-signing."""

from __future__ import annotations

import importlib.util
import io
import json
import py_compile
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import runtime_config
from core import ed25519
from core.updater import _verify_ed25519_hex, installer_signing_message


def _load_packaging_module(name: str, filename: str):
    path = ROOT / "packaging" / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RESOLVE_MOD = _load_packaging_module("pidi_resolve_release_test", "resolve_release.py")
PAYLOAD_MOD = _load_packaging_module("pidi_package_payload_test", "package_app_payload.py")


class ReleaseAutomationTests(unittest.TestCase):
    def test_docs_tests_ci_only_skips_release(self) -> None:
        res = RESOLVE_MOD.resolve_release(
            event="push",
            ref_type="branch",
            ref_name="main",
            changed_files=[
                "README.md",
                "packaging/RELEASE_GUIDE.md",
                ".github/workflows/build-installers.yml",
                "tests/test_core.py",
                "packaging/resolve_release.py",
            ],
            latest_tag="v1.1.0",
            latest_version="1.1.0",
            current_app_version="1.1.0",
        )
        self.assertEqual(res["should_publish"], "false")
        self.assertEqual(res["build_installers"], "false")
        self.assertEqual(res["needs_version_commit"], "false")
        self.assertEqual(res["release_tier"], "skip")
        self.assertEqual(res["skip_reason"], "no-app-or-runtime-changes")

    def test_app_change_auto_bumps_patch_tier1(self) -> None:
        for changed in (["app.py"], ["web/index.html"], ["core/ukp_runner.py"]):
            with self.subTest(changed=changed):
                res = RESOLVE_MOD.resolve_release(
                    event="push",
                    ref_type="branch",
                    ref_name="main",
                    changed_files=changed,
                    latest_tag="v1.1.0",
                    latest_version="1.1.0",
                    current_app_version="1.1.0",
                )
                self.assertEqual(res["should_publish"], "true")
                self.assertEqual(res["version"], "1.1.1")
                self.assertEqual(res["needs_version_commit"], "true")
                self.assertEqual(res["build_installers"], "false")
                self.assertEqual(res["release_tier"], "tier1")

    def test_manual_minor_bump_is_respected_without_extra_commit(self) -> None:
        res = RESOLVE_MOD.resolve_release(
            event="push",
            ref_type="branch",
            ref_name="main",
            changed_files=["app.py", "core/version.py"],
            latest_tag="v1.1.0",
            latest_version="1.1.0",
            current_app_version="1.2.0",
        )
        self.assertEqual(res["should_publish"], "true")
        self.assertEqual(res["version"], "1.2.0")
        self.assertEqual(res["needs_version_commit"], "false")
        self.assertEqual(res["build_installers"], "false")
        self.assertEqual(res["release_tier"], "tier1")

    def test_stale_app_version_uses_latest_tag_plus_patch(self) -> None:
        res = RESOLVE_MOD.resolve_release(
            event="push",
            ref_type="branch",
            ref_name="main",
            changed_files=["app.py"],
            latest_tag="v1.1.3",
            latest_version="1.1.3",
            current_app_version="1.1.0",
        )
        self.assertEqual(res["should_publish"], "true")
        self.assertEqual(res["version"], "1.1.4")
        self.assertEqual(res["needs_version_commit"], "true")
        self.assertEqual(res["build_installers"], "false")

    def test_runtime_change_triggers_tier2_installers(self) -> None:
        for changed in (["runtime_config.py"], ["launcher.py"], ["packaging/requirements.txt"]):
            with self.subTest(changed=changed):
                res = RESOLVE_MOD.resolve_release(
                    event="push",
                    ref_type="branch",
                    ref_name="main",
                    changed_files=changed,
                    latest_tag="v1.1.0",
                    latest_version="1.1.0",
                    current_app_version="1.1.0",
                )
                self.assertEqual(res["should_publish"], "true")
                self.assertEqual(res["build_installers"], "true")
                self.assertEqual(res["release_tier"], "tier2")
                self.assertEqual(res["version"], "1.1.1")
                self.assertEqual(res["needs_version_commit"], "true")

    def test_skip_markers_suppress_release(self) -> None:
        for msg in ("Fix typo [skip ci]", "Update data [skip release]", "WIP [no release]"):
            with self.subTest(msg=msg):
                res = RESOLVE_MOD.resolve_release(
                    event="push",
                    ref_type="branch",
                    ref_name="main",
                    head_commit_msg=msg,
                    changed_files=["app.py"],
                    latest_tag="v1.1.0",
                    latest_version="1.1.0",
                    current_app_version="1.1.0",
                )
                self.assertEqual(res["should_publish"], "false")
                self.assertEqual(res["release_tier"], "skip")
                self.assertEqual(res["skip_reason"], "commit-skip-marker")

    def test_pull_request_never_publishes(self) -> None:
        res = RESOLVE_MOD.resolve_release(
            event="pull_request",
            ref_type="branch",
            ref_name="12/merge",
            changed_files=["app.py", "runtime_config.py"],
            latest_tag="v1.1.0",
            latest_version="1.1.0",
            current_app_version="1.1.0",
        )
        self.assertEqual(res["should_publish"], "false")
        self.assertEqual(res["build_installers"], "false")
        self.assertEqual(res["release_tier"], "skip")
        self.assertEqual(res["skip_reason"], "pull-request")

    def test_tag_push_builds_tier2_without_version_commit(self) -> None:
        res = RESOLVE_MOD.resolve_release(
            event="push",
            ref_type="tag",
            ref_name="v1.2.0",
            latest_tag="v1.2.0",
            latest_version="1.2.0",
            current_app_version="1.2.0",
        )
        self.assertEqual(res["should_publish"], "true")
        self.assertEqual(res["version"], "1.2.0")
        self.assertEqual(res["build_installers"], "true")
        self.assertEqual(res["needs_version_commit"], "false")
        self.assertEqual(res["release_tier"], "tier2")

    def test_workflow_dispatch_auto_version_app_only(self) -> None:
        res = RESOLVE_MOD.resolve_release(
            event="workflow_dispatch",
            ref_type="branch",
            ref_name="main",
            input_version="auto",
            input_app_only="true",
            input_publish="true",
            latest_tag="v1.1.0",
            latest_version="1.1.0",
            current_app_version="1.1.0",
        )
        self.assertEqual(res["should_publish"], "true")
        self.assertEqual(res["version"], "1.1.1")
        self.assertEqual(res["needs_version_commit"], "true")
        self.assertEqual(res["build_installers"], "false")
        self.assertEqual(res["release_tier"], "tier1")

    def test_set_version_updates_temp_version_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vf = Path(tmp) / "version.py"
            vf.write_text('"""doc"""\nAPP_VERSION = "1.1.0"\n', encoding="utf-8")
            RESOLVE_MOD.set_version_in_file(vf, "1.1.1")
            self.assertIn('APP_VERSION = "1.1.1"', vf.read_text(encoding="utf-8"))

    def test_set_version_invalidates_same_second_pyc_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vf = Path(tmp) / "tmp_ver_mod.py"
            vf.write_text('"""doc"""\nAPP_VERSION = "1.1.0"\n', encoding="utf-8")
            pyc_path = Path(importlib.util.cache_from_source(str(vf)))
            py_compile.compile(str(vf), cfile=str(pyc_path), doraise=True)
            self.assertTrue(pyc_path.is_file())

            RESOLVE_MOD.set_version_in_file(vf, "1.1.1")
            self.assertFalse(pyc_path.exists())

            proc = subprocess.run(
                [sys.executable, "-c", f"import sys; sys.path.insert(0, {tmp!r}); import tmp_ver_mod; print(tmp_ver_mod.APP_VERSION)"],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.stdout.strip(), "1.1.1")

    def test_fetch_previous_installers_resigns_valid_and_rejects_tampered(self) -> None:
        seed, pub = ed25519.generate_keypair()
        sha_good = "a" * 64
        sha_bad = "b" * 64
        size = 123456
        sig_good = ed25519.sign(
            seed, installer_signing_message("1.1.0", "windows-x64", sha_good, size)
        ).hex()
        sig_bad = "00" * 64
        prev_manifest = {
            "schema_version": 1,
            "version": "1.1.0",
            "min_runtime": 1,
            "release_url": "https://github.com/Keblinger/pidi-ukp-autofill/releases/tag/v1.1.0",
            "installers": {
                "windows-x64": {
                    "url": "https://github.com/Keblinger/pidi-ukp-autofill/releases/download/v1.1.0/Setup.exe",
                    "size": size,
                    "sha256": sha_good,
                    "sig_ed25519": sig_good,
                },
                "macos-arm64": {
                    "url": "https://github.com/Keblinger/pidi-ukp-autofill/releases/download/v1.1.0/arm64.dmg",
                    "size": size,
                    "sha256": sha_bad,
                    "sig_ed25519": sig_bad,
                },
            },
        }
        body = json.dumps(prev_manifest).encode("utf-8")

        class _FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        with (
            patch.object(runtime_config, "UPDATE_PUBLIC_KEY", pub.hex()),
            patch.object(PAYLOAD_MOD.urllib.request, "urlopen", return_value=_FakeResp(body)),
        ):
            carried = PAYLOAD_MOD._fetch_previous_installers(
                "https://github.com/Keblinger/pidi-ukp-autofill/releases/latest/download/update-manifest.json",
                "1.1.1",
                seed,
            )

        self.assertEqual(list(carried.keys()), ["windows-x64"])
        entry = carried["windows-x64"]
        new_msg = installer_signing_message("1.1.1", "windows-x64", sha_good, size)
        old_msg = installer_signing_message("1.1.0", "windows-x64", sha_good, size)
        self.assertTrue(_verify_ed25519_hex(pub.hex(), new_msg, entry["sig_ed25519"]))
        self.assertFalse(_verify_ed25519_hex(pub.hex(), old_msg, entry["sig_ed25519"]))


if __name__ == "__main__":
    unittest.main()
