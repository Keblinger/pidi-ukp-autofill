"""Shared schema, verified Kemenkes UKP RS dropdown options, aliases, and spelling map."""

from __future__ import annotations

import re

HOME_URL = "https://internsip-logbook.kemkes.go.id/peserta/home"
API_ORIGIN = "https://api-internsip-logbook.kemkes.go.id"
ICD_SEARCH_URL = API_ORIGIN + "/api/participant/icd/search"

STANDARD_COLUMNS = [
    "No",
    "No_RM",
    "Tanggal_Pelayanan",
    "Inisial_Pasien",
    "Jenis_Kelamin",
    "Jenis_Tindakan",
    "Sumber_Data",
    "Kategori_Pasien",
    "Kategori_Kasus",
    "Berat_Badan_kg",
    "Tinggi_Badan_cm",
    "Anamnesis",
    "Pemeriksaan_Fisik",
    "Pemeriksaan_Penunjang",
    "Diagnosis_Utama_ICD10",
    "Farmakoterapi",
    "Non_Farmakoterapi",
    "Monitoring_Evaluasi",
    "Diagnosis_Banding_ICD10",
    "Status_Rujukan",
    "Level_SKDI",
    "Catatan_Anomali",
]

REQUIRED_CANONICAL_KEYS = [
    "no_rm",
    "tanggal_pelayanan",
    "inisial_pasien",
    "jenis_kelamin",
    "jenis_tindakan",
    "sumber_data",
    "kategori_pasien",
    "kategori_kasus",
    "berat_badan",
    "tinggi_badan",
    "anamnesis",
    "pemeriksaan_fisik",
    "pemeriksaan_penunjang",
    "diagnosis_utama",
    "monitoring_evaluasi",
    "diagnosis_banding",
    "status_rujukan",
]

VALID_OPTIONS = {
    "jenis_kelamin": ["Laki-laki", "Perempuan"],
    "jenis_tindakan": [
        "Medik",
        "Bedah",
        "Kegawatdaruratan",
        "Kejiwaan",
        "Medikolegal",
        "Kebidanan-perinatal",
    ],
    "sumber_data": ["Rawat Jalan", "Rawat Inap", "Rawat Darurat"],
    "kategori_pasien": ["Bayi-Anak", "Dewasa", "Lansia"],
    "kategori_kasus": ["Non-Covid", "Suspect", "Probable", "Kontak Erat", "Konfirmasi"],
    "status_rujukan": ["Rujuk", "Tidak rujuk"],
}

# Flexible header matching so minor LLM naming differences still parse cleanly
COLUMN_ALIASES: dict[str, list[str]] = {
    "no": ["no", "no.", "nomor", "id", "row_id", "urut"],
    "no_rm": ["no_rm", "no. rm", "no rm", "rekam medis", "no. rekam medis", "no rekam medis", "norm", "rm"],
    "tanggal_pelayanan": [
        "tanggal_pelayanan", "tanggal pelayanan", "tgl pelayanan", "tgl. pelayanan",
        "tanggal", "tgl", "tgl_daftar", "tgl. daftar", "tgl daftar", "date",
    ],
    "inisial_pasien": ["inisial_pasien", "inisial pasien", "inisial", "nama pasien", "nama", "initial"],
    "jenis_kelamin": ["jenis_kelamin", "jenis kelamin", "jk", "j.k.", "j.k", "gender", "sex", "kelamin"],
    "jenis_tindakan": ["jenis_tindakan", "jenis tindakan", "tindakan", "kode kegiatan", "kategori tindakan"],
    "sumber_data": ["sumber_data", "sumber data", "sumber", "unit", "layanan", "instalasi"],
    "kategori_pasien": ["kategori_pasien", "kategori pasien", "kelompok usia", "golongan usia"],
    "kategori_kasus": ["kategori_kasus", "kategori kasus", "status covid", "kasus covid"],
    "berat_badan": ["berat_badan_kg", "berat badan kg", "berat badan", "berat_badan", "bb (kg)", "bb form (kg)", "bb"],
    "tinggi_badan": ["tinggi_badan_cm", "tinggi badan cm", "tinggi badan", "tinggi_badan", "tb (cm)", "tb form (cm)", "tb", "pb"],
    "anamnesis": ["anamnesis", "subjek", "subjek (s)", "subjective", "keluhan", "s"],
    "pemeriksaan_fisik": ["pemeriksaan_fisik", "pemeriksaan fisik", "pf", "objek", "objek (o)", "objective", "o"],
    "pemeriksaan_penunjang": ["pemeriksaan_penunjang", "pemeriksaan penunjang", "penunjang", "lab", "hasil lab", "radiologi"],
    "diagnosis_utama": [
        "diagnosis_utama_icd10", "diagnosis utama icd10", "diagnosis_utama", "diagnosis utama",
        "diagnosis utama (icd-10 portal)", "diagnosis / masalah", "diagnosis", "diagnosa", "diagnosa icd-10", "dx",
    ],
    "farmakoterapi": ["farmakoterapi", "terapi farmakoterapi", "obat", "resep", "obat / resep", "terapi obat"],
    "non_farmakoterapi": ["non_farmakoterapi", "non-farmakoterapi", "non farmakoterapi", "edukasi", "tatalaksana non farmakoterapi"],
    "monitoring_evaluasi": [
        "monitoring_evaluasi", "monitoring evaluasi", "monitoring & evaluasi", "monitoring dan evaluasi",
        "monitoring", "evaluasi", "monev",
    ],
    "diagnosis_banding": [
        "diagnosis_banding_icd10", "diagnosis banding icd10", "diagnosis_banding", "diagnosis banding",
        "diagnosis banding (icd-10 portal)", "ddx", "dd",
    ],
    "status_rujukan": ["status_rujukan", "status rujukan", "rujukan", "rujuk"],
    "level_skdi": ["level_skdi", "level skdi", "skdi", "kompetensi skdi"],
    "catatan_anomali": ["catatan_anomali", "catatan anomali", "catatan anomali & koreksi", "catatan", "anomali"],
}

