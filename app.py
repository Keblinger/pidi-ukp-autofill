#!/usr/bin/env python3
"""Local 1-click Web UI server for PIDI UKP Autofill (UKP Rumah Sakit)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import socket
import sys
import threading
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from core.excel_parser import parse_tabular_file
from core.icd_catalog import download_catalog, load_catalog, portal_session
from core.icd_resolver import FIELDS, resolve_icds, validate_catalog
from core.ukp_runner import active_status_csv, check_session, open_login_browser, run_batch
from core.updater import UpdateManager, _ssl_context
from core.version import APP_VERSION, EXIT_CODE_RESTART, RUNTIME_ABI

ROOT_DIR = Path(__file__).resolve().parent
WEB_DIR = ROOT_DIR / "web"
PROMPTS_DIR = ROOT_DIR / "prompts"
TEMPLATES_DIR = ROOT_DIR / "templates"
FROZEN = getattr(sys, "frozen", False)
DATA_DIR = ROOT_DIR
if FROZEN:
    executable_dir = Path(sys.executable).resolve().parent
    if sys.platform == "darwin":
        DATA_DIR = Path.home() / "Library" / "Application Support" / "PIDI UKP Autofill"
        browser_dir = executable_dir.parent / "Resources" / "playwright-browsers"
    else:
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        DATA_DIR = local_app_data / "PIDI UKP Autofill"
        browser_dir = executable_dir / "playwright-browsers"
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_dir)

WORK_DIR = DATA_DIR / "work"
UPLOADS_DIR = DATA_DIR / "uploads"
LOGS_DIR = DATA_DIR / "logs"
PROFILE_DIR = DATA_DIR / "browser_profile"

ACTIVE_ENTRIES_PATH = WORK_DIR / "active_entries.json"
STATUS_CSV_PATH = WORK_DIR / "logbook_status.csv"
CATALOG_NAME = "icd10_portal.csv"
BUNDLED_CATALOG = ROOT_DIR / "data" / CATALOG_NAME

# Serialize changes to the active workbook and browser profile. Async workers
# keep their own busy flags after the HTTP request has returned.
ACTION_LOCK = threading.Lock()
LOCK = threading.Lock()
UPDATE_MANAGER = UpdateManager(
    updates_dir=DATA_DIR / "updates",
    current_version=APP_VERSION,
    runtime_abi=RUNTIME_ABI,
    frozen=FROZEN,
)
_DESKTOP_CONTROLS: dict[str, Any] = {"request_restart": None, "request_exit": None}


def _empty_session() -> dict[str, Any]:
    return {"logged_in": False, "fullname": None, "checking": False, "logging_in": False, "error": None}


def _empty_run() -> dict[str, Any]:
    return {"running": False, "mode": None, "current": 0, "total": 0,
            "ok": 0, "fail": 0, "logs": [], "screenshots": []}


STATE: dict[str, Any] = {"session": _empty_session(), "run": _empty_run(), "stop_event": None}


def _portal_busy() -> bool:
    return STATE["run"]["running"] or STATE["session"]["logging_in"] or STATE["session"]["checking"]


def _logout() -> None:
    """Retire the active workbook and remove only the application's Chromium profile."""
    files = [p for p in (ACTIVE_ENTRIES_PATH, STATUS_CSV_PATH) if p.exists()]
    archive = WORK_DIR / "archive" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if files:
        archive.mkdir(parents=True)
    moved = []
    try:
        for path in files:
            dest = archive / path.name
            path.rename(dest)
            moved.append((dest, path))
        if PROFILE_DIR.exists():
            shutil.rmtree(PROFILE_DIR)
    except OSError:
        for dest, path in reversed(moved):
            dest.rename(path)
        raise
    with LOCK:
        STATE.update(session=_empty_session(), run=_empty_run(), stop_event=None)


def _find_free_port(preferred: int = 8765) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return 0


def _append_log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    with LOCK:
        STATE["run"]["logs"].append(f"[{ts}] {msg}")
        if len(STATE["run"]["logs"]) > 200:
            STATE["run"]["logs"] = STATE["run"]["logs"][-200:]


