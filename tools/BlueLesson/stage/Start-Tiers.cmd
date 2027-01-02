@echo off
setlocal
cd /d "%~dp0"
set "TIER=tier_screen.py"
if not exist "%TIER%" set "TIER=renderer\stage\tier_screen.py"
if not exist "%TIER%" (
    echo Cannot find tier_screen.py. Extract the entire ZIP first.
    pause
    exit /b 1
)
set "PYTHONUTF8=1"
python -c "import sys;sys.exit(sys.version_info[:2] < (3,10))" >nul 2>&1
if errorlevel 1 (
    py -3 -u "%TIER%" --open
) else (
    python -u "%TIER%" --open
)
if errorlevel 1 (
    echo Check Python 3.10+, Pillow and port 17653. See TIERS.md.
    pause
    exit /b 1
)
