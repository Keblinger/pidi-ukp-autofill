# Panduan Rilis & Automatic Update (`pidi-ukp-autofill`)

Aplikasi ini memakai **2-Tier Hybrid Automatic Update** dengan **auto-download diam-diam di latar belakang**:
- **Tier 1 (update harian, ~300 KB):** kode `app.py`, `core/`, `web/`, `prompts/`, `templates/`, `data/`. Diunduh diam-diam saat aplikasi terbuka, diverifikasi SHA-256 + Ed25519, lalu otomatis aktif saat user membuka aplikasi berikutnya (atau lewat tombol **Mulai Ulang Sekarang**).
- **Tier 2 (update besar/runtime):** hanya ketika `RUNTIME_ABI` di `runtime_config.py` dinaikkan (misalnya upgrade Python, Playwright/Chromium, atau tambah library pip/native). User mendapat notifikasi untuk mengunduh installer penuh.

---

## Bagian 1 — Setup 1 Kali Saja (Rilis Perdana `v1.1.0`)

1. **Hapus rilis lama `v1.0.0` di GitHub (jika ada):**
   Buka `https://github.com/Keblinger/pidi-ukp-autofill/releases` → buka `v1.0.0` → klik **Delete release** (dan hapus tag `v1.0.0` bila perlu). Installer lokal `1.0.0` di folder `dist/` sudah dihapus.
2. **Simpan Secret tanda tangan di GitHub:**
   - Buka repo di GitHub → **Settings → Secrets and variables → Actions → New repository secret**.
   - **Name:** `UPDATE_SIGNING_PRIVATE_KEY`
   - **Value:** isi 64 karakter hex dari file privat `.pidi-update-signing.key` (berada **di luar** folder repo Git: `/Users/zulfanrizky/Documents/Project UKP Borang/.pidi-update-signing.key`).
   - **Jangan pernah** mengunggah atau meng-commit file `.pidi-update-signing.key` ke Git! Simpan juga cadangannya di password manager.
3. **Commit, push `main`, dan buat tag `v1.1.0`:**
   ```bash
   cd "pidi-ukp-autofill"
   git add -A
   git commit -m "Add automatic update system and bump to v1.1.0"
   git push origin main
   git tag v1.1.0
   git push origin v1.1.0
   ```
   GitHub Actions otomatis membangun `pidi-app-1.1.0.zip`, 3 installer (`Windows-x64`, `macOS-arm64`, `macOS-x86_64`), menandatangani semuanya, membuat `update-manifest.json`, dan menerbitkan Release **`v1.1.0`**.
4. **Pengguna lama `v1.0.0`:**
   Karena `v1.0.0` belum memiliki updater, mereka cukup memasang **`v1.1.0` satu kali saja**. Mulai `v1.1.0` ke atas semua pembaruan berjalan otomatis.

---

## Bagian 2 — Alur Harian (`dev` → `main` Otomatis Rilis Update)

Struktur branch repository:
- **`dev`**: branch kerja harian & PR fitur/perbaikan (tidak merilis ke user).
- **`main`**: branch produksi. **Setiap merge dari `dev` → `main` otomatis merilis update baru ke user.**

### Cara Utama — Merge PR `dev` → `main` (Otomatis Penuh)
1. Kerjakan perubahan di branch `dev` (atau feature branch → PR ke `dev`).
2. Buat Pull Request dari **`dev` → `main`**. CI otomatis menjalankan unit test tanpa menerbitkan rilis.
3. Klik **Merge pull request** ke `main`. GitHub Actions otomatis:
   - Mendeteksi file yang berubah sejak tag rilis terakhir (`v*.*.*`).
   - **Auto-bump versi**: jika `APP_VERSION` di [`core/version.py`](../core/version.py) belum diubah manual, PATCH otomatis dinaikkan (mis. `1.1.0` → `1.1.1` → `1.1.2`). Jika sudah dinaikkan manual di `dev` (mis. `1.2.0` atau `2.0.0`), versi manual tersebut dipakai apa adanya.
   - **Auto-pilih Tier**:
     - Perubahan kode aplikasi (`app.py`, `core/`, `web/`, `prompts/`, `templates/`, `data/`, `LICENSE`) → **Tier 1** (`~250 KB`, selesai ~30 detik di `ubuntu-latest`), link installer sebelumnya otomatis dipertahankan & ditandatangani ulang untuk manifest versi baru.
     - Perubahan runtime (`runtime_config.py`, `launcher.py`, `_runtime_deps.py`, `packaging/requirements.txt`, `packaging/build.py`, `packaging/windows.iss`, `packaging/licenses/`) → **Tier 2** (rebuild installer Windows + macOS Intel + macOS Apple Silicon di `macos-26`).
     - Hanya perubahan docs/test/CI (`README.md`, `RELEASE_GUIDE.md`, `tests/`, `.github/`, dll.) atau ada marker `[skip ci]` / `[skip release]` di pesan commit → **skip rilis** (hanya menjalankan unit test).
   - Commit bump versi dengan pesan `chore(release): bump version to vX.Y.Z [skip ci]`, membuat tag `vX.Y.Z`, melakukan fast-forward sync ke branch `dev` (jika tidak ada commit baru yang mendahului di `dev`), dan menerbitkan GitHub Release `vX.Y.Z` sebagai **Latest**.

