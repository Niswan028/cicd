@echo off
setlocal enabledelayedexpansion
title CaseLens - Offline Clean-Machine Installer
cd /d "%~dp0.."

if not exist "offline_bundle\requirements.lock.txt" (
  echo [ERROR] Missing offline_bundle\requirements.lock.txt
  exit /b 1
)

if not exist "offline_bundle\wheels" (
  echo [ERROR] offline_bundle\wheels directory is missing.
  echo Populate it on a connected build machine using:
  echo   python -m pip download --no-deps -r offline_bundle\requirements.lock.txt -d offline_bundle\wheels
  exit /b 1
)

dir /b "offline_bundle\wheels\*.whl" "offline_bundle\wheels\*.tar.gz" >nul 2>&1
if errorlevel 1 (
  echo [ERROR] No .whl or .tar.gz packages found in offline_bundle\wheels.
  exit /b 1
)

echo Checking Python...
python --version
if errorlevel 1 (
  echo [ERROR] Python not found on PATH.
  exit /b 1
)

echo Installing pinned CaseLens dependencies from local wheelhouse (NO internet)...
python -m pip install --no-index --find-links "offline_bundle\wheels" -r "offline_bundle\requirements.lock.txt"
if errorlevel 1 (
  echo [ERROR] Offline pip install failed with exit code !errorlevel!.
  exit /b !errorlevel!
)

if not exist "frontend\dist\index.html" (
  echo [ERROR] Prebuilt frontend\dist\index.html is missing.
  exit /b 1
)

echo [OK] Offline installation complete. Start CaseLens via desktop\Start_CaseLens.bat
exit /b 0