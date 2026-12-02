@echo off
cd /d "%~dp0"
git pull --ff-only
echo.
echo Si el Modelfile ha cambiado, ejecuta: ollama create capri -f Modelfile
pause
