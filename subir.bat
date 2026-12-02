@echo off
cd /d "%~dp0"
set /p MSG=Mensaje del cambio: 
if "%MSG%"=="" set MSG=cambios
git add -A
git commit -m "%MSG%"
git push
pause
