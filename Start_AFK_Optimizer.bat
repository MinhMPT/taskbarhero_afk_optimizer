@echo off
cd /d "%~dp0"
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
where pythonw >nul 2>&1
if %errorlevel% equ 0 (
    start "" pythonw -m afk_optimizer
) else (
    start "" python -m afk_optimizer
)
