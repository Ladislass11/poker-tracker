@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem версия-exe не требует Python: если рядом есть PokerTracker.exe, запускаем его
if exist PokerTracker.exe (set RUN=PokerTracker.exe) else (set RUN=python poker_tracker.py)
echo Через 5 секунд будет снимок экрана. Переключитесь на игру со столом!
timeout /t 5 >nul
%RUN% --check
if exist check.png (start "" check.png) else (echo Снимок не получился - смотрите сообщение выше.)
pause
