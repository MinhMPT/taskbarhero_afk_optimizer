@echo off
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
cd /d "%ROOT%"
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
set "PYTHONPATH=%ROOT%\src;%PYTHONPATH%"
python -m afk_optimizer.cli off --no-elevate %*
echo.
pause
