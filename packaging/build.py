"""Build the self-contained installer for the current operating system."""

from __future__ import annotations

import argparse
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import sysconfig
import importlib.util
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.version import APP_VERSION

_PAYLOAD_SPEC = importlib.util.spec_from_file_location(
    "pidi_package_app_payload", Path(__file__).resolve().parent / "package_app_payload.py"
)
assert _PAYLOAD_SPEC and _PAYLOAD_SPEC.loader
_PAYLOAD_MOD = importlib.util.module_from_spec(_PAYLOAD_SPEC)
_PAYLOAD_SPEC.loader.exec_module(_PAYLOAD_MOD)
collect_payload_files = _PAYLOAD_MOD.collect_payload_files

MAC = sys.platform == "darwin"
ARCH = platform.machine().lower()
BUILD = ROOT / "build" / (f"packaging-{ARCH}" if MAC else "packaging")
DIST = ROOT / "dist"
APP_NAME = "PIDI UKP Autofill"


def run(*args: str | Path, **kwargs) -> None:
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def build_macos(bundle: Path, version: str, arch: str, output: Path) -> None:
    resources = bundle / "Contents" / "Resources"
    copy_browsers(BUILD / "playwright-browsers", resources / "playwright-browsers")
    info_plist = bundle / "Contents" / "Info.plist"
    info = plistlib.loads(info_plist.read_bytes())
    info.update(CFBundleVersion=version, CFBundleShortVersionString=version)
    info_plist.write_bytes(plistlib.dumps(info))
    # Re-seal the app after adding browser resources. This is an ad-hoc signature.
    run("codesign", "--force", "--sign", "-", bundle)
    run("codesign", "--verify", "--strict", bundle)
    run(bundle / "Contents" / "MacOS" / APP_NAME, "--check-bundle")

    stage = BUILD / "dmg"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir()
    run("ditto", bundle, stage / bundle.name)
    (stage / "Applications").symlink_to("/Applications")
    image = output / f"PIDI-UKP-Autofill-{version}-macOS-{arch}.dmg"
    run("hdiutil", "create", "-ov", "-volname", APP_NAME, "-srcfolder", stage, "-format", "UDZO", image)
    run("hdiutil", "verify", image)
    print(f"Installer: {image}")


def copy_browsers(source: Path, destination: Path) -> None:
    destination.mkdir()
    for component in sorted(source.iterdir()):
        if component.is_dir() and component.name.startswith(("chromium-", "chromium_headless_shell-", "ffmpeg-")):
            shutil.copytree(component, destination / component.name, symlinks=True)


def license_files() -> list[tuple[Path, str]]:
    python_license = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
    if not python_license.is_file():
        python_license = Path(sys.base_prefix) / "LICENSE.txt"
    licenses = [(python_license, "licenses/Python")]
    for file in sorted((ROOT / "packaging" / "licenses").glob("*/LICENCE.*")):
        licenses.append((file, f"licenses/{file.parent.name}"))
    pkg_names = ["playwright", "greenlet", "filelock", "pyinstaller"]
    if importlib.util.find_spec("certifi") is not None:
        pkg_names.append("certifi")
    for name in pkg_names:
        package = distribution(name)
        for file in package.files or ():
            if file.name.startswith(("LICENSE", "COPYING")) and ".dist-info" in file.parts[0]:
                licenses.append((file.locate(), f"licenses/{name}"))
    return licenses


def stage_app_bundle(destination: Path) -> Path:
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    for src, rel in collect_payload_files(ROOT):
        target = destination / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=APP_VERSION)
    parser.add_argument("--iscc", default="ISCC.exe", help="Path to the Inno Setup compiler on Windows")
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version, flags=re.ASCII):
        parser.error("--version must have the form MAJOR.MINOR.PATCH")
    if args.version != APP_VERSION:
        parser.error(f"--version ({args.version}) must match core/version.py APP_VERSION ({APP_VERSION})")

    if not (MAC and ARCH in ("arm64", "x86_64") or sys.platform == "win32" and ARCH == "amd64"):
        parser.error("Use native macOS arm64/x86_64 or Windows x64 Python.")

    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(exist_ok=True)
    browsers = BUILD / "playwright-browsers"
    python = ["/usr/bin/arch", f"-{ARCH}", sys.executable] if MAC else [sys.executable]
    run(*python, "-m", "playwright", "install", "chromium",
        env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(browsers)})

    app_bundle = stage_app_bundle(BUILD / "app_bundle")
    freeze = [
        *python, "-m", "PyInstaller", "--noconfirm", "--windowed",
        "--name", APP_NAME, "--specpath", BUILD, "--workpath", BUILD / "freeze",
        "--distpath", BUILD / "dist",
        "--exclude-module", "app",
        "--exclude-module", "core",
    ]
    if importlib.util.find_spec("certifi") is not None:
        freeze.extend(["--collect-data", "certifi"])
    if MAC:
        freeze.extend(["--target-arch", ARCH, "--osx-bundle-identifier", "io.github.keblinger.pidi-ukp-autofill"])
    resources: list[tuple[Path, str]] = [
        (app_bundle, "app_bundle"),
        (ROOT / "LICENSE", "."),
        *license_files(),
    ]
    for source, destination in resources:
        freeze.extend(["--add-data", f"{source}{os.pathsep}{destination}"])
    run(*freeze, ROOT / "launcher.py", env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(BUILD / "cache")})

    if MAC:
        build_macos(BUILD / "dist" / f"{APP_NAME}.app", args.version, ARCH, DIST)
    else:
        app_dir = BUILD / "dist" / APP_NAME
        copy_browsers(browsers, app_dir / "playwright-browsers")
        report = BUILD / "bundle-check.log"
        report.unlink(missing_ok=True)
        try:
            run(app_dir / f"{APP_NAME}.exe", "--check-bundle", timeout=120,
                env={**os.environ, "PIDI_BUNDLE_CHECK_LOG": str(report)})
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if report.is_file():
                print(report.read_text(encoding="utf-8"), file=sys.stderr)
            raise
        run(args.iscc, f"/DAppVersion={args.version}", ROOT / "packaging" / "windows.iss")


if __name__ == "__main__":
    main()
