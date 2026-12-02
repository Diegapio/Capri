"""Capri - lógica sin interfaz: configuración, memoria, búsqueda web, clima,
decisión automática de herramientas, sugerencia de notas y gestión de modelos.

Todo lo que no necesita ventana vive aquí, para poder probarlo sin abrir la app.
"""

import json
import os
import platform
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from importlib import metadata
from pathlib import Path

import ollama

import capri_api

__version__ = "0.3.0"

# --- configuración -----------------------------------------------------------
# CAPRI_HOME permite cambiar la carpeta de datos (se usa en las pruebas).
BASE = Path(os.environ.get("CAPRI_HOME") or Path(__file__).resolve().parent)

DEFAULT_CONFIG = {
    "model": "capri",            # nombre que le diste con "ollama create capri"
    "city": "",                  # opcional, p. ej. "Fuenlabrada, Madrid"
    "search_command": "/buscar",
    "sources_command": "/fuentes",
    "max_messages": 20,          # mensajes que se reenvían al modelo
    "max_results": 5,            # resultados de búsqueda web
    "keep_alive": "30m",         # cuánto tiempo sigue el modelo en memoria sin uso
    "auto_search": True,         # que Capri decida sola cuándo usar internet o el clima
    "router_model": "",          # modelo que decide qué herramienta usar; vacío = el mismo
    "suggest_notes": True,       # que proponga anotar datos tuyos en la libreta
    "style": "neutral",          # estilo de conversación: neutral, romantico, profesional, descarado
    "provider": "local",         # "local" (Ollama) o el nombre de un proveedor guardado
    "providers": {},             # nombre -> {"base_url": ..., "model": ...}; las claves van aparte
}