def _parse_row_filter(spec: str) -> set[int] | None:
    spec = (spec or "").strip()
    if not spec:
        return None
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            first, last = int(a.strip()), int(b.strip())
            if first > last:
                raise ValueError("Urutan filter terbalik.")
            out.update(range(first, last + 1))
        else:
            out.add(int(part))
    if not out:
        raise ValueError("Filter tidak berisi nomor baris.")
    return out


def _read_catalog() -> tuple[Path, list[dict[str, str]] | None]:
    synced = WORK_DIR / CATALOG_NAME
    if synced.is_file():
        try:
            return synced, load_catalog(synced)
        except (OSError, ValueError):
            if not BUNDLED_CATALOG.is_file():
                raise
    if BUNDLED_CATALOG.is_file():
        return BUNDLED_CATALOG, load_catalog(BUNDLED_CATALOG)
    return BUNDLED_CATALOG, None


def _catalog():
    return _read_catalog()[1]


def _validate_icds(payload: dict) -> None:
    items = _catalog()
    if items is not None:
        validate_catalog(payload, items)


def _load_active_payload() -> dict[str, Any] | None:
    if not ACTIVE_ENTRIES_PATH.exists():
        return None
    try:
        return json.loads(ACTIVE_ENTRIES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_active_payload(payload: dict[str, Any]) -> None:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_ENTRIES_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy per-request polling logs in terminal
        return

    def _send_json(self, code: int, data: Any) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, download_name: str | None = None) -> None:
        if not path.exists() or not path.is_file():
            self._send_json(404, {"error": f"File tidak ditemukan: {path.name}"})
            return
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            self._send_file(WEB_DIR / "index.html")
            return

        if path == "/api/update/status":
            self._send_json(200, UPDATE_MANAGER.get_status())
            return

        if path == "/api/prompt":
            p_file = PROMPTS_DIR / "PROMPT_BUAT_REKAP_EXCEL.md"
            text = p_file.read_text(encoding="utf-8") if p_file.exists() else ""
            # Extract fenced text block for clean 1-click copy
            copy_text = text
            if "```text" in text:
                parts = text.split("```text", 1)[1].split("```", 1)
                if parts:
                    copy_text = parts[0].strip()
            self._send_json(200, {"prompt": copy_text, "full_markdown": text})
            return

        if path == "/api/download/template":
            self._send_file(TEMPLATES_DIR / "template_ukp.xlsx", "template_ukp.xlsx")
            return

        if path == "/api/download/contoh":
            self._send_file(TEMPLATES_DIR / "contoh_fiktif_ukp.xlsx", "contoh_fiktif_ukp.xlsx")
            return

        if path in ("/api/download/icd", "/api/icd-catalog"):
            try:
                catalog, items = _read_catalog()
                if path == "/api/download/icd":
                    self._send_file(catalog, CATALOG_NAME)
                    return
                bundled = catalog == BUNDLED_CATALOG
                stamp = catalog.stat().st_mtime if not bundled else None
                self._send_json(200, {"items": items or [], "updated": stamp, "bundled": bundled})
            except (OSError, ValueError) as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if path == "/api/download/status-csv":
            payload = _load_active_payload()
            if not payload:
                self._send_json(404, {"error": "Belum ada rekap aktif."})
                return
            data = active_status_csv(STATUS_CSV_PATH, payload["entries"])
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="logbook_status.csv"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/entries":
            payload = _load_active_payload()
            if not payload:
                self._send_json(200, {"loaded": False})
            else:
                try:
                    _validate_icds(payload)
                except (OSError, ValueError) as exc:
                    self._send_json(500, {"error": str(exc)})
                    return
                self._send_json(200, {"loaded": True, **payload})
            return

        if path == "/api/session":
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("refresh", ["0"])[0] == "1":
                with LOCK:
                    if _portal_busy() or ACTION_LOCK.locked():
                        self._send_json(409, {"error": "Tunggu proses portal yang sedang berjalan selesai."})
                        return
                    STATE["session"]["checking"] = True
                try:
                    res = check_session(PROFILE_DIR)
                except Exception as exc:
                    res = {**_empty_session(), "error": str(exc)}
                with LOCK:
                    STATE["session"].update({**res, "checking": False})
            with LOCK:
                self._send_json(200, {**STATE["session"], "has_profile": PROFILE_DIR.is_dir()})
            return

        if path == "/api/run/status":
            with LOCK:
                self._send_json(200, {
                    "running": STATE["run"]["running"],
                    "mode": STATE["run"]["mode"],
                    "current": STATE["run"]["current"],
                    "total": STATE["run"]["total"],
                    "ok": STATE["run"]["ok"],
                    "fail": STATE["run"]["fail"],
                    "logs": list(STATE["run"]["logs"]),
                    "screenshots": list(STATE["run"]["screenshots"]),
                    "has_status_csv": STATUS_CSV_PATH.exists(),
                })
            return

        if path.startswith("/api/screenshots/"):
            raw_name = urllib.parse.unquote(path.removeprefix("/api/screenshots/"))
            safe_name = Path(raw_name).name
            if not safe_name.endswith(".png"):
                self._send_json(400, {"error": "Hanya file PNG yang diizinkan."})
                return
            with LOCK:
                if safe_name not in STATE["run"]["screenshots"]:
                    self._send_json(404, {"error": "Screenshot tidak tersedia."})
                    return
            self._send_file(LOGS_DIR / safe_name)
            return

        self._send_json(404, {"error": "Endpoint tidak ditemukan."})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/update/check":
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self._send_json(403, {"error": "Permintaan hanya dapat dilakukan dari aplikasi."})
                return
            UPDATE_MANAGER.start_check_async(force=True)
            self._send_json(200, UPDATE_MANAGER.get_status())
            return

        if path == "/api/stop":
            with LOCK:
                ev = STATE.get("stop_event")
                if ev:
                    ev.set()
            _append_log("Meminta penghentian aman setelah baris aktif selesai...")
            self._send_json(200, {"stopping": True})
            return

        if not ACTION_LOCK.acquire(blocking=False):
            self._send_json(409, {"error": "Tunggu proses yang sedang berjalan selesai."})
            return
        try:
            with LOCK:
                if _portal_busy():
                    self._send_json(409, {"error": "Tunggu proses portal yang sedang berjalan selesai."})
                    return
            self._handle_action(path)
        finally:
            ACTION_LOCK.release()

    def _handle_action(self, path: str) -> None:
        if path == "/api/update/restart":
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self._send_json(403, {"error": "Permintaan hanya dapat dilakukan dari aplikasi."})
                return
            status = UPDATE_MANAGER.get_status()
            restart_cb = _DESKTOP_CONTROLS.get("request_restart")
            if not FROZEN or not status.get("staged_version") or not callable(restart_cb):
                self._send_json(400, {"error": "Belum ada pembaruan siap pasang yang dapat dimulai ulang."})
                return
            restart_cb()
            self._send_json(200, {"restarting": True, "target_version": status["staged_version"]})
            return

        if path == "/api/update/install-runtime":
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self._send_json(403, {"error": "Permintaan hanya dapat dilakukan dari aplikasi."})
                return
            if not FROZEN:
                self._send_json(400, {"error": "Pembaruan installer otomatis hanya tersedia pada aplikasi terpasang."})
                return
            try:
                status = UPDATE_MANAGER.start_installer_update(_DESKTOP_CONTROLS.get("request_exit"))
            except RuntimeError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, {"started": True, **status})
            return

        if path == "/api/logout":
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self._send_json(403, {"error": "Logout hanya dapat dilakukan dari aplikasi."})
                return
            try:
                _logout()
            except OSError:
                self._send_json(500, {"error": "Logout gagal. Tutup browser portal dan file status, lalu coba lagi."})
                return
            self._send_json(200, {"ok": True})
            return

        if path == "/api/upload":
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                self._send_json(400, {"error": "File kosong."})
                return
            if length > 25 * 1024 * 1024:
                self._send_json(400, {"error": "Ukuran file maksimal 25 MB."})
                return
            raw_name = urllib.parse.unquote(self.headers.get("X-Filename", "upload.xlsx"))
            safe_name = Path(raw_name).name
            ext = Path(safe_name).suffix.lower()
            if ext not in (".xlsx", ".xlsm", ".csv"):
                self._send_json(400, {"error": "Gunakan file .xlsx atau .csv."})
                return

            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            dest = UPLOADS_DIR / safe_name
            dest.write_bytes(self.rfile.read(length))
            try:
                result = parse_tabular_file(dest)
                _validate_icds(result)
            except Exception as exc:
                self._send_json(400, {"error": f"Gagal membaca file: {exc}"})
                return
            _save_active_payload(result)
            self._send_json(200, {"loaded": True, **result})
            return

        if path == "/api/icd-catalog/sync":
            try:
                with portal_session(PROFILE_DIR) as (page, auth):
                    count = download_catalog(page, auth, WORK_DIR / CATALOG_NAME)
                self._send_json(200, {"count": count})
            except Exception as exc:
                self._send_json(502, {"error": f"Gagal memperbarui daftar ICD-10. {exc}"})
            return

        if path == "/api/verify-icd":
            payload = _load_active_payload()
            if not payload or not payload.get("entries"):
                self._send_json(400, {"error": "Upload file Excel/CSV terlebih dahulu."})
                return
            try:
                items = _catalog()
                report = resolve_icds(payload["entries"], PROFILE_DIR, items)
                if items is not None:
                    validate_catalog(payload, items)
            except Exception as exc:
                self._send_json(500, {"error": f"Gagal verifikasi ICD-10: {exc}"})
                return
            _save_active_payload(payload)
            self._send_json(200, report)
            return

        if path == "/api/apply-icd-fix":
            body = self._read_json_body()
            old_term = str(body.get("original", "")).strip()
            new_term = str(body.get("replacement", "")).strip()
            if not old_term or not new_term:
                self._send_json(400, {"error": "Istilah lama dan pengganti wajib diisi."})
                return
            payload = _load_active_payload()
            if not payload:
                self._send_json(400, {"error": "Belum ada data yang diunggah."})
                return
            field = body.get("field")
            entry = next((e for e in payload["entries"] if e["row_id"] == body.get("row_id")), None)
            if not entry or field not in FIELDS:
                self._send_json(400, {"error": "Baris atau jenis diagnosis tidak valid."})
                return
            values = entry["form_data"][field]
            index = next((i for i, term in enumerate(values) if term.strip().casefold() == old_term.casefold()), None)
            if index is None or any(t.casefold() == new_term.casefold() for t in values):
                self._send_json(409, {"error": "Diagnosis sudah berubah atau duplikat. Verifikasi ulang."})
                return
            try:
                items = _catalog()
                if items is not None and sum(x["name"].strip() == new_term for x in items) != 1:
                    self._send_json(400, {"error": "Pilih nama unik dari daftar ICD-10 portal."})
                    return
                values[index] = new_term
                if items is not None:
                    validate_catalog(payload, items)
                _save_active_payload(payload)
            except (OSError, ValueError) as exc:
                self._send_json(500, {"error": str(exc)})
                return
            self._send_json(200, {"ok": True, "replaced_count": 1})
            return

        if path == "/api/login":
            with LOCK:
                STATE["session"]["logging_in"] = True
                STATE["session"]["error"] = None

            def worker() -> None:
                try:
                    res = open_login_browser(PROFILE_DIR)
                    with LOCK:
                        STATE["session"].update({**res, "logging_in": False})
                except Exception as exc:
                    with LOCK:
                        STATE["session"].update({**_empty_session(), "error": str(exc)})

            threading.Thread(target=worker, daemon=True).start()
            self._send_json(200, {"started": True})
            return

        if path == "/api/run":
            payload = _load_active_payload()
            if not payload or not payload.get("entries"):
                self._send_json(400, {"error": "Upload file Excel/CSV terlebih dahulu di Langkah 2."})
                return

            body = self._read_json_body()
            mode = str(body.get("mode", "dry-run"))
            if mode not in ("dry-run", "check", "draft", "submit"):
                self._send_json(400, {"error": "Mode tidak valid."})
                return
            try:
                row_ids = _parse_row_filter(str(body.get("rows", "")))
            except ValueError:
                self._send_json(400, {"error": "Format filter baris tidak valid. Contoh: 1-2 atau 1,3,5"})
                return
            limit = int(body.get("limit") or 0) or (2 if mode == "dry-run" and not row_ids else None)
            headless = mode == "check" or bool(body.get("headless", False))

            try:
                _validate_icds(payload)
            except (OSError, ValueError) as exc:
                self._send_json(500, {"error": str(exc)})
                return
            stop_ev = threading.Event()
            with LOCK:
                STATE["stop_event"] = stop_ev
                STATE["run"] = {**_empty_run(), "running": True, "mode": mode}

            _append_log(f"Rekap: {payload['file_name']} • Mode: {mode}")
            def on_event(ev: dict[str, Any]) -> None:
                _append_log(ev.get("message", ""))
                with LOCK:
                    STATE["run"]["current"] = ev.get("current", STATE["run"]["current"])
                    STATE["run"]["total"] = ev.get("total", STATE["run"]["total"])
                    if ev.get("type") == "row_ok":
                        STATE["run"]["ok"] += 1
                    elif ev.get("type") == "row_fail":
                        STATE["run"]["fail"] += 1
                    if ev.get("screenshot") and ev["screenshot"] not in STATE["run"]["screenshots"]:
                        STATE["run"]["screenshots"].append(ev["screenshot"])

            def worker() -> None:
                try:
                    run_batch(
                        entries=payload["entries"],
                        mode=mode,
                        status_path=STATUS_CSV_PATH,
                        profile_dir=PROFILE_DIR,
                        logs_dir=LOGS_DIR,
                        row_ids=row_ids,
                        limit=limit,
                        headless=headless,
                        stop_event=stop_ev,
                        on_event=on_event,
                    )
                except Exception as exc:
                    _append_log(f"[ERROR] {exc}")
                finally:
                    with LOCK:
                        STATE["run"]["running"] = False

            threading.Thread(target=worker, daemon=True).start()
            self._send_json(200, {"started": True, "mode": mode})
            return

        self._send_json(404, {"error": "Endpoint tidak ditemukan."})