DROPDOWN_ALIASES: dict[str, dict[str, str]] = {
    "jenis_kelamin": {
        "l": "Laki-laki", "lk": "Laki-laki", "laki": "Laki-laki", "laki-laki": "Laki-laki",
        "laki laki": "Laki-laki", "male": "Laki-laki", "m": "Laki-laki", "pria": "Laki-laki",
        "p": "Perempuan", "pr": "Perempuan", "perempuan": "Perempuan",
        "female": "Perempuan", "f": "Perempuan", "wanita": "Perempuan",
    },
    "jenis_tindakan": {
        "medik": "Medik", "medis": "Medik",
        "bedah": "Bedah",
        "kegawatdaruratan": "Kegawatdaruratan", "gawat darurat": "Kegawatdaruratan", "emergency": "Kegawatdaruratan",
        "kejiwaan": "Kejiwaan", "psikiatri": "Kejiwaan",
        "medikolegal": "Medikolegal",
        "kebidanan-perinatal": "Kebidanan-perinatal", "kebidanan perinatal": "Kebidanan-perinatal",
        "kebidanan": "Kebidanan-perinatal", "perinatal": "Kebidanan-perinatal", "obgyn": "Kebidanan-perinatal",
    },
    "sumber_data": {
        "rawat jalan": "Rawat Jalan", "ralan": "Rawat Jalan", "poli": "Rawat Jalan",
        "poliklinik": "Rawat Jalan", "rj": "Rawat Jalan", "outpatient": "Rawat Jalan",
        "rawat inap": "Rawat Inap", "ranap": "Rawat Inap", "ri": "Rawat Inap",
        "inpatient": "Rawat Inap", "bangsal": "Rawat Inap",
        "rawat darurat": "Rawat Darurat", "igd": "Rawat Darurat", "ugd": "Rawat Darurat",
        "rd": "Rawat Darurat", "er": "Rawat Darurat",
    },
    "kategori_pasien": {
        "bayi-anak": "Bayi-Anak", "bayi anak": "Bayi-Anak", "bayi": "Bayi-Anak",
        "anak": "Bayi-Anak", "neonatus": "Bayi-Anak", "pediatri": "Bayi-Anak", "balita": "Bayi-Anak",
        "dewasa": "Dewasa", "adult": "Dewasa",
        "lansia": "Lansia", "geriatri": "Lansia", "elderly": "Lansia",
    },
    "kategori_kasus": {
        "non-covid": "Non-Covid", "non covid": "Non-Covid", "noncovid": "Non-Covid",
        "bukan covid": "Non-Covid", "negatif covid": "Non-Covid", "tidak": "Non-Covid",
        "suspect": "Suspect", "suspek": "Suspect",
        "probable": "Probable", "probabel": "Probable",
        "kontak erat": "Kontak Erat",
        "konfirmasi": "Konfirmasi", "confirmed": "Konfirmasi",
    },
    "status_rujukan": {
        "rujuk": "Rujuk", "ya": "Rujuk", "true": "Rujuk", "dirujuk": "Rujuk", "iya": "Rujuk",
        "tidak rujuk": "Tidak rujuk", "tidak dirujuk": "Tidak rujuk", "tidak": "Tidak rujuk",
        "false": "Tidak rujuk", "non-rujuk": "Tidak rujuk", "non rujuk": "Tidak rujuk", "tuntas": "Tidak rujuk",
    },
}

# Common US -> UK medical spelling conversions for WHO ICD-10 (2010) database
US_TO_UK_MEDICAL: dict[str, str] = {
    "hemangioma": "haemangioma",
    "hemorrhage": "haemorrhage",
    "hemorrhagic": "haemorrhagic",
    "hemolytic": "haemolytic",
    "hemolysis": "haemolysis",
    "hematuria": "haematuria",
    "diarrhea": "diarrhoea",
    "anemia": "anaemia",
    "anemic": "anaemic",
    "edema": "oedema",
    "hypokalemia": "hypokalaemia",
    "hyperkalemia": "hyperkalaemia",
    "hyponatremia": "hyponatraemia",
    "hypernatremia": "hypernatraemia",
    "hypocalcemia": "hypocalcaemia",
    "hypercalcemia": "hypercalcaemia",
    "septicemia": "septicaemia",
    "seborrheic": "seborrhoeic",
    "esophagus": "oesophagus",
    "esophageal": "oesophageal",
    "pediatric": "paediatric",
    "leukemia": "leukaemia",
    "dyspnea": "dyspnoea",
    "apnea": "apnoea",
    "fetus": "foetus",
    "fetal": "foetal",
    "hemiplegia": "hemiplegia",
    "gynecology": "gynaecology",
    "orthopedic": "orthopaedic",
    "gonorrhea": "gonorrhoea",
    "menorrhea": "menorrhoea",
    "cyanosis": "cyanosis",
    "tumor": "tumour",
}


def to_uk_medical_spelling(term: str) -> str:
    """Convert common US medical spellings to British WHO ICD-10 (2010) spellings."""
    out = term
    for us, uk in US_TO_UK_MEDICAL.items():
        out = re.sub(rf"\b{re.escape(us)}\b", lambda m, u=uk: u.capitalize() if m.group(0)[0].isupper() else u, out, flags=re.IGNORECASE)
    return out


def normalize_header(raw: str) -> str:
    return re.sub(r"\s+", " ", str(raw or "").strip().lower()).replace("_", " ").strip()
