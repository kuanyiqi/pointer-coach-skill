@echo off
chcp 65001 >nul
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "pointer_coach.py"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo 没有找到 Python，请先安装 Python 3.10 或更新版本。
        pause
        exit /b
    )
    start "" python "pointer_coach.py"
)
