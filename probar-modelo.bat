@echo off
cd /d "%~dp0"
if "%~2"=="" (
  echo Crea una variante de Capri con otro modelo base para probarlo.
  echo Uso: probar-modelo.bat modelo_base nombre_nuevo
  echo Ejemplo: probar-modelo.bat gemma3:12b capri12b
  pause
  exit /b 1
)
".venv\Scripts\python.exe" herramientas\variante.py %1 %2
pause
