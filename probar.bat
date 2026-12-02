@echo off
cd /d "%~dp0"
echo Ejecutando las pruebas automaticas...
".venv\Scripts\python.exe" -m unittest discover -s tests -t .
pause
