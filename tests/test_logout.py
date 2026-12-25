"""Exercise account changes with a temporary profile and fictional entries only."""

import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from playwright.sync_api import expect, sync_playwright

import app


class TestLogout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = patch.multiple(
            app, WORK_DIR=root, PROFILE_DIR=root / "profile", UPLOADS_DIR=root / "uploads",
            LOGS_DIR=root / "logs", ACTIVE_ENTRIES_PATH=root / "active_entries.json",
            STATUS_CSV_PATH=root / "logbook_status.csv",
            STATE=dict(session=app._empty_session(), run=app._empty_run(), stop_event=None),
        )
        paths.start()
        self.addCleanup(paths.stop)
        app.PROFILE_DIR.mkdir()
        (app.PROFILE_DIR / "Cookies").write_text("first account")
        app.STATUS_CSV_PATH.write_text("old status")

    def test_failed_logout_keeps_workbook_and_history(self):
        app.ACTIVE_ENTRIES_PATH.write_text("old workbook")
        with patch("app.shutil.rmtree", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                app._logout()
        self.assertEqual(app.ACTIVE_ENTRIES_PATH.read_text(), "old workbook")
        self.assertEqual(app.STATUS_CSV_PATH.read_text(), "old status")

    def test_logout_blocks_busy_profile_and_preserves_catalog(self):
        handler = object.__new__(app.AppHandler)
        handler.path = "/api/logout"
        handler.headers = {}
        handler._send_json = Mock()
        for section, flag in (("session", "checking"), ("session", "logging_in"), ("run", "running")):
            app.STATE[section][flag] = True
            handler.do_POST()
            self.assertEqual(handler._send_json.call_args.args[0], 409)
            app.STATE[section][flag] = False
        with app.ACTION_LOCK:
            handler.do_POST()
            self.assertEqual(handler._send_json.call_args.args[0], 409)
        self.assertTrue(app.PROFILE_DIR.exists())
        catalog = app.WORK_DIR / app.CATALOG_NAME
        catalog.write_text("code,name\nA00,Cholera\n")
        handler.do_POST()
        handler.do_POST()
        self.assertEqual(handler._send_json.call_args.args[0], 200)
        self.assertFalse(app.PROFILE_DIR.exists())
        self.assertEqual(app._catalog(), [{"code": "A00", "name": "Cholera"}])

    def test_switch_account_from_ui(self):
        app.STATE["session"].update(logged_in=True, fullname="Akun Pertama")
        app.STATE["run"].update(logs=["old log"], screenshots=["old.png"])
        app.LOGS_DIR.mkdir()
        (app.LOGS_DIR / "old.png").write_bytes(b"old")
        server = ThreadingHTTPServer(("127.0.0.1", 0), app.AppHandler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        def login(profile):
            self.assertFalse(profile.exists())
            profile.mkdir()
            return dict(logged_in=True, fullname="Akun Kedua", error=None)

        with sync_playwright() as pw, patch.object(app, "open_login_browser", side_effect=login):
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.goto(base)
            expect(page.locator("#sessionBadge")).to_contain_text("Akun Pertama")
            page.locator("#btnOpenIcdModal").click()
            expect(page.locator("#catalogInfo")).to_contain_text("Daftar bawaan")
            self.assertEqual(page.request.get(base + "/api/download/icd").body(),
                             app.BUNDLED_CATALOG.read_bytes())
            page.locator("#catalogQuery").fill("A00")
            expect(page.locator("#catalogHits")).to_contain_text("Cholera")
            page.keyboard.press("Escape")
            expect(page.locator("#icdModal")).to_be_hidden()
            page.locator("#fileInput").set_input_files(app.TEMPLATES_DIR / "contoh_fiktif_ukp.xlsx")
            expect(page.locator("#entriesSection")).to_be_visible()
            page.locator("#btnVerifyIcd").click()
            expect(page.locator("#icdReport")).to_contain_text("Daftar lokal")
            expect(page.locator("#btnVerifyIcd")).to_be_enabled()
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.locator("#btnLogout").click()
            self.assertTrue(app.PROFILE_DIR.exists())
            page.once("dialog", lambda dialog: dialog.accept())
            with page.expect_event("load"):
                page.locator("#btnLogout").click()
            expect(page.locator("#sessionBadge")).to_have_text("Belum Login")
            expect(page.locator("#stepUpload")).to_be_visible()
            expect(page.locator("#entriesSection")).to_be_hidden()
            expect(page.locator("#btnDownloadCsv")).to_be_hidden()
            self.assertFalse(app.PROFILE_DIR.exists())
            self.assertFalse(app.ACTIVE_ENTRIES_PATH.exists())
            self.assertFalse(app.STATUS_CSV_PATH.exists())
            archive, = (app.WORK_DIR / "archive").iterdir()
            self.assertTrue((archive / app.ACTIVE_ENTRIES_PATH.name).is_file())
            self.assertEqual((archive / app.STATUS_CSV_PATH.name).read_text(), "old status")
            self.assertEqual(page.request.get(base + "/api/screenshots/old.png").status, 404)
            self.assertEqual(app.STATE["run"], app._empty_run())
            page.locator("#btnLogin").click()
            expect(page.locator("#sessionBadge")).to_contain_text("Akun Kedua")
            page.locator("#btnOpenIcdModal").click()
            expect(page.locator("#catalogInfo")).to_contain_text("Daftar bawaan")
            browser.close()
