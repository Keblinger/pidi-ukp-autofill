"""Read the portal's paginated ICD dictionary. Store only codes and names locally."""

from __future__ import annotations

import csv
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.schema import API_ORIGIN, HOME_URL, ICD_SEARCH_URL


def open_portal_home(page, timeout=30000) -> dict:
    """Capture the portal session only for the official API origin."""
    auth = {}

    def capture_session(request):
        if request.url.startswith(API_ORIGIN + "/") and "authorization" in request.headers:
            auth["Authorization"] = request.headers["authorization"]

    page.on("request", capture_session)
    try:
        page.goto(HOME_URL, wait_until="networkidle", timeout=timeout)
    finally:
        page.remove_listener("request", capture_session)
    return auth


@contextmanager
def portal_session(profile_dir: Path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(profile_dir), headless=True)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            auth = open_portal_home(page)
            if not auth:
                raise RuntimeError("Silakan login ke portal Kemenkes di Langkah 3.")
            yield page, auth
        finally:
            ctx.close()


def fetch_page(page, auth, query: str, number: int = 1) -> dict:
    try:
        response = page.request.get(
            ICD_SEARCH_URL, params={"page": number, "limit": 100, "icd_name": query},
            headers=auth, max_redirects=0,
        )
    except Exception:
        raise RuntimeError(f"Koneksi ke API ICD-10 gagal pada halaman {number}.") from None
    try:
        if response.status in (401, 403):
            raise RuntimeError("Sesi portal tidak aktif. Silakan login ulang di Langkah 3.")
        if response.status != 200:
            raise RuntimeError(f"API ICD-10 gagal (HTTP {response.status}, halaman {number}).")
        data = response.json()["data"]
        if not isinstance(data["result"], list):
            raise ValueError
        return data
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("Format respons API ICD-10 tidak sesuai.") from None
    finally:
        response.dispose()


def download_catalog(page, auth, path: Path) -> int:
    """Validate pagination and IDs before atomically replacing a previous snapshot."""
    rows = {}
    count = None
    number = 1
    while True:
        data = fetch_page(page, auth, "", number)
        if count is None:
            count = data["count"]
        if not count or data["count"] != count or data["page"] != number or not data["result"]:
            raise RuntimeError(f"Daftar ICD-10 tidak lengkap atau berubah di halaman {number}.")
        for item in data["result"]:
            uid = item["id"]
            if not uid or uid in rows or not item["name"].strip() or not item["code"].strip():
                raise RuntimeError(f"Entri ICD-10 kosong atau berulang di halaman {number}.")
            rows[uid] = (item["code"], item["name"])
        if len(rows) >= count:
            break
        number += 1
        time.sleep(0.25)
    if len(rows) != count:
        raise RuntimeError("Jumlah ICD-10 berbeda dari total portal.")

    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False, newline="", encoding="utf-8-sig") as f:
        tmp = Path(f.name)
        writer = csv.writer(f)
        writer.writerow(["code", "name"])
        writer.writerows(rows.values())
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return count


def load_catalog(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or any(not r.get("code") or not r.get("name") for r in rows):
        raise ValueError("Daftar ICD-10 lokal tidak valid. Perbarui di Langkah 1.")
    return rows
