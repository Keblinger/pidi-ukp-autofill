"""End-to-end Playwright tests for the 3-step Web UI flow."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

import app
from core.updater import UpdateManager
from core.version import APP_VERSION


def _make_sample_csv(path: Path) -> Path:
    content = (
        "No,No_RM,Tanggal_Pelayanan,Inisial_Pasien,Jenis_Kelamin,Jenis_Tindakan,"
        "Sumber_Data,Kategori_Pasien,Kategori_Kasus,Berat_Badan_kg,Tinggi_Badan_cm,"
        "Anamnesis,Pemeriksaan_Fisik,Pemeriksaan_Penunjang,Diagnosis_Utama_ICD10,"
        "Farmakoterapi,Non_Farmakoterapi,Monitoring_Evaluasi,Diagnosis_Banding_ICD10,"
        "Status_Rujukan,Level_SKDI,Catatan_Anomali\n"
        '1,100001,18/12/2026,AB,Laki-laki,Medik,Rawat Jalan,Dewasa,Non-Covid,65,170,'
        '"Batuk demam","KU baik","Tidak dilakukan","Pneumonia, unspecified",'
        '"Paracetamol 3x500mg","Istirahat","Kontrol 3 hari","Dyspepsia",Tidak rujuk,4A,Tidak ada\n'
        '2,100002,19/12/2026,Budi Santoso,Perempuan,Medik,Rawat Jalan,Dewasa,Non-Covid,55,160,'
        '"Pusing lemas","KU sedang","Hb rendah","Anemia, unspecified",'
        '"Ferrous sulfate 1x1","Nutrisi","Kontrol 1 minggu","Headache",Tidak rujuk,4A,Tidak ada\n'
        '3,100003,20/12/2026,CD,Laki-laki,Medik,Rawat Jalan,Bayi-Anak,Non-Covid,20,115,'
        '"Nyeri tenggorok","KU baik","Tidak dilakukan","Acute pharyngitis unspecified",'
        '"Paracetamol sirup","Minum hangat","Kontrol 3 hari","Headache",Tidak rujuk,4A,Tidak ada\n'
    )
    path.write_text(content, encoding="utf-8")
    return path


class TestUIFlow(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mgr = UpdateManager(
            updates_dir=self.root / "updates",
            current_version=APP_VERSION,
            runtime_abi=1,
            frozen=True,
            public_key_hex="00" * 32,
        )
        patches = patch.multiple(
            app,
            WORK_DIR=self.root,
            PROFILE_DIR=self.root / "profile",
            UPLOADS_DIR=self.root / "uploads",
            LOGS_DIR=self.root / "logs",
            ACTIVE_ENTRIES_PATH=self.root / "active_entries.json",
            STATUS_CSV_PATH=self.root / "logbook_status.csv",
            STATE=dict(session=app._empty_session(), run=app._empty_run(), stop_event=None),
            UPDATE_MANAGER=self.mgr,
        )
        patches.start()
        self.addCleanup(patches.stop)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.AppHandler)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def test_three_step_flow_auto_verify_filters_reload_and_update_banner(self) -> None:
        csv_path = _make_sample_csv(self.root / "uji_alur.csv")
        errors: list[str] = []

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                page.on("pageerror", lambda e: errors.append(str(e)))

                # 1. Empty state starts on Step 1 with Step 2 and Step 3 disabled
                page.goto(self.base)
                expect(page.locator("#stepUpload")).to_be_visible()
                expect(page.locator("#stepReview")).to_be_hidden()
                expect(page.locator("#stepRun")).to_be_hidden()
                expect(page.locator("#stepBtn2")).to_be_disabled()
                expect(page.locator("#stepBtn3")).to_be_disabled()

                # 1b. Branding & night mode toggle persist across reload
                expect(page.locator("header")).not_to_contain_text("RS Kemenkes")
                expect(page.locator("#btnLogin")).to_have_text("Login Logbook")
                expect(page.locator("#btnLoginGate")).to_have_text("Login Logbook")
                expect(page.locator("footer")).to_contain_text("By Keblinger")
                expect(page.locator("footer")).not_to_contain_text("Lokal & Open-Source")
                page.locator("#btnThemeToggle").click()
                expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                page.reload()
                expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                page.locator("#btnThemeToggle").click()
                expect(page.locator("html")).to_have_attribute("data-theme", "light")

                # 2. AI modal opens, loads prompt, closes with Escape
                page.locator("#btnOpenAiModal").click()
                expect(page.locator("#aiModal")).to_be_visible()
                expect(page.locator("#promptPreview")).to_contain_text("Diagnosis_Utama_ICD10")
                expect(page.locator("#promptPreview")).to_contain_text("icd10_portal.csv")
                page.keyboard.press("Escape")
                expect(page.locator("#aiModal")).to_be_hidden()

                # 3. Upload CSV -> auto jump to Step 2 + auto-verify ICD-10 without clicking button
                page.locator("#fileInput").set_input_files(csv_path)
                expect(page.locator("#stepReview")).to_be_visible()
                expect(page.locator("#activeFileName")).to_have_text("uji_alur.csv")
                expect(page.locator("#icdReport")).to_contain_text("Daftar lokal")
                expect(page.locator("#icdReport")).to_contain_text("1 diagnosis perlu ditinjau")
                expect(page.locator("#icdReport")).to_contain_text("Acute pharyngitis unspecified")
                expect(page.locator("#statErr")).to_have_text("1")
                expect(page.locator("#statWarn")).to_have_text("1")
                expect(page.locator("#statValid")).to_have_text("1")

                # Verify auto-fix US->UK applied to row 2
                saved_before = json.loads(app.ACTIVE_ENTRIES_PATH.read_text(encoding="utf-8"))
                self.assertEqual(saved_before["entries"][1]["form_data"]["diagnosis_utama"], ["Anaemia, unspecified"])

                # 4. Apply ICD fix inline -> error drops to 0 and persists to ACTIVE_ENTRIES_PATH
                page.locator(".icd-fix-row select").first.select_option(value="Acute pharyngitis, unspecified")
                page.locator(".icd-fix-row button", has_text="Terapkan").click()
                expect(page.locator("#statErr")).to_have_text("0")
                expect(page.locator("#icdReport")).to_contain_text("Semua diagnosis cocok dengan portal")
                saved_after = json.loads(app.ACTIVE_ENTRIES_PATH.read_text(encoding="utf-8"))
                self.assertEqual(saved_after["entries"][2]["form_data"]["diagnosis_utama"], ["Acute pharyngitis, unspecified"])

                # 5. Status filter chips accurately filter table rows
                page.locator(".filter-chip[data-filter='WARNING']").click()
                self.assertEqual(page.locator("#entriesBody tr").count(), 1)
                page.locator(".filter-chip[data-filter='ERROR']").click()
                expect(page.locator("#entriesBody")).to_contain_text("Tidak ada baris dengan status ini.")
                page.locator(".filter-chip[data-filter='ALL']").click()
                self.assertEqual(page.locator("#entriesBody tr").count(), 3)

                # 6. Navigate to Step 3 -> login gate visible, runOutput hidden, modes change CTA, advanced collapsed
                page.locator("#btnNextToRun").click()
                expect(page.locator("#stepRun")).to_be_visible()
                expect(page.locator("#runLoginGate")).to_be_visible()
                expect(page.locator("#runOutput")).to_be_hidden()
                self.assertFalse(page.locator("#advancedRunOpts").evaluate("el => el.open"))
                expect(page.locator("#btnStartRunLabel")).to_have_text("Mulai Uji Coba")
                page.locator(".mode-card[data-mode='draft']").click()
                expect(page.locator("#btnStartRunLabel")).to_have_text("Simpan ke Draf")
                page.locator(".mode-card[data-mode='submit']").click()
                expect(page.locator("#btnStartRunLabel")).to_have_text("Kirim Data Final")

                # 7. Reload with active file lands directly on Step 2
                page.reload()
                expect(page.locator("#stepReview")).to_be_visible()
                expect(page.locator("#activeFileName")).to_have_text("uji_alur.csv")

                # 8. Reload while running lands directly on Step 3 with runOutput visible
                with app.LOCK:
                    app.STATE["run"].update(running=True, mode="dry-run", current=1, total=2, ok=1, fail=0, logs=["Mengisi baris #1"])
                page.reload()
                expect(page.locator("#stepRun")).to_be_visible()
                expect(page.locator("#runOutput")).to_be_visible()
                expect(page.locator("#progressText")).to_contain_text("1/2")
                with app.LOCK:
                    app.STATE["run"].update(running=False)

                # 9. Staged update banner displays restart button and dismisses cleanly
                with self.mgr._lock:
                    self.mgr._status.update(state="staged", staged_version="1.2.3", notes=["Perbaikan UI"])
                page.reload()
                expect(page.locator("#updateBanner")).to_be_visible()
                expect(page.locator("#btnUpdateRestart")).to_be_visible()
                page.locator("#btnUpdateDismiss").click()
                expect(page.locator("#updateBanner")).to_be_hidden()

                self.assertEqual(errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
