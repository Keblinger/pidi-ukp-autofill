"""Regression tests for visit identity across uploads, using fictional records."""

import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import ukp_runner as runner


def entry(number, rm="TEST-A", date="01/01/2026"):
    return {"row_id": number, "form_data": {
        "no_rekam_medis": rm, "tanggal_pelayanan": date, "inisial_pasien": "AA",
    }}


class TestVisitHistory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "status.csv"
        self.path.write_text(
            "row_id,no_rm,inisial_pasien,tanggal_pelayanan,status,mode,timestamp,error_message\n"
            "1,TEST-A,AA,01/01/2026,SUCCESS,submit,,\n"
            "2,TEST-B,AA,01/01/2026,DRAFT_SAVED,draft,,\n",
            encoding="utf-8",
        )

    def batch(self, entries, mode, fail=False):
        events = []
        with (patch("playwright.sync_api.sync_playwright"),
              patch.object(runner, "fetch_visits", return_value={}),
              patch.object(runner, "_is_logged_in", return_value=True),
              patch.object(runner, "_navigate_to_ukp_add_form"),
              patch.object(runner, "fill_ukp_form", side_effect=ValueError("test") if fail else None,
                           return_value={"berat_badan": 60, "tinggi_badan": 170, "status_rujukan": "-"}),
              patch.object(runner, "_submit_ukp_form", return_value="SUCCESS"),
              patch.object(runner.time, "sleep")):
            runner.run_batch(entries, mode, self.path, self.root, self.root, on_event=events.append)
        return [ev["row_id"] for ev in events if ev["type"] == "progress"]

    def test_multiple_uploads_reordering_and_repeated_visit(self):
        entries = [entry(1, "TEST-C"), entry(2, date="02/01/2026"), entry(3), entry(4, "TEST-C")]
        self.assertEqual(self.batch(entries, "submit"), [1, 2])
        self.assertEqual(self.batch([entry(1), entry(8, "TEST-C")], "submit"), [])
        self.assertEqual(len(runner.load_status_csv(self.path)), 4)
        export = runner.active_status_csv(self.path, [entry(9), entry(1, "TEST-D")])
        rows = list(csv.DictReader(io.StringIO(export.decode())))
        self.assertEqual([(r["row_id"], r["no_rm"], r["status"]) for r in rows],
                         [("9", "TEST-A", "SUCCESS"), ("1", "TEST-D", "PENDING")])

    def test_dry_run_and_failures_cannot_erase_saved_visits(self):
        visits = [entry(5), entry(6, "TEST-B")]
        for fail in (False, True):
            self.assertEqual(self.batch(visits, "dry-run", fail), [5, 6])
        self.assertEqual(self.batch(visits, "submit", fail=True), [6])
        self.assertEqual(self.batch(visits, "draft"), [])
        self.assertEqual(self.batch(visits, "submit"), [6])
        self.assertEqual(self.batch(visits, "submit"), [])

    def test_check_and_both_write_modes_share_live_protection(self):
        remote = {("7", "01/01/2026"): {"APPROVED"}, ("test-c", "01/01/2026"): {"DRAFT"}}
        rows = [entry(1, "0007"), entry(2, "TEST-C"), entry(3, "TEST-D"), entry(4)]
        before = self.path.read_bytes()
        with (patch("playwright.sync_api.sync_playwright"),
              patch.object(runner, "fetch_visits", return_value=remote) as fetch,
              patch.object(runner, "_is_logged_in", return_value=True),
              patch.object(runner, "_navigate_to_ukp_add_form") as navigate,
              patch.object(runner, "_submit_ukp_form") as submit):
            events = []
            result = runner.run_batch(rows, "check", self.path, self.root, self.root, on_event=events.append)
            self.assertEqual(result["ready"], 1)
            self.assertEqual([e["row_id"] for e in events if e["type"] == "skipped"], [1, 2, 4])
            self.assertTrue(any("belum cocok" in event["message"] for event in events))
            remote[("test-d", "01/01/2026")] = {"SUBMITTED"}
            for mode in ("draft", "submit"):
                result = runner.run_batch(rows, mode, self.path, self.root, self.root)
                self.assertEqual(result["total"], 0)
            self.assertEqual(fetch.call_count, 3)
            navigate.assert_not_called()
            submit.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)

    def test_colliding_row_numbers_do_not_hide_new_visits(self):
        # A shorter second upload reuses all row numbers of an earlier sheet.
        rows = [entry(i, f"NEW-{i}") for i in range(1, 36)]
        invalid = {1, 16, 17, 22, 33, 34, 35}
        with self.path.open("a") as f:
            for i in range(1, 44):
                f.write(f"{i},OLD-{i},AA,01/01/2026,SUCCESS,submit,,\n")
        for row in rows:
            if row["row_id"] in invalid:
                row["validation"] = {"status": "ERROR", "errors": ["ICD"]}
        with (patch("playwright.sync_api.sync_playwright"),
              patch.object(runner, "_is_logged_in", return_value=True),
              patch.object(runner, "fetch_visits", return_value={("new-2", "01/01/2026"): {"SUBMITTED"}})):
            result = runner.run_batch(rows, "check", self.path, self.root, self.root)
            self.assertEqual(result["ready"], 27)

    def test_invalid_filter_never_expands_to_all_rows(self):
        from app import _parse_row_filter
        for spec in (",", "8-1", "5,9-3"):
            with self.assertRaises(ValueError):
                _parse_row_filter(spec)
        self.assertIsNone(_parse_row_filter(""))

    def test_incomplete_history_stops_before_form(self):
        with (patch("playwright.sync_api.sync_playwright"),
              patch.object(runner, "_is_logged_in", return_value=True),
              patch.object(runner, "fetch_visits", side_effect=RuntimeError("incomplete")),
              patch.object(runner, "_navigate_to_ukp_add_form") as navigate):
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                runner.run_batch([entry(1, "TEST-C")], "submit", self.path, self.root, self.root)
            navigate.assert_not_called()