### Cara Alternatif — Jalankan Manual lewat GitHub Web (`workflow_dispatch`)
1. Buka tab **Actions** → pilih workflow **Build installers** → klik **Run workflow** di branch `main`.
2. Isi input:
   - `version`: biarkan `auto` (atau isi manual `MAJOR.MINOR.PATCH` yang cocok dengan `core/version.py`).
   - `platform`: `all`
   - `app_only`: default `true` untuk rilis kilat Tier 1; ubah ke `false` jika ingin rebuild `.dmg` & `.exe`.
   - `publish_release`: centang **`true`**.
   - `release_notes`: *(opsional)* tulis ringkasan perubahan (pisahkan dengan `;`).
3. Klik **Run workflow** dan tunggu selesai.

### Cara Alternatif — Lewat Terminal (Rilis Tag Penuh Tier 2)
```bash
cd "pidi-ukp-autofill"
git checkout main
git pull origin main
# Naikkan APP_VERSION di core/version.py, misalnya "1.1.0" -> "1.2.0"
git add core/version.py
git commit -m "Bump version to 1.2.0"
git push origin main
git tag v1.2.0
git push origin v1.2.0
```

### Apa yang Terjadi di Komputer User?
- Saat user membuka aplikasi, aplikasi otomatis diam-diam memeriksa `releases/latest/download/update-manifest.json` setiap kali aplikasi dibuka (tanpa jeda tunggu beberapa jam dan tanpa memicu batas rate limit GitHub API).
- Paket `pidi-app-1.1.X.zip` (~300 KB) diunduh diam-diam di background, dicek SHA-256, tanda tangan Ed25519, zip-slip, dan `py_compile`.
- Saat user **membuka aplikasi berikutnya** (atau klik **Mulai Ulang Sekarang** di banner hijau), versi baru langsung aktif tanpa kehilangan sesi login Kemenkes maupun rekap Excel.
- Jika versi baru gagal start, `launcher.py` otomatis **rollback** ke versi sebelumnya dan menandai versi rusak agar tidak crash-loop.

---

## Bagian 3 — Update Besar / Dependency Native (Tier 2)

Lakukan ini **hanya jika** Anda mengubah:
- `packaging/requirements.txt` (mis. upgrade Playwright/Chromium, openpyxl, filelock, PyInstaller, certifi)
- Versi Python di CI
- Modul native baru di `_runtime_deps.py` atau perubahan pada `launcher.py` / `runtime_config.py`

Langkah:
1. Naikkan `RUNTIME_ABI` di [`runtime_config.py`](../runtime_config.py) (mis. `1` → `2`).
2. Naikkan `APP_VERSION` di [`core/version.py`](../core/version.py) (mis. `"1.2.0"`).
3. Push ke `main` lalu push tag `v1.2.0` (atau `workflow_dispatch` dengan `app_only=false` dan `publish_release=true`).
4. Aplikasi user lama akan menampilkan banner installer baru dengan tombol **Unduh & Pasang** (tidak mengunduh 370 MB diam-diam tanpa izin).

---

## Troubleshooting & Rollback Darurat

- **Salah rilis versi yang bermasalah:**
  1. Naikkan `APP_VERSION` ke patch berikutnya (mis. `1.1.2`) berisi perbaikan, lalu rilis lewat Cara A (`app_only=true`) atau Cara B.
  2. Jika perlu segera menarik rilis rusak, hapus rilis tersebut di GitHub Releases agar `releases/latest` kembali menunjuk ke rilis sehat sebelumnya.
- **Error `UPDATE_SIGNING_PRIVATE_KEY` tidak cocok:**
  Pastikan isi secret GitHub berasal dari file `.pidi-update-signing.key` yang pasangan public key-nya tertulis di `runtime_config.py`.
- **Log rollback di komputer user:**
  - macOS: `~/Library/Application Support/PIDI UKP Autofill/logs/updater_rollback.log`
  - Windows: `%LOCALAPPDATA%\PIDI UKP Autofill\logs\updater_rollback.log`
