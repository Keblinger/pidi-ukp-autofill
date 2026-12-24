"""Reusable Playwright runner for Kemenkes PIDI UKP Rumah Sakit logbook."""

from __future__ import annotations

import csv
import io
import random
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Callable

from core.icd_catalog import open_portal_home
from core.schema import HOME_URL
from core.ukp_history import VisitKey, fetch_visits, matching_key, skip_reason

MONTH_MAP = {
    "januari": 1, "january": 1, "jan": 1,
    "februari": 2, "february": 2, "feb": 2,
    "maret": 3, "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "agustus": 8, "august": 8, "agu": 8, "aug": 8,
    "september": 9, "sep": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "desember": 12, "december": 12, "des": 12, "dec": 12,
}

STATUS_FIELDS = [
    "row_id",
    "no_rm",
    "inisial_pasien",
    "tanggal_pelayanan",
    "status",
    "mode",
    "timestamp",
    "error_message",
]


class SessionExpiredError(RuntimeError):
    """Raised when the portal login session is inactive or expired."""


def _human_delay(min_s: float = 0.4, max_s: float = 1.0) -> None:
    time.sleep(random.uniform(min_s, max_s))


# Row numbers are local to an upload. Legacy CSVs already contain both visit fields.
History = dict[VisitKey, dict[str, str]]


def _visit_key(entry: dict) -> VisitKey:
    form = entry["form_data"]
    return form["no_rekam_medis"].strip(), form["tanggal_pelayanan"].strip()


def load_status_csv(path: Path) -> History:
    if not path.exists():
        return {}
    records: History = {}
    priority = {"SUCCESS": 3, "DRAFT_SAVED": 2, "PENDING": 0}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = row["no_rm"].strip(), row["tanggal_pelayanan"].strip()
            if not all(key):
                continue
            if key not in records or priority.get(row["status"], 1) >= priority.get(records[key]["status"], 1):
                records[key] = row
    return records


def _status_row(entry: dict, status: str, mode: str = "", error: str = "") -> dict[str, str]:
    rm, date = _visit_key(entry)
    return {
        "row_id": str(entry["row_id"]),
        "no_rm": rm,
        "inisial_pasien": entry["form_data"]["inisial_pasien"],
        "tanggal_pelayanan": date,
        "status": status,
        "mode": mode,
        "timestamp": datetime.now().isoformat(timespec="seconds") if mode else "",
        "error_message": error,
    }


def active_status_csv(path: Path, entries: list[dict]) -> bytes:
    """Export just the active upload, in its current order and numbering."""
    records = load_status_csv(path)
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=STATUS_FIELDS)
    writer.writeheader()
    for entry in entries:
        row = records.get(_visit_key(entry)) or _status_row(entry, "PENDING")
        writer.writerow(dict(row, row_id=str(entry["row_id"])))
    return out.getvalue().encode("utf-8")


def _record_result(path: Path, records: History, entry: dict, status: str, mode: str, error: str = "") -> None:
    key = _visit_key(entry)
    previous = records.get(key, {}).get("status")
    if previous == "SUCCESS" or (previous == "DRAFT_SAVED" and status != "SUCCESS"):
        return
    records[key] = _status_row(entry, status, mode, error)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", newline="", delete=False) as f:
        writer = csv.DictWriter(f, fieldnames=STATUS_FIELDS)
        writer.writeheader()
        writer.writerows(records.values())
    Path(f.name).replace(path)


def _is_logged_in(page) -> bool:
    url = (page.url or "").lower()
    if any(k in url for k in ("login", "sso", "signin", "auth")):
        return False
    return page.locator("button:has-text('Logbook Rumah Sakit')").count() > 0


