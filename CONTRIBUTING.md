# Contribuir

1. Crea una rama y haz el cambio.
2. Ejecuta `probar.bat` (o `python -m unittest discover -s tests -t .`); deben pasar todas.
3. Actualiza `CHANGELOG.md` y, si cambias comandos, el README y la ayuda (`/ayuda`).
4. Abre un pull request.

Estilo: la lógica sin interfaz va en `capri_core.py`/`capri_api.py` con pruebas; `chat.py` solo la ventana.