def _run_desktop(port: int, open_browser: bool = True) -> int:
    import tkinter as tk
    from tkinter import messagebox, ttk

    from filelock import FileLock, Timeout

    window = tk.Tk()
    window.withdraw()
    restart_requested = False
    update_timer: threading.Timer | None = None
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with FileLock(DATA_DIR / "instance.lock", timeout=0):
            with ThreadingHTTPServer(("127.0.0.1", _find_free_port(port)), AppHandler) as server:
                url = f"http://127.0.0.1:{server.server_port}"
                UPDATE_MANAGER.mark_boot_healthy()

                def request_restart() -> None:
                    nonlocal restart_requested
                    restart_requested = True
                    os.environ["PIDI_RESTART_PORT"] = str(server.server_port)
                    window.after(150, window.quit)

                def request_exit() -> None:
                    window.after(150, window.quit)

                _DESKTOP_CONTROLS["request_restart"] = request_restart
                _DESKTOP_CONTROLS["request_exit"] = request_exit

                def close_window() -> None:
                    with LOCK:
                        busy = _portal_busy() or ACTION_LOCK.locked()
                    if busy:
                        messagebox.showinfo("Proses masih berjalan", "Tunggu proses portal selesai sebelum keluar.")
                        return
                    window.quit()

                window.title(f"PIDI UKP Autofill v{APP_VERSION}")
                window.protocol("WM_DELETE_WINDOW", close_window)
                if sys.platform == "darwin":
                    window.createcommand("::tk::mac::Quit", close_window)
                frame = ttk.Frame(window, padding=24)
                frame.pack()
                ttk.Label(frame, text=f"PIDI UKP Autofill v{APP_VERSION} berjalan di browser.").pack(pady=(0, 6))
                update_label = ttk.Label(frame, text="", foreground="#0f766e")
                update_label.pack(pady=(0, 10))
                ttk.Button(frame, text="Buka di Browser", command=lambda: webbrowser.open(url)).pack(fill="x")
                ttk.Button(frame, text="Keluar", command=close_window).pack(fill="x", pady=(8, 0))

                def refresh_update_label() -> None:
                    st = UPDATE_MANAGER.get_status()
                    state = st.get("state")
                    if state == "staged" and st.get("staged_version"):
                        update_label.config(
                            text=f"Update v{st['staged_version']} siap saat aplikasi dibuka berikutnya."
                        )
                    elif state == "downloading":
                        update_label.config(text=f"Mengunduh pembaruan v{st.get('latest_version')}...")
                    elif state == "installer_available" and st.get("latest_version"):
                        update_label.config(text=f"Installer v{st['latest_version']} tersedia di halaman browser.")
                    elif state == "installer_downloading":
                        update_label.config(text=f"Mengunduh installer ({st.get('progress_pct', 0)}%)...")
                    else:
                        update_label.config(text="")
                    window.after(3000, refresh_update_label)

                server_thread = threading.Thread(target=server.serve_forever, daemon=True)
                server_thread.start()
                if os.environ.get("PIDI_DISABLE_AUTO_UPDATE") != "1":
                    update_timer = threading.Timer(3.0, UPDATE_MANAGER.start_check_async, kwargs={"force": False})
                    update_timer.daemon = True
                    update_timer.start()
                try:
                    window.deiconify()
                    refresh_update_label()
                    if open_browser:
                        window.after(100, webbrowser.open, url)
                    window.mainloop()
                finally:
                    if update_timer is not None:
                        update_timer.cancel()
                    _DESKTOP_CONTROLS["request_restart"] = None
                    _DESKTOP_CONTROLS["request_exit"] = None
                    server.shutdown()
                    server_thread.join()
    except Timeout:
        messagebox.showinfo("PIDI UKP Autofill", "Aplikasi sudah berjalan. Gunakan jendela yang sudah terbuka.")
    except OSError as exc:
        messagebox.showerror("PIDI UKP Autofill", f"Aplikasi gagal dijalankan.\n\n{exc}")
        return 1
    finally:
        window.destroy()
    return EXIT_CODE_RESTART if restart_requested else 0


