# Proveedores de API

Capri puede responder con un servicio externo compatible con la API de OpenAI en lugar de Ollama.

```
/proveedor añadir or openrouter qwen/qwen3-8b
/proveedor clave or TU_CLAVE
/proveedor usar or
/proveedor usar local      (vuelve a Ollama)
```

Presets: `openrouter`, `deepseek`, `gemini`, `huggingface`, `lemonade` (servidor local, sin clave).
También vale una dirección propia que empiece por `https://` (o `http://` solo en este mismo PC).
Con una API, `/modelo identificador` cambia el modelo del proveedor activo.

## Claves

Se leen primero de la variable de entorno `CAPRI_KEY_<NOMBRE>` (nombre en mayúsculas) y, si no existe,
de `secrets.json`, que está en `.gitignore`. Ese archivo **no está cifrado**: protégelo como cualquier
archivo con contraseñas. La clave no aparece en el chat ni en los informes de `/diagnostico`.

## Privacidad

Con un proveedor activo se envían a él tus mensajes, la hora, la ciudad, la libreta y los resultados
de las herramientas. El clasificador y la sugerencia de notas siguen usando Ollama en local; sin Ollama
la decisión automática no actúa y quedan `/buscar` y `/tiempo`.
