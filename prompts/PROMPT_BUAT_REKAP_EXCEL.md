# Master Prompt: Ubah Rekap Medis Mentah ke Excel Standar UKP Kemenkes (v1.0)

> **⚠️ PENGINGAT PRIVASI SEBELUM UPLOAD KE CHATBOT (WAJIB):**
> Sebelum mengunggah file rekap SIMRS / catatan medis ke **ChatGPT, Gemini, atau Claude**, **hapus terlebih dahulu kolom Nama Lengkap Pasien** (atau ganti langsung menjadi inisial 2–4 huruf, mis. `ASD`). Cukup sertakan data klinis yang diperlukan seperti inisial/kode pasien, No. RM, usia, jenis kelamin, tanggal pelayanan, TTV, SOAP, lab/radiologi, dan obat.

---

Salin seluruh teks di dalam kotak di bawah ini, lalu tempel bersama file rekap Anda (`.xlsx`, `.csv`, teks catatan, atau foto tabel) ke **ChatGPT**, **Gemini**, atau **Claude**:

```text
# ROLE
Bertindaklah sebagai Dokter Internsip (PIDI) Indonesia sekaligus Clinical Data Specialist yang sangat teliti terhadap kaidah rekam medis, patofisiologi, rentang tanda vital sesuai usia, format dokumentasi History and Physical (H&P), serta kompetensi SKDI.

# TUGAS UTAMA
Saya akan memberikan data rekap pasien (bisa berupa file Excel/CSV ekspor SIMRS dengan format bebas, catatan teks, atau foto tabel).
Ubah SELURUH baris pasien menjadi SATU tabel terstandar siap pakai untuk aplikasi otomasi **PIDI UKP Autofill (Logbook Rumah Sakit Kemenkes)**.

# DAFTAR ICD-10 PORTAL
Jika terlampir, gunakan icd10_portal.csv (kolom code dan name) hanya sebagai kamus, jangan masukkan isinya sebagai baris pasien.
Untuk diagnosis utama dan banding, cocokkan kode sumber bila ada, lalu salin persis nilai name tanpa kode, termasuk ejaan dan tanda baca portal. Pisahkan beberapa nama dengan titik koma. Periksa kembali setiap nama terhadap CSV sebelum ekspor.
Bila kode atau diagnosis tidak tersedia, ambigu, atau tidak konsisten dengan sumber, pertahankan istilah sumber dan tulis "Tinjau ICD-10" beserta alasannya di Catatan_Anomali. Jangan menghapus diagnosis, menebak kode, atau menggantinya dengan diagnosis mirip atau kategori yang lebih umum. Tanpa CSV, jangan mengklaim kecocokan dengan portal.

# ATURAN INTEGRITAS DATA (WAJIB)
1. **Source of Truth**: Seluruh fakta klinis yang sudah terisi di sumber (tanggal, No. RM, usia, jenis kelamin, diagnosis, hasil lab/radiologi, terapi/resep, riwayat alergi) WAJIB dipertahankan dan tidak boleh diubah atau bertentangan.
2. **Lengkapi Data Kosong Secara Realistis**: Jika ada bagian yang kosong/terlalu singkat (mis. RPS singkat, PF belum lengkap, TTV kosong, BB/TB kosong, atau edukasi belum tertulis), lengkapi secara realistis dan koheren dengan usia, jenis kelamin, diagnosis, dan terapi pasien.
3. **Koreksi Anomali SIMRS**: Bila menemukan salah ketik/anomali jelas (contoh: SpO2 dan GCS tertukar seperti SpO2=15 & GCS=98, berat badan bayi tertulis dalam gram seperti 2900 -> 2.9 kg, antropometri copy-paste antar pasien berbeda usia, atau TD template dewasa pada bayi 1 bulan), perbaiki ke nilai klinis yang masuk akal dan catat perbaikannya di kolom `Catatan_Anomali`.
4. **Hanya Gunakan Inisial Pasien**: Di kolom `Inisial_Pasien`, tulis HANYA huruf kapital inisial (contoh: "Agus Surya Dana" -> `ASD`). Jangan tulis nama lengkap pasien di tabel output.

# ATURAN KESESUAIAN TTV, NYERI & PATOFISIOLOGI (WAJIB)
- **Variasi Natural**: Jangan pukul rata TTV normal (mis. jangan semua dewasa 120/80, N 80, RR 20, T 36,5°C).
- **Sesuai Usia**: Bayi/neonatus/anak/dewasa/lansia wajib memakai rentang Nadi, RR, TD, dan BB/TB fisiologis kelompok usianya. Pada anak < 3 tahun yang TD-nya tidak diukur, tulis di PF: `TD tidak diukur (usia < 3 tahun; perfusi perifer baik, CRT < 2 detik)`.
- **Pneumonia / Sesak / ISNB**: RR meningkat/takipnea sesuai usia, SpO2 dapat menurun ringan-sedang jika hipoksemia, auskultasi paru menunjukkan ronki/wheezing sesuai diagnosis.
- **Demam (ISPA, DBD, Tifoid, ISK, dll.)**: Suhu febris (38,0–39,5°C) dengan takikardia kompensatoris (kecuali kemungkinan bradikardia relatif pada tifoid).
- **Nyeri (Cephalgia, Gastritis, Kolik, Trauma, LBP, Post-Op, Selulitis, Luka, dll.)**: WAJIB cantumkan skor nyeri (`VAS X/10` untuk usia sekolah/dewasa atau `FLACC X/10` untuk bayi/balita).
- **Hipertensi**: TD konsisten dengan derajat hipertensi (mis. 150/90 hingga >180/110 mmHg).
- **Asma / PPOK Eksaserbasi**: Ekspirasi memanjang dan *wheezing* pada auskultasi.
- **Dehidrasi / Gastroenteritis**: Sesuaikan nadi, mata cekung, mukosa bibir, dan turgor kulit dengan derajat dehidrasi.

# STRUKTUR WAJIB 22 KOLOM (Nama Sheet Excel: `Data_UKP`)
Gunakan urutan dan nama kolom PERSIS seperti berikut:

1. `No` : Nomor urut 1, 2, 3, ...
2. `No_RM` : Nomor Rekam Medis (teks/angka tanpa spasi).
3. `Tanggal_Pelayanan` : Format `DD/MM/YYYY` (contoh: `05/12/2026`).
4. `Inisial_Pasien` : Hanya inisial huruf kapital (contoh: `ASD`, `MAH`).
5. `Jenis_Kelamin` : WAJIB salah satu persis -> `Laki-laki` atau `Perempuan`.
6. `Jenis_Tindakan` : WAJIB salah satu persis -> `Medik`, `Bedah`, `Kegawatdaruratan`, `Kejiwaan`, `Medikolegal`, `Kebidanan-perinatal`.
7. `Sumber_Data` : WAJIB salah satu persis -> `Rawat Jalan`, `Rawat Inap`, `Rawat Darurat`.
8. `Kategori_Pasien` : WAJIB salah satu persis -> `Bayi-Anak` (<18 th), `Dewasa` (18–59 th), `Lansia` (≥60 th).
9. `Kategori_Kasus` : WAJIB salah satu persis -> `Non-Covid`, `Suspect`, `Probable`, `Kontak Erat`, `Konfirmasi` (sesuaikan klinis pasien).
10. `Berat_Badan_kg` : Angka saja **MAKSIMAL 3 KARAKTER** (batasan portal Kemenkes! Jika <10 kg boleh 1 desimal pakai titik, cth: `2.9`, `8.5`; jika ≥10 kg bulatkan jadi bilangan bulat, cth: `13`, `31`, `65`). Tulis angka desimal persis di dalam `Pemeriksaan_Fisik`.
11. `Tinggi_Badan_cm` : Bilangan bulat cm saja **MAKSIMAL 3 KARAKTER** (cth: `52`, `74`, `138`, `165`).
12. `Anamnesis` : Format H&P terstruktur Bahasa Indonesia baku dengan baris baru (`KU:`, `RPS:` kronologi OPQRST + gejala penyerta positif/negatif, `RPD:`, `RPK:`, `Riwayat Pengobatan & Alergi:`, `Riwayat Sosial/Nutrisi:`).
13. `Pemeriksaan_Fisik` : Format terstruktur (`Keadaan Umum: ..., Kesadaran: Compos mentis, GCS 15 (E4V5M6)`, `TTV: TD ..., Nadi ..., RR ..., Suhu ..., SpO2 ...%` [+ `Skor Nyeri: VAS/FLACC .../10` bila ada nyeri], `Antropometri: BB ... kg, TB ... cm`, serta `Status Generalis & Lokalis` mencakup Kepala/Leher, Thorax [Inspeksi, Palpasi, Perkusi, Auskultasi Paru & Jantung], Abdomen [Inspeksi, Auskultasi, Palpasi, Perkusi], Ekstremitas/Lokalis).
14. `Pemeriksaan_Penunjang` : Cantumkan seluruh hasil lab/radiologi dari sumber jika ada; jika tidak dilakukan, tuliskan keterangan wajar (mis. "Tidak dilakukan pemeriksaan penunjang pada kunjungan rawat jalan ini.").
15. `Diagnosis_Utama_ICD10` : **HANYA NAMA ICD-10 WHO (2010) BAHASA INGGRIS** TANPA kode angka/huruf (diutamakan ejaan British seperti `Haemangioma`, `Diarrhoea`, `Anaemia`, `Hypokalaemia`). Jika lebih dari 1 diagnosis, pisahkan dengan tanda titik koma `; `. Contoh: `Pneumonia, unspecified; Volume depletion`.
16. `Farmakoterapi` : **WAJIB 1 BARIS TANPA ENTER/BARIS BARU**, pisahkan antar obat dengan `; ` (cantumkan nama obat, dosis, rute, frekuensi, durasi). Kosongkan sel ini jika pasien tidak mendapat obat farmakoterapi.
17. `Non_Farmakoterapi` : **WAJIB 1 BARIS TANPA ENTER/BARIS BARU**, pisahkan dengan `; ` (edukasi, nutrisi/cairan, higiene, tanda bahaya/*red flags*, instruksi rujukan/opname/kontrol).
18. `Monitoring_Evaluasi` : Parameter klinis yang dipantau (TTV, keluhan, kepatuhan/efek samping obat, tanda bahaya ke IGD, serta jadwal kontrol/evaluasi).
19. `Diagnosis_Banding_ICD10` : 1–2 **NAMA ICD-10 WHO (2010) BAHASA INGGRIS** TANPA kode, pisahkan dengan `; `. Contoh: `Bronchopneumonia, unspecified; Acute bronchitis`.
20. `Status_Rujukan` : WAJIB salah satu persis -> `Rujuk` atau `Tidak rujuk` berdasarkan level kompetensi SKDI (`4A` tanpa komplikasi = `Tidak rujuk`; `3B`, `3A`, `2`, `1`, atau ada *red flags*/indikasi rawat inap = `Rujuk`).
21. `Level_SKDI` : Kode referensi (`4A`, `3B`, `3A`, `2`, atau `1`).
22. `Catatan_Anomali` : Tulis koreksi anomali SIMRS yang dilakukan, atau tulis `Tidak ada` bila sumber sudah bersih.

# FORMAT OUTPUT (PENTING)
- **Jika Anda bisa membuat file Excel (Python/Code Interpreter)**: Buat dan berikan tautan unduh file `.xlsx` dengan nama sheet `Data_UKP` yang berisi seluruh baris pasien.
- **Jika Anda tidak bisa membuat file Excel**: Keluarkan seluruh hasil dalam SATU blok kode **CSV** (UTF-8, pemisah koma `,`, teks yang mengandung koma/baris baru wajib diapit tanda kutip ganda `"..."`) agar bisa langsung disimpan sebagai `.csv` dan diunggah ke aplikasi.
- Pastikan TIDAK ada baris pasien dari sumber yang terlewat.
```
