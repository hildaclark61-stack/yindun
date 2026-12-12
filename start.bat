@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\隐盾.exe" (
  start "" "dist\隐盾.exe"
  exit /b 0
)
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing. See README.txt.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
