# PIDI UKP Autofill (v1.0 — UKP Rumah Sakit)

Asisten pengisian otomatis **Logbook UKP Rumah Sakit** pada portal Kemenkes (`internsip-logbook.kemkes.go.id`) yang dirancang khusus untuk **dokter peserta PIDI non-teknis** — cukup **klik-ganda** dan ikuti tampilan web berbahasa Indonesia di browser Anda.

> **Disclaimer:** Proyek ini bersifat open-source independen (bukan aplikasi resmi Kemenkes). Seluruh proses berjalan **100% lokal di komputer Anda**. Tanggung jawab akhir atas keakuratan rekam medis tetap berada pada dokter peserta PIDI.

---

## Fitur Utama
- **No Terminal**: Cukup klik-ganda `JALANKAN_WINDOWS.bat` (Windows) atau `JALANKAN_MAC.command` (macOS) → otomatis membuka Web UI lokal di browser.
- **Solusi Format Rekap Berbeda-beda**: Dilengkapi **Master Prompt Chatbot/LLM** (1-klik salin) untuk mengubah rekap SIMRS apa pun melalui **ChatGPT, Gemini, atau Claude** menjadi Excel/CSV standar H&P.
- **Verifikasi ICD-10 tanpa login** memakai 18.424 entri bawaan dari portal. Aplikasi menormalkan ejaan US→UK (mis. `Hemangioma` → `Haemangioma`) dan memberi saran jika istilah belum cocok.
- **Ganti akun** melalui tombol **Logout / Ganti Akun** di Langkah 3.
- **Aman & Anti-Duplikat**:
  - Mendukung mode **Uji Coba (Dry-Run)** dengan screenshot bukti tanpa klik Simpan.
  - Mendukung mode **Simpan Sebagai Draf** agar Anda bisa me-review ulang di portal Kemenkes.
  - Otomatis melewati baris yang sudah berhasil (`SUCCESS`) bila dijalankan ulang.

---

## Alur Kerja (4 Langkah Mudah)

```mermaid
flowchart TD
    A["1. Rekap SIMRS Mentah"] --> B["2. Salin Master Prompt di Web UI → Tempel ke ChatGPT / Gemini / Claude"]
    B --> C["3. Download Excel Standar (.xlsx / .csv)"]
    C --> D["4. Upload ke Web UI → Verifikasi ICD-10 → Login Kemenkes 1x"]
    D --> E["5. Jalankan Uji Coba / Simpan Draf / Kirim Data"]
```

---

## Cara Pasang (Windows & macOS)

### Langkah 1 — Install Python (Cukup Sekali)
Unduh **Python 3.10–3.13** dari situs resmi: https://www.python.org/downloads/
- **Windows (PENTING):** Saat jendela instalasi terbuka, **CENTANG kotak `Add python.exe to PATH`** di bagian bawah sebelum menekan *Install Now*.
- **macOS:** Unduh installer macOS lalu klik *Continue* hingga selesai.

### Langkah 2 — Download Aplikasi Ini
1. Di halaman GitHub ini, klik tombol hijau **`<> Code`** → **`Download ZIP`**.
2. Ekstrak (*Extract All*) folder tersebut ke tempat yang mudah ditemukan (mis. `Documents` atau `Desktop`).

### Langkah 3 — Jalankan 1-Klik
- **Windows:** Klik-ganda file **`JALANKAN_WINDOWS.bat`**.
- **macOS:** Klik-ganda file **`JALANKAN_MAC.command`**.

Pada **pemakaian pertama**, aplikasi akan otomatis mengunduh komponen yang dibutuhkan (±2–5 menit, butuh internet). Setelah selesai, browser akan otomatis membuka `http://127.0.0.1:8765`.

> **Catatan:** Jangan tutup jendela hitam (Terminal MacOS/CMD di Windows) selama aplikasi sedang dipakai.

---

## Panduan Penggunaan
1. **Buat Excel Standar Pakai Chatbot AI**:
   - Daftar ICD-10 sudah disertakan di `data/icd10_portal.csv`. Cari kode atau nama di Langkah 1 tanpa login atau unduhan tambahan. Untuk chatbot, lampirkan file itu bersama **Master Prompt**.
   - Jika daftar portal berubah, login di Langkah 3 dan klik **Perbarui daftar ICD-10**. Aplikasi mengutamakan hasil pembaruan di `work/icd10_portal.csv`. Tombol **Unduh daftar ICD-10 (.csv)** menyalin daftar yang sedang dipakai. Pembaruan yang gagal tidak menimpa daftar sebelumnya.
   - **REKOMENDASI: Hapus kolom Nama Lengkap Pasien** dari rekap SIMRS Anda demi privasi.
   - Unggah rekap anonim + tempel Master Prompt ke **ChatGPT / Gemini / Claude**.
   - Unduh file `.xlsx` hasilnya (atau salin blok kode CSV lalu simpan sebagai `.csv`).
   - *Ingin mencoba dulu tanpa data sendiri?* Klik **Download Contoh Fiktif (3 Kasus)**.
