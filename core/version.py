"""Single source of truth for PIDI UKP Autofill version and update constants."""

from __future__ import annotations

import re

from runtime_config import (
    ALLOWED_UPDATE_HOSTS,
    EXIT_CODE_RESTART,
    GITHUB_REPO,
    MANIFEST_URL,
    RELEASES_URL,
    RUNTIME_ABI,
    UPDATE_PUBLIC_KEY,
)

APP_VERSION = "1.1.1"

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$", flags=re.ASCII)


def parse_version(version: str) -> tuple[int, int, int]:
    """Parse a strict MAJOR.MINOR.PATCH version string into a comparable tuple."""
    if not isinstance(version, str):
        raise ValueError(f"Versi harus berupa teks: {version!r}")
    match = _SEMVER_RE.fullmatch(version.strip())
    if not match:
        raise ValueError(f"Format versi tidak valid (gunakan MAJOR.MINOR.PATCH): {version!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


__all__ = [
    "APP_VERSION",
    "ALLOWED_UPDATE_HOSTS",
    "EXIT_CODE_RESTART",
    "GITHUB_REPO",
    "MANIFEST_URL",
    "RELEASES_URL",
    "RUNTIME_ABI",
    "UPDATE_PUBLIC_KEY",
    "parse_version",
]
