@echo off
cd /d "%~dp0"
if "%~1"=="" (
  echo Compara modelos con las mismas frases y guarda un informe en comparaciones\
  echo Uso: comparar.bat modelo1 modelo2 ...
  echo Ejemplo: comparar.bat capri capri12b
  pause
  exit /b 1
)
".venv\Scripts\python.exe" herramientas\comparar.py %*
pause
