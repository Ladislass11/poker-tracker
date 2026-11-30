@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem версия-exe не требует Python: если рядом есть PokerTracker.exe, запускаем его
if exist PokerTracker.exe (set RUN=PokerTracker.exe) else (set RUN=python poker_tracker.py)
set BB=
set /p BB="Большой блайнд стола (например 500 или 1000, Enter - определить самой): "
if "%BB%"=="" (%RUN% --hints) else (%RUN% --hints --bb %BB%)
pause
