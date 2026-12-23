"""Exercise portal confirmations in an isolated Chromium page with a fake API."""

import unittest

from playwright.sync_api import sync_playwright

from core.ukp_runner import _submit_ukp_form


class TestUKPSubmit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.posts = []
        self.status = 201

        def route_request(route):
            if route.request.url == "https://ukp.test/":
                route.fulfill(content_type="text/html", body="<html></html>")
            elif route.request.url == "https://ukp.test/borang/pidi/ukp":
                self.posts.append(route.request.post_data)
                route.fulfill(status=self.status, json={})
            else:
                route.abort()

        self.page.route("**/*", route_request)
        self.page.goto("https://ukp.test/")
        self.page.set_content("""
            <script>
              function save(mode) {
                fetch('/borang/pidi/ukp', {method: 'POST', body: mode});
              }
            </script>
            <button onclick="setTimeout(() => finalDialog.hidden = false, 1200)">Kirim Data</button>
            <button onclick="draftDialog.hidden = false">Simpan Sebagai Draf</button>
            <div role="dialog">Tambah data lain
              <button onclick="save('wrong')">Tambah</button>
            </div>
            <div role="dialog" id="finalDialog" hidden>
              <p>Tambah data UKP</p>
              <p>Apakah Anda yakin ingin menambah data UKP baru ke logbook ?</p>
              <button onclick="save('cancel')">Batal</button>
              <button onclick="save('submit')">Tambah</button>
            </div>
            <div role="dialog" id="draftDialog" hidden>
              <button onclick="save('draft')">Simpan</button>
            </div>
        """)

    def test_delayed_confirmation_only_clicks_ukp_once(self):
        self.assertEqual(_submit_ukp_form(self.page, "submit"), "SUCCESS")
        self.assertEqual(self.posts, ["submit"])

    def test_rejected_confirmation_is_not_success_or_retried(self):
        self.status = 422
        with self.assertRaisesRegex(RuntimeError, "HTTP 422"):
            _submit_ukp_form(self.page, "submit")
        self.assertEqual(self.posts, ["submit"])

    def test_draft_does_not_submit_final(self):
        self.assertEqual(_submit_ukp_form(self.page, "draft"), "DRAFT_SAVED")
        self.assertEqual(self.posts, ["draft"])

    def test_dry_run_cannot_submit(self):
        with self.assertRaises(ValueError):
            _submit_ukp_form(self.page, "dry-run")
        self.assertEqual(self.posts, [])
