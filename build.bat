@echo off
chcp 65001 >nul
cd /d "%~dp0"
title PyMC Launcher - сборка EXE

python -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo Установка PyInstaller...
    python -m pip install pyinstaller
    if errorlevel 1 goto :error
)

echo Сборка EXE...
pyinstaller --clean --noconfirm "PyInstaller.spec"
if errorlevel 1 goto :error

echo.
echo Готово: "%~dp0dist\PyMC Launcher.exe"
echo.
pause
exit /b 0

:error
echo.
echo Ошибка сборки. Проверьте вывод выше.
pause
exit /b 1
