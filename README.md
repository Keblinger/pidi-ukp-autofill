# PIDI UKP Autofill

Aplikasi bantu isi otomatis **Logbook UKP Rumah Sakit** di website Kemenkes (`internsip-logbook.kemkes.go.id`).

> **Catatan:** Bukan aplikasi resmi Kemenkes. Semua data tetap di laptop Anda. Pastikan selalu memeriksa kembali data sebelum dikirim.

---

## Instalasi

Unduh aplikasi di halaman **[Download (Releases)](https://github.com/Keblinger/pidi-ukp-autofill/releases)**:

- **Mac:** Pilih **macOS-arm64** (Mac chip M1/M2/M3/M4) atau **macOS-x86_64** (Mac lama/Intel). Buka file, seret aplikasi ke **Applications**, lalu buka.
  - *Jika terblokir saat pertama dibuka:* tutup pesannya → buka **System Settings → Privacy & Security** → klik **Open Anyway**.
- **Windows:** Pilih **Windows-x64-Setup.exe**, buka, lalu ikuti pemasangan sampai selesai. Buka aplikasi dari menu **Start**.
  - *Jika muncul layar biru peringatan:* klik **More info → Run anyway**.

Setelah dibuka, tampilan aplikasi akan otomatis muncul di browser Anda.

---

## Penggunaan

1. **Rapikan data rekap pakai AI (opsional)**
   Hapus kolom **Nama Pasien** demi privasi. Klik **Buat Excel AI** di pojok kanan atas, salin prompt-nya, lalu kirim bersama file rekap Anda ke **ChatGPT / Gemini / Claude** untuk dibuatkan file Excel standar.
2. **Upload file Excel / CSV**
   Unggah file di tahap **1. Upload**. Aplikasi langsung membawa Anda ke tahap **2. Cek Data** dan memeriksa kelengkapan data serta diagnosis ICD-10 secara otomatis.
3. **Login Kemenkes**
   Klik **Login Kemenkes** di pojok kanan atas lalu masuk ke akun Kemenkes Anda seperti biasa.
4. **Jalankan pengisian otomatis**
   Di tahap **3. Jalankan**, pilih **Uji Coba** dulu untuk melihat hasilnya, lalu pilih **Simpan Draf** (disarankan) agar bisa dicek ulang di website Kemenkes, atau langsung **Kirim Final**.

---

## FAQ

- **Apakah data pasien aman?**
  Ya, aplikasi hanya berjalan di laptop Anda. Cukup pastikan nama pasien sudah dihapus sebelum rekap dikirim ke ChatGPT/Gemini/Claude.
- **Bagaimana jika internet putus di tengah jalan?**
  Jalankan ulang saja. Data yang sudah masuk otomatis dilewati agar tidak dobel.
- **Mau ganti akun dokter lain?**
  Klik **Ganti Akun** di pojok kanan atas.
- **Bagaimana cara update aplikasi ke versi terbaru?**
  Mulai versi **1.1.0**, aplikasi otomatis memeriksa dan mengunduh pembaruan kecil (~300 KB) di latar belakang lalu mengaktifkannya saat Anda membuka aplikasi berikutnya (atau lewat tombol **Mulai Ulang Sekarang**). Data kerja dan sesi login Kemenkes tetap aman.
- **Ada Masalah?**
  Silahkan Create an Issue.
