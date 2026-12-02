# Cambios

## 0.3.0
- Proveedores de API compatibles con OpenAI (`/proveedor`): OpenRouter, DeepSeek, Gemini, Hugging Face,
  Lemonade o una dirección propia. Claves por variable de entorno o `secrets.json` (fuera de git).
  El clasificador y las notas siguen en local con Ollama.
- Estilos de conversación: `/estilo` (neutral, romantico, profesional, descarado).
- `/diagnostico`: informe sin claves, conversaciones ni libreta.
- Nuevo `capri_api.py`, carpeta `docs/`, ROADMAP, CONTRIBUTING, SECURITY y CI de GitHub Actions (Windows).

## 0.2.0
- Tiempo real con Open-Meteo (sin clave): Capri decide sola cuándo usarlo; `/tiempo [ciudad]`
  para forzarlo. Usa la ciudad de `config.json` si no dices otra.
- El clasificador automático ahora elige entre nada, buscar en internet o mirar el tiempo.
- Sugerencia de notas: tras contarle algo duradero sobre ti, propone anotarlo (`/si` o `/no`).
  Se puede desactivar con `suggest_notes`.
- `/modelo` para ver los modelos instalados y cambiar de uno a otro sin reiniciar.
- Herramientas `probar-modelo.bat` y `comparar.bat` para probar modelos más grandes con las
  mismas frases y ver su velocidad.
- Ejemplos de conversación (`MESSAGE`) en el `Modelfile`.
- La lógica sin interfaz pasa a `capri_core.py`; `chat.py` queda solo con la ventana.
- Pruebas automáticas (`probar.bat`): núcleo, ventana y herramientas.

## 0.1.0
- Primera versión: chat de escritorio con Ollama, respuestas en streaming y botón Parar.
- Búsqueda web automática y con `/buscar`, con reintentos y sin responder de memoria si no hay
  resultados. `/fuentes` bajo demanda.
- Fecha y hora reales, historial persistente, libreta con `/recuerda`, `/memoria`, `/olvida`.
- `config.json`, modelo precargado, icono propio y scripts de instalación y sincronización.
