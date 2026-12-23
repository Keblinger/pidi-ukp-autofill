@echo off
chcp 65001 >nul
cd /d "%~dp0"
title PIDI UKP Autofill - Logbook Kemenkes (RS)

echo ============================================================
echo   PIDI UKP AUTOFILL v1.0 (Logbook Rumah Sakit Kemenkes)
echo ============================================================
echo.

set "PY_CMD="
where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 --version >nul 2>nul
    if %ERRORLEVEL%==0 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>nul
    if %ERRORLEVEL%==0 set "PY_CMD=python"
)

if not defined PY_CMD (
    echo [ERROR] Python 3 belum terpasang di komputer ini.
    echo.
    echo Silakan pasang Python 3.10 - 3.13 dari:
    echo   https://www.python.org/downloads/
    echo.
    echo PENTING: Saat menginstall, CENTANG kotak "Add python.exe to PATH".
    echo Setelah selesai install, klik-ganda file ini lagi.
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Menyiapkan lingkungan aplikasi pertama kali...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Gagal membuat virtual environment.
        pause
        exit /b 1
    )
    echo [2/3] Menginstall library yang dibutuhkan (Playwright ^& OpenPyXL)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Gagal menginstall library. Pastikan koneksi internet aktif.
        pause
        exit /b 1
    )
    echo [3/3] Mengunduh browser otomatis Chromium (cukup sekali, mohon tunggu)...
    ".venv\Scripts\python.exe" -m playwright install chromium
    if errorlevel 1 (
        echo [ERROR] Gagal mengunduh Chromium. Pastikan koneksi internet aktif.
        pause
        exit /b 1
    )
    echo.
    echo [OK] Persiapan pertama kali selesai!
    echo.
)

echo Membuka Web UI Lokal di browser Anda...
echo (Jangan tutup jendela hitam ini selama aplikasi sedang dipakai.)
echo.
".venv\Scripts\python.exe" app.py
if errorlevel 1 (
    echo.
    echo [ERROR] Aplikasi berhenti dengan error. Silakan baca pesan di atas.
    pause
)