def check_session(profile_dir: Path) -> dict[str, Any]:
    """Quick headless check of whether persistent profile is logged in to Kemenkes."""
    from playwright.sync_api import sync_playwright

    profile_dir.mkdir(parents=True, exist_ok=True)
    fullname: str | None = None
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(user_data_dir=str(profile_dir), headless=True)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            def on_resp(resp):
                nonlocal fullname
                if "/api/participant/profile" in resp.url and resp.status == 200:
                    try:
                        fullname = resp.json().get("data", {}).get("fullname")
                    except Exception:
                        pass

            page.on("response", on_resp)
            page.goto(HOME_URL, wait_until="networkidle", timeout=30000)
            ok = _is_logged_in(page)
            ctx.close()
        return {"logged_in": ok, "fullname": fullname if ok else None, "error": None}
    except Exception as exc:
        return {"logged_in": False, "fullname": None, "error": str(exc)}


def open_login_browser(profile_dir: Path, timeout_sec: int = 600) -> dict[str, Any]:
    """Open headed Chromium so user logs in manually (CAPTCHA/OTP safe); auto-closes once logged in."""
    from playwright.sync_api import sync_playwright

    profile_dir.mkdir(parents=True, exist_ok=True)
    logged_in = False
    fullname: str | None = None

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1366, "height": 900},
            locale="id-ID",
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def on_resp(resp):
            nonlocal fullname
            if "/api/participant/profile" in resp.url and resp.status == 200:
                try:
                    fullname = resp.json().get("data", {}).get("fullname")
                except Exception:
                    pass

        page.on("response", on_resp)
        try:
            page.goto(HOME_URL, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass

        start = time.time()
        while time.time() - start < timeout_sec:
            if not ctx.pages or all(pg.is_closed() for pg in ctx.pages):
                break
            active = next((pg for pg in reversed(ctx.pages) if not pg.is_closed()), None)
            if active:
                try:
                    if _is_logged_in(active):
                        active.wait_for_timeout(1200)
                        logged_in = True
                        break
                except Exception:
                    pass
            time.sleep(1.5)

        try:
            ctx.close()
        except Exception:
            pass

    return {
        "logged_in": logged_in,
        "fullname": fullname if logged_in else None,
        "error": None if logged_in else "Jendela browser ditutup sebelum login selesai.",
    }


def _navigate_to_ukp_add_form(page) -> None:
    if "/peserta/ukp" not in page.url or "ukpAdd" in page.url:
        page.goto(HOME_URL, wait_until="networkidle", timeout=45000)
        if not _is_logged_in(page):
            raise SessionExpiredError("Sesi login Kemenkes kedaluwarsa. Silakan login ulang di Langkah 3.")

    ukp_link = page.locator("a:has-text('UKP'), button:has-text('UKP')").first
    if ukp_link.count() == 0 or not ukp_link.is_visible():
        rs_btn = page.locator("button:has-text('Logbook Rumah Sakit')").first
        rs_btn.wait_for(state="visible", timeout=15000)
        rs_btn.click()
        page.wait_for_timeout(400)

    ukp_link = page.locator("a:has-text('UKP'), button:has-text('UKP')").first
    ukp_link.wait_for(state="visible", timeout=15000)
    ukp_link.click()
    page.wait_for_timeout(1200)

    add_btn = page.locator("button:has-text('Tambah Data UKP')").first
    add_btn.wait_for(state="visible", timeout=20000)
    add_btn.click()
    page.locator("input[placeholder='Masukkan no. Rekam Medis']").first.wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(600)


def _dispatch_events(loc) -> None:
    loc.evaluate(
        """el => {
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
            el.dispatchEvent(new Event('blur', { bubbles: true }));
        }"""
    )


def _select_headless_dropdown(page, placeholder_text: str, label_fallback: str, option_text: str) -> str:
    btn = page.locator(f"button:has-text('{placeholder_text}')").first
    if btn.count() == 0 or not btn.is_visible():
        btn = page.locator(
            f"div:has(> div > label:text-is('{label_fallback}')) button, "
            f"div:has(> label:text-is('{label_fallback}')) button"
        ).first
    btn.wait_for(state="visible", timeout=10000)
    btn.scroll_into_view_if_needed()
    btn_id = btn.get_attribute("id")
    btn.click()

    opt = page.locator("[role='option']").filter(
        has_text=re.compile(rf"^\s*{re.escape(option_text)}\s*$")
    ).first
    opt.wait_for(state="visible", timeout=10000)
    opt.click()
    page.wait_for_timeout(300)

    verify_btn = page.locator(f"[id='{btn_id}']").first if btn_id else btn
    actual = verify_btn.inner_text().strip()
    if actual.lower() != option_text.lower():
        raise ValueError(f"Dropdown '{label_fallback}' tidak cocok: expected={option_text!r}, actual={actual!r}")
    return actual


def _select_datepicker_date(page, iso_date: str, expected_id_date: str) -> str:
    target_year, target_month, _ = [int(x) for x in iso_date.split("-")]
    date_btn = page.locator("button:has(.bg-calendar)").first
    date_btn.wait_for(state="visible", timeout=10000)
    date_btn.scroll_into_view_if_needed()
    date_btn.click()

    cal = page.locator(".vc-container").first
    cal.wait_for(state="visible", timeout=10000)

    for _ in range(36):
        day_cell = cal.locator(f".vc-day.id-{iso_date}").first
        if day_cell.count() > 0 and day_cell.is_visible():
            if "not-in-month" not in (day_cell.get_attribute("class") or ""):
                break
        title_text = cal.locator(".vc-title").first.inner_text().strip().lower()
        parts = title_text.split()
        if len(parts) >= 2 and parts[0] in MONTH_MAP:
            cur_ym = (int(parts[-1]), MONTH_MAP[parts[0]])
            target_ym = (target_year, target_month)
            if target_ym < cur_ym:
                cal.locator(".vc-arrow.vc-prev").first.click()
            elif target_ym > cur_ym:
                cal.locator(".vc-arrow.vc-next").first.click()
            else:
                break
            page.wait_for_timeout(300)
        else:
            break

    day_content = cal.locator(f".vc-day.id-{iso_date} .vc-day-content").first
    day_content.wait_for(state="visible", timeout=10000)
    day_content.click()
    page.wait_for_timeout(350)

    actual = date_btn.inner_text().strip()
    if actual != expected_id_date:
        raise ValueError(f"Tanggal tidak cocok: expected={expected_id_date!r}, actual={actual!r}")
    return actual


def _fill_text_and_verify(loc, value: str, field_name: str, sequential: bool = False) -> str:
    loc.wait_for(state="visible", timeout=10000)
    loc.scroll_into_view_if_needed()
    loc.click()
    loc.fill("")
    if sequential:
        loc.press_sequentially(value, delay=35)
    else:
        loc.fill(value)
    _dispatch_events(loc)
    time.sleep(0.15)
    actual = loc.input_value()
    if actual != value:
        raise ValueError(f"Field '{field_name}' gagal terverifikasi: expected={value!r}, actual={actual!r}")
    return actual


def _select_multi_diagnoses(page, container_selector: str, terms: list[str], field_label: str) -> list[str]:
    container = page.locator(container_selector).first
    container.wait_for(state="visible", timeout=10000)
    container.scroll_into_view_if_needed()

    selected: list[str] = []
    for term in terms:
        search_inp = container.locator("input[placeholder='search']").first
        if search_inp.count() == 0 or not search_inp.is_visible():
            arrow = container.locator(".bg-arrow-down").first
            if arrow.count() > 0 and arrow.is_visible():
                arrow.click()
            else:
                container.click(position={"x": 120, "y": 15})
            search_inp = container.locator("input[placeholder='search']").first
            search_inp.wait_for(state="visible", timeout=10000)

        search_inp.click()
        search_inp.fill("")
        search_inp.press_sequentially(term, delay=20)
        with page.expect_response(lambda r: "/icd/search" in r.url and r.request.method == "GET", timeout=15000) as pending:
            search_inp.press("Enter")
        response = pending.value
        if response.status in (401, 403):
            raise SessionExpiredError("Sesi pencarian ICD-10 tidak aktif. Silakan login ulang.")
        if not response.ok:
            raise RuntimeError(f"Pencarian ICD-10 gagal (HTTP {response.status}).")
        hits = response.json()["data"]["result"]
        exact = [hit for hit in hits if hit["name"].strip().casefold() == term.strip().casefold()]
        if not exact:
            raise ValueError(f"{field_label}: '{term}' tidak ditemukan persis di API ({len(hits)} hasil). Periksa ICD-10 di Langkah 2.")
        if len(exact) > 1:
            raise ValueError(f"{field_label}: '{term}' memiliki beberapa kode. Tinjau langsung di portal.")

        opts = container.locator(".max-h-\\[200px\\] > div")
        # The browser collapses repeated spaces in the portal's labels.
        pattern = re.compile(r"^\s*" + r"\s+".join(map(re.escape, term.split())) + r"\s*$", re.I)
        option = opts.filter(has_text=pattern)
        option.click(timeout=8000)
        search_inp.wait_for(state="hidden", timeout=5000)
        if " ".join(term.split()).casefold() not in " ".join(container.inner_text().split()).casefold():
            raise ValueError(f"{field_label}: '{term}' diklik namun tidak tampil di chip terpilih.")
        selected.append(term)
    return selected


def fill_ukp_form(page, entry: dict[str, Any]) -> dict[str, Any]:
    f = entry["form_data"]
    verified: dict[str, Any] = {}

    verified["jenis_tindakan"] = _select_headless_dropdown(
        page, "Pilih jenis tindakan", "Jenis Tindakan", f["jenis_tindakan"]
    )
    _human_delay(0.3, 0.7)

    rm_inp = page.locator("input[placeholder='Masukkan no. Rekam Medis']").first
    verified["no_rekam_medis"] = _fill_text_and_verify(rm_inp, f["no_rekam_medis"], "No. Rekam Medis")

    verified["sumber_data"] = _select_headless_dropdown(
        page, "Pilih sumber data", "Sumber Data", f["sumber_data"]
    )
    _human_delay(0.3, 0.7)

    verified["tanggal_pelayanan"] = _select_datepicker_date(
        page, f["tanggal_pelayanan_iso"], f["tanggal_pelayanan"]
    )

    ini_inp = page.locator("input[placeholder*='Agus Surya Dana']").first
    verified["inisial_pasien"] = _fill_text_and_verify(ini_inp, f["inisial_pasien"], "Inisial pasien")

    jk_radio = page.locator(f"input[name='gender'][value='{f['jenis_kelamin_value']}']").first
    jk_radio.scroll_into_view_if_needed()
    jk_radio.check()
    if not jk_radio.is_checked():
        raise ValueError(f"Radio gender '{f['jenis_kelamin_value']}' gagal terpilih.")
    verified["jenis_kelamin"] = f["jenis_kelamin"]
    _human_delay(0.3, 0.6)

    verified["kategori_pasien"] = _select_headless_dropdown(
        page, "Pilih kategori pasien", "Kategori pasien", f["kategori_pasien"]
    )
    verified["kategori_kasus"] = _select_headless_dropdown(
        page, "Pilih kategori kasus", "Kategori kasus", f["kategori_kasus"]
    )
    _human_delay(0.3, 0.6)

    bb_inp = page.locator("input[placeholder='Cth: 45']").first
    verified["berat_badan"] = _fill_text_and_verify(bb_inp, str(f["berat_badan"]), "Berat badan", sequential=True)
    tb_inp = page.locator("input[placeholder='Cth: 158']").first
    verified["tinggi_badan"] = _fill_text_and_verify(tb_inp, str(f["tinggi_badan"]), "Tinggi badan", sequential=True)
    _human_delay(0.3, 0.6)

    verified["anamnesis_len"] = len(
        _fill_text_and_verify(page.locator("textarea[placeholder*='keluhan utama']").first, f["anamnesis"], "Anamnesis")
    )
    verified["pemeriksaan_fisik_len"] = len(
        _fill_text_and_verify(page.locator("textarea[placeholder*='kondisi umum']").first, f["pemeriksaan_fisik"], "Pemeriksaan fisik")
    )
    verified["pemeriksaan_penunjang_len"] = len(
        _fill_text_and_verify(page.locator("textarea[placeholder*='hasil Lab']").first, f["pemeriksaan_penunjang"], "Pemeriksaan penunjang")
    )
    _human_delay(0.4, 0.8)

    verified["diagnosis_utama"] = _select_multi_diagnoses(
        page, ".options-multi-diagnosis", f["diagnosis_utama"], "Diagnosis / masalah"
    )
    _human_delay(0.4, 0.8)

    farm_cb = page.get_by_label("Farmakoterapi", exact=True)
    farm_inp = page.locator("input[placeholder='Masukkan tata laksana']").nth(0)
    if f["farmakoterapi_checked"]:
        farm_cb.check()
        page.wait_for_timeout(200)
        verified["farmakoterapi"] = _fill_text_and_verify(farm_inp, f["farmakoterapi"], "Farmakoterapi")
    else:
        if farm_cb.is_checked():
            farm_cb.uncheck()
        verified["farmakoterapi"] = "(tidak dicentang)"

    nonfarm_cb = page.get_by_label("Non-Farmakoterapi", exact=True)
    nonfarm_inp = page.locator("input[placeholder='Masukkan tata laksana']").nth(1)
    if f["non_farmakoterapi_checked"]:
        nonfarm_cb.check()
        page.wait_for_timeout(200)
        verified["non_farmakoterapi"] = _fill_text_and_verify(nonfarm_inp, f["non_farmakoterapi"], "Non-Farmakoterapi")
    else:
        if nonfarm_cb.is_checked():
            nonfarm_cb.uncheck()
        verified["non_farmakoterapi"] = "(tidak dicentang)"
    _human_delay(0.3, 0.6)

    verified["monitoring_evaluasi_len"] = len(
        _fill_text_and_verify(page.locator("textarea[placeholder*='monitoring dan evaluasi']").first, f["monitoring_evaluasi"], "Monitoring dan evaluasi")
    )
    _human_delay(0.3, 0.6)

    verified["diagnosis_banding"] = _select_multi_diagnoses(
        page, ".options-multi-diagnosis_banding", f["diagnosis_banding"], "Diagnosis Banding"
    )
    _human_delay(0.3, 0.6)

    rj_radio = page.locator(f"input[name='rujukan'][value='{f['status_rujukan_value']}']").first
    rj_radio.scroll_into_view_if_needed()
    rj_radio.check()
    if not rj_radio.is_checked():
        raise ValueError(f"Radio rujukan '{f['status_rujukan_value']}' gagal terpilih.")
    verified["status_rujukan"] = f["status_rujukan"]

    return verified


def _submit_ukp_form(page, mode: str) -> str:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    if mode not in ("draft", "submit"):
        raise ValueError("Mode pengiriman UKP tidak valid.")
    btn_text = "Simpan Sebagai Draf" if mode == "draft" else "Kirim Data"
    btn = page.get_by_role("button", name=btn_text, exact=True)
    btn.wait_for(state="visible", timeout=10000)
    btn.scroll_into_view_if_needed()

    with page.expect_response(
        lambda r: "/borang/pidi/ukp" in r.url and r.request.method in ("POST", "PUT"),
        timeout=20000,
    ) as resp_info:
        btn.click()
        if mode == "submit":
            # The UKP form and confirmation share a title. Only the dialog
            # asks to add a new record and has a button named exactly "Tambah".
            dialog = page.get_by_role("dialog").filter(
                has_text=re.compile(r"menambah data UKP baru ke logbook", re.I)
            )
            confirm_btn = dialog.get_by_role("button", name="Tambah", exact=True)
        else:
            confirm_btn = page.locator(
                ".swal2-confirm, [role='dialog'] button:has-text('Ya'), "
                "[role='dialog'] button:has-text('Kirim'), [role='dialog'] button:has-text('Simpan')"
            ).first
        try:
            confirm_btn.wait_for(state="visible", timeout=5000)
        except PlaywrightTimeoutError:
            # Some portal versions save immediately. Still require the API response.
            pass
        else:
            if not resp_info.is_done():
                confirm_btn.click(timeout=5000)

    resp = resp_info.value
    if not resp.ok:
        raise RuntimeError(f"API '{btn_text}' gagal (HTTP {resp.status}): {resp.text()[:250]}")
    page.wait_for_timeout(1500)
    return "DRAFT_SAVED" if mode == "draft" else "SUCCESS"


def run_batch(
    entries: list[dict[str, Any]],
    mode: str,
    status_path: Path,
    profile_dir: Path,
    logs_dir: Path,
    row_ids: set[int] | None = None,
    limit: int | None = None,
    headless: bool = False,
    stop_event: threading.Event | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Execute batch UKP filling with progress callbacks and graceful stop support."""
    from playwright.sync_api import sync_playwright

    def emit(payload: dict[str, Any]) -> None:
        if on_event:
            on_event(payload)

    if mode not in ("dry-run", "check", "draft", "submit"):
        raise ValueError("Mode tidak valid.")
    records = load_status_csv(status_path)
    candidates = []
    invalid = 0
    for entry in entries:
        rid = int(entry["row_id"])
        if row_ids is not None and rid not in row_ids:
            continue
        if entry.get("validation", {}).get("status") == "ERROR":
            invalid += 1
            reasons = " | ".join(entry["validation"].get("errors", []))
            emit({"type": "skipped", "row_id": rid, "message": f"[DILEWATI] Baris #{rid} — {reasons}"})
            continue
        candidates.append(entry)

    def finish_check(message: str, ready: int = 0) -> dict:
        result = {"ok": 0, "fail": 0, "total": 0, "screenshots": []}
        emit({"type": "done", "current": 0, **result, "message": message})
        return dict(result, ready=ready)

    if not candidates:
        return finish_check(f"Tidak ada baris siap. Gagal validasi: {invalid}." if invalid
                            else "Filter tidak cocok dengan baris mana pun.")
    if mode != "dry-run":
        emit({"type": "checking", "message": "Memeriksa riwayat UKP RS di portal sebelum pengisian…"})
    ok_count = 0
    fail_count = 0
    screenshots: list[str] = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
            viewport={"width": 1366, "height": 900},
            locale="id-ID",
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            auth = open_portal_home(page, timeout=45000)
            if not _is_logged_in(page):
                raise SessionExpiredError("Belum login ke portal Kemenkes. Silakan login dulu di Langkah 3.")

            selected = candidates
            if mode != "dry-run":
                visits = fetch_visits(page.request, auth)
                saved = {matching_key(*k): r["status"] for k, r in records.items()
                         if r["status"] == "DRAFT_SAVED"}
                saved.update({matching_key(*k): "SUCCESS" for k, r in records.items()
                              if r["status"] == "SUCCESS"})
                selected = []
                seen = set()
                for entry in candidates:
                    rid = int(entry["row_id"])
                    key = matching_key(*_visit_key(entry))
                    reason = skip_reason(visits.get(key, set()), saved.get(key, ""), mode)
                    if not reason and key in seen:
                        reason = "Nomor RM dan tanggal pelayanan berulang di file ini."
                    if reason:
                        emit({"type": "skipped", "row_id": rid, "message": f"[DILEWATI] Baris #{rid} — {reason}"})
                        continue
                    seen.add(key)
                    selected.append(entry)
                summary = (f"Siap: {len(selected)} • Riwayat atau duplikat: {len(candidates)-len(selected)}"
                           f" • Gagal validasi: {invalid}")
                if mode == "check" or not selected:
                    if selected:
                        ids = ", ".join(str(e["row_id"]) for e in selected)
                        emit({"type": "ready", "message": f"Baris siap: {ids}"})
                    return finish_check(summary + ". Tidak ada data yang disimpan.", len(selected))
                emit({"type": "history", "message": summary})

            if limit and limit > 0:
                selected = selected[:limit]
            total = len(selected)
            logs_dir.mkdir(parents=True, exist_ok=True)
            emit({"type": "start", "current": 0, "total": total,
                  "message": f"Memulai mode {mode.upper()} untuk {total} baris..."})
            for idx, entry in enumerate(selected, start=1):
                if stop_event and stop_event.is_set():
                    emit({"type": "stopped", "current": idx - 1, "total": total, "message": "Dihentikan aman oleh pengguna."})
                    break

                rid = int(entry["row_id"])
                f = entry["form_data"]
                label = f"Row #{rid} (RM {f['no_rekam_medis']}, {f['inisial_pasien']}, {f['tanggal_pelayanan']})"
                emit({"type": "progress", "current": idx - 1, "total": total, "row_id": rid, "message": f"Mengisi {label}..."})

                try:
                    _navigate_to_ukp_add_form(page)
                    verified = fill_ukp_form(page, entry)

                    if mode == "dry-run":
                        shot_name = f"dry_run_row_{rid}.png"
                        page.screenshot(path=str(logs_dir / shot_name), full_page=True)
                        screenshots.append(shot_name)
                        _record_result(status_path, records, entry, "DRY_RUN_OK", mode)
                        ok_count += 1
                        emit({
                            "type": "row_ok",
                            "current": idx,
                            "total": total,
                            "row_id": rid,
                            "status": "DRY_RUN_OK",
                            "screenshot": shot_name,
                            "message": f"[OK] {label} terverifikasi (BB={verified['berat_badan']} TB={verified['tinggi_badan']}, {verified['status_rujukan']}).",
                        })
                    else:
                        final_status = _submit_ukp_form(page, mode)
                        _record_result(status_path, records, entry, final_status, mode)
                        ok_count += 1
                        emit({
                            "type": "row_ok",
                            "current": idx,
                            "total": total,
                            "row_id": rid,
                            "status": final_status,
                            "message": f"[{final_status}] {label} berhasil disimpan.",
                        })

                except SessionExpiredError as exc:
                    emit({"type": "error", "current": idx, "total": total, "row_id": rid, "message": str(exc)})
                    raise
                except Exception as exc:
                    fail_count += 1
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    err_shot = f"error_row_{rid}_{ts}.png"
                    try:
                        page.screenshot(path=str(logs_dir / err_shot), full_page=True)
                        screenshots.append(err_shot)
                    except Exception:
                        err_shot = ""
                    msg = str(exc).replace("\n", " ")[:280]
                    _record_result(status_path, records, entry, "FAILED", mode, msg)
                    emit({
                        "type": "row_fail",
                        "current": idx,
                        "total": total,
                        "row_id": rid,
                        "status": "FAILED",
                        "screenshot": err_shot or None,
                        "message": f"[GAGAL] {label}: {msg}",
                    })

                if idx < total and not (stop_event and stop_event.is_set()):
                    time.sleep(random.uniform(2.0, 4.0))
        finally:
            ctx.close()

    emit({
        "type": "done",
        "current": ok_count + fail_count,
        "total": total,
        "ok": ok_count,
        "fail": fail_count,
        "message": f"Selesai! Berhasil: {ok_count}, Gagal: {fail_count}.",
    })
    return {"ok": ok_count, "fail": fail_count, "total": total, "screenshots": screenshots}