HISTORY_FILE = BASE / "history.json"   # conversación guardada
MEMORY_FILE = BASE / "memory.json"     # libreta de datos sobre ti
CONFIG_FILE = BASE / "config.json"
SECRETS_FILE = BASE / "secrets.json"   # claves de los proveedores (fuera de git)
DIAG_DIR = BASE / "diagnosticos"       # informes de /diagnostico
MAX_SAVED = 200                        # mensajes que se guardan en el historial
MAX_MEMORY_ITEMS = 40                  # notas máximas en la libreta
RESTORE_SHOWN = 10                     # mensajes que se muestran al restaurar


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    """Escribe en un archivo temporal y lo renombra, para no corromper el original."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_config():
    """Lee config.json. Si no existe, lo crea con los valores por defecto."""
    config = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            config.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            print(f"[config.json no es válido ({e}); uso los valores por defecto]")
    else:
        try:
            write_json(CONFIG_FILE, DEFAULT_CONFIG)
        except OSError:
            pass
    return config


CONFIG = load_config()


def save_config():
    """Guarda la configuración actual (por ejemplo tras cambiar de modelo con /modelo)."""
    try:
        write_json(CONFIG_FILE, CONFIG)
        return True
    except OSError:
        return False


# --- historial y libreta -----------------------------------------------------
def load_history():
    data = read_json(HISTORY_FILE, [])
    if not isinstance(data, list):
        return []
    return [
        {"role": m["role"], "content": m["content"]}
        for m in data
        if isinstance(m, dict)
        and m.get("role") in ("user", "assistant")
        and isinstance(m.get("content"), str)
    ]


def load_memory():
    data = read_json(MEMORY_FILE, [])
    return [str(x) for x in data] if isinstance(data, list) else []


def add_memory(note):
    """Añade una nota a la libreta y devuelve cuántas hay. ValueError si está llena."""
    memory = load_memory()
    if len(memory) >= MAX_MEMORY_ITEMS:
        raise ValueError(f"La libreta está llena ({MAX_MEMORY_ITEMS} notas). Borra alguna con /olvida N.")
    memory.append(note)
    write_json(MEMORY_FILE, memory)
    return len(memory)


# --- fecha y hora ------------------------------------------------------------
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def now_text():
    """Fecha y hora actuales del PC, en español (sin depender del idioma de Windows)."""
    n = datetime.now()
    return (f"{DIAS[n.weekday()]} {n.day} de {MESES[n.month - 1]} de {n.year}, "
            f"{n.hour:02d}:{n.minute:02d}")


def system_note():
    """Dato del sistema que viaja con cada mensaje: hora, ciudad y libreta."""
    city = f" El usuario está en {CONFIG['city']}." if CONFIG["city"] else ""
    notes = ""
    memory = load_memory()
    if memory:
        notes = (
            "\nCosas que sabes del usuario (úsalas con naturalidad cuando vengan "
            "al caso, sin recitarlas):\n" + "\n".join(f"- {m}" for m in memory)
        )
    style = style_text()
    style = f"\n{style}" if style else ""
    return f"[Dato del sistema: ahora es {now_text()}.{city} Úsalo solo si viene al caso.{notes}{style}]"


# --- búsqueda web ------------------------------------------------------------
STOPWORDS = {
    "qué", "que", "cómo", "como", "cuál", "cual", "quién", "quien", "dónde", "donde",
    "cuándo", "cuando", "por", "para", "con", "sin", "los", "las", "una", "uno", "unos",
    "unas", "del", "al", "de", "la", "el", "en", "es", "son", "me", "te", "se", "lo",
    "hablan", "dime", "dices", "sabes", "puedes", "decirme", "busca", "tiene", "hay",
}


def clean_query(query):
    """Quita comillas y signos que a veces hacen que el buscador no devuelva nada."""
    for ch in '¿?¡!"“”«»\'':
        query = query.replace(ch, " ")
    return " ".join(query.split())


def keywords(query):
    """Versión corta con solo las palabras importantes."""
    words = [w for w in clean_query(query).split() if w.lower() not in STOPWORDS and len(w) > 2]
    return " ".join(words[:6])


def web_search(query, n=None):
    """Busca en DuckDuckGo, reintentando con variantes. Devuelve lista de dicts
    con title, href y body; vacía si no hay nada. Lanza el último error si todo falla."""
    from ddgs import DDGS

    n = n or CONFIG["max_results"]
    cleaned = clean_query(query)
    attempts = [(cleaned, "es-es"), (cleaned, "wt-wt")]
    short = keywords(query)
    if short and short.lower() != cleaned.lower():
        attempts.append((short, "wt-wt"))

    last_error = None
    for q, region in attempts:
        try:
            results = DDGS().text(q, region=region, max_results=n)
            if results:
                return results
        except Exception as e:
            last_error = e
    if last_error is not None:
        raise last_error
    return []


def build_context(query, results):
    """Convierte los resultados de búsqueda en texto para que el modelo lo lea."""
    if not results:
        return (
            f"Se ha buscado «{query}» en internet y no se ha encontrado nada útil. "
            "Díselo al usuario con naturalidad y no inventes nada."
        )
    lines = [f"Resultados de una búsqueda en internet para «{query}»:"]
    for i, r in enumerate(results, 1):
        body = (r.get("body") or "")[:300]
        lines.append(f"{i}. {r.get('title', '')} - {body} ({r.get('href', '')})")
    lines.append(
        "Responde usando solo esta información, con seguridad y naturalidad, "
        "como si lo supieras tú. No digas 'según...', no cites fuentes ni "
        "pegues enlaces, salvo que el usuario te los pida. Si la información "
        "no basta para responder, dilo."
    )
    return "\n".join(lines)


# --- clima real (Open-Meteo, gratuito y sin clave) -----------------------------
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

WEATHER_CODES = {
    0: "despejado", 1: "casi despejado", 2: "parcialmente nuboso", 3: "nublado",
    45: "niebla", 48: "niebla con escarcha",
    51: "llovizna ligera", 53: "llovizna", 55: "llovizna intensa",
    56: "llovizna helada", 57: "llovizna helada intensa",
    61: "lluvia ligera", 63: "lluvia", 65: "lluvia fuerte",
    66: "lluvia helada", 67: "lluvia helada fuerte",
    71: "nieve ligera", 73: "nieve", 75: "nieve fuerte", 77: "granizo fino",
    80: "chubascos ligeros", 81: "chubascos", 82: "chubascos fuertes",
    85: "chubascos de nieve", 86: "chubascos de nieve fuertes",
    95: "tormenta", 96: "tormenta con granizo", 99: "tormenta con granizo fuerte",
}


def _get_json(url, params, timeout=8):
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={"User-Agent": "Capri/" + __version__})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def geocode(place):
    """Busca un lugar por nombre. Admite 'Ciudad' o 'Ciudad, Provincia/País'."""
    name, _, hint = place.partition(",")
    name, hint = name.strip(), hint.strip().lower()
    candidates = [name]
    if " " in name:
        candidates.append(name.split()[0])   # "Fuenlabrada Madrid" -> "Fuenlabrada"
    for candidate in candidates:
        data = _get_json(
            GEOCODING_URL,
            {"name": candidate, "count": 5, "language": "es", "format": "json"},
        )
        results = data.get("results") or []
        if not results:
            continue
        if hint:
            for r in results:
                blob = f"{r.get('admin1', '')} {r.get('admin2', '')} {r.get('country', '')}".lower()
                if hint in blob:
                    return r
        return results[0]
    raise LookupError(f"no encuentro el lugar «{place}»")


def _num(value, suffix=""):
    return "?" if value is None else f"{round(value)}{suffix}"


def format_weather(location, data):
    """Convierte la respuesta de Open-Meteo en un texto claro para el modelo."""
    label = location.get("name", "")
    region = location.get("admin1")
    if region and region != label:
        label += f" ({region}, {location.get('country', '')})"
    elif location.get("country"):
        label += f" ({location['country']})"

    cur = data.get("current", {})
    lines = [
        f"Tiempo en {label}. Ahora: {_num(cur.get('temperature_2m'), ' °C')} "
        f"(sensación {_num(cur.get('apparent_temperature'), ' °C')}), "
        f"{WEATHER_CODES.get(cur.get('weather_code'), 'condición desconocida')}, "
        f"humedad {_num(cur.get('relative_humidity_2m'), ' %')}, "
        f"viento {_num(cur.get('wind_speed_10m'), ' km/h')}, "
        f"precipitación {cur.get('precipitation', 0)} mm."
    ]

    daily = data.get("daily", {})
    days = daily.get("time", [])
    for i, day in enumerate(days):
        if i == 0:
            name = "Hoy"
        elif i == 1:
            name = "Mañana"
        else:
            try:
                name = DIAS[datetime.strptime(day, "%Y-%m-%d").weekday()].capitalize()
            except ValueError:
                name = day

        def pick(key):
            values = daily.get(key, [])
            return values[i] if i < len(values) else None

        lines.append(
            f"{name}: mínima {_num(pick('temperature_2m_min'), ' °C')}, "
            f"máxima {_num(pick('temperature_2m_max'), ' °C')}, "
            f"{WEATHER_CODES.get(pick('weather_code'), 'condición desconocida')}, "
            f"probabilidad de lluvia {_num(pick('precipitation_probability_max'), ' %')}."
        )
    return "\n".join(lines)


def get_weather(place):
    """Devuelve el tiempo actual y la previsión de 3 días de un lugar. Lanza excepción si falla."""
    place = (place or CONFIG["city"]).strip()
    if not place:
        raise LookupError("no sé de qué ciudad hablas")
    location = geocode(place)
    data = _get_json(
        FORECAST_URL,
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                       "precipitation,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                     "precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 3,
            "wind_speed_unit": "kmh",
        },
    )
    return format_weather(location, data)


def build_weather_context(info):
    return (
        f"Datos meteorológicos reales y actuales:\n{info}\n"
        "Responde usando solo estos datos, con seguridad y naturalidad, como si lo "
        "supieras tú. Di solo lo que el usuario pregunta, sin recitar todo. "
        "No cites la fuente salvo que te la pidan."
    )


# --- ¿qué herramienta hace falta? (decisión automática) -----------------------
ROUTER_SYSTEM = (
    "Eres un clasificador. Tu única tarea es decidir qué necesita el mensaje del "
    "usuario. Respondes SIEMPRE con una sola línea: la palabra NO; o CLIMA: seguido "
    "de la ciudad (o nada si el usuario no la dice); o BUSCAR: seguido de una consulta "
    "breve de 3 a 6 palabras. No escribes nada más."
)

ROUTER_PROMPT = """Usa CLIMA si pregunta por el tiempo o la meteorología: lluvia, temperatura, \\
calor, frío, paraguas, previsión.
Usa BUSCAR si trata de: noticias, precios, resultados deportivos, estrenos, series, juegos, \\
películas, música, personas o empresas concretas, o cualquier dato reciente, que cambie con \\
el tiempo o que podrías no saber con seguridad.
Usa NO para: saludos, charla, opiniones, consejos, emociones, matemáticas, código, \\
conocimiento general que no cambia, ni la fecha ni la hora (el sistema ya las sabe).

