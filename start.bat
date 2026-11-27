@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title AUTO BUY

REM UTF-8 de log tieng Viet khong loi
chcp 65001 >nul 2>nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

REM ============================================================
REM   AUTO BUY - Chay ung dung
REM   Lan dau chua cai dat: chay install.bat truoc.
REM ============================================================

REM ---------- Kiem tra moi truong ----------
if not exist ".venv\Scripts\python.exe" (
    echo [LOI] Chua cai dat. Hay chay install.bat truoc.
    echo.
    choice /c YN /m "Chay install.bat ngay bay gio"
    if !ERRORLEVEL!==1 (
        call install.bat
        if errorlevel 1 exit /b 1
    ) else (
        exit /b 1
    )
)
if not exist "node_modules\electron\dist\electron.exe" (
    echo [LOI] Thieu Electron. Hay chay install.bat truoc.
    pause
    exit /b 1
)

set "VPY=.venv\Scripts\python.exe"

REM ---------- Cong API ----------
if not defined AB_API_PORT set "AB_API_PORT=8790"

REM ---------- Giai phong cong neu ban ----------
echo [start] Kiem tra cong %AB_API_PORT%...
"%VPY%" tools\free_port.py %AB_API_PORT%

REM ---------- Bat backend Python ----------
echo [start] Bat backend API...
start "AUTOBUY-backend" /min "%VPY%" "server.py" --port %AB_API_PORT% --no-kill-port

REM ---------- Cho API san sang ----------
echo [start] Cho API san sang...
"%VPY%" tools\wait_api.py %AB_API_PORT% 45
if errorlevel 1 echo       [CANH BAO] API chua phan hoi — van mo giao dien.

REM ---------- Mo giao dien Electron ----------
echo [start] Mo giao dien...
call npx electron .
set "CODE=%ERRORLEVEL%"

REM ---------- Don dep ----------
echo.
echo [stop] Dang dung backend...
"%VPY%" tools\free_port.py %AB_API_PORT% >nul 2>nul

if not "%CODE%"=="0" (
    echo.
    echo [LOI] Ung dung thoat voi ma %CODE%.
    echo       Xem log: data\logs\backend.log
    pause
)
exit /b %CODE%
