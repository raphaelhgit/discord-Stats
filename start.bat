@echo off
cd /d "%~dp0"
echo Recherche de package.zip dans ce dossier...
python tools\build_dashboard.py
if errorlevel 1 pause & exit /b 1
start "" "dashboard\index.html"
pause