Ejemplos:
Mensaje: hola, qué tal -> NO
Mensaje: estoy agobiado con los exámenes -> NO
Mensaje: qué hora es -> NO
Mensaje: cuéntame un chiste -> NO
Mensaje: qué tiempo hace hoy -> CLIMA:
Mensaje: va a llover mañana en Sevilla -> CLIMA: Sevilla
Mensaje: llevo paraguas o no -> CLIMA:
Mensaje: quién ganó el partido de ayer del Madrid -> BUSCAR: resultado partido Real Madrid ayer
Mensaje: de qué va la segunda temporada de Edgerunners -> BUSCAR: Cyberpunk Edgerunners segunda temporada argumento
Mensaje: cuánto cuesta una RTX 4060 -> BUSCAR: precio RTX 4060

{context}Mensaje: {text} ->"""

NOT_A_PLACE = {"hoy", "mañana", "ahora", "aquí", "aqui", "fuera", "ya", "hoy día"}


def _ask_classifier(system, prompt, max_tokens=40):
    """Pregunta corta al modelo, sin personalidad y con temperatura 0. Devuelve la primera línea."""
    reply = ollama.chat(
        model=CONFIG["router_model"] or CONFIG["model"],
        messages=[
            {"role": "system", "content": system},   # sustituye a la personalidad
            {"role": "user", "content": prompt},
        ],
        options={"temperature": 0, "num_predict": max_tokens},
        keep_alive=CONFIG["keep_alive"],
    )
    answer = reply["message"]["content"].strip()
    return answer.splitlines()[0].strip() if answer else ""


def decide_action(messages):
    """Decide si el último mensaje necesita una herramienta.

    Devuelve ("weather", lugar), ("search", consulta) o None si no hace falta ninguna.
    Ante cualquier duda o error, devuelve None (responder sin herramientas).
    """
    text = messages[-1]["content"]
    recent = messages[-3:-1]   # hasta dos mensajes anteriores, por si es una pregunta de seguimiento
    context = ""
    if recent:
        lines = "\n".join(
            f"{'Usuario' if m['role'] == 'user' else 'Capri'}: {m['content'][:200]}"
            for m in recent
        )
        context = f"Conversación reciente:\n{lines}\n\n"

    try:
        first = _ask_classifier(ROUTER_SYSTEM, ROUTER_PROMPT.format(context=context, text=text))
    except Exception:
        return None

    upper = first.upper()
    if upper.startswith("CLIMA"):
        place = clean_query(first.split(":", 1)[1]) if ":" in first else ""
        if place.lower() in NOT_A_PLACE:
            place = ""
        return ("weather", place[:80])
    if upper.startswith("BUSCAR"):
        query = clean_query(first.split(":", 1)[1]) if ":" in first else ""
        if 2 <= len(query) <= 120:
            return ("search", query)
        return ("search", clean_query(text)[:120])   # no supo formular la consulta: usamos tu mensaje
    return None


# --- sugerencia de notas para la libreta ----------------------------------------
PERSONAL_HINTS = (
    "me llamo", "mi nombre", "soy ", "tengo ", "me gusta", "me encanta", "me flipa",
    "odio", "no me gusta", "trabajo", "estudio", "vivo", "mi ", "mis ", "prefiero",
    "toco ", "juego ", "cumplo", "nací",
)

NOTE_SYSTEM = (
    "Eres un extractor de datos. Lees un mensaje del usuario y decides si cuenta un dato "
    "personal duradero que merezca recordarse: su nombre, gustos, aficiones, trabajo, "
    "estudios, mascotas, familia, proyectos o preferencias. Ignora estados de ánimo "
    "pasajeros, preguntas y peticiones. Respondes con una sola línea: la palabra NADA, o "
    "NOTA: seguido de una frase corta y clara en tercera persona. No escribes nada más."
)

NOTE_PROMPT = """Ejemplos:
Mensaje: me llamo Alex -> NOTA: Se llama Alex
Mensaje: me flipa el synthwave y la música de los 80 -> NOTA: Le gusta el synthwave y la música de los 80
Mensaje: estudio informática -> NOTA: Estudia informática
Mensaje: tengo un gato que se llama Miau -> NOTA: Tiene un gato llamado Miau
Mensaje: hoy estoy cansado -> NADA
Mensaje: qué tiempo hace -> NADA
Mensaje: ayúdame con este código -> NADA

