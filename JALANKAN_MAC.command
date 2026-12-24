#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

echo "============================================================"
echo "  PIDI UKP AUTOFILL v1.1 (Logbook Rumah Sakit Kemenkes)"
echo "============================================================"
echo ""

PY_CMD=""
for cand in python3.12 python3.11 python3.13 python3.10 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    PY_CMD="$cand"
    break
  fi
done

if [ -z "$PY_CMD" ]; then
  echo "[ERROR] Python 3 belum terpasang di Mac ini."
  echo ""
  echo "Silakan pasang Python 3.10 - 3.13 dari:"
  echo "  https://www.python.org/downloads/macos/"
  echo "Setelah selesai install, klik-ganda file ini lagi."
  echo ""
  read -r -p "Tekan ENTER untuk menutup..."
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/3] Menyiapkan lingkungan aplikasi pertama kali ($PY_CMD)..."
  "$PY_CMD" -m venv .venv
  echo "[2/3] Menginstall library yang dibutuhkan (Playwright & OpenPyXL)..."
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
  echo "[3/3] Mengunduh browser otomatis Chromium (cukup sekali, mohon tunggu)..."
  .venv/bin/python -m playwright install chromium
  echo ""
  echo "[OK] Persiapan pertama kali selesai!"
  echo ""
fi

echo "Membuka Web UI Lokal di browser Anda..."
echo "(Jangan tutup jendela Terminal ini selama aplikasi sedang dipakai.)"
echo ""
.venv/bin/python app.py
