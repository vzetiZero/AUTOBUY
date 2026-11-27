@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

REM ============================================================
REM   AUTO BUY - Day moi thay doi len GitHub
REM   Repo: https://github.com/vzetiZero/AUTOBUY.git
REM ============================================================

echo ============================================================
echo   AUTO BUY - Push len GitHub
echo ============================================================
echo.

git rev-parse --is-inside-work-tree >nul 2>nul
if errorlevel 1 (
    echo [LOI] Thu muc nay chua phai git repo.
    pause
    exit /b 1
)

REM ---------- Xem thay doi ----------
echo Cac file thay doi:
git status --short
echo.

set "MSG=%~1"
if "%MSG%"=="" (
    set /p "MSG=Mo ta thay doi (Enter = cap nhat tu dong): "
)
if "%MSG%"=="" set "MSG=cap nhat"

REM ---------- Commit + push ----------
git add -A
git diff --cached --quiet
if not errorlevel 1 (
    echo Khong co thay doi nao de commit.
    goto :push_only
)

git commit -m "%MSG%"
if errorlevel 1 (
    echo [LOI] commit that bai.
    pause
    exit /b 1
)

:push_only
echo.
echo [push] Dang day len origin main...
set "GIT_TERMINAL_PROMPT=1"
git push origin main
if errorlevel 1 (
    echo.
    echo [LOI] push that bai. Kiem tra quyen truy cap repo hoac dang nhap GitHub.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo   DA PUSH THANH CONG
echo   https://github.com/vzetiZero/AUTOBUY
echo ============================================================
exit /b 0