class TestPortalHistory(unittest.TestCase):
    def fetch(self, pages):
        from core.ukp_history import fetch_visits, SEARCH_URL

        def response(page):
            resp = Mock(status=200)
            resp.json.return_value = {"data": page}
            return resp

        request = Mock()
        request.get.side_effect = [response(p) for p in pages]
        result = fetch_visits(request, {"Authorization": "test"})
        for i, call in enumerate(request.get.call_args_list, 1):
            self.assertEqual(call.args, (SEARCH_URL,))
            self.assertEqual(call.kwargs["params"], {"page": i, "limit": 100, "stase_type": "RS"})
            self.assertEqual(call.kwargs["max_redirects"], 0)
        return result

    def test_complete_pagination_and_empty_history(self):
        self.assertEqual(self.fetch([dict(page=1, count=0, result=[])]), {})
        row = dict(rekam_medis="007", pelayanan_date="2026-03-04")
        pages = [dict(page=i, count=2, result=[dict(row, id=i, status=status)])
                 for i, status in enumerate(["SUBMITTED", "APPROVED"], 1)]
        self.assertEqual(self.fetch(pages), {("7", "04/03/2026"): {"SUBMITTED", "APPROVED"}})

    def test_reject_changed_or_partial_pages(self):
        row = dict(id=1, rekam_medis="007", pelayanan_date="2026-03-04", status="SUBMITTED")
        first = dict(page=1, count=2, result=[row])
        second = dict(first, page=2, result=[dict(row, id=2)])
        for page in (first, dict(second, count=3), dict(second, result=[]), dict(second, result=[row]),
                     dict(second, result=[dict(row, id=2, pelayanan_date=None)])):
            with self.assertRaisesRegex(RuntimeError, "tidak lengkap"):
                self.fetch([first, page])
