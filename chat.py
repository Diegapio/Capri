"""Capri - chat de escritorio (PySide6 + Ollama).

Esta parte solo se ocupa de la ventana y del hilo de respuesta.
Toda la lógica (búsqueda, clima, memoria, modelos...) está en capri_core.py.
"""

import sys
import threading

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QIcon, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import capri_api
from capri_core import (
    BASE,
    CONFIG,
    HISTORY_FILE,
    MAX_SAVED,
    MEMORY_FILE,
    RESTORE_SHOWN,
    STYLES,
    active_provider,
    add_memory,
    add_provider,
    build_context,
    build_weather_context,
    chat_stream,
    decide_action,
    extract_note,
    get_weather,
    list_models,
    load_history,
    load_memory,
    maybe_personal,
    provider_names,
    remove_provider,
    resolve_model,
    resolve_style,
    save_config,
    save_diagnostic,
    set_api_key,
    set_provider,
    set_provider_model,
    system_note,
    warmup,
    web_search,
    write_json,
)

PLACEHOLDER = "Escribe y pulsa Enter...  (/ayuda para ver los comandos)"

AYUDA = f"""Comandos:
  {CONFIG['search_command']} tema      busca en internet y responde con lo que encuentre
  {CONFIG['sources_command']}            enlaces de la última búsqueda
  /tiempo [ciudad]  el tiempo real (sin ciudad, usa la de config.json)
  /recuerda algo    anota algo sobre ti en la libreta
  /memoria          muestra la libreta
  /olvida N         borra la nota N  (o /olvida todo)
  /si  /no          aceptar o descartar una nota que ella te propone
  /modelo [nombre]  ver los modelos instalados o cambiar de modelo
  /estilo [nombre]  ver o cambiar el estilo de conversación
  /proveedor        usar una API en vez de Ollama (escribe /proveedor para ver cómo)
  /diagnostico      guarda un informe para pedir ayuda (sin claves ni conversaciones)
  /nueva            empieza una conversación limpia (la libreta se conserva)

Capri decide sola cuándo buscar en internet o mirar el tiempo."""

STYLE = """
QWidget { background-color: #0d0f14; color: #d7e0ea;
          font-family: Consolas, monospace; font-size: 14px; }
QTextEdit { border: 1px solid #1f6f78; padding: 8px; }
QLineEdit { border: 1px solid #1f6f78; padding: 8px; color: #7ff7ff; }
QLineEdit:disabled { color: #4a5560; }
QPushButton { border: 1px solid #1f6f78; padding: 8px 14px; }
QPushButton:hover:enabled { background-color: #16202a; }
QPushButton:disabled { color: #4a5560; border-color: #1a2a30; }
"""