Mensaje: {text} ->"""


def maybe_personal(text):
    """Filtro barato: ¿el mensaje podría contener un dato personal? Evita llamar al modelo siempre."""
    t = text.lower().strip()
    if t.startswith("/") or len(t) < 12:
        return False
    return any(hint in t for hint in PERSONAL_HINTS)


def extract_note(text, existing=()):
    """Si el mensaje cuenta algo duradero sobre el usuario, devuelve una nota corta; si no, None."""
    first = _ask_classifier(NOTE_SYSTEM, NOTE_PROMPT.format(text=text), max_tokens=60)
    if not first.upper().startswith("NOTA"):
        return None
    note = first.split(":", 1)[1].strip().strip('"«»\'') if ":" in first else ""
    if not 3 <= len(note) <= 140:
        return None
    low = note.lower()
    for old in existing:
        o = old.lower()
        if low in o or o in low:
            return None   # ya está anotado
    return note


# --- estilos de conversación ---------------------------------------------------
# Se aplican a la siguiente respuesta y se suman a la personalidad del Modelfile.
STYLES = {
    "neutral": ("Sin ajustes: la personalidad de siempre.", ""),
    "romantico": (
        "Más cálida y cercana, con cariño sin empalago.",
        "Estilo de conversación: cálido, cercano y afectuoso, con cariño sincero pero sin "
        "empalagar ni exagerar. Mantén tu carácter.",
    ),
    "profesional": (
        "Seria, clara y al grano.",
        "Estilo de conversación: profesional, claro y ordenado. Sin bromas ni jerga; "
        "respuestas precisas y bien estructuradas.",
    ),
    "descarado": (
        "Más atrevida, con sarcasmo y humor.",
        "Estilo de conversación: descarado e irónico, con humor y sarcasmo suave. "
        "Nunca hirientes ni faltones; mantén el respeto.",
    ),
}
STYLE_ALIASES = {"romantic": "romantico", "romántico": "romantico", "business": "profesional",
                 "wild": "descarado"}


def resolve_style(name):
    """Devuelve el nombre canónico del estilo, o None si no existe."""
    name = (name or "").strip().lower()
    name = STYLE_ALIASES.get(name, name)
    return name if name in STYLES else None


def style_text():
    """Instrucción de estilo para el modelo ('' en el estilo neutral o si el valor no es válido)."""
    name = resolve_style(CONFIG.get("style")) or "neutral"
    return STYLES[name][1]


# --- proveedores de API (compatibles con OpenAI) --------------------------------
PROVIDER_NAME = re.compile(r"^[A-Za-z0-9_-]{1,30}$")


def key_env_name(name):
    return "CAPRI_KEY_" + re.sub(r"[^A-Za-z0-9]", "_", name).upper()


def get_api_key(name):
    """Clave de un proveedor: primero la variable de entorno CAPRI_KEY_<NOMBRE>, luego secrets.json."""
    key = os.environ.get(key_env_name(name))
    if key:
        return key.strip()
    secrets = read_json(SECRETS_FILE, {})
    value = secrets.get(name, "") if isinstance(secrets, dict) else ""
    return value.strip() if isinstance(value, str) else ""


def set_api_key(name, key):
    secrets = read_json(SECRETS_FILE, {})
    if not isinstance(secrets, dict):
        secrets = {}
    if key:
        secrets[name] = key.strip()
    else:
        secrets.pop(name, None)
    write_json(SECRETS_FILE, secrets)


def provider_names():
    providers = CONFIG.get("providers")
    return sorted(providers) if isinstance(providers, dict) else []


def active_provider():
    """El proveedor de API en uso (dict con name, base_url y model), o None si se usa Ollama."""
    name = CONFIG.get("provider") or "local"
    if name == "local":
        return None
    providers = CONFIG.get("providers")
    info = providers.get(name) if isinstance(providers, dict) else None
    if not isinstance(info, dict) or not info.get("base_url") or not info.get("model"):
        return None   # configuración rota: volvemos a lo local, que es lo más privado
    return {"name": name, "base_url": info["base_url"], "model": info["model"]}


def add_provider(name, target, model):
    """Guarda un proveedor. 'target' es un preset (openrouter...) o una dirección https://..."""
    if not PROVIDER_NAME.match(name) or name.lower() == "local":
        raise ValueError("el nombre solo puede llevar letras, números, - y _ (y no puede ser «local»)")
    if not model:
        raise ValueError("falta el modelo (el identificador que te da el proveedor)")
    base_url = capri_api.validate_base_url(capri_api.PRESETS.get(target.lower(), target))
    # Se crea un diccionario nuevo para no tocar DEFAULT_CONFIG por referencia.
    CONFIG["providers"] = {**(CONFIG.get("providers") or {}), name: {"base_url": base_url, "model": model}}
    save_config()
    return base_url


