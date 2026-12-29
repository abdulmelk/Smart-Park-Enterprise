@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo ===== SmartPark Enterprise =====

REM Use the Python Launcher because "python" may point to the Microsoft Store alias.
py -3.12 --version >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python 3.12 was not found through the Windows Python Launcher.
  echo Install Python 3.12 and make sure the "py" launcher is available.
  pause
  exit /b 1
)

if not exist "venv\Scripts\python.exe" (
  echo [1/4] Creating Python 3.12 environment...
  py -3.12 -m venv venv
  if errorlevel 1 goto :fail
)

echo [2/4] Installing requirements...
"venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :fail
"venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo [3/4] Preparing database...
"venv\Scripts\python.exe" manage.py migrate
if errorlevel 1 goto :fail
"venv\Scripts\python.exe" manage.py seed_demo
if errorlevel 1 goto :fail
"venv\Scripts\python.exe" manage.py check
if errorlevel 1 goto :fail

echo [4/4] Starting SmartPark at http://127.0.0.1:8000
echo Demo login: admin / Demo@12345
echo Starting the Django server in a separate window...
start "SmartPark Server" /min "%CD%\venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8000

echo Waiting for the server to become ready...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$deadline=(Get-Date).AddSeconds(60); do { try { $response=Invoke-WebRequest -Uri 'http://127.0.0.1:8000/' -UseBasicParsing -TimeoutSec 2 -MaximumRedirection 5; if ($response.StatusCode -ge 200) { exit 0 } } catch {}; Start-Sleep -Seconds 1 } while ((Get-Date) -lt $deadline); exit 1"
if errorlevel 1 goto :server_timeout

echo Server is ready. Opening the staff dashboard and customer portal...
start "" "http://127.0.0.1:8000/"
start "" "http://127.0.0.1:8000/portal/"
exit /b 0

:server_timeout
echo.
echo ERROR: SmartPark did not respond within 60 seconds.
echo Check the SmartPark Server window for startup errors.
pause
exit /b 1

:fail
echo.
echo ERROR: A previous step failed. SmartPark was NOT started.
echo Read the error shown above and send it for diagnosis.
pause
exit /b 1
