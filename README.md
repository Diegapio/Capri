# Capri

Asistente de escritorio **local** (corre en tu PC con [Ollama](https://ollama.com), sin enviar
nada a la nube), con personalidad propia, en español y con acceso a internet.
Inspirada en la estética cyberpunk. Idea y referencia: el proyecto público
*Capri-Capricorn-The-Desktop-Construct*; aquí el código es propio, no copiado.

## Qué hace

- Chat de escritorio (PySide6) con respuestas en streaming y botón **Parar**.
- Modelo local con Ollama (`gemma3:4b` por defecto); la personalidad y unos ejemplos de
  conversación viven en el `Modelfile`.
- **Decide sola qué herramienta usar**: busca en internet (DuckDuckGo) cuando hace falta algo
  reciente o que no sabe, y mira el **tiempo real** (Open-Meteo, sin clave) cuando le preguntas
  por el clima. Si una herramienta falla, te avisa en vez de inventar.
- Conoce la **fecha y la hora** reales del PC.
- **Memoria**: la conversación se retoma al abrir, y hay una libreta de datos sobre ti. Cuando
  le cuentas algo duradero (tu nombre, tus gustos...) **te propone anotarlo** y tú aceptas o no.
- **Cambio de modelo en caliente** (`/modelo`) y herramientas para comparar modelos.
- **Proveedores de API** opcionales (OpenRouter, DeepSeek, Gemini...) en vez de Ollama: [docs/external-api.md](docs/external-api.md).
- **Estilos de conversación** (`/estilo`) y `/diagnostico` para pedir ayuda sin filtrar datos.
- `config.json`, icono propio, modelo precargado al abrir y pruebas automáticas.

## Requisitos

- Windows 10/11, Python 3.12, [Ollama](https://ollama.com) y Git.
- GPU con unos 8 GB de VRAM recomendada (probado con una RTX 4060).

## Instalación (en cada PC)

```
git clone https://github.com/TU_USUARIO/capri.git C:\Capri
cd C:\Capri
instalar.bat
```

`instalar.bat` crea el entorno virtual, instala las dependencias, descarga el modelo base y crea
el modelo `capri` a partir del `Modelfile`. Después, doble clic en **`Capri.bat`**.
Si algo falla, usa `Capri-debug.bat`: deja la consola abierta para ver el error.

## Comandos del chat

| Comando | Qué hace |
|---|---|
| `/buscar tema` | Fuerza una búsqueda en internet |
| `/tiempo [ciudad]` | Fuerza consultar el tiempo (sin ciudad, usa la de `config.json`) |
| `/fuentes` | Enlaces de la última consulta (también vale "dame la referencia") |
| `/recuerda algo` | Anota algo sobre ti en la libreta |
| `/memoria` | Muestra la libreta |
| `/olvida N` / `/olvida todo` | Borra una nota o toda la libreta |
| `/si` / `/no` | Acepta o descarta la nota que ella te propone |
| `/modelo [nombre]` | Sin nombre, lista los modelos instalados; con nombre, cambia (se guarda) |
| `/estilo [nombre]` | Sin nombre, lista los estilos; con nombre, cambia (se guarda) |
| `/proveedor ...` | Usar una API en vez de Ollama (`/proveedor` explica cómo) |
| `/diagnostico` | Guarda un informe sin claves ni conversaciones |
| `/nueva` | Conversación limpia (la libreta se conserva) |
| `/ayuda` | Lista de comandos |

No hace falta usar `/buscar` ni `/tiempo`: ella decide sola. Existen para forzarlo.
Para `/buscar`, mejor palabras clave (`significado choom cyberpunk`) que preguntas largas.

## Configuración

Se crea `config.json` solo al primer arranque (plantilla en `config.example.json`).
Hay que cerrar y abrir la app tras editarlo a mano.

| Clave | Qué es |
|---|---|
| `style` | `neutral`, `romantico`, `profesional` o `descarado` |
| `provider` / `providers` | `local` o el nombre de un proveedor guardado (se gestiona con `/proveedor`) |
| `model` | Nombre del modelo en Ollama (`capri`) |
| `city` | Tu ciudad, p. ej. `"Fuenlabrada, Madrid"`. La usa para el tiempo cuando no dices otra |
| `auto_search` | `false` para desactivar la decisión automática (solo `/buscar` y `/tiempo`) |
| `suggest_notes` | `false` para que no proponga anotar cosas |
| `router_model` | Modelo que decide la herramienta; vacío = el mismo de siempre |
| `keep_alive` | Cuánto tiempo sigue el modelo en memoria sin uso (`"30m"`, `"5m"`...) |
| `max_messages` | Mensajes recientes que se envían al modelo |
| `max_results` | Resultados de búsqueda que se leen |

## Probar modelos más grandes

Con 8 GB de VRAM caben modelos de unos 7-9B cuantizados. Mira en la
[librería de Ollama](https://ollama.com/library) qué hay y elige uno con buen español
(ojo con los modelos de "razonamiento": piensan en voz alta y suelen hacerlo en inglés).

```
probar-modelo.bat gemma3:12b capri12b     (crea una variante con tu misma personalidad)
comparar.bat capri capri12b               (mismas frases a los dos, informe en comparaciones\)
```

Y para quedarte con uno, en el chat: `/modelo capri12b`. Un modelo que no cabe entero en la
VRAM se reparte con la RAM y va bastante más lento; el informe de `comparar` te dice los
tokens por segundo.

## Estructura

| Archivo | Para qué |
|---|---|
| `chat.py` | La ventana y el hilo de respuesta |
| `capri_api.py` | Cliente de proveedores compatibles con OpenAI |
| `capri_core.py` | Toda la lógica sin interfaz: config, memoria, búsqueda, clima, router, notas |
| `Modelfile` | Personalidad y ejemplos de conversación |
| `herramientas/` | `variante.py` y `comparar.py` |
| `tests/` | Pruebas automáticas (`probar.bat`) |
| `*.bat` | `Capri`, `Capri-debug`, `instalar`, `actualizar`, `subir`, `probar`, `probar-modelo`, `comparar` |

## Trabajar con dos PCs

Cada PC tiene su copia (`git clone`). Flujo:

- Antes de empezar: `actualizar.bat` (hace `git pull`).
- Al terminar: `subir.bat` (pide un mensaje, hace `git add`, `commit` y `push`).

**No se sincronizan** (están en `.gitignore`): `history.json` (conversaciones), `secrets.json` (claves de API), `diagnosticos/`, `memory.json`
(libreta), `config.json`, y las variantes de modelo y comparaciones generadas. Cada PC tiene lo
suyo. Si prefieres compartir la libreta entre equipos, quita `memory.json` del `.gitignore`; el
repo es privado, pero ahí queda todo lo que anotes, así que piénsalo antes.

Si cambias el `Modelfile`, hay que recrear el modelo en cada PC:
`ollama create capri -f Modelfile`.

## Pruebas

`probar.bat` ejecuta las pruebas automáticas (unas 80). Usan un Ollama simulado y una carpeta
temporal, así que no tocan tus datos ni necesitan internet. Conviene ejecutarlas antes de
`subir.bat` si has cambiado código.

## Problemas conocidos y soluciones

- **`py` no se reconoce**: con Python de la Microsoft Store usa `python`, no `py`.
- **`Activate.ps1` bloqueado**: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`,
  o no actives el entorno y usa `.venv\Scripts\python.exe chat.py`.
- **Error de ruta larga al instalar PySide6**: usa `PySide6-Essentials` (ya está así en
  `requirements.txt`) y un entorno virtual en una ruta corta.
- **Responde en inglés o "piensa" en voz alta**: pasa con modelos de razonamiento como Qwen3.
  Gemma 3 no tiene ese problema.
- **Se inventa datos** (series, fechas, hora, clima): es normal en modelos pequeños. Por eso la
  hora la pone el programa y lo demás pasa por las herramientas. Para comprobar de dónde sale
  una respuesta, `/fuentes`.
- **El clasificador a veces se equivoca** (busca de más o de menos): un 4B no es perfecto. Se
  afina cambiando los ejemplos de `ROUTER_PROMPT` en `capri_core.py`, o con `/buscar` y `/tiempo`.
- **Icono de Python en la barra de tareas**: ancla la app desde su ventana abierta
  (clic derecho sobre el icono, "Anclar"), no el acceso directo del `.bat`.

## Ideas pendientes

- Voz: Whisper para escuchar y Piper para hablar.
- Personaje animado en el escritorio.
- Que lea páginas web completas, no solo los fragmentos del buscador.
- Más herramientas: abrir programas, leer archivos, generar imágenes.