def remove_provider(name):
    providers = dict(CONFIG.get("providers") or {})
    if name not in providers:
        raise KeyError(name)
    del providers[name]
    CONFIG["providers"] = providers
    if CONFIG.get("provider") == name:
        CONFIG["provider"] = "local"
    set_api_key(name, "")
    save_config()


def set_provider(name):
    """Cambia entre 'local' y un proveedor guardado."""
    if name != "local" and name not in provider_names():
        raise KeyError(name)
    CONFIG["provider"] = name
    save_config()


def set_provider_model(model):
    """Cambia el modelo del proveedor activo."""
    info = active_provider()
    if info is None:
        raise ValueError("no hay un proveedor de API activo")
    CONFIG["providers"] = {**CONFIG["providers"],
                           info["name"]: {"base_url": info["base_url"], "model": model}}
    save_config()


def chat_stream(messages):
    """Respuesta en streaming desde Ollama o desde el proveedor activo. Devuelve trozos de texto."""
    info = active_provider()
    if info is None:
        for chunk in ollama.chat(model=CONFIG["model"], messages=messages, stream=True,
                                 keep_alive=CONFIG["keep_alive"]):
            yield chunk["message"]["content"]
    else:
        yield from capri_api.chat_stream(info["base_url"], info["model"], messages,
                                         key=get_api_key(info["name"]))


