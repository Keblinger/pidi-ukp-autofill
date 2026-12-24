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

1. **Rapikan data rekap pakai AI**
   Hapus kolom **Nama Pasien** demi privasi. Salin teks panduan di Langkah 1 aplikasi, lalu kirim bersama file rekap Anda ke **ChatGPT / Gemini / Claude** untuk dibuatkan file Excel yang rapi.
2. **Masukkan file Excel**
   Unggah file Excel hasil tadi di Langkah 2. Aplikasi otomatis mengecek kelengkapan data dan diagnosis ICD-10.
3. **Login Kemenkes**
   Di Langkah 3, klik tombol login lalu masuk ke akun Kemenkes Anda seperti biasa.
4. **Mulai isi otomatis**
   Pilih **Uji Coba** dulu untuk melihat hasilnya, lalu pilih **Simpan Sebagai Draf** (disarankan) agar bisa dicek ulang di website Kemenkes, atau langsung **Kirim Data Final**.

---

## FAQ

- **Apakah data pasien aman?**
  Ya, aplikasi hanya berjalan di laptop Anda. Cukup pastikan nama pasien sudah dihapus sebelum rekap dikirim ke ChatGPT/Gemini/Claude.
- **Bagaimana jika internet putus di tengah jalan?**
  Jalankan ulang saja. Data yang sudah masuk otomatis dilewati agar tidak dobel.
- **Mau ganti akun dokter lain?**
  Klik **Logout / Ganti Akun** di Langkah 3.
- **Bagaimana cara update aplikasi ke versi terbaru?**
  Mulai versi **1.1.0**, aplikasi otomatis memeriksa dan mengunduh pembaruan kecil (~300 KB) di latar belakang lalu mengaktifkannya saat Anda membuka aplikasi berikutnya (atau lewat tombol **Mulai Ulang Sekarang**). Data kerja dan sesi login Kemenkes tetap aman.
- **Ada Masalah?**
  Silahkan Create an Issue.
