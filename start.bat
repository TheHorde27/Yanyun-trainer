@echo off
setlocal
cd /d "%~dp0"

set "YANYUN_HOST=127.0.0.1"
if not defined YANYUN_PORT set "YANYUN_PORT=8765"
if not defined YANYUN_DB_PATH set "YANYUN_DB_PATH=%LOCALAPPDATA%\YanyunOptimizer\yanyun.db"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Local virtualenv .venv\Scripts\python.exe not found.
    echo Run the following commands in the repository root first:
    echo   python -m venv .venv
    echo   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
    pause
    exit /b 1
)

if not exist "frontend\dist\index.html" (
    echo [INFO] frontend\dist\index.html not found. Building frontend locally...
    where npm.cmd >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] npm.cmd not found. Install Node.js 20+ and run:
        echo   npm.cmd --prefix frontend install
        echo   npm.cmd --prefix frontend run build
        pause
        exit /b 1
    )
    call npm.cmd --prefix frontend run build
    if errorlevel 1 (
        echo [ERROR] Frontend build failed.
        pause
        exit /b 1
    )
)

echo ========================================================================
echo   Yanyun Optimizer (Local-first / Offline / 127.0.0.1 Only)
echo   URL : http://%YANYUN_HOST%:%YANYUN_PORT%
echo   DB  : %YANYUN_DB_PATH%
echo   Mode: Zero telemetry / Zero game automation / Local SQLite
echo ========================================================================
echo.

set "BROWSER_FLAG=--open-browser"
if defined YANYUN_NO_BROWSER set "BROWSER_FLAG="

".venv\Scripts\python.exe" -m yanyun_optimizer.web --host "%YANYUN_HOST%" --port "%YANYUN_PORT%" --db "%YANYUN_DB_PATH%" %BROWSER_FLAG% %*
endlocal
