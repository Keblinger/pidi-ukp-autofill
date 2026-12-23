#!/usr/bin/env python3
"""Generate official blank Excel template and 100%-fictional example workbook."""

from __future__ import annotations

import sys
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.schema import STANDARD_COLUMNS, VALID_OPTIONS

TEMPLATES_DIR = ROOT_DIR / "templates"

GUIDE_ROWS = [
    ("No", "Opsional", "Nomor urut baris (1, 2, 3, ...)."),
    ("No_RM", "Wajib", "Nomor Rekam Medis pasien (hanya angka/kode)."),
    ("Tanggal_Pelayanan", "Wajib", "Format DD/MM/YYYY (cth: 05/12/2026)."),
    ("Inisial_Pasien", "Wajib", "Hanya inisial huruf kapital (cth: ASD). JANGAN tulis nama lengkap pasien."),
    ("Jenis_Kelamin", "Wajib", "Dropdown: Laki-laki / Perempuan."),
    ("Jenis_Tindakan", "Wajib", "Dropdown: Medik / Bedah / Kegawatdaruratan / Kejiwaan / Medikolegal / Kebidanan-perinatal."),
    ("Sumber_Data", "Wajib", "Dropdown: Rawat Jalan / Rawat Inap / Rawat Darurat."),
    ("Kategori_Pasien", "Wajib", "Dropdown: Bayi-Anak (<18 th) / Dewasa (18-59 th) / Lansia (>=60 th)."),
    ("Kategori_Kasus", "Wajib", "Dropdown: Non-Covid / Suspect / Probable / Kontak Erat / Konfirmasi."),
    ("Berat_Badan_kg", "Wajib", "Angka maksimal 3 karakter (cth: 2.9, 8.5, 31, 65). Portal Kemenkes me-reset jika >3 karakter."),
    ("Tinggi_Badan_cm", "Wajib", "Bilangan bulat cm maksimal 3 karakter (cth: 52, 95, 165)."),
    ("Anamnesis", "Wajib", "Format H&P: KU, RPS (OPQRST), RPD, RPK, Riwayat Pengobatan & Alergi, Sosial."),
    ("Pemeriksaan_Fisik", "Wajib", "KU, GCS, TTV realistis sesuai usia (+ VAS/FLACC bila nyeri), Antropometri, Inspeksi-Palpasi-Perkusi-Auskultasi."),
    ("Pemeriksaan_Penunjang", "Wajib", "Hasil lab/radiologi bila ada, atau keterangan tidak dilakukan."),
    ("Diagnosis_Utama_ICD10", "Wajib", "Nama ICD-10 Bahasa Inggris WHO 2010 TANPA kode. Pisahkan dengan ';' bila >1."),
    ("Farmakoterapi", "Opsional", "WAJIB 1 baris tanpa Enter, pisahkan dengan ';'. Kosongkan jika tidak ada obat."),
    ("Non_Farmakoterapi", "Opsional", "WAJIB 1 baris tanpa Enter, pisahkan dengan ';' (edukasi, red flags, kontrol)."),
    ("Monitoring_Evaluasi", "Wajib", "Parameter pemantauan klinis, red flags, dan rencana kontrol."),
    ("Diagnosis_Banding_ICD10", "Wajib", "1-2 nama ICD-10 Bahasa Inggris WHO 2010 TANPA kode, pisahkan dengan ';'."),
    ("Status_Rujukan", "Wajib", "Dropdown: Rujuk / Tidak rujuk (sesuai level kompetensi SKDI)."),
    ("Level_SKDI", "Opsional", "Referensi review: 4A / 3B / 3A / 2 / 1."),
    ("Catatan_Anomali", "Opsional", "Catatan koreksi otomatis anomali dari rekap sumber."),
]