def _check_bundle() -> None:
    from tempfile import TemporaryDirectory
    from tkinter import Tcl
    from urllib.request import urlopen

    from playwright.sync_api import sync_playwright

    Tcl()
    _ssl_context()
    with ThreadingHTTPServer(("127.0.0.1", 0), AppHandler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            for route in ("/", "/api/prompt", "/api/download/contoh", "/api/download/template", "/api/download/icd"):
                with urlopen(base_url + route, timeout=10) as response:
                    if not response.read():
                        raise RuntimeError(f"Resource kosong: {route}")
            with urlopen(base_url + "/api/update/status", timeout=10) as response:
                update_data = json.loads(response.read().decode("utf-8"))
                if response.status != 200 or update_data.get("current_version") != APP_VERSION:
                    raise RuntimeError("Status versi updater tidak sesuai.")
            with sync_playwright() as playwright:
                if not Path(playwright.chromium.executable_path).is_file():
                    raise RuntimeError("Chromium untuk login tidak ditemukan.")
                with TemporaryDirectory() as profile:
                    context = playwright.chromium.launch_persistent_context(
                        profile, headless=True, java_script_enabled=False,
                    )
                    try:
                        page = context.pages[0]
                        page.goto(base_url)
                        if "PIDI UKP Autofill" not in page.title():
                            raise RuntimeError("Judul halaman aplikasi tidak ditemukan.")
                    finally:
                        context.close()
        finally:
            server.shutdown()
            thread.join()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PIDI UKP Autofill Local Web UI")
    parser.add_argument("--port", type=int, default=8765, help="Port localhost (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Jangan otomatis membuka browser")
    parser.add_argument("--skip-open-browser", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--wait-pid", type=int, default=None, help=argparse.SUPPRESS)
    if FROZEN:
        parser.add_argument("--check-bundle", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if FROZEN:
        if args.check_bundle:
            try:
                _check_bundle()
                return 0
            except Exception:
                report = os.environ.get("PIDI_BUNDLE_CHECK_LOG")
                if not report:
                    raise
                import traceback

                Path(report).write_text(traceback.format_exc(), encoding="utf-8")
                return 1
        if not args.no_browser:
            return _run_desktop(args.port, open_browser=not args.skip_open_browser)

    port = _find_free_port(args.port)
    server = ThreadingHTTPServer(("127.0.0.1", port), AppHandler)
    url = f"http://127.0.0.1:{server.server_port}"
    print("=" * 60)
    print(f"PIDI UKP Autofill v{APP_VERSION} berjalan di: {url}")
    print("Tekan Ctrl+C untuk menghentikan server.")
    print("=" * 60)

    if not args.no_browser and not args.skip_open_browser:
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