# --- hilo de generación ------------------------------------------------------
class ChatWorker(QThread):
    """Prepara el contexto (búsqueda, clima) y pide la respuesta a Ollama en un hilo aparte."""

    busy = Signal(str)            # aviso discreto mientras trabaja ("buscando...")
    sources = Signal(str, list)   # (consulta, lista de (título, url))
    status = Signal(str)          # texto que sí se escribe en el chat (errores)
    token = Signal(str)           # cada trozo de texto según llega
    done = Signal(str)            # respuesta (completa o parcial si se paró)
    failed = Signal(str)          # mensaje de error
    note = Signal(str)            # nota que propone anotar en la libreta

    def __init__(self, messages, action=None, question=None):
        super().__init__()
        self.messages = messages
        self.action = action      # ("search", consulta) / ("weather", lugar) si lo pidió el usuario
        self.question = question  # pregunta que se le pasa al modelo junto a los datos

    # --- herramientas: devuelven el contexto, o None si ya se ha avisado del fallo ---
    def use_search(self, query):
        self.busy.emit("Capri está buscando en internet...")
        error = None
        try:
            results = web_search(query)
        except Exception as e:
            error, results = e, []
        self.sources.emit(query, [(r.get("title", ""), r.get("href", "")) for r in results])
        if not results:
            # Sin resultados no dejamos que el modelo conteste de memoria.
            if error is not None and "no results" not in str(error).lower():
                self.status.emit(f"[la búsqueda ha fallado: {error}]")
            else:
                self.status.emit("[no he encontrado resultados para eso; prueba con otras palabras]")
            self.done.emit("")
            return None
        return build_context(query, results)

    def use_weather(self, place):
        place = place or CONFIG["city"]
        if not place:
            self.status.emit('[¿de qué ciudad? dímela, o pon "city" en config.json]')
            self.done.emit("")
            return None
        self.busy.emit("Capri está mirando el tiempo...")
        try:
            info = get_weather(place)
        except Exception as e:
            self.status.emit(f"[no he podido consultar el tiempo: {e}]")
            self.done.emit("")
            return None
        self.sources.emit(f"tiempo en {place}", [("Open-Meteo", "https://open-meteo.com/")])
        return build_weather_context(info)

    def run(self):
        full = ""
        user_text = self.messages[-1]["content"]
        try:
            messages = list(self.messages)
            action, question = self.action, self.question

            if action is None:
                question = user_text
                if CONFIG["auto_search"]:
                    self.busy.emit("Capri está pensando...")
                    action = decide_action(messages)

            if action:
                kind, arg = action
                context = self.use_weather(arg) if kind == "weather" else self.use_search(arg)
                if context is None:
                    return
                # Solo en esta petición: el contexto no se guarda en el historial.
                messages[-1] = {
                    "role": "user",
                    "content": f"{context}\n\nPregunta del usuario: {question}",
                }

            if self.isInterruptionRequested():
                self.done.emit("")
                return

            # La hora y la libreta van solo en esta petición, no se guardan en el historial.
            last = messages[-1]
            messages[-1] = {
                "role": last["role"],
                "content": f"{system_note()}\n{last['content']}",
            }

            for piece in chat_stream(messages):
                if self.isInterruptionRequested():
                    break
                full += piece
                self.token.emit(piece)
            self.done.emit(full)
        except Exception as e:  # Ollama apagado, modelo que no existe, etc.
            self.failed.emit(str(e))
            return

        self.suggest_note(user_text, full)

    def suggest_note(self, user_text, answer):
        """Tras responder, mira si el usuario ha contado algo que merezca anotarse."""
        if not (
            answer.strip()
            and CONFIG["suggest_notes"]
            and not self.isInterruptionRequested()
            and maybe_personal(user_text)
        ):
            return
        try:
            note = extract_note(user_text, load_memory())
        except Exception:
            return   # es un extra: si falla, no molestamos
        if note:
            self.note.emit(note)