# 100% fictional pediatric, adult, and elderly sample entries (NO real patient data)
FICTIONAL_ROWS = [
    [
        1, "900001", "02/12/2026", "BFA", "Laki-laki", "Medik", "Rawat Jalan", "Bayi-Anak", "Non-Covid", "14", "96",
        "KU: Batuk pilek sejak 3 hari disertai BAB encer 3 kali sejak tadi pagi.\n"
        "RPS: Pasien anak laki-laki usia 3 tahun 2 bulan (data contoh fiktif) dibawa ibu dengan keluhan batuk berdahak ringan dan pilek encer sejak 3 hari, disertai demam sumer-sumer malam hari. Sejak pagi hari BAB encer 3x tanpa lendir maupun darah. Anak masih mau minum aktif, air mata masih ada, muntah proyektil dan sesak napas disangkal.\n"
        "RPD: Tidak ada riwayat asma atau rawat inap sebelumnya.\n"
        "RPK: Tidak ada riwayat alergi berat atau kontak TB di rumah.\n"
        "Riwayat Pengobatan & Alergi: Belum minum obat sebelum ke poli. Riwayat alergi obat/makanan disangkal.\n"
        "Riwayat Sosial/Nutrisi: Tinggal bersama orang tua, masih aktif bermain dan minum baik.",
        "Keadaan Umum: Tampak sakit ringan, Kesadaran: Compos mentis, GCS 15 (E4V5M6)\n"
        "TTV: TD tidak diukur (usia 3 tahun stabil; perfusi perifer baik, CRT < 2 detik), Nadi 116 x/menit, RR 28 x/menit, Suhu 37,8°C, SpO2 98% (udara ruangan)\n"
        "Antropometri: BB 14,2 kg, TB 96 cm\n"
        "Kepala/Leher: Normosefal, mata tidak cekung, air mata (+), mukosa bibir lembap, tampak rinore bening, faring hiperemis ringan tanpa eksudat.\n"
        "Thorax (Paru): Inspeksi simetris tanpa retraksi; palpasi simetris; perkusi sonor; auskultasi bronkovesikuler normal, ronki (-/-), wheezing (-/-).\n"
        "Thorax (Jantung): BJ I/II murni reguler, murmur (-).\n"
        "Abdomen: Inspeksi datar; auskultasi bising usus meningkat ringan; palpasi supel, nyeri tekan (-), turgor kulit kembali cepat.\n"
        "Ekstremitas: Hangat, sianosis (-), CRT < 2 detik.",
        "Tidak dilakukan pemeriksaan laboratorium atau radiologi pada kunjungan rawat jalan tanpa tanda bahaya ini.",
        "Acute upper respiratory infection, unspecified; Other and unspecified gastroenteritis and colitis of infectious origin",
        "Paracetamol syrup 120 mg/5 mL 7 mL tiap 8 jam PO KP demam; Zinc syrup 20 mg/5 mL 5 mL (20 mg) tiap 24 jam PO selama 10 hari; Probiotik 1 sachet tiap 24 jam PO",
        "Berikan oralit 100 mL setiap kali BAB encer; lanjutkan makan dan minum seperti biasa; cuci tangan sebelum makan; jauhkan dari asap rokok; segera ke IGD bila sesak, mata cekung, malas minum, BAB berdarah, atau demam tinggi menetap",
        "Pantau frekuensi/konsistensi BAB, tanda dehidrasi, suhu tubuh, laju napas, dan asupan cairan harian. Kontrol ulang bila belum membaik dalam 3 hari atau segera bila muncul tanda bahaya.",
        "Acute bronchitis; Volume depletion",
        "Tidak rujuk", "4A", "Data contoh fiktif",
    ],
    [
        2, "900002", "02/12/2026", "DSW", "Perempuan", "Medik", "Rawat Jalan", "Dewasa", "Non-Covid", "64", "158",
        "KU: Nyeri kepala tegang di tengkuk sejak 2 hari (kontrol hipertensi).\n"
        "RPS: Pasien perempuan usia 48 tahun (data contoh fiktif) datang dengan keluhan nyeri kepala terasa berat di daerah tengkuk sejak 2 hari terakhir, skala nyeri sedang (VAS 4/10), terutama muncul setelah kurang tidur dan lupa minum obat darah tinggi 3 hari terakhir. Keluhan pandangan kabur mendadak, nyeri dada, sesak napas, bicara pelo, maupun kelemahan anggota gerak disangkal.\n"
        "RPD: Riwayat hipertensi sejak 4 tahun lalu; riwayat DM dan penyakit ginjal disangkal.\n"
        "RPK: Ayah memiliki riwayat hipertensi.\n"
        "Riwayat Pengobatan & Alergi: Biasa minum amlodipine 5 mg malam hari (tidak rutin 3 hari terakhir). Riwayat alergi obat disangkal.\n"
        "Riwayat Sosial/Nutrisi: Pekerjaan kantoran, konsumsi kopi 2 gelas/hari, jarang olahraga rutin.",
        "Keadaan Umum: Tampak sakit ringan, Kesadaran: Compos mentis, GCS 15 (E4V5M6)\n"
        "TTV: TD 158/96 mmHg, Nadi 84 x/menit, RR 18 x/menit, Suhu 36,6°C, SpO2 98% (udara ruangan), Skor Nyeri: VAS 4/10\n"
        "Antropometri: BB 64 kg, TB 158 cm (IMT 25,6 kg/m2)\n"
        "Kepala/Leher: Normosefal, konjungtiva tidak anemis, sklera tidak ikterik, JVP tidak meningkat.\n"
        "Thorax (Paru): Inspeksi simetris; palpasi fremitus simetris; perkusi sonor; auskultasi vesikuler normal, ronki (-/-), wheezing (-/-).\n"
        "Thorax (Jantung): Iktus kordis tidak bergeser; BJ I/II murni reguler, murmur (-), gallop (-).\n"
        "Abdomen: Datar, bising usus normal, supel, nyeri tekan (-).\n"
        "Neurologis & Ekstremitas: Saraf kranial dan kekuatan motorik keempat ekstremitas normal, edema tungkai (-), akral hangat.",
        "Tidak dilakukan pemeriksaan penunjang ulang pada kunjungan kontrol ini (pertimbangkan profil lipid & fungsi ginjal berkala).",
        "Essential (primary) hypertension",
        "Amlodipine 5 mg 1 tablet tiap 24 jam malam hari PO; Paracetamol 500 mg 1 tablet tiap 8 jam PO KP nyeri kepala",
        "Edukasi kepatuhan minum obat antihipertensi setiap hari; diet rendah garam (<5 g/hari) dan batasi kafein; olahraga aerobik ringan 30 menit 5x/minggu; kelola stres dan tidur cukup; segera ke IGD bila nyeri kepala sangat hebat, nyeri dada, sesak, penglihatan kabur, atau kelemahan sesisi tubuh",
        "Pantau tekanan darah harian di rumah (target <140/90 mmHg), kepatuhan amlodipine, perbaikan nyeri kepala (VAS), dan tanda kerusakan organ target. Kontrol ulang 1 bulan.",
        "Secondary hypertension; Migraine",
        "Tidak rujuk", "4A", "Data contoh fiktif",
    ],
    [
        3, "900003", "03/12/2026", "HSR", "Laki-laki", "Medik", "Rawat Darurat", "Lansia", "Non-Covid", "58", "164",
        "KU: Sesak napas dan demam tinggi sejak 2 hari.\n"
        "RPS: Pasien laki-laki usia 68 tahun (data contoh fiktif) datang ke IGD diantar keluarga dengan keluhan sesak napas yang memberat sejak 1 hari terakhir disertai batuk berdahak kuning kehijauan dan demam tinggi sejak 2 hari. Nafsu makan dan minum menurun drastis sejak kemarin sehingga tampak lemas. Nyeri dada kiri menjalar ke lengan disangkal.\n"
        "RPD: Riwayat hipertensi terkontrol; riwayat gagal jantung atau PPOK berat tidak diketahui pasti.\n"
        "RPK: Tidak ada riwayat penyakit menular aktif di keluarga.\n"
        "Riwayat Pengobatan & Alergi: Rutin candesartan 8 mg. Riwayat alergi obat disangkal.\n"
        "Riwayat Sosial/Nutrisi: Riwayat merokok aktif jangka panjang, tinggal bersama anak.",
        "Keadaan Umum: Tampak sakit sedang-berat, Kesadaran: Compos mentis, GCS 15 (E4V5M6)\n"
        "TTV: TD 104/66 mmHg, Nadi 112 x/menit, RR 28 x/menit, Suhu 38,7°C, SpO2 92% (udara ruangan -> naik ke 97% dengan kanul oksigen 3 L/menit)\n"
        "Antropometri: BB 58 kg, TB 164 cm\n"
        "Kepala/Leher: Normosefal, mata tampak sedikit cekung, mukosa bibir agak kering, napas cuping hidung minimal.\n"
        "Thorax (Paru): Inspeksi takipnea dengan retraksi interkostal ringan; palpasi fremitus sedikit meningkat di basal kanan; perkusi agak redup di basal kanan; auskultasi suara napas bronkovesikuler disertai ronki basah kasar di lapangan bawah paru kanan, wheezing (-/-).\n"
        "Thorax (Jantung): BJ I/II reguler takikardia, murmur (-).\n"
        "Abdomen: Datar, bising usus normal, supel, turgor kulit agak lambat.\n"
        "Ekstremitas: Hangat, CRT 2 detik, edema pretibial (-).",
        "Rencana segera di IGD: Darah lengkap, elektrolit, ureum/kreatinin, GDS, dan Foto Thorax AP (hasil menunggu).",
        "Pneumonia, unspecified; Volume depletion",
        "Oksigen kanul nasal 3 L/menit titrasi target SpO2 >= 94%; Rehidrasi kristaloid NaCl 0,9% 500 mL IV sesuai evaluasi hemodinamik; Paracetamol 1 g IV KP demam",
        "Stabilisasi ABC di IGD dan rawat inap/konsul Sp.PD untuk antibiotik empiris IV serta pemantauan oksigenasi ketat; edukasi keluarga mengenai kondisi serius dan rencana perawatan; hentikan paparan asap rokok",
        "Pantau ketat SpO2, RR, TD, Nadi, Suhu, kesadaran, balans cairan/diuresis per jam, serta hasil laboratorium dan foto thorax. Tanda bahaya syok sepsis/gagal napas segera lapor DPJP.",
        "Bronchopneumonia, unspecified; Chronic obstructive pulmonary disease, unspecified",
        "Rujuk", "3B", "Data contoh fiktif",
    ],
]


