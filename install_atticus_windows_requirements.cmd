@echo off
setlocal EnableExtensions EnableDelayedExpansion

REM ATTICUS Windows dependency installer (no venv)
REM Usage:
REM   install_atticus_windows_requirements.cmd
REM   install_atticus_windows_requirements.cmd --dev
REM
REM Installs into the current interpreter's user site-packages by default.
REM Intended to be placed in the ATTICUS project root next to pyproject.toml.

set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%" >nul 2>&1
if errorlevel 1 (
    echo ERROR: Could not enter script directory.
    pause
    exit /b 1
)

set "PY_CMD="
set "MODE=runtime"
if /I "%~1"=="--dev" set "MODE=dev"

where py >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)

if not defined PY_CMD (
    echo ERROR: Python was not found in PATH.
    echo Install Python 3.11+ and ensure either "py" or "python" is available.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo =========================================
echo ATTICUS Windows Requirements Installer
echo Mode: %MODE%
echo Project root: %CD%
echo Interpreter: %PY_CMD%
echo =========================================
echo.

if not exist "pyproject.toml" (
    echo ERROR: pyproject.toml was not found in:
    echo   %CD%
    echo Put this script in the ATTICUS project root.
    popd >nul 2>&1
    pause
    exit /b 1
)

REM Verify Python version >= 3.11
%PY_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
    echo ERROR: ATTICUS requires Python 3.11 or newer.
    %PY_CMD% --version
    popd >nul 2>&1
    pause
    exit /b 1
)

REM Ensure pip exists
%PY_CMD% -m pip --version >nul 2>&1
if errorlevel 1 (
    echo [0/6] Bootstrapping pip with ensurepip...
    %PY_CMD% -m ensurepip --upgrade
    if errorlevel 1 (
        echo ERROR: Could not bootstrap pip.
        popd >nul 2>&1
        pause
        exit /b 1
    )
)

echo [1/6] Upgrading packaging tools...
%PY_CMD% -m pip install --user --upgrade pip setuptools wheel
if errorlevel 1 (
    echo ERROR: Failed to upgrade pip/setuptools/wheel.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo.
echo [2/6] Installing ATTICUS package and runtime dependencies...
if /I "%MODE%"=="dev" (
    %PY_CMD% -m pip install --user -e ".[secure,dev]"
) else (
    %PY_CMD% -m pip install --user -e ".[secure]"
)
if errorlevel 1 (
    echo ERROR: ATTICUS installation failed.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo.
echo [3/6] Verifying dependency consistency...
%PY_CMD% -m pip check
if errorlevel 1 (
    echo ERROR: pip check reported dependency conflicts.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo.
echo [4/6] Running import smoke test for ATTICUS runtime...
%PY_CMD% -c "import importlib.util, sys; mods=['tkinter','openai','anthropic','google.genai','keyring']; missing=[m for m in mods if importlib.util.find_spec(m) is None]; print('Missing modules:', ', '.join(missing) if missing else 'none'); raise SystemExit(1 if missing else 0)"
if errorlevel 1 (
    echo ERROR: One or more ATTICUS runtime modules are still missing.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo.
echo [5/6] Checking that ATTICUS entry points resolve...
%PY_CMD% -c "import importlib.util, sys; required=['main','ui.app','providers.openai_provider','providers.anthropic_provider','providers.gemini_provider']; missing=[m for m in required if importlib.util.find_spec(m) is None]; print('Missing ATTICUS modules:', ', '.join(missing) if missing else 'none'); raise SystemExit(1 if missing else 0)"
if errorlevel 1 (
    echo ERROR: ATTICUS package import resolution failed.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo.
echo [6/6] Final interpreter details...
%PY_CMD% --version
%PY_CMD% -m pip show atticus 2>nul

echo.
echo =========================================
echo SUCCESS: ATTICUS requirements are installed.
echo.
echo Notes:
echo - This script installs into the CURRENT interpreter without a virtual environment.
echo - The secure install path includes keyring support.
echo - If you used --user, Windows may place console entry points under:
echo   %%APPDATA%%\Python\Python311\Scripts  (or your active version)
echo - You can launch ATTICUS with: %PY_CMD% main.py
if /I "%MODE%"=="dev" echo - Dev tooling was also installed: pytest, mypy, ruff, pyright.
echo =========================================

popd >nul 2>&1
pause
exit /b 0
