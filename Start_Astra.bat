@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYQTGRAPH_QT_LIB=PySide6"
set "VENV_PY=.astra-env\Scripts\python.exe"
set "CHECK=from PySide6 import QtSvg, QtWidgets; import obd, pyqtgraph, serial, numpy"

if exist "%VENV_PY%" goto local_env
rem Prefer supported 64-bit versions with widely available binary packages.
for %%V in (3.12 3.11 3.13 3.10 3) do (
    py -%%V -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "ASTRA_PY=py -%%V"
        goto selected
    )
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)" >nul 2>&1
if errorlevel 1 goto missing
set "ASTRA_PY=python"

:selected
rem Use a working installation without changing any of its packages.
%ASTRA_PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto run
echo Preparing a private Python environment in this folder...
%ASTRA_PY% -m venv ".astra-env"
if errorlevel 1 goto failed

:local_env
set "ASTRA_PY=%VENV_PY%"
%ASTRA_PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto run
echo Downloading required packages for first use. Internet access is needed.
%ASTRA_PY% -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed

:run
%ASTRA_PY% main.py %*
if errorlevel 1 goto failed
popd
exit /b 0

:missing
echo Python was not found. Install 64-bit Python 3.12 with the Windows launcher.
echo Then open this file again.
goto report

:failed
echo Astra could not finish setup or start. Read the message above.
echo Extract the entire ZIP to a writable folder before running it.
echo For help, open README.md in this folder.

:report
pause
popd
exit /b 1
