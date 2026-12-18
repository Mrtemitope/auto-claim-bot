@echo off
title ATMS MTPE Operator
cd /d "%~dp0"
echo Starting ATMS MTPE Operator...
python -m bot.main
echo Bot stopped.
pause
