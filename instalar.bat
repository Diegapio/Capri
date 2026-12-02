@echo off
cd /d "%~dp0"
echo === Instalando Capri ===

where python >nul 2>nul
if errorlevel 1 (
  echo No encuentro Python. Instala Python 3.12 desde python.org y marca "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv" python -m venv .venv
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Fallo al instalar las dependencias.
  pause
  exit /b 1
)

where ollama >nul 2>nul
if errorlevel 1 (
  echo No encuentro Ollama. Instalalo desde https://ollama.com y vuelve a ejecutar este archivo.
  pause
  exit /b 1
)

echo Descargando el modelo base, puede tardar...
ollama pull gemma3:4b
echo Creando el modelo capri...
ollama create capri -f Modelfile

echo.
echo Listo. Abre Capri.bat para hablar con ella.
pause
