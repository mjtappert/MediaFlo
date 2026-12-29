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
echo Python 3.10 or later was not found. Installing Python 3.15 for your user...
call :install_python
if errorlevel 1 goto failure
if defined UV_EXE goto create_with_uv
goto create_with_py

:create_with_py
py -3 -m venv "%~dp0.venv-windows"
goto check_venv

:create_with_uv
"%UV_EXE%" venv --seed --python 3.15 "%~dp0.venv-windows"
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
rem On Python 3.15, packages built for a free-threaded Python too are swapped for ones that work everywhere.
"%PYTHON%" "%~dp0packaging\windows\fix_abi3t_wheels.py"
copy /y "requirements.txt" ".venv-windows\mediaflo-requirements.txt" >nul
if errorlevel 1 goto setup_error

:launch
if not exist "%PYTHONW%" goto setup_error
start "" /d "%~dp0" "%PYTHONW%" -m mediaflo
if errorlevel 1 goto setup_error
exit /b 0

:install_python
rem Installs Python 3.15 for the current user only. Uses winget when available; otherwise uv.
set "UV_EXE="
where winget >nul 2>&1
if errorlevel 1 goto install_python_uv
winget install --id Python.Python.3.15 --scope user --silent --accept-package-agreements --accept-source-agreements
py -3 -c "import sys; sys.exit(not sys.version_info[:2] >= (3, 10))" >nul 2>&1
if not errorlevel 1 exit /b 0

:install_python_uv
powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:UV_NO_MODIFY_PATH='1'; irm https://astral.sh/uv/install.ps1 | iex"
if errorlevel 1 exit /b 1
set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
if not exist "%UV_EXE%" exit /b 1
"%UV_EXE%" python install 3.15
if errorlevel 1 exit /b 1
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
