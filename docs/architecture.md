# Arquitectura

| Archivo | Responsabilidad |
|---|---|
| `chat.py` | Ventana (PySide6), comandos y el hilo que genera la respuesta. |
| `capri_core.py` | Lógica sin interfaz: configuración, memoria, búsqueda, clima, router de herramientas, estilos, proveedores, diagnóstico. |
| `capri_api.py` | Cliente de proveedores compatibles con OpenAI (solo biblioteca estándar). |
| `herramientas/` | Utilidades de línea de comandos para probar modelos. |
| `tests/` | Pruebas automáticas; no necesitan red ni Ollama. |

Reglas del diseño:

- Lo que no necesita ventana vive en `capri_core.py` o `capri_api.py`, para poder probarlo sin abrirla.
- El clasificador (decide si hace falta buscar o mirar el tiempo) y la sugerencia de notas **siempre corren en local** con Ollama, también cuando la respuesta viene de una API.
- Los datos personales (`history.json`, `memory.json`, `config.json`, `secrets.json`, `diagnosticos/`) están en `.gitignore`.
