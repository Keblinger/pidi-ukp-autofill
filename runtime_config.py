"""Immutable runtime settings frozen into launcher.py.

This module is intentionally kept outside app_bundle so a downloaded Tier 1
app payload cannot tamper with the update host allowlist, signing public key,
or runtime ABI level.
"""

from __future__ import annotations

RUNTIME_ABI = 1
GITHUB_REPO = "Keblinger/pidi-ukp-autofill"
MANIFEST_URL = f"https://github.com/{GITHUB_REPO}/releases/latest/download/update-manifest.json"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
ALLOWED_UPDATE_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "github-releases.githubusercontent.com",
    }
)
# Populated by packaging/package_app_payload.py generate-keys --update-config
UPDATE_PUBLIC_KEY = "0f6972eba51a024eda40e1f0cfb8c4ff8fdc231f171d4cb82e8a670eee75042d"
EXIT_CODE_RESTART = 75
