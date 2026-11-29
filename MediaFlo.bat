@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if errorlevel 1 goto folder_error

set "PYTHON=%~dp0.venv-windows\Scripts\python.exe"
set "PYTHONW=%~dp0.venv-windows\Scripts\pythonw.exe"
if exist "%PYTHON%" goto check_dependencies

echo Setting up MediaFlo for Windows...
py -3 -c "import sys; sys.exit(not sys.version_info[:2] >= (3, 10))" >nul 2>&1
if not errorlevel 1 goto create_with_py
python -c "import sys; sys.exit(not sys.version_info[:2] >= (3, 10))" >nul 2>&1
if not errorlevel 1 goto create_with_python
echo Python 3.10 or later was not found. Install Python from python.org,
echo enable the Python launcher or add Python to PATH, then try again.
goto failure

:create_with_py
py -3 -m venv "%~dp0.venv-windows"
goto check_venv

:create_with_python
python -m venv "%~dp0.venv-windows"

:check_venv
if errorlevel 1 goto setup_error
if not exist "%PYTHON%" goto setup_error

:check_dependencies
if not exist ".venv-windows\mediaflo-requirements.txt" goto install_dependencies
fc /b "requirements.txt" ".venv-windows\mediaflo-requirements.txt" >nul 2>&1
if errorlevel 1 goto install_dependencies
"%PYTHON%" -c "import mediaflo.ui" >nul 2>&1
if errorlevel 1 goto install_dependencies
goto launch

:install_dependencies
echo Installing MediaFlo dependencies. This may take a few minutes...
"%PYTHON%" -m pip install --disable-pip-version-check -r "%~dp0requirements.txt"
if errorlevel 1 goto setup_error
"%PYTHON%" -c "import mediaflo.ui"
if errorlevel 1 goto setup_error
copy /y "requirements.txt" ".venv-windows\mediaflo-requirements.txt" >nul
if errorlevel 1 goto setup_error

:launch
if not exist "%PYTHONW%" goto setup_error
start "" /d "%~dp0" "%PYTHONW%" -m mediaflo
if errorlevel 1 goto setup_error
exit /b 0

:folder_error
echo Could not open the MediaFlo folder.
goto failure

:setup_error
echo MediaFlo could not be set up or started. Check the messages above.
echo Make sure this folder is writable and internet access is available for setup.

:failure
echo.
pause
exit /b 1
