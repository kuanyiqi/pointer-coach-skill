@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "pointer_coach.py"
pause
