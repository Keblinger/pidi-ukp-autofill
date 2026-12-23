"""Unit and HTTP integration tests for PIDI UKP Autofill."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import openpyxl

import app as web_app
from core.excel_parser import parse_tabular_file
from core.schema import to_uk_medical_spelling
from core.template_generator import generate_all


class TestCorePipeline(unittest.TestCase):
    def test_templates_and_fictional_example(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t_path, e_path = generate_all(Path(tmp))
            self.assertTrue(t_path.exists())
            self.assertTrue(e_path.exists())

            wb = openpyxl.load_workbook(t_path)
            self.assertIn("Data_UKP", wb.sheetnames)
            self.assertIn("Panduan_Pengisian", wb.sheetnames)
            ws = wb["Data_UKP"]
            self.assertGreaterEqual(len(ws.data_validations.dataValidation), 6)
            wb.close()

            parsed = parse_tabular_file(e_path)
            self.assertEqual(parsed["summary"]["total"], 3)
            self.assertEqual(parsed["summary"]["with_errors"], 0)
            self.assertEqual(parsed["summary"]["rujuk"], 1)
            self.assertEqual(parsed["summary"]["tidak_rujuk"], 2)

    def test_messy_llm_csv_auto_healing(self) -> None:
        csv_content = (
            "No;No. RM;Tgl;Nama Pasien;JK;Tindakan;Sumber;Kelompok Usia;Status Covid;BB;TB;"
            "Anamnesis;PF;Penunjang;Diagnosis;Obat;Non Farmakoterapi;Evaluasi;DDx;Rujukan\n"
            '1;123456;2026-12-05;Budi Santoso;L;Medis;Ralan;Anak;Non Covid;13,3 kg;73.5 cm;'
            '"KU: Batuk";"KU baik, GCS 15";"Tidak dilakukan";'
            '"J18.9 - Pneumonia, unspecified; B05.2 Measles complicated by pneumonia (J17.1*)";'
            '"Paracetamol 3x1\nAmbroxol 3x1";"Istirahat\nMinum hangat";"Kontrol 3 hari";'
            '"Hemangioma; Acute bronchitis";"Tidak"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "messy.csv"
            p.write_text(csv_content, encoding="utf-8-sig")
            parsed = parse_tabular_file(p)
            self.assertEqual(parsed["summary"]["total"], 1)
            self.assertEqual(parsed["summary"]["with_errors"], 0)
            row = parsed["entries"][0]
            f = row["form_data"]
            self.assertEqual(f["inisial_pasien"], "BS")
            self.assertEqual(f["jenis_kelamin"], "Laki-laki")
            self.assertEqual(f["jenis_tindakan"], "Medik")
            self.assertEqual(f["sumber_data"], "Rawat Jalan")
            self.assertEqual(f["kategori_pasien"], "Bayi-Anak")
            self.assertEqual(f["kategori_kasus"], "Non-Covid")
            self.assertEqual(f["tanggal_pelayanan"], "05/12/2026")
            self.assertEqual(f["berat_badan"], "13")
            self.assertEqual(f["tinggi_badan"], "74")
            self.assertNotIn("\n", f["farmakoterapi"])
            self.assertNotIn("\n", f["non_farmakoterapi"])
            self.assertEqual(
                f["diagnosis_utama"],
                ["Pneumonia, unspecified", "Measles complicated by pneumonia"],
            )
            self.assertEqual(f["status_rujukan"], "Tidak rujuk")
            self.assertEqual(row["validation"]["status"], "WARNING")

    def test_us_to_uk_spelling(self) -> None:
        self.assertEqual(to_uk_medical_spelling("Hemangioma"), "Haemangioma")
        self.assertEqual(to_uk_medical_spelling("Diarrhea and anemia"), "Diarrhoea and anaemia")
        self.assertEqual(to_uk_medical_spelling("Hypokalemia"), "Hypokalaemia")

    def test_http_endpoints_smoke(self) -> None:
        from http.server import ThreadingHTTPServer

        # Never replace the user's active workbook during the upload test.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        paths = patch.multiple(
            web_app, WORK_DIR=root, UPLOADS_DIR=root / "uploads",
            ACTIVE_ENTRIES_PATH=root / "active_entries.json", STATUS_CSV_PATH=root / "status.csv",
        )
        paths.start()
        self.addCleanup(paths.stop)

        server = ThreadingHTTPServer(("127.0.0.1", 0), web_app.AppHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        try:
            # Index HTML
            with urllib.request.urlopen(f"{base}/") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("PIDI UKP Autofill", r.read().decode("utf-8"))

            # Prompt API
            with urllib.request.urlopen(f"{base}/api/prompt") as r:
                self.assertEqual(r.status, 200)
                pdata = json.loads(r.read().decode("utf-8"))
                self.assertIn("Diagnosis_Utama_ICD10", pdata["prompt"])

            # Downloads
            for ep in ("/api/download/template", "/api/download/contoh"):
                with urllib.request.urlopen(f"{base}{ep}") as r:
                    self.assertEqual(r.status, 200)
                    self.assertGreater(len(r.read()), 1000)

            # Upload fictional workbook
            ex_bytes = (ROOT_DIR / "templates" / "contoh_fiktif_ukp.xlsx").read_bytes()
            req = urllib.request.Request(
                f"{base}/api/upload",
                data=ex_bytes,
                headers={"X-Filename": urllib.parse.quote("contoh_fiktif_ukp.xlsx")},
                method="POST",
            )
            with urllib.request.urlopen(req) as r:
                self.assertEqual(r.status, 200)
                up = json.loads(r.read().decode("utf-8"))
                self.assertEqual(up["summary"]["total"], 3)

            # Run status
            with urllib.request.urlopen(f"{base}/api/run/status") as r:
                self.assertEqual(r.status, 200)
                st = json.loads(r.read().decode("utf-8"))
                self.assertFalse(st["running"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
