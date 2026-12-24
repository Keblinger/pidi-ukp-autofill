"""Read-only UKP RS history checks. Keep only visit keys and statuses in memory."""

from __future__ import annotations

from datetime import date

from core.schema import API_ORIGIN

SEARCH_URL = API_ORIGIN + "/api/participant/borang/pidi/ukp/search"
VisitKey = tuple[str, str]
PortalVisits = dict[VisitKey, set[str]]


def matching_key(rm: str, day: str) -> VisitKey:
    # Excel may remove leading zeros from numeric record numbers. Preserve the
    # actual value in the form and CSV, normalize only for duplicate detection.
    rm = rm.strip().casefold()
    if rm.isdecimal():
        rm = rm.lstrip("0") or "0"
    return rm, day.strip()


def _page(request, auth: dict, number: int) -> dict:
    try:
        response = request.get(
            SEARCH_URL, headers=auth, max_redirects=0, timeout=30000,
            params={"page": number, "limit": 100, "stase_type": "RS"},
        )
    except Exception:
        raise RuntimeError("Koneksi untuk cek riwayat UKP gagal. Periksa jaringan dan coba lagi.") from None
    try:
        if response.status in (401, 403):
            raise RuntimeError("Sesi portal tidak aktif. Login ulang di Langkah 3.")
        if response.status != 200:
            raise RuntimeError(f"Cek riwayat UKP gagal (HTTP {response.status}).")
        return response.json()["data"]
    finally:
        response.dispose()


def fetch_visits(request, auth: dict) -> PortalVisits:
    """Reject a partial snapshot, including empty intermediate or repeated pages."""
    if not auth:
        raise RuntimeError("Sesi portal tidak terbaca. Login ulang di Langkah 3.")
    visits: PortalVisits = {}
    ids = set()
    expected = None
    number = 1
    try:
        while True:
            data = _page(request, auth, number)
            if expected is None:
                expected = data["count"]
            rows = data["result"]
            if (type(expected) is not int or expected < 0 or data["count"] != expected
                    or data["page"] != number or not isinstance(rows, list)
                    or (not rows and expected) or len(ids) + len(rows) > expected):
                raise ValueError
            for item in rows:
                uid = item["id"]
                rm = item["rekam_medis"]
                day = date.fromisoformat(item["pelayanan_date"]).strftime("%d/%m/%Y")
                status = item["status"].strip().upper()
                if (not uid or uid in ids or not isinstance(rm, (str, int))
                        or not str(rm).strip() or not status):
                    raise ValueError
                ids.add(uid)
                visits.setdefault(matching_key(str(rm), day), set()).add(status)
            if len(ids) == expected:
                return visits
            number += 1
    except (ValueError, KeyError, TypeError, AttributeError):
        raise RuntimeError("Riwayat UKP tidak lengkap atau berubah. Ulangi cek sebelum menyimpan.") from None


def skip_reason(statuses: set[str], local: str, mode: str) -> str:
    if statuses:
        if statuses & {"SUBMITTED", "APPROVED"}:
            return "Sudah terkirim di portal (" + ", ".join(sorted(statuses)) + ")."
        if statuses == {"DRAFT"}:
            return "Sudah ada draf. Tinjau dan lanjutkan draf di portal."
        return "Kunjungan sudah ada di portal (" + ", ".join(sorted(statuses)) + "). Tinjau di portal."
    if local == "SUCCESS" or (local == "DRAFT_SAVED" and mode == "draft"):
        return f"Riwayat lokal {local} belum cocok dengan portal. Periksa akun dan kunjungan di portal."
    return ""
