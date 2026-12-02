"""Capri - cliente para proveedores de IA compatibles con la API de OpenAI.

Solo usa la biblioteca estándar, así que no añade dependencias. No sabe nada de la
configuración ni de dónde se guardan las claves: eso vive en capri_core.py.
Las claves nunca se incluyen en los mensajes de error.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

# Ajustes rápidos: /proveedor añadir <nombre> <preset> <modelo>
PRESETS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "huggingface": "https://router.huggingface.co/v1",
    "lemonade": "http://127.0.0.1:13305/api/v1",   # servidor local, no necesita clave
}

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class ApiError(Exception):
    """Error de un proveedor, con un mensaje apto para enseñar al usuario."""


def is_loopback(base_url):
    return (urllib.parse.urlparse(base_url).hostname or "") in LOOPBACK_HOSTS


def validate_base_url(base_url):
    """Devuelve la URL limpia. Exige https, salvo en servidores de este mismo PC."""
    url = (base_url or "").strip().rstrip("/")
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("la dirección debe empezar por https:// (o ser un servidor local)")
    if parts.scheme == "http" and not is_loopback(url):
        raise ValueError("un servidor remoto tiene que usar https:// para no enviar tus datos sin cifrar")
    return url


def needs_key(base_url):
    return not is_loopback(base_url)


def chat_stream(base_url, model, messages, key="", timeout=60):
    """Pide una respuesta en streaming y va devolviendo los trozos de texto.

    Lanza ApiError si falla. Al cerrar el generador (por ejemplo al pulsar Parar)
    se cierra también la conexión.
    """
    if needs_key(base_url) and not key:
        raise ApiError("falta la clave de este proveedor (mira /proveedor)")

    headers = {"Content-Type": "application/json", "User-Agent": "Capri"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    body = json.dumps({"model": model, "messages": messages, "stream": True}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions", data=body, headers=headers, method="POST"
    )

    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = e.read(300).decode("utf-8", "replace").strip()
        raise ApiError(f"el proveedor respondió {e.code}: {detail}" if detail
                       else f"el proveedor respondió {e.code}") from None
    except urllib.error.URLError as e:
        raise ApiError(f"no puedo conectar con el proveedor: {e.reason}") from None
    except (TimeoutError, OSError) as e:
        raise ApiError(f"no puedo conectar con el proveedor: {e}") from None

    with response:
        for raw in response:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                data = json.loads(payload)
            except ValueError:
                continue
            choices = data.get("choices") or []
            if not choices:
                continue
            piece = (choices[0].get("delta") or {}).get("content")
            if piece:
                yield piece