2. **Upload & Validasi Excel**:
   - Tarik file `.xlsx`/`.csv` ke kotak upload di Langkah 2.
   - Periksa ringkasan (`Lolos Validasi`, `Peringatan`, `Error`, `Rujuk` vs `Tidak rujuk`).
   - Aplikasi memeriksa diagnosis utama dan banding saat upload dan sebelum pengisian. Baris dengan nama yang tidak ditemukan atau memiliki beberapa kode akan dilewati. Perbarui daftar bila portal berubah.
   - Klik **Verifikasi Diagnosis ICD-10** untuk melihat rincian per baris. Tanpa daftar lokal, verifikasi ini memakai API setelah login di Langkah 3. Hanya koreksi ejaan US→UK yang cocok persis yang diterapkan otomatis. Tinjau saran terhadap sumber sebelum menerapkan perubahan pada satu baris dan satu kolom. Perubahan berlaku pada rekap aktif lokal. Mengunggah ulang file akan menggantinya.
3. **Akun Portal Kemenkes**:
   - Klik **Buka Browser & Login Kemenkes**, selesaikan login manual (termasuk CAPTCHA/OTP).
   - Sesi tersimpan di `browser_profile/`. Setelah membuka ulang aplikasi, klik **Cek Ulang Status Login** untuk memeriksa akun aktif.
   - Untuk berganti akun, tunggu proses selesai, klik **Logout / Ganti Akun**, lalu konfirmasi. Aplikasi menghapus profil browser lokalnya. Sesi di browser lain tetap berlaku.
   - Rekap aktif dan status pengisian dipindahkan ke `work/archive/` dalam folder bertanggal. Unggahan dan screenshot lama tetap di komputer. Setelah login kembali, unggah rekap yang sesuai dan cek riwayat portal. Aplikasi tidak memuat ulang status yang diarsipkan, termasuk jika Anda kembali ke akun sebelumnya.
4. **Jalankan Pengisian**:
   - Klik **Cek riwayat portal** untuk memeriksa baris pilihan tanpa membuka formulir atau mengubah data. Log menampilkan baris siap, alasan baris dilewati, dan ringkasan. Mode draf dan final otomatis melakukan pemeriksaan baru setiap kali dijalankan. Uji coba tetap dapat mengisi ulang formulir tanpa menyimpan.
   - Aplikasi membaca seluruh daftar UKP RS akun aktif. Jika sesi kedaluwarsa atau daftar tidak lengkap, pengisian berhenti sebelum formulir dibuka. Login kembali bila perlu, lalu ulangi pemeriksaan. Kunjungan yang sudah ada di portal, termasuk draf, dilewati. Lanjutkan draf langsung di portal. Jika status sukses lokal tidak ditemukan di portal, periksa akun dan riwayat sebelum melanjutkan.
   - Pilih **Uji Coba (Dry-Run)** dulu → cek screenshot bukti di bawah halaman.
   - Lanjut ke **Simpan Sebagai Draf** (paling disarankan) → review di portal Kemenkes.
   - Untuk **Kirim Data Final**, periksa filter baris lalu konfirmasi sekali di aplikasi. Untuk setiap baris yang diproses, aplikasi mengeklik **Kirim Data** lalu **Tambah** pada dialog **Tambah data UKP**. Tunggu hingga aplikasi menerima respons sukses dari portal. Baris berstatus `SUCCESS` akan dilewati.

---

## Privasi & Keamanan Data Pasien
- Seluruh file upload, cache, sesi browser, dan screenshot hanya tersimpan di komputer Anda (`work/`, `uploads/`, `browser_profile/`, `logs/`).
- `.gitignore` repository ini secara otomatis memblokir file `.xlsx`, `.csv`, dan `browser_profile/` kecuali template, contoh fiktif, dan kamus bawaan `data/icd10_portal.csv` yang hanya memuat kode dan nama diagnosis.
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
  Periksa portal sebelum mengulang jika koneksi terputus saat menyimpan. Aplikasi mencocokkan **nomor RM dan tanggal pelayanan** dengan riwayat lokal di `work/logbook_status.csv`, termasuk setelah berganti file atau mengurutkan ulang baris. Mode final melewati `SUCCESS`. Mode draf juga melewati `DRAFT_SAVED`. Untuk pencocokan, nol di depan nomor RM numerik diabaikan. Nilai di formulir tidak diubah. Jika ada dua kunjungan berbeda dengan RM dan tanggal yang sama, periksa secara manual karena aplikasi menganggapnya satu kunjungan. Unduhan status CSV hanya memuat rekap aktif.
- **Sesi login kedaluwarsa?**
  Klik kembali **Buka Browser & Login Kemenkes** di Langkah 3.

---

## Lisensi
Didistribusikan dengan lisensi terbuka [MIT License](LICENSE).
