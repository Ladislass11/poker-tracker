@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist PokerTracker.exe (
  echo Это версия без Python: ставить ничего не нужно. Запустите 2_check.bat
  pause
  exit /b
)
echo Устанавливаю библиотеки...
python -m pip install -r requirements.txt
echo.
echo Готово. Теперь запустите 2_check.bat
pause
