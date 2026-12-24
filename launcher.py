#!/usr/bin/env python3
"""Frozen bootstrapper for PIDI UKP Autofill.

Selects between the immutable bundled app_bundle/ and a verified Tier 1 update
stored under DATA_DIR/updates/releases/<version>/, with automatic crash-loop
rollback and clean self-restart support.

This module must NEVER import app or core at top level.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

import runtime_config

if getattr(sys, "frozen", False):
    import _runtime_deps  # noqa: F401

_STATE_FILE = "state.json"
_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$", flags=re.ASCII)
_APP_VERSION_RE = re.compile(r"""^APP_VERSION\s*=\s*["'](\d+\.\d+\.\d+)["']""", re.MULTILINE)


def _parse_version(version: str) -> tuple[int, int, int]:
    match = _SEMVER_RE.fullmatch((version or "").strip())
    if not match:
        raise ValueError(f"Format versi tidak valid: {version!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _parse_wait_pid(argv: list[str]) -> tuple[int | None, list[str]]:
    wait_pid: int | None = None
    cleaned: list[str] = []
    idx = 0
    while idx < len(argv):
        if argv[idx] == "--wait-pid" and idx + 1 < len(argv):
            try:
                wait_pid = int(argv[idx + 1])
            except ValueError:
                wait_pid = None
            idx += 2
            continue
        cleaned.append(argv[idx])
        idx += 1
    return wait_pid, cleaned


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        synchronize = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return False
        try:
            wait_timeout = 0x00000102
            return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == wait_timeout
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _wait_for_pid(pid: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and _pid_alive(pid):
        time.sleep(0.15)


def data_dir() -> Path:
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PIDI UKP Autofill"
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return local_app_data / "PIDI UKP Autofill"


def bundled_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass) / "app_bundle"
        return Path(sys.executable).resolve().parent / "app_bundle"
    return Path(__file__).resolve().parent


def read_payload_version(app_dir: Path) -> str:
    version_file = app_dir / "core" / "version.py"
    text = version_file.read_text(encoding="utf-8")
    match = _APP_VERSION_RE.search(text)
    if not match:
        raise ValueError(f"APP_VERSION tidak ditemukan di {version_file}")
    return match.group(1)


def _load_state(updates_dir: Path) -> dict[str, Any]:
    default: dict[str, Any] = {
        "active_version": None,
        "active_min_runtime": 1,
        "previous_version": None,
        "status": "healthy",
        "boot_attempts": 0,
        "bad_versions": [],
        "last_checked": 0.0,
    }
    path = updates_dir / _STATE_FILE
    if not path.is_file():
        return default
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    if not isinstance(raw, dict):
        return default
    default.update(raw)
    if not isinstance(default.get("bad_versions"), list):
        default["bad_versions"] = []
    if not isinstance(default.get("boot_attempts"), int):
        default["boot_attempts"] = 0
    if not isinstance(default.get("active_min_runtime"), int):
        default["active_min_runtime"] = 1
    return default


def _save_state(updates_dir: Path, state: dict[str, Any]) -> None:
    updates_dir.mkdir(parents=True, exist_ok=True)
    target = updates_dir / _STATE_FILE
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


def _is_valid_release(
    rel_dir: Path,
    version: str,
    bundled_ver: str,
    min_runtime: int,
    runtime_abi: int,
    bad_versions: set[str],
) -> bool:
    if not version or version in bad_versions:
        return False
    if min_runtime > runtime_abi:
        return False
    try:
        if _parse_version(version) <= _parse_version(bundled_ver):
            return False
    except ValueError:
        return False
    if not (rel_dir / "app.py").is_file() or not (rel_dir / "core" / "version.py").is_file():
        return False
    try:
        return read_payload_version(rel_dir) == version
    except (OSError, ValueError):
        return False


def select_app_dir(updates_dir: Path, bundled_dir: Path, runtime_abi: int) -> tuple[Path, str | None]:
    """Choose the active payload directory and update boot attempt counters atomically."""
    bundled_ver = read_payload_version(bundled_dir)
    state = _load_state(updates_dir)
    changed = False

    for _ in range(3):
        active = state.get("active_version")
        if not isinstance(active, str) or not active:
            break

        bad_versions = [v for v in state.get("bad_versions", []) if isinstance(v, str)]
        bad_set = set(bad_versions)
        status = state.get("status", "healthy")
        attempts = int(state.get("boot_attempts", 0))
        prev = state.get("previous_version")
        prev_ver = prev if isinstance(prev, str) and prev != active and prev not in bad_set else None

        # Crash-loop guard: two unsuccessful starts while pending_verify trigger auto-rollback.
        if status == "pending_verify" and attempts >= 2:
            if active not in bad_set:
                bad_versions.append(active)
            state.update(
                bad_versions=bad_versions,
                active_version=prev_ver,
                previous_version=None,
                status="healthy",
                boot_attempts=0,
            )
            changed = True
            continue

        rel_dir = updates_dir / "releases" / active
        min_rt = int(state.get("active_min_runtime", 1))
        if _is_valid_release(rel_dir, active, bundled_ver, min_rt, runtime_abi, bad_set):
            if status in ("staged", "pending_verify"):
                state["status"] = "pending_verify"
                state["boot_attempts"] = attempts + 1
                changed = True
            if changed:
                _save_state(updates_dir, state)
            return rel_dir, active

        # Release is missing, older than bundled installer, blacklisted, or requires newer runtime.
        state.update(
            active_version=prev_ver,
            previous_version=None,
            status="healthy",
            boot_attempts=0,
        )
        changed = True

    if changed:
        _save_state(updates_dir, state)
    return bundled_dir, None


def _purge_app_modules() -> None:
    for mod_name in list(sys.modules):
        if mod_name == "app" or mod_name == "core" or mod_name.startswith("core."):
            sys.modules.pop(mod_name, None)


def _record_rollback(logs_dir: Path, bad_version: str, tb_text: str) -> None:
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = logs_dir / "updater_rollback.log"
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with log_file.open("a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] Rollback dari versi {bad_version}\n{tb_text}\n")
    except OSError:
        pass


def _rollback_version(updates_dir: Path, bad_version: str, bundled_ver: str, runtime_abi: int) -> None:
    state = _load_state(updates_dir)
    bad_versions = [v for v in state.get("bad_versions", []) if isinstance(v, str)]
    if bad_version not in bad_versions:
        bad_versions.append(bad_version)
    bad_set = set(bad_versions)
    prev = state.get("previous_version")
    fallback: str | None = None
    if isinstance(prev, str) and prev not in bad_set:
        rel_dir = updates_dir / "releases" / prev
        if _is_valid_release(rel_dir, prev, bundled_ver, 1, runtime_abi, bad_set):
            fallback = prev
    state.update(
        bad_versions=bad_versions,
        active_version=fallback,
        previous_version=None,
        status="healthy",
        boot_attempts=0,
    )
    _save_state(updates_dir, state)


def _restart_self(port: str) -> int:
    if sys.platform == "darwin":
        os.execv(sys.executable, [sys.executable, "--port", port, "--skip-open-browser"])
        return 0
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [sys.executable, "--port", port, "--skip-open-browser", "--wait-pid", str(os.getpid())],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )
    return 0


def run_with_rollback(
    argv: list[str],
    updates_dir: Path,
    bundled_dir: Path,
    runtime_abi: int,
    logs_dir: Path | None = None,
) -> int:
    """Import and execute app.main() from the active payload, rolling back on startup failure."""
    bundled_ver = read_payload_version(bundled_dir)
    os.environ["PIDI_BUNDLED_VERSION"] = bundled_ver
    check_bundle = "--check-bundle" in argv
    attempted: set[str] = set()
    active_logs_dir = logs_dir or (updates_dir.parent / "logs")

    while True:
        if check_bundle:
            app_dir, chosen_version = bundled_dir, None
        else:
            app_dir, chosen_version = select_app_dir(updates_dir, bundled_dir, runtime_abi)

        if chosen_version is not None and chosen_version in attempted:
            _rollback_version(updates_dir, chosen_version, bundled_ver, runtime_abi)
            app_dir, chosen_version = bundled_dir, None

        if chosen_version is not None:
            attempted.add(chosen_version)

        app_dir_str = str(app_dir.resolve())
        os.environ["PIDI_APP_ROOT"] = app_dir_str
        _purge_app_modules()
        if app_dir_str in sys.path:
            sys.path.remove(app_dir_str)
        sys.path.insert(0, app_dir_str)

        try:
            import app  # type: ignore[import-not-found]

            return int(app.main(argv))
        except Exception as exc:
            if chosen_version is None:
                raise
            state_after = _load_state(updates_dir)
            still_unverified = (
                state_after.get("active_version") == chosen_version
                and state_after.get("status") != "healthy"
            )
            if not still_unverified and not isinstance(exc, (ImportError, SyntaxError)):
                raise
            _record_rollback(active_logs_dir, chosen_version, traceback.format_exc())
            _rollback_version(updates_dir, chosen_version, bundled_ver, runtime_abi)
            if app_dir_str in sys.path:
                sys.path.remove(app_dir_str)
            _purge_app_modules()
            # Loop retries once with previous_version or bundled_dir.


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    wait_pid, cleaned_argv = _parse_wait_pid(raw_argv)
    if wait_pid is not None:
        _wait_for_pid(wait_pid)

    base_data = data_dir()
    updates_dir = base_data / "updates"
    bundled_dir = bundled_app_dir()
    check_bundle = "--check-bundle" in cleaned_argv
    try:
        rc = run_with_rollback(
            cleaned_argv,
            updates_dir=updates_dir,
            bundled_dir=bundled_dir,
            runtime_abi=runtime_config.RUNTIME_ABI,
            logs_dir=base_data / "logs",
        )
    except Exception:
        if not check_bundle:
            raise
        report = os.environ.get("PIDI_BUNDLE_CHECK_LOG")
        if not report:
            raise
        Path(report).write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    if rc == runtime_config.EXIT_CODE_RESTART and getattr(sys, "frozen", False):
        port = os.environ.get("PIDI_RESTART_PORT", "8765")
        return _restart_self(port)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
