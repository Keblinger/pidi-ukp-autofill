"""Universal auto-healing Excel (.xlsx) & CSV parser for PIDI UKP Autofill."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from core.schema import (
    COLUMN_ALIASES,
    DROPDOWN_ALIASES,
    REQUIRED_CANONICAL_KEYS,
    VALID_OPTIONS,
    normalize_header,
)

ICD_PREFIX_RE = re.compile(r"^[A-Za-z]\d{2}(?:\.\d{1,2})?\*?\s*[-:–]?\s*")


def _map_headers(raw_headers: list[Any]) -> tuple[dict[str, int], list[str]]:
    """Map canonical keys -> column index using flexible aliases."""
    normalized = [normalize_header(str(h) if h is not None else "") for h in raw_headers]
    mapping: dict[str, int] = {}

    for canonical, aliases in COLUMN_ALIASES.items():
        alias_norm = [normalize_header(a) for a in aliases]
        # Pass 1: exact match
        found = None
        for idx, h in enumerate(normalized):
            if h and h in alias_norm and idx not in mapping.values():
                found = idx
                break
        if found is not None:
            mapping[canonical] = found

    missing = [k for k in REQUIRED_CANONICAL_KEYS if k not in mapping]
    return mapping, missing


def _parse_date(val: Any) -> tuple[str | None, str | None]:
    """Return (iso_yyyy_mm_dd, display_dd_mm_yyyy) or (None, None)."""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d"), val.strftime("%d/%m/%Y")
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d"), val.strftime("%d/%m/%Y")
    s = str(val or "").strip()
    if not s:
        return None, None
    # Strip time portion if present
    s = s.split(" ")[0].split("T")[0]
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        dt = date(y, mo, d)
        return dt.strftime("%Y-%m-%d"), dt.strftime("%d/%m/%Y")
    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        dt = date(y, mo, d)
        return dt.strftime("%Y-%m-%d"), dt.strftime("%d/%m/%Y")
    return None, None


def _make_initials(raw: str) -> tuple[str, bool]:
    s = str(raw or "").strip()
    cleaned_alpha = re.sub(r"[^A-Za-z]", "", s)
    # Already short initials with no spaces/dots
    if s and " " not in s and "." not in s and len(s) <= 6 and s.isalpha():
        return s.upper(), False
    tokens = [t for t in re.split(r"[\s.]+", s) if t]
    if len(tokens) > 1:
        initials = "".join(t[0].upper() for t in tokens if t[0].isalpha())
        return initials[:6] or cleaned_alpha[:3].upper(), True
    if cleaned_alpha:
        return cleaned_alpha[:4].upper(), len(cleaned_alpha) > 6
    return "", False


def _parse_number_for_form(val: Any, is_height: bool = False) -> tuple[str, float | None, bool]:
    """Normalize BB/TB to <=3 chars for portal Vue max='3' constraint."""
    s = str(val or "").strip()
    if not s:
        return "", None, False
    m = re.search(r"(\d+(?:[.,]\d+)?)", s)
    if not m:
        return "", None, False
    num = float(m.group(1).replace(",", "."))
    changed = False

    if is_height:
        rounded = int(round(num))
        out = str(rounded)
        changed = (out != m.group(1).replace(",", "."))
        return out[:3], num, changed

    # Weight (kg): keep 1 decimal if < 10 kg (e.g. '2.9'), otherwise round int
    if num > 250:
        # Likely grams entered by mistake (e.g., 2900 -> 2.9 kg)
        num = round(num / 1000.0, 1)
        changed = True
    if num < 10:
        out = f"{num:.1f}"
        if out.endswith(".0"):
            out = out[:-2]
    else:
        out = str(int(round(num)))
    if len(out) > 3:
        out = str(int(round(num)))[:3]
        changed = True
    elif out != m.group(1).replace(",", "."):
        changed = True
    return out, num, changed


def _collapse_single_line(val: Any) -> tuple[str, bool]:
    s = str(val or "").strip()
    if not s:
        return "", False
    if "\n" in s or "\r" in s:
        parts = [p.strip(" -•") for p in re.split(r"[\r\n]+", s) if p.strip()]
        return "; ".join(parts), True
    return re.sub(r"\s+", " ", s), False


def _parse_diagnoses(val: Any) -> tuple[list[str], list[str]]:
    """Split semicolon/newline separated diagnoses & strip leading ICD-10 codes."""
    s = str(val or "").strip()
    if not s:
        return [], []
    fixes: list[str] = []
    raw_items = re.split(r"[;\r\n]+", s)
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        t = item.strip()
        if not t or t in ("-", "—"):
            continue
        stripped = ICD_PREFIX_RE.sub("", t).strip()
        if stripped != t and stripped:
            fixes.append(f"Kode ICD dibersihkan: '{t}' -> '{stripped}'")
            t = stripped
        # Drop parenthetical trailing codes like '(J17.1*)'
        no_paren_code = re.sub(r"\s*\([A-Z]\d{2}(?:\.\d+)?\*?\)\s*$", "", t).strip()
        if no_paren_code != t and no_paren_code:
            fixes.append(f"Kode dalam kurung dibersihkan: '{t}' -> '{no_paren_code}'")
            t = no_paren_code
        key = t.lower()
        if t and key not in seen:
            seen.add(key)
            cleaned.append(t)
    return cleaned, fixes


def _normalize_dropdown(field: str, val: Any) -> tuple[str, bool]:
    s = str(val or "").strip()
    if not s:
        return "", False
    valid = VALID_OPTIONS[field]
    # Exact match
    for v in valid:
        if s.lower() == v.lower():
            return v, (s != v)
    alias_map = DROPDOWN_ALIASES.get(field, {})
    norm = re.sub(r"\s+", " ", s.lower())
    if norm in alias_map:
        mapped = alias_map[norm]
        return mapped, (mapped != s)
    return s, False


def _read_rows_from_file(path: Path) -> tuple[str, list[list[Any]]]:
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(path, data_only=True)
        sheet_name = "Data_UKP" if "Data_UKP" in wb.sheetnames else wb.sheetnames[0]
        ws = wb[sheet_name]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        return sheet_name, rows
    if ext == ".csv":
        raw_bytes = path.read_bytes()
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
            delim = dialect.delimiter
        except Exception:
            delim = ";" if text.splitlines()[0].count(";") > text.splitlines()[0].count(",") else ","
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        return "CSV", list(reader)
    raise ValueError(f"Format file tidak didukung: {ext}. Gunakan .xlsx atau .csv.")


def parse_tabular_file(file_path: Path) -> dict[str, Any]:
    sheet_name, all_rows = _read_rows_from_file(file_path)
    # Find header row (first non-empty row)
    header_idx = None
    for i, r in enumerate(all_rows):
        if any(cell is not None and str(cell).strip() != "" for cell in r):
            header_idx = i
            break
    if header_idx is None:
        return {
            "file_name": file_path.name,
            "sheet_name": sheet_name,
            "missing_required_columns": REQUIRED_CANONICAL_KEYS,
            "summary": {"total": 0, "valid": 0, "with_warnings": 0, "with_errors": 0, "rujuk": 0, "tidak_rujuk": 0},
            "entries": [],
        }

    headers = all_rows[header_idx]
    col_map, missing = _map_headers(headers)

    entries: list[dict[str, Any]] = []
    valid_cnt = warn_cnt = err_cnt = rujuk_cnt = tidak_rujuk_cnt = 0

    for offset, row in enumerate(all_rows[header_idx + 1 :], start=1):
        if not any(cell is not None and str(cell).strip() != "" for cell in row):
            continue

        def get(key: str) -> Any:
            idx = col_map.get(key)
            if idx is None or idx >= len(row):
                return ""
            return row[idx] if row[idx] is not None else ""

        errors: list[str] = []
        warnings: list[str] = []
        auto_fixes: list[str] = []

        # row_id
        raw_no = str(get("no")).strip()
        try:
            row_id = int(float(raw_no)) if raw_no else offset
        except ValueError:
            row_id = offset

        # No RM
        no_rm = re.sub(r"\.0$", "", str(get("no_rm")).strip())
        if not no_rm:
            errors.append("No. RM kosong.")

        # Date
        tgl_iso, tgl_id = _parse_date(get("tanggal_pelayanan"))
        if not tgl_iso or not tgl_id:
            errors.append(f"Tanggal tidak valid: '{get('tanggal_pelayanan')}'. Gunakan DD/MM/YYYY atau YYYY-MM-DD.")

        # Initials
        raw_ini = str(get("inisial_pasien")).strip()
        inisial, shortened = _make_initials(raw_ini)
        if not inisial:
            errors.append("Inisial pasien kosong.")
        elif shortened:
            warnings.append(f"Nama/inisial otomatis disingkat menjadi '{inisial}' demi privasi.")
            auto_fixes.append(f"Inisial: '{raw_ini}' -> '{inisial}'")

        # Categorical dropdowns
        norm_cats: dict[str, str] = {}
        for cat_key in ("jenis_kelamin", "jenis_tindakan", "sumber_data", "kategori_pasien", "kategori_kasus", "status_rujukan"):
            val, fixed = _normalize_dropdown(cat_key, get(cat_key))
            if not val:
                errors.append(f"{cat_key.replace('_', ' ').title()} kosong.")
            elif val not in VALID_OPTIONS[cat_key]:
                errors.append(f"{cat_key.replace('_', ' ').title()}='{val}' tidak valid. Pilihan: {', '.join(VALID_OPTIONS[cat_key])}.")
            elif fixed:
                auto_fixes.append(f"{cat_key}: '{get(cat_key)}' -> '{val}'")
            norm_cats[cat_key] = val

        # BB & TB (<= 3 chars)
        bb_form, bb_exact, bb_changed = _parse_number_for_form(get("berat_badan"), is_height=False)
        if not bb_form:
            errors.append("Berat badan kosong/tidak valid.")
        elif bb_changed:
            auto_fixes.append(f"BB disesuaikan maks 3 karakter: '{get('berat_badan')}' -> '{bb_form}'")

        tb_form, tb_exact, tb_changed = _parse_number_for_form(get("tinggi_badan"), is_height=True)
        if not tb_form:
            errors.append("Tinggi badan kosong/tidak valid.")
        elif tb_changed:
            auto_fixes.append(f"TB disesuaikan maks 3 karakter: '{get('tinggi_badan')}' -> '{tb_form}'")

        # Multi-line H&P text fields
        anamnesis = str(get("anamnesis")).strip()
        pf = str(get("pemeriksaan_fisik")).strip()
        penunjang = str(get("pemeriksaan_penunjang")).strip() or "Tidak dilakukan pemeriksaan penunjang pada kunjungan ini."
        monitoring = str(get("monitoring_evaluasi")).strip()
        if not anamnesis:
            errors.append("Anamnesis kosong.")
        if not pf:
            errors.append("Pemeriksaan fisik kosong.")
        if not monitoring:
            errors.append("Monitoring & evaluasi kosong.")

        # Single-line Tata Laksana
        farmako, f_fixed = _collapse_single_line(get("farmakoterapi"))
        if f_fixed:
            auto_fixes.append("Farmakoterapi dirapikan menjadi 1 baris (newline -> '; ').")
        if farmako.lower() in ("-", "—", "tidak ada", "nihil", "none"):
            farmako = ""
        non_farmako, nf_fixed = _collapse_single_line(get("non_farmakoterapi"))
        if nf_fixed:
            auto_fixes.append("Non-Farmakoterapi dirapikan menjadi 1 baris (newline -> '; ').")
        if non_farmako.lower() in ("-", "—", "tidak ada", "nihil", "none"):
            non_farmako = ""

        # Diagnoses
        dx_list, dx_fixes = _parse_diagnoses(get("diagnosis_utama"))
        auto_fixes.extend(dx_fixes)
        if not dx_list:
            errors.append("Diagnosis utama (ICD-10 Inggris) kosong.")

        ddx_list, ddx_fixes = _parse_diagnoses(get("diagnosis_banding"))
        auto_fixes.extend(ddx_fixes)
        if not ddx_list:
            errors.append("Diagnosis banding (ICD-10 Inggris) kosong.")

        if norm_cats.get("status_rujukan") == "Rujuk":
            rujuk_cnt += 1
        elif norm_cats.get("status_rujukan") == "Tidak rujuk":
            tidak_rujuk_cnt += 1

        if errors:
            row_status = "ERROR"
            err_cnt += 1
        elif warnings or auto_fixes:
            row_status = "WARNING" if warnings else "VALID"
            if warnings:
                warn_cnt += 1
            else:
                valid_cnt += 1
        else:
            row_status = "VALID"
            valid_cnt += 1

        entries.append({
            "row_id": row_id,
            "validation": {
                "status": row_status,
                "errors": errors,
                "warnings": warnings,
                "auto_fixes": auto_fixes,
            },
            "form_data": {
                "jenis_tindakan": norm_cats["jenis_tindakan"],
                "no_rekam_medis": no_rm,
                "sumber_data": norm_cats["sumber_data"],
                "tanggal_pelayanan_iso": tgl_iso or "",
                "tanggal_pelayanan": tgl_id or "",
                "inisial_pasien": inisial,
                "jenis_kelamin": norm_cats["jenis_kelamin"],
                "jenis_kelamin_value": "MALE" if norm_cats["jenis_kelamin"] == "Laki-laki" else "FEMALE",
                "kategori_pasien": norm_cats["kategori_pasien"],
                "kategori_kasus": norm_cats["kategori_kasus"],
                "berat_badan": bb_form,
                "tinggi_badan": tb_form,
                "berat_badan_exact_kg": bb_exact,
                "tinggi_badan_exact_cm": tb_exact,
                "anamnesis": anamnesis,
                "pemeriksaan_fisik": pf,
                "pemeriksaan_penunjang": penunjang,
                "diagnosis_utama": dx_list,
                "farmakoterapi_checked": bool(farmako),
                "farmakoterapi": farmako,
                "non_farmakoterapi_checked": bool(non_farmako),
                "non_farmakoterapi": non_farmako,
                "monitoring_evaluasi": monitoring,
                "diagnosis_banding": ddx_list,
                "status_rujukan": norm_cats["status_rujukan"],
                "status_rujukan_value": "true" if norm_cats["status_rujukan"] == "Rujuk" else "false",
            },
            "metadata": {
                "level_skdi": str(get("level_skdi")).strip(),
                "catatan_anomali": str(get("catatan_anomali")).strip(),
            },
        })

    return {
        "file_name": file_path.name,
        "sheet_name": sheet_name,
        "missing_required_columns": missing,
        "summary": {
            "total": len(entries),
            "valid": valid_cnt,
            "with_warnings": warn_cnt,
            "with_errors": err_cnt,
            "rujuk": rujuk_cnt,
            "tidak_rujuk": tidak_rujuk_cnt,
        },
        "entries": entries,
    }
