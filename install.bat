@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

chcp 65001 >nul 2>nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

echo ============================================================
echo   AUTO BUY - Cai dat
echo   (ban ca nhan: khong license, khong xac minh)
echo ============================================================
echo.

REM ============================================================
REM  1. Kiem tra Python
REM ============================================================
echo [1/6] Kiem tra Python...
set "PY_CMD="

py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [LOI] Khong tim thay Python 3.10+
    echo       Tai tai: https://www.python.org/downloads/windows/
    echo       Khi cai nho tick "Add python.exe to PATH".
    goto :fail
)

REM Kiem tra phien ban (do bang file phu, tranh dau ngoac trong batch)
%PY_CMD% -c "import sys; open('_pyver.tmp','w').write(sys.version.split()[0]); sys.exit(0 if sys.version_info >= (3,10) else 7)" >nul 2>nul
if errorlevel 7 (
    echo [LOI] Python qua cu — can 3.10 tro len.
    del /q _pyver.tmp >nul 2>nul
    goto :fail
)
set "PYVER=unknown"
if exist "_pyver.tmp" (
    set /p PYVER=<_pyver.tmp
    del /q _pyver.tmp >nul 2>nul
)
echo       OK: Python %PYVER%

REM ============================================================
REM  2. Kiem tra Node.js
REM ============================================================
echo [2/6] Kiem tra Node.js...
node --version >nul 2>nul
if errorlevel 1 (
    echo [LOI] Khong tim thay Node.js
    echo       Tai tai: https://nodejs.org/  — chon ban LTS 18 tro len
    goto :fail
)
set "NODEVER=unknown"
for /f "delims=" %%v in ('node --version') do set "NODEVER=%%v"
echo       OK: Node %NODEVER%

REM ============================================================
REM  3. Tao moi truong ao Python
REM ============================================================
echo [3/6] Tao moi truong ao Python...
if exist ".venv\Scripts\python.exe" (
    echo       Da co .venv, bo qua.
) else (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [LOI] Khong tao duoc .venv
        goto :fail
    )
    echo       Da tao .venv
)
set "VPY=.venv\Scripts\python.exe"
if not exist "%VPY%" (
    echo [LOI] Khong thay %VPY%
    goto :fail
)

REM ============================================================
REM  4. Cai thu vien Python
REM ============================================================
echo [4/6] Cai thu vien Python...
"%VPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
"%VPY%" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
    echo [LOI] Cai thu vien Python that bai.
    echo       Thu chay: .venv\Scripts\python.exe -m pip install -r requirements.txt
    goto :fail
)
"%VPY%" -m pip check >nul 2>nul
echo       OK: da cai thu vien Python.

REM ============================================================
REM  5. Cai thu vien Node (Electron)
REM ============================================================
echo [5/6] Cai thu vien Node (Electron)...
call npm install --no-audit --no-fund --foreground-scripts
if errorlevel 1 (
    echo [LOI] npm install that bai.
    echo       Thu chay: npm install
    goto :fail
)
echo       OK: da cai Electron.

REM ============================================================
REM  6. Kiem tra binary Electron
REM ============================================================
echo [6/6] Kiem tra binary Electron...
if exist "node_modules\electron\dist\electron.exe" goto :electron_ok

echo       Chua co electron.exe — thu tai/giai nen lai...
if not exist "node_modules\electron\install.js" goto :electron_cache
pushd "node_modules\electron"
node install.js
popd
if exist "node_modules\electron\dist\electron.exe" goto :electron_ok

:electron_cache
set "ECACHE=%LOCALAPPDATA%\electron\Cache"
if not exist "%ECACHE%" goto :electron_missing
for /r "%ECACHE%" %%z in (electron-v*-win32-x64.zip) do (
    if not exist "node_modules\electron\dist\electron.exe" (
        echo       Giai nen %%~nxz ...
        powershell -NoProfile -Command "Expand-Archive -LiteralPath '%%z' -DestinationPath 'node_modules\electron\dist' -Force" >nul 2>nul
    )
)
if not exist "node_modules\electron\dist\electron.exe" goto :electron_missing

:electron_ok
powershell -NoProfile -Command "Set-Content -LiteralPath 'node_modules\electron\path.txt' -Value 'electron.exe' -NoNewline -Encoding ascii" >nul 2>nul
if not exist "node_modules\electron\path.txt" echo electron.exe>"node_modules\electron\path.txt"
echo       OK: electron.exe san sang.
goto :post_install

:electron_missing
echo       [CANH BAO] Chua co electron.exe.
echo       Thu lai: npm install --foreground-scripts

REM ============================================================
REM  Hoan tat
REM ============================================================
:post_install
if not exist "data"         mkdir "data"
if not exist "data\logs"    mkdir "data\logs"
if not exist "data\shots"   mkdir "data\shots"
if not exist "data\backups" mkdir "data\backups"

echo.
echo ============================================================
echo   CAI DAT HOAN TAT
echo ============================================================
echo   Chay ung dung:  start.bat
echo   Backend rieng:  .venv\Scripts\python.exe start.py --web
echo   API docs:       http://127.0.0.1:8790/docs
echo.
echo   Du lieu: data\yodobashi.db  (SQLite)
echo   Mat khau / the / token duoc ma hoa DPAPI tren may nay.
echo ============================================================
echo.
pause
exit /b 0

:fail
echo.
echo ============================================================
echo   CAI DAT THAT BAI — xem loi ben tren
echo ============================================================
echo.
pause
exit /b 1
