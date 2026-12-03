@echo off
setlocal EnableExtensions DisableDelayedExpansion
where py.exe >nul 2>&1
if errorlevel 1 goto fallback
py.exe -3.15 -I -c "import sys; sys.exit(sys.version_info[:3] != (3, 15, 2))" >nul 2>&1
if errorlevel 1 goto fallback
py.exe -3.15 -I "%~dp0scripts\setup_windows.py" %*
exit /b %errorlevel%

:fallback
where python.exe >nul 2>&1
if errorlevel 1 (
    echo ERROR: Install standard 64-bit CPython 3.15.2 with Tcl/Tk and the Python launcher. 1>&2
    exit /b 1
)
python.exe -I -c "import sys; sys.exit(sys.version_info[:3] != (3, 15, 2))"
if errorlevel 1 (
    echo ERROR: The python.exe on PATH must be CPython 3.15.2. Install it or use the Python launcher. 1>&2
    exit /b 1
)
python.exe -I "%~dp0scripts\setup_windows.py" %*
exit /b %errorlevel%
