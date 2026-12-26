@echo off
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
cd /d "%ROOT%"

echo Building TaskbarHero_AFK_Optimizer.exe into build\ ...
python -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --uac-admin ^
    --icon "%ROOT%\src\afk_optimizer\assets\app_icon.ico" ^
    --add-data "%ROOT%\src\afk_optimizer\assets\app_icon.ico;afk_optimizer\assets" ^
    --name TaskbarHero_AFK_Optimizer ^
    --paths "%ROOT%\src" ^
    --distpath "%ROOT%\build" ^
    --workpath "%ROOT%\build\_pyinstaller" ^
    --specpath "%ROOT%\build\_pyinstaller" ^
    "%ROOT%\src\afk_optimizer\entry.py"

if %errorlevel% neq 0 (
    echo Build failed! Make sure PyInstaller is installed: pip install pyinstaller
    exit /b %errorlevel%
)

echo.
echo Build succeeded: %ROOT%\build\TaskbarHero_AFK_Optimizer.exe