def _style_sheet_common(ws, col_widths: dict[int, int]) -> None:
    for col_idx, w in col_widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = w
    ws.freeze_panes = "E2"


def build_workbook(out_path: Path, rows: list[list]) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data_UKP"

    header_fill = PatternFill("solid", fgColor="0F766E")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.append(STANDARD_COLUMNS)
    for col_idx in range(1, len(STANDARD_COLUMNS) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    ws.row_dimensions[1].height = 30

    for r_idx, row in enumerate(rows, start=2):
        ws.append(row)
        for col_idx in range(1, len(STANDARD_COLUMNS) + 1):
            c = ws.cell(row=r_idx, column=col_idx)
            c.alignment = Alignment(vertical="top", wrap_text=True)
            c.font = Font(size=9.5)
            c.border = border

    # Add Excel dropdown data validations for categorical columns (rows 2..500)
    dropdown_map = {
        "Jenis_Kelamin": VALID_OPTIONS["jenis_kelamin"],
        "Jenis_Tindakan": VALID_OPTIONS["jenis_tindakan"],
        "Sumber_Data": VALID_OPTIONS["sumber_data"],
        "Kategori_Pasien": VALID_OPTIONS["kategori_pasien"],
        "Kategori_Kasus": VALID_OPTIONS["kategori_kasus"],
        "Status_Rujukan": VALID_OPTIONS["status_rujukan"],
    }
    for col_name, options in dropdown_map.items():
        col_letter = get_column_letter(STANDARD_COLUMNS.index(col_name) + 1)
        formula = '"' + ",".join(options) + '"'
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        dv.errorTitle = "Pilihan Tidak Sesuai"
        dv.error = f"Pilih salah satu: {', '.join(options)}"
        ws.add_data_validation(dv)
        dv.add(f"{col_letter}2:{col_letter}500")

    widths = {
        1: 6, 2: 11, 3: 15, 4: 13, 5: 13, 6: 18, 7: 14, 8: 14, 9: 13,
        10: 12, 11: 12, 12: 46, 13: 46, 14: 34, 15: 34, 16: 36, 17: 36,
        18: 34, 19: 30, 20: 14, 21: 11, 22: 24,
    }
    _style_sheet_common(ws, widths)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(STANDARD_COLUMNS))}{max(2, len(rows) + 1)}"

    # Guide sheet
    ws2 = wb.create_sheet("Panduan_Pengisian")
    ws2.append(["Nama Kolom", "Status", "Penjelasan & Aturan"])
    for col_idx in range(1, 4):
        c = ws2.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    for i, item in enumerate(GUIDE_ROWS, start=2):
        ws2.append(list(item))
        for col_idx in range(1, 4):
            c = ws2.cell(row=i, column=col_idx)
            c.alignment = Alignment(vertical="top", wrap_text=True)
            c.font = Font(size=9.5)
            c.border = border
    ws2.column_dimensions["A"].width = 26
    ws2.column_dimensions["B"].width = 12
    ws2.column_dimensions["C"].width = 88
    ws2.freeze_panes = "A2"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)


def generate_all(output_dir: Path | None = None) -> tuple[Path, Path]:
    target_dir = output_dir or TEMPLATES_DIR
    template_path = target_dir / "template_ukp.xlsx"
    example_path = target_dir / "contoh_fiktif_ukp.xlsx"
    build_workbook(template_path, [])
    build_workbook(example_path, FICTIONAL_ROWS)
    return template_path, example_path


if __name__ == "__main__":
    t_path, e_path = generate_all()
    print(f"Generated: {t_path}")
    print(f"Generated: {e_path}")