# --- ventana -----------------------------------------------------------------
class ChatWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Capri")
        self.resize(520, 640)
        self.setStyleSheet(STYLE)

        self.history = load_history()   # lista de {"role": ..., "content": ...}
        self.worker = None
        self.stop_requested = False
        self.last_sources = []          # fuentes de la última búsqueda
        self.last_query = ""
        self.pending_note = None        # nota propuesta, esperando /si o /no

        self.log = QTextEdit()
        self.log.setReadOnly(True)

        self.input = QLineEdit()
        self.input.setPlaceholderText(PLACEHOLDER)
        self.input.returnPressed.connect(self.send)

        self.stop_button = QPushButton("Parar")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)

        row = QHBoxLayout()
        row.addWidget(self.input)
        row.addWidget(self.stop_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.log)
        layout.addLayout(row)

        self.input.setFocus()
        self.restore_log()

        # Carga el modelo en segundo plano mientras escribes el primer mensaje.
        threading.Thread(target=warmup, daemon=True).start()

    # --- utilidades -------------------------------------------------------
    def append_text(self, text):
        """Inserta texto plano al final (así no se pierden los espacios)."""
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def reply(self, text, message):
        """Respuesta del propio programa a un comando (no pasa por el modelo)."""
        self.append_text(f"\n> {text}\n\n{message}\n")

    # --- historial --------------------------------------------------------
    def restore_log(self):
        """Muestra los últimos mensajes de la conversación guardada."""
        if not self.history:
            return
        self.append_text("[conversación anterior restaurada; /nueva para empezar de cero]\n")
        for m in self.history[-RESTORE_SHOWN:]:
            if m["role"] == "user":
                self.append_text(f"\n> {m['content']}\n")
            else:
                self.append_text(f"\nCapri: {m['content']}\n")

    def save_history(self):
        self.history = self.history[-MAX_SAVED:]
        try:
            write_json(HISTORY_FILE, self.history)
        except OSError as e:
            self.append_text(f"[no he podido guardar el historial: {e}]\n")

    # --- comandos ---------------------------------------------------------
    def handle_command(self, text):
        """Ejecuta los comandos que resuelve el propio programa. Devuelve True si era uno."""
        cmd, _, arg = text.partition(" ")
        cmd, arg = cmd.lower(), arg.strip()

        if cmd == "/ayuda":
            self.reply(text, AYUDA)

        elif cmd == "/nueva":
            self.history = []
            self.save_history()
            self.last_sources = []
            self.pending_note = None
            self.log.clear()
            self.append_text("[conversación nueva]\n")

        elif cmd == "/recuerda":
            if not arg:
                self.reply(text, "Dime qué quieres que recuerde. Ejemplo: /recuerda me llamo Alex")
            else:
                self.save_note(text, arg)

        elif cmd == "/si":
            if self.pending_note is None:
                self.reply(text, "No hay ninguna nota pendiente.")
            else:
                note, self.pending_note = self.pending_note, None
                self.save_note(text, note)

        elif cmd == "/no":
            if self.pending_note is None:
                self.reply(text, "No hay ninguna nota pendiente.")
            else:
                self.pending_note = None
                self.reply(text, "Vale, no la anoto.")

        elif cmd == "/memoria":
            memory = load_memory()
            if memory:
                lines = "\n".join(f"  {i}. {m}" for i, m in enumerate(memory, 1))
                self.reply(text, f"Lo que tengo anotado:\n{lines}")
            else:
                self.reply(text, "La libreta está vacía. Usa /recuerda para añadir algo.")

        elif cmd == "/olvida":
            memory = load_memory()
            try:
                if arg.lower() == "todo":
                    write_json(MEMORY_FILE, [])
                    self.reply(text, "Libreta vaciada.")
                elif arg.isdigit() and 1 <= int(arg) <= len(memory):
                    removed = memory.pop(int(arg) - 1)
                    write_json(MEMORY_FILE, memory)
                    self.reply(text, f"Borrado: {removed}")
                else:
                    self.reply(text, "Usa /olvida N (número de la nota, míralo con /memoria) o /olvida todo.")
            except OSError as e:
                self.reply(text, f"[no he podido actualizar la libreta: {e}]")

        elif cmd == "/modelo":
            self.change_model(text, arg)

        elif cmd == "/estilo":
            self.change_style(text, arg)

        elif cmd == "/proveedor":
            self.manage_provider(text, arg)

        elif cmd == "/diagnostico":
            try:
                path = save_diagnostic()
                self.reply(text, f"Informe guardado en {path}\nNo lleva claves, conversaciones ni notas.")
            except OSError as e:
                self.reply(text, f"[no he podido guardar el informe: {e}]")

        else:
            return False
        return True

    def save_note(self, text, note):
        try:
            count = add_memory(note)
            self.reply(text, f"Anotado ({count}): {note}")
        except (ValueError, OSError) as e:
            self.reply(text, f"[no he podido anotarlo: {e}]")

    def change_model(self, text, name):
        info = active_provider()
        if info is not None:   # con una API el modelo es un identificador del proveedor
            if not name:
                self.reply(text, f"Proveedor: {info['name']}  ·  modelo: {info['model']}\n"
                                 "Cambia con /modelo identificador")
            else:
                set_provider_model(name)
                self.reply(text, f"Ahora uso {name} en {info['name']}.")
            return
        try:
            names = list_models()
        except Exception as e:
            self.reply(text, f"[no puedo hablar con Ollama: {e}]")
            return
        current = resolve_model(CONFIG["model"], names)
        if not name:
            lines = "\n".join(f"  {'*' if n == current else ' '} {n}" for n in names) or "  (ninguno)"
            self.reply(text, f"Modelo actual: {CONFIG['model']}\nInstalados:\n{lines}\n"
                             "Cambia con /modelo nombre")
            return
        if resolve_model(name, names) is None:
            self.reply(text, f"No tengo instalado «{name}». Mira la lista con /modelo.")
            return
        CONFIG["model"] = name
        saved = save_config()
        threading.Thread(target=warmup, daemon=True).start()
        extra = " (guardado en config.json)" if saved else " (solo hasta cerrar la app)"
        self.reply(text, f"Ahora hablo con {name}{extra}.")

    def change_style(self, text, name):
        if not name:
            current = resolve_style(CONFIG.get("style")) or "neutral"
            lines = "\n".join(f"  {'*' if n == current else ' '} {n}: {desc}"
                              for n, (desc, _) in STYLES.items())
            self.reply(text, f"Estilo actual: {current}\n{lines}\nCambia con /estilo nombre")
            return
        style = resolve_style(name)
        if style is None:
            self.reply(text, f"No conozco el estilo «{name}». Mira la lista con /estilo.")
            return
        CONFIG["style"] = style
        saved = save_config()
        extra = "" if saved else " (solo hasta cerrar la app)"
        self.reply(text, f"Estilo: {style}. Se nota desde la próxima respuesta{extra}.")

    PROVEEDOR_AYUDA = (
        "Proveedores de API (compatibles con OpenAI):\n"
        "  /proveedor añadir nombre preset|https://... modelo\n"
        "  /proveedor clave nombre CLAVE   (también vale la variable CAPRI_KEY_NOMBRE)\n"
        "  /proveedor usar nombre   ·   /proveedor usar local\n"
        "  /proveedor quitar nombre\n"
        "Presets: " + ", ".join(capri_api.PRESETS) + "\n"
        "Con una API, tus mensajes, la libreta y los resultados de las herramientas "
        "se envían a ese proveedor."
    )

    def manage_provider(self, text, arg):
        parts = arg.split()
        action = parts[0].lower() if parts else ""
        info = active_provider()

        if not action:
            names = provider_names()
            lines = "\n".join(f"  {'*' if info and n == info['name'] else ' '} {n}" for n in names)
            current = f"{info['name']} ({info['model']})" if info else "local (Ollama)"
            saved = f"Guardados:\n{lines}\n" if names else ""
            self.reply(text, f"En uso: {current}\n{saved}{self.PROVEEDOR_AYUDA}")

        elif action in ("añadir", "anadir") and len(parts) >= 4:
            try:
                url = add_provider(parts[1], parts[2], " ".join(parts[3:]))
            except ValueError as e:
                self.reply(text, f"[no he podido añadirlo: {e}]")
                return
            self.reply(text, f"Guardado «{parts[1]}» ({url}). Pon su clave con /proveedor clave "
                             f"{parts[1]} CLAVE y actívalo con /proveedor usar {parts[1]}.")

        elif action == "clave" and len(parts) == 3:
            masked = f"/proveedor clave {parts[1]} ****"   # la clave no se escribe en el chat
            if parts[1] not in provider_names():
                self.reply(masked, f"No tengo un proveedor llamado «{parts[1]}».")
                return
            try:
                set_api_key(parts[1], parts[2])
                self.reply(masked, "Clave guardada en secrets.json (no se sube a git).")
            except OSError as e:
                self.reply(masked, f"[no he podido guardar la clave: {e}]")

        elif action == "usar" and len(parts) == 2:
            try:
                set_provider(parts[1])
            except KeyError:
                self.reply(text, f"No tengo un proveedor llamado «{parts[1]}». Mira /proveedor.")
                return
            if parts[1] == "local":
                threading.Thread(target=warmup, daemon=True).start()
                self.reply(text, "Vuelvo a Ollama: todo se queda en tu PC.")
            else:
                self.reply(text, f"Ahora uso {parts[1]}. Desde ahora tus mensajes, la libreta y los "
                                 "resultados de las herramientas se envían a ese proveedor.")

        elif action == "quitar" and len(parts) == 2:
            try:
                remove_provider(parts[1])
            except KeyError:
                self.reply(text, f"No tengo un proveedor llamado «{parts[1]}».")
                return
            self.reply(text, f"Proveedor «{parts[1]}» borrado, con su clave.")

        else:
            shown = "/proveedor clave ****" if action == "clave" else text   # nunca se muestra una clave
            self.reply(shown, self.PROVEEDOR_AYUDA)

    # --- fuentes ----------------------------------------------------------
    def asks_sources(self, text):
        t = text.lower()
        if t.startswith(CONFIG["sources_command"]):
            return True
        # Frase corta pidiendo la referencia, solo si hay una búsqueda previa
        return bool(self.last_sources) and len(t.split()) <= 8 and any(
            w in t for w in ("fuente", "referencia", "enlace", "link")
        )

    def show_sources(self, text):
        self.append_text(f"\n> {text}\n\n")
        if not self.last_sources:
            self.append_text("(Todavía no he consultado nada en esta sesión.)\n")
            return
        lines = "\n".join(
            f"  [{i}] {title[:70]}\n      {url}"
            for i, (title, url) in enumerate(self.last_sources, 1)
        )
        self.append_text(f"Fuentes de la última consulta ({self.last_query}):\n{lines}\n")

    def on_sources(self, query, sources):
        self.last_query = query
        self.last_sources = sources

    def on_busy(self, message):
        self.input.setPlaceholderText(message)

    def on_note(self, note):
        self.pending_note = note
        self.append_text(f"[¿Anoto «{note}» en la libreta? Escribe /si o /no]\n")

    # --- flujo del chat ---------------------------------------------------
    def send(self):
        text = self.input.text().strip()
        if not text or self.worker is not None:
            return

        if self.asks_sources(text):
            self.input.clear()
            self.show_sources(text)
            return

        if text.startswith("/") and self.handle_command(text):
            self.input.clear()
            return

        action = question = None
        low = text.lower()
        search_prefix = CONFIG["search_command"] + " "
        if low.startswith(search_prefix):
            query = text[len(search_prefix):].strip()
            if not query:
                return
            action, question = ("search", query), query
        elif low == "/tiempo" or low.startswith("/tiempo "):
            place = text[len("/tiempo"):].strip()
            action = ("weather", place)
            question = f"¿Qué tiempo hace en {place}?" if place else "¿Qué tiempo hace hoy?"

        self.pending_note = None
        self.input.clear()
        self.input.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.stop_requested = False

        self.history.append({"role": "user", "content": text})
        self.append_text(f"\n> {text}\n\nCapri: ")

        recent = self.history[-CONFIG["max_messages"]:]
        while recent and recent[0]["role"] != "user":   # siempre empieza por un mensaje tuyo
            recent = recent[1:]
        self.worker = ChatWorker(recent, action, question)
        self.worker.status.connect(self.append_text)
        self.worker.busy.connect(self.on_busy)
        self.worker.sources.connect(self.on_sources)
        self.worker.token.connect(self.append_text)
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.worker.note.connect(self.on_note)
        self.worker.finished.connect(self.finish_turn)  # se emite cuando el hilo ya acabó
        self.worker.start()

    def stop(self):
        if self.worker is not None:
            self.stop_requested = True
            self.stop_button.setEnabled(False)
            self.worker.requestInterruption()

    def on_done(self, full):
        if full.strip():
            self.history.append({"role": "assistant", "content": full})
            self.save_history()
        else:
            self.history.pop()  # no hubo respuesta: quitamos tu mensaje para no desordenar
        self.append_text(" [parada]\n" if self.stop_requested else "\n")

    def on_failed(self, error):
        self.history.pop()  # quitamos tu último mensaje para no desordenar el historial
        self.append_text(f"\n[error: {error}]\n")

    def finish_turn(self):
        """Se llama cuando el hilo ha terminado de verdad (señal finished)."""
        worker = self.worker
        self.worker = None
        if worker is not None:
            worker.wait()
            worker.deleteLater()
        self.stop_button.setEnabled(False)
        self.input.setPlaceholderText(PLACEHOLDER)
        self.input.setEnabled(True)
        self.input.setFocus()

    def closeEvent(self, event):
        if self.worker is not None:
            self.worker.requestInterruption()
            self.worker.wait(3000)
        event.accept()


def load_icon():
    """Icono de la app: capri.ico (varios tamaños) o capri.png, junto a chat.py."""
    for name in ("capri.ico", "capri.png"):
        path = BASE / name
        if path.exists():
            icon = QIcon(str(path))
            if icon.availableSizes():
                return icon
    return QIcon()


if __name__ == "__main__":
    # En Windows, sin una identidad propia la barra de tareas agrupa la ventana
    # bajo el icono de Python (pythonw.exe) en vez de usar el de Capri.
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("capri.desktop.assistant")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setWindowIcon(load_icon())
    window = ChatWindow()
    window.show()
    sys.exit(app.exec())
