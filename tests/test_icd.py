"""Portal dictionary, verification and preflight tests using synthetic data."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import app
from core.icd_catalog import download_catalog, fetch_page, load_catalog
from core.icd_resolver import resolve_icds, validate_catalog
from core.ukp_runner import run_batch


def entry(n=1):
    return {
        "row_id": n,
        "validation": {"status": "VALID", "warnings": [], "errors": []},
        "form_data": {"diagnosis_utama": ["Anemia"], "diagnosis_banding": ["Example, specified"]},
    }


ITEMS = [{"code": "X01", "name": "Anaemia"}, {"code": "X02", "name": "Example, unspecified"}]


class TestCatalog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / app.CATALOG_NAME

    def test_bundled_catalog_offline_and_sync_precedence(self):
        with patch.object(app, "WORK_DIR", self.root):
            path, items = app._read_catalog()
            self.assertEqual(path, app.BUNDLED_CATALOG)
            self.assertGreater(len(items), 18000)
            self.assertTrue(all(set(item) == {"code", "name"} for item in items))
            self.assertIn({"code": "A00", "name": "Cholera"}, items)
            self.assertFalse(self.path.exists())
            self.path.write_text("code,name\nX01,Anaemia\n")
            self.assertEqual(app._read_catalog(), (self.path, ITEMS[:1]))
            self.path.write_text("broken")
            self.assertEqual(app._catalog(), items)

    @patch("core.icd_catalog.time.sleep")
    @patch("core.icd_catalog.fetch_page")
    def test_pagination_and_preserve_previous_if_incomplete(self, fetch, sleep):
        pages = [{"page": n, "count": 2, "result": [dict(row, id=n, extra="private")]}
                 for n, row in enumerate(ITEMS, 1)]
        fetch.side_effect = pages
        self.assertEqual(download_catalog(None, {}, self.path), 2)
        self.assertEqual(load_catalog(self.path), ITEMS)
        self.assertEqual(fetch.call_args.args[-1], 2)
        for invalid in [dict(pages[1], count=3), dict(pages[1], result=[]), dict(pages[0], page=2)]:
            fetch.side_effect = [pages[0], invalid]
            with self.assertRaises(RuntimeError):
                download_catalog(None, {}, self.path)
            self.assertEqual(load_catalog(self.path), ITEMS)

    def test_failed_request_is_not_a_missing_diagnosis(self):
        page = Mock()
        page.request.get.return_value.status = 403
        with self.assertRaisesRegex(RuntimeError, "login"):
            fetch_page(page, {}, "Example")

    def test_spelling_only_never_fuzzy_replacement(self):
        e = entry()
        report = resolve_icds([e], self.root, ITEMS)
        self.assertEqual(e["form_data"]["diagnosis_utama"], ["Anaemia"])
        self.assertEqual(e["form_data"]["diagnosis_banding"], ["Example, specified"])
        miss = report["results"][1]
        self.assertEqual(miss["status"], "NOT_FOUND")
        self.assertEqual(miss["suggestions"][0]["code"], "X02")
        self.assertEqual(miss["locations"][0]["field"], "diagnosis_banding")
        self.assertEqual(report["summary"]["entries_updated"], 1)

    def test_unavailable_or_ambiguous_skipped_without_opening_browser(self):
        e = entry()
        e["form_data"]["diagnosis_utama"] = ["Anaemia"]
        data = {"summary": {}, "entries": [e]}
        items = ITEMS + [{"code": "X03", "name": "Anaemia"}]
        validate_catalog(data, items)
        validate_catalog(data, items)
        self.assertEqual(len(e["validation"]["errors"]), 2)
        self.assertEqual(data["summary"]["with_errors"], 1)
        events = []
        result = run_batch([e], "submit", self.root / "status.csv", self.root, self.root, on_event=events.append)
        self.assertEqual(result["total"], 0)
        self.assertEqual(events[0]["type"], "skipped")
        self.assertFalse((self.root / "status.csv").exists())
        e["validation"]["errors"].append("Tanggal kosong")
        e["form_data"]["diagnosis_banding"] = ["Example, unspecified"]
        validate_catalog(data, ITEMS)
        self.assertEqual(e["validation"]["errors"], ["Tanggal kosong"])

    def test_manual_fix_is_scoped_to_one_field_and_row(self):
        active = self.root / "active.json"
        data = {"summary": {}, "entries": [entry(1), entry(2)]}
        data["entries"][0]["form_data"]["diagnosis_utama"] = ["Example, specified"]
        active.write_text(json.dumps(data))
        self.path.write_text('code,name\nX01,Anaemia\nX02,"Example, unspecified"\n')
        handler = object.__new__(app.AppHandler)
        handler.path = "/api/apply-icd-fix"
        handler._read_json_body = Mock()
        handler._send_json = Mock()
        body = dict(original="Example, specified", replacement="not in dictionary",
                    row_id=1, field="diagnosis_banding")
        handler._read_json_body.return_value = body
        with patch.multiple(app, WORK_DIR=self.root, ACTIVE_ENTRIES_PATH=active):
            app.AppHandler.do_POST(handler)
            self.assertEqual(handler._send_json.call_args.args[0], 400)
            self.assertEqual(json.loads(active.read_text()), data)
            body["replacement"] = "Example, unspecified"
            app.AppHandler.do_POST(handler)
            self.assertEqual(handler._send_json.call_args.args[0], 200)
        first, second = json.loads(active.read_text())["entries"]
        self.assertEqual(first["form_data"]["diagnosis_banding"], ["Example, unspecified"])
        self.assertEqual(first["form_data"]["diagnosis_utama"], ["Example, specified"])
        self.assertEqual(second["form_data"], data["entries"][1]["form_data"])