# --- diagnóstico -------------------------------------------------------------------
def _package_version(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "no instalado"


def build_diagnostic():
    """Informe para pegar al pedir ayuda. No incluye claves, conversaciones ni notas."""
    info = active_provider()
    lines = [
        f"Capri {__version__}",
        f"Generado: {now_text()}",
        f"Python {sys.version.split()[0]} en {platform.platform()}",
        f"PySide6-Essentials: {_package_version('PySide6-Essentials')}, "
        f"ollama: {_package_version('ollama')}, ddgs: {_package_version('ddgs')}",
        "",
        "Configuración:",
        f"  modelo local: {CONFIG.get('model')}  (router: {CONFIG.get('router_model') or 'el mismo'})",
        f"  proveedor activo: {info['name'] if info else 'local'}",
        f"  estilo: {resolve_style(CONFIG.get('style')) or 'neutral'}",
        f"  auto_search: {CONFIG.get('auto_search')}, suggest_notes: {CONFIG.get('suggest_notes')}",
        f"  keep_alive: {CONFIG.get('keep_alive')}, max_messages: {CONFIG.get('max_messages')}, "
        f"max_results: {CONFIG.get('max_results')}",
        f"  ciudad: {'configurada' if CONFIG.get('city') else 'vacía'}",
        "",
        "Proveedores guardados:",
    ]
    names = provider_names()
    for name in names:
        p = CONFIG["providers"][name]
        has_key = "sí" if get_api_key(name) else "no"
        lines.append(f"  {name}: {p.get('base_url')}  modelo={p.get('model')}  clave: {has_key}")
    if not names:
        lines.append("  (ninguno)")

    lines += ["", "Ollama:"]
    try:
        installed = list_models()
        lines.append(f"  responde; modelos instalados: {', '.join(installed) or '(ninguno)'}")
    except Exception as e:
        lines.append(f"  no responde ({type(e).__name__})")

    lines += [
        "",
        "Datos locales:",
        f"  mensajes en el historial: {len(load_history())}",
        f"  notas en la libreta: {len(load_memory())}",
    ]
    return "\n".join(lines) + "\n"


def save_diagnostic():
    """Guarda el informe en diagnosticos/ y devuelve la ruta."""
    DIAG_DIR.mkdir(exist_ok=True)
    path = DIAG_DIR / f"diagnostico-{datetime.now():%Y%m%d-%H%M%S}.txt"
    path.write_text(build_diagnostic(), encoding="utf-8")
    return path


# --- modelos ------------------------------------------------------------------
def list_models():
    """Nombres de los modelos instalados en Ollama (admite versiones nueva y antigua de la librería)."""
    response = ollama.list()
    models = getattr(response, "models", None)
    if models is None and isinstance(response, dict):
        models = response.get("models", [])
    names = []
    for m in models or []:
        if isinstance(m, dict):
            name = m.get("model") or m.get("name")
        else:
            name = getattr(m, "model", None) or getattr(m, "name", None)
        if name:
            names.append(name)
    return sorted(names)


def resolve_model(name, names):
    """Empareja 'capri' con 'capri:latest'. Devuelve el nombre completo o None."""
    for n in names:
        if n == name or n == f"{name}:latest":
            return n
    return None


def warmup():
    """Carga el modelo en memoria para que la primera respuesta no tarde."""
    if active_provider() is not None:
        return   # con una API no hay nada que precargar
    try:
        ollama.generate(model=CONFIG["model"], keep_alive=CONFIG["keep_alive"])
    except Exception:
        pass  # si Ollama no está listo, el error saldrá al enviar el primer mensaje
