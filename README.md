# PIDI UKP Autofill (v1.0 — UKP Rumah Sakit)

Asisten pengisian otomatis **Logbook UKP Rumah Sakit** pada portal Kemenkes (`internsip-logbook.kemkes.go.id`) yang dirancang khusus untuk **dokter peserta PIDI non-teknis** — cukup **klik-ganda** dan ikuti tampilan web berbahasa Indonesia di browser Anda.

> **Disclaimer:** Proyek ini bersifat open-source independen (bukan aplikasi resmi Kemenkes). Seluruh proses berjalan **100% lokal di komputer Anda**. Tanggung jawab akhir atas keakuratan rekam medis & pilihan SKDI tetap berada pada dokter peserta PIDI.

---

## Fitur Utama
- **Tanpa Ribet Terminal**: Cukup klik-ganda `JALANKAN_WINDOWS.bat` (Windows) atau `JALANKAN_MAC.command` (macOS) → otomatis membuka Web UI lokal di browser.
- **Solusi Format Rekap Berbeda-beda**: Dilengkapi **Master Prompt Chatbot/LLM** (1-klik salin) untuk mengubah rekap SIMRS apa pun melalui **ChatGPT, Gemini, atau Claude** menjadi Excel/CSV standar H&P.
- **Verifikasi ICD-10 Otomatis ke Portal**: Menormalkan ejaan medis US→UK (mis. `Hemangioma` → `Haemangioma`), membersihkan kode ICD yang menempel, dan memberi saran langsung dari database Kemenkes bila ada istilah belum cocok.
- **Aman & Anti-Duplikat**:
  - Mendukung mode **Uji Coba (Dry-Run)** dengan screenshot bukti tanpa klik Simpan.
  - Mendukung mode **Simpan Sebagai Draf** agar Anda bisa me-review ulang di portal Kemenkes.
  - Otomatis melewati baris yang sudah berhasil (`SUCCESS`) bila dijalankan ulang.

---

## Alur Kerja (4 Langkah Mudah)

```mermaid
flowchart TD
    A["1. Rekap SIMRS Mentah (hapus nama lengkap!)"] --> B["2. Salin Master Prompt di Web UI → Tempel ke ChatGPT / Gemini / Claude"]
    B --> C["3. Download Excel Standar (.xlsx / .csv)"]
    C --> D["4. Upload ke Web UI → Verifikasi ICD-10 → Login Kemenkes 1x"]
    D --> E["5. Jalankan Uji Coba / Simpan Draf / Kirim Data"]
```

---

## Cara Pasang (Khusus Pemula / Windows & macOS)

### Langkah A — Install Python (Cukup Sekali)
Unduh **Python 3.10–3.13** dari situs resmi: https://www.python.org/downloads/
- **Windows (PENTING):** Saat jendela instalasi terbuka, **CENTANG kotak `Add python.exe to PATH`** di bagian bawah sebelum menekan *Install Now*.
- **macOS:** Unduh installer macOS lalu klik *Continue* hingga selesai.

### Langkah B — Download Aplikasi Ini
1. Di halaman GitHub ini, klik tombol hijau **`<> Code`** → **`Download ZIP`**.
2. Ekstrak (*Extract All*) folder tersebut ke tempat yang mudah ditemukan (mis. `Documents` atau `Desktop`).

### Langkah C — Jalankan 1-Klik
- **Windows:** Klik-ganda file **`JALANKAN_WINDOWS.bat`**.
- **macOS:** Klik-ganda file **`JALANKAN_MAC.command`**.

Pada **pemakaian pertama**, aplikasi akan otomatis mengunduh komponen yang dibutuhkan (±2–5 menit, butuh internet). Setelah selesai, browser akan otomatis membuka `http://127.0.0.1:8765`.

> **Catatan:** Jangan tutup jendela hitam (Terminal/CMD) selama aplikasi sedang dipakai.

---

## Panduan Penggunaan Harian
1. **Buat Excel Standar Pakai Chatbot AI**:
   - Klik tombol **Salin Master Prompt** di Langkah 1 Web UI.
   - **Hapus kolom Nama Lengkap Pasien** dari rekap SIMRS Anda demi privasi.
   - Unggah rekap anonim + tempel Master Prompt ke **ChatGPT / Gemini / Claude**.
   - Unduh file `.xlsx` hasilnya (atau salin blok kode CSV lalu simpan sebagai `.csv`).
   - *Ingin mencoba dulu tanpa data sendiri?* Klik **Download Contoh Fiktif (3 Kasus)**.
2. **Upload & Validasi Excel**:
   - Tarik file `.xlsx`/`.csv` ke kotak upload di Langkah 2.
   - Periksa ringkasan (`Siap Diisi`, `Peringatan`, `Error`, `Rujuk` vs `Tidak rujuk`).
   - Klik **Verifikasi Diagnosis ICD-10 ke Portal** (setelah login di Langkah 3).
3. **Login Portal Kemenkes (Cukup Sekali)**:
   - Klik **Buka Browser & Login Kemenkes**, selesaikan login manual (termasuk CAPTCHA/OTP).
   - Sesi akan tersimpan lokal di folder `browser_profile/` (tidak pernah dikirim ke mana pun).
4. **Jalankan Pengisian**:
   - Pilih **Uji Coba (Dry-Run)** dulu → cek screenshot bukti di bawah halaman.
   - Lanjut ke **Simpan Sebagai Draf** (paling disarankan) → review di portal Kemenkes.
   - Untuk **Kirim Data Final**, periksa filter baris lalu konfirmasi sekali di aplikasi. Untuk setiap baris yang diproses, aplikasi mengeklik **Kirim Data** lalu **Tambah** pada dialog **Tambah data UKP**. Tunggu hingga aplikasi menerima respons sukses dari portal. Baris berstatus `SUCCESS` akan dilewati.

---

## Privasi & Keamanan Data Pasien
- Seluruh file upload, cache, sesi browser, dan screenshot hanya tersimpan di komputer Anda (`work/`, `uploads/`, `browser_profile/`, `logs/`).
- `.gitignore` repository ini secara otomatis memblokir semua file `.xlsx`, `.csv`, dan `browser_profile/` agar tidak pernah sengaja ter-upload ke GitHub.
- Selalu anonimkan nama lengkap pasien sebelum mengunggah rekap ke chatbot publik (UU PDP & kerahasiaan rekam medis).

---

## FAQ & Troubleshooting
- **Windows muncul peringatan biru "Windows protected your PC" (SmartScreen)?**
  Klik **More info** → **Run anyway**.
- **macOS muncul peringatan "cannot be opened because it is from an unidentified developer"?**
  **Klik kanan** (atau Control+Klik) pada `JALANKAN_MAC.command` → pilih **Open** → **Open**.
- **Muncul error "Python belum terpasang"?**
  Pastikan Anda menginstall Python 3.10–3.13 dan di Windows sudah mencentang **`Add python.exe to PATH`**, lalu restart komputer jika perlu.
- **Bagaimana jika internet putus di tengah pengisian?**
  Jalankan kembali saja — aplikasi membaca `work/logbook_status.csv` dan otomatis melewati baris yang sudah berstatus `SUCCESS` (atau `DRAFT_SAVED`).
- **Sesi login kedaluwarsa?**
  Klik kembali **Buka Browser & Login Kemenkes** di Langkah 3.

---

## Lisensi
Didistribusikan dengan lisensi terbuka [MIT License](LICENSE).
