@echo off
cd /d "%~dp0"
set "PYW=C:\Users\91874\AppData\Local\Programs\Python\Python311\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"
if "%~1"=="" (
    start "" "%PYW%" "%~dp0main.py"
) else (
    start "" "%PYW%" "%~dp0main.py" "%~1"
)
