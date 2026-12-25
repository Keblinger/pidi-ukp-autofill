"""Resolve automatic release decisions, version bumps, and release notes."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.version import APP_VERSION, parse_version

RUNTIME_FILES = frozenset(
    {
        "runtime_config.py",
        "launcher.py",
        "_runtime_deps.py",
        "packaging/requirements.txt",
        "packaging/build.py",
        "packaging/windows.iss",
    }
)
RUNTIME_PREFIXES = ("packaging/licenses/",)
APP_FILES = frozenset({"app.py", "LICENSE"})
APP_PREFIXES = ("core/", "web/", "prompts/", "templates/", "data/")
SKIP_MARKERS = ("[skip ci]", "[skip release]", "[no release]")
_APP_VERSION_RE = re.compile(r"""^APP_VERSION\s*=\s*["']([^"']+)["']""", flags=re.MULTILINE)


def _normalize_path(path: str) -> str:
    return path.strip().replace("\\", "/").lstrip("./")


def classify_changed_files(paths: Iterable[str]) -> tuple[bool, bool]:
    """Return (runtime_changed, app_changed) for a list of repo-relative paths."""
    runtime_changed = False
    app_changed = False
    for raw in paths:
        rel = _normalize_path(raw)
        if not rel or rel == "core/version.py":
            continue
        if rel in RUNTIME_FILES or rel.startswith(RUNTIME_PREFIXES):
            runtime_changed = True
        elif rel in APP_FILES or rel.startswith(APP_PREFIXES):
            app_changed = True
    return runtime_changed, app_changed


def _bump_patch(version: str) -> str:
    major, minor, patch = parse_version(version)
    return f"{major}.{minor}.{patch + 1}"


def _read_app_version(repo_root: Path) -> str:
    version_file = repo_root / "core" / "version.py"
    if not version_file.is_file():
        return APP_VERSION
    text = version_file.read_text(encoding="utf-8")
    match = _APP_VERSION_RE.search(text)
    if not match:
        raise ValueError(f"APP_VERSION tidak ditemukan di {version_file}")
    value = match.group(1).strip()
    parse_version(value)
    return value


def _git_lines(repo_root: Path, *args: str) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def find_latest_tag(repo_root: Path = ROOT) -> tuple[str | None, str | None]:
    """Return (tag_name, version_str) for the highest valid vMAJOR.MINOR.PATCH tag."""
    best: tuple[tuple[int, int, int], str, str] | None = None
    for tag in _git_lines(repo_root, "tag", "--list", "v*.*.*"):
        ver = tag[1:] if tag.startswith("v") else tag
        try:
            parsed = parse_version(ver)
        except ValueError:
            continue
        if best is None or parsed > best[0]:
            best = (parsed, tag, ver)
    if best is None:
        return None, None
    return best[1], best[2]


def list_changed_files_since(repo_root: Path, base_tag: str | None) -> list[str]:
    if base_tag:
        return _git_lines(repo_root, "diff", "--name-only", f"{base_tag}..HEAD")
    return _git_lines(repo_root, "ls-files")


def resolve_release(
    *,
    event: str,
    ref_type: str,
    ref_name: str,
    head_commit_msg: str = "",
    input_version: str = "",
    input_app_only: str = "false",
    input_publish: str = "false",
    changed_files: Iterable[str] = (),
    latest_tag: str | None = None,
    latest_version: str | None = None,
    current_app_version: str = APP_VERSION,
) -> dict[str, str]:
    """Pure decision function for GitHub Actions release automation."""
    parse_version(current_app_version)
    if latest_version is not None:
        parse_version(latest_version)

    base_tag = latest_tag or ""
    event_norm = (event or "").strip().lower()
    ref_type_norm = (ref_type or "").strip().lower()
    ref_name_clean = (ref_name or "").strip()

    if event_norm == "pull_request":
        return {
            "version": current_app_version,
            "should_publish": "false",
            "build_installers": "false",
            "needs_version_commit": "false",
            "base_tag": base_tag,
            "release_tier": "skip",
            "skip_reason": "pull-request",
        }

    if event_norm == "workflow_dispatch":
        should_publish = "true" if str(input_publish).strip().lower() == "true" else "false"
        build_installers = "false" if str(input_app_only).strip().lower() == "true" else "true"
        ver_input = (input_version or "").strip()
        if ver_input.lower() in ("", "auto"):
            if latest_version is None or parse_version(current_app_version) > parse_version(latest_version):
                target = current_app_version
                needs_commit = "false"
            else:
                target = _bump_patch(latest_version)
                needs_commit = "true" if (should_publish == "true" and ref_name_clean == "main") else "false"
        else:
            parse_version(ver_input)
            target = ver_input
            needs_commit = "false"
        return {
            "version": target,
            "should_publish": should_publish,
            "build_installers": build_installers,
            "needs_version_commit": needs_commit,
            "base_tag": base_tag,
            "release_tier": "tier2" if build_installers == "true" else "tier1",
            "skip_reason": "",
        }

    if event_norm == "push" and ref_type_norm == "tag":
        target = ref_name_clean.removeprefix("v")
        parse_version(target)
        return {
            "version": target,
            "should_publish": "true",
            "build_installers": "true",
            "needs_version_commit": "false",
            "base_tag": base_tag,
            "release_tier": "tier2",
            "skip_reason": "",
        }

    if event_norm == "push" and ref_type_norm == "branch" and ref_name_clean == "main":
        msg_lower = (head_commit_msg or "").lower()
        if any(marker in msg_lower for marker in SKIP_MARKERS):
            return {
                "version": current_app_version,
                "should_publish": "false",
                "build_installers": "false",
                "needs_version_commit": "false",
                "base_tag": base_tag,
                "release_tier": "skip",
                "skip_reason": "commit-skip-marker",
            }
        runtime_changed, app_changed = classify_changed_files(changed_files)
        manual_bump = latest_version is None or (
            parse_version(current_app_version) > parse_version(latest_version)
        )
        if not (runtime_changed or app_changed or manual_bump):
            return {
                "version": current_app_version,
                "should_publish": "false",
                "build_installers": "false",
                "needs_version_commit": "false",
                "base_tag": base_tag,
                "release_tier": "skip",
                "skip_reason": "no-app-or-runtime-changes",
            }
        if manual_bump:
            target = current_app_version
            needs_commit = "false"
        else:
            assert latest_version is not None
            target = _bump_patch(latest_version)
            needs_commit = "true"
        if runtime_changed:
            build_installers = "true"
            release_tier = "tier2"
        else:
            build_installers = "false"
            release_tier = "tier1"
        return {
            "version": target,
            "should_publish": "true",
            "build_installers": build_installers,
            "needs_version_commit": needs_commit,
            "base_tag": base_tag,
            "release_tier": release_tier,
            "skip_reason": "",
        }

    return {
        "version": current_app_version,
        "should_publish": "false",
        "build_installers": "false",
        "needs_version_commit": "false",
        "base_tag": base_tag,
        "release_tier": "skip",
        "skip_reason": "non-release-branch",
    }


def _invalidate_pyc_cache(source_file: Path) -> None:
    """Remove cached .pyc files so same-second same-size writes are never shadowed."""
    pycache_dir = source_file.parent / "__pycache__"
    candidates: list[Path] = [source_file.with_suffix(".pyc")]
    if pycache_dir.is_dir():
        candidates.extend(pycache_dir.glob(f"{source_file.stem}.*.pyc"))
        candidates.extend(pycache_dir.glob(f"{source_file.stem}.pyc"))
    for pyc_path in candidates:
        try:
            pyc_path.unlink(missing_ok=True)
        except OSError:
            pass


def set_version_in_file(version_file: Path, new_version: str) -> None:
    """Update APP_VERSION assignment inside a core/version.py file."""
    target = new_version.strip()
    parse_version(target)
    text = version_file.read_text(encoding="utf-8")
    updated, count = _APP_VERSION_RE.subn(f'APP_VERSION = "{target}"', text, count=1)
    if count != 1:
        raise SystemExit(f"Gagal memperbarui APP_VERSION di {version_file} (match={count}).")
    version_file.write_text(updated, encoding="utf-8")
    _invalidate_pyc_cache(version_file)


def _filter_commit_subjects(subjects: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    lines: list[str] = []
    for raw in subjects:
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("chore(release):") or "[skip ci]" in low or "[skip release]" in low:
            continue
        if line in seen:
            continue
        seen.add(line)
        lines.append(line)
        if len(lines) >= 8:
            break
    return lines


def generate_release_notes(
    *,
    repo_root: Path,
    base_tag: str = "",
    notes_input: str = "",
) -> list[str]:
    raw_input = (notes_input or "").strip()
    if raw_input:
        parts: list[str] = []
        for chunk in re.split(r"[\r\n;]+", raw_input):
            cleaned = chunk.strip().lstrip("-*•").strip()
            if cleaned:
                parts.append(cleaned)
            if len(parts) >= 8:
                break
        if parts:
            return parts

    log_args = [f"{base_tag}..HEAD"] if base_tag else ["-n", "8"]
    no_merges = _git_lines(repo_root, "log", *log_args, "--pretty=format:%s", "--no-merges")
    lines = _filter_commit_subjects(no_merges)
    if not lines:
        with_merges = _git_lines(repo_root, "log", *log_args, "--pretty=format:%s")
        lines = _filter_commit_subjects(with_merges)
    return lines or ["Pembaruan dan perbaikan stabilitas."]


def _cmd_resolve(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    latest_tag, latest_version = find_latest_tag(repo_root)
    current_version = _read_app_version(repo_root)
    changed_files: list[str] = []
    if (
        args.event.strip().lower() == "push"
        and args.ref_type.strip().lower() == "branch"
        and args.ref_name.strip() == "main"
    ):
        changed_files = list_changed_files_since(repo_root, latest_tag)

    decision = resolve_release(
        event=args.event,
        ref_type=args.ref_type,
        ref_name=args.ref_name,
        head_commit_msg=args.head_commit_msg,
        input_version=args.input_version,
        input_app_only=args.input_app_only,
        input_publish=args.input_publish,
        changed_files=changed_files,
        latest_tag=latest_tag,
        latest_version=latest_version,
        current_app_version=current_version,
    )
    output_lines = [f"{key}={value}" for key, value in decision.items()]
    for line in output_lines:
        print(line)
    if args.github_output:
        gh_out = Path(args.github_output)
        with gh_out.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(output_lines) + "\n")
    return 0


def _cmd_set_version(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    version_file = repo_root / "core" / "version.py"
    set_version_in_file(version_file, args.version)
    print(f"APP_VERSION diperbarui menjadi {args.version.strip()} ({version_file})")
    return 0


def _cmd_release_notes(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    notes = generate_release_notes(
        repo_root=repo_root,
        base_tag=args.base_tag,
        notes_input=args.notes_input,
    )
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(notes) + "\n", encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_res = sub.add_parser("resolve", help="Tentukan versi, tier, dan apakah rilis dijalankan")
    p_res.add_argument("--event", required=True)
    p_res.add_argument("--ref-type", required=True)
    p_res.add_argument("--ref-name", required=True)
    p_res.add_argument("--head-commit-msg", default="")
    p_res.add_argument("--input-version", default="")
    p_res.add_argument("--input-app-only", default="false")
    p_res.add_argument("--input-publish", default="false")
    p_res.add_argument("--github-output", default="")
    p_res.add_argument("--repo-root", default=str(ROOT))
    p_res.set_defaults(func=_cmd_resolve)

    p_set = sub.add_parser("set-version", help="Perbarui APP_VERSION di core/version.py")
    p_set.add_argument("version")
    p_set.add_argument("--repo-root", default=str(ROOT))
    p_set.set_defaults(func=_cmd_set_version)

    p_notes = sub.add_parser("release-notes", help="Buat file catatan rilis")
    p_notes.add_argument("--base-tag", default="")
    p_notes.add_argument("--notes-input", default="")
    p_notes.add_argument("--output", required=True)
    p_notes.add_argument("--repo-root", default=str(ROOT))
    p_notes.set_defaults(func=_cmd_release_notes)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
