"""Pruebas de la ventana (modo offscreen) con un Ollama y unas herramientas simulados."""

import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests import helpers  # noqa: F401

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

import capri_core as core

if QApplication is not None:
    import chat


def fake_chat(**kwargs):
    """Ollama simulado: respuestas en streaming y clasificadores (router y notas)."""
    if kwargs.get("stream"):
        FakeOllama.stream_calls.append(kwargs)

        def gen():
            for piece in FakeOllama.pieces:
                time.sleep(FakeOllama.delay)
                yield {"message": {"content": piece}}
        return gen()

    system = kwargs["messages"][0]["content"]
    text = kwargs["messages"][-1]["content"].rsplit("Mensaje:", 1)[-1].lower()
    if system.startswith("Eres un extractor"):
        return {"message": {"content": "NOTA: Se llama Alex" if "me llamo" in text else "NADA"}}
    if "roto" in text:
        raise RuntimeError("clasificador caído")
    if "tiempo" in text:
        return {"message": {"content": "CLIMA:"}}
    if "gta" in text:
        return {"message": {"content": "BUSCAR: gta vi fecha lanzamiento"}}
    return {"message": {"content": "NO"}}


class FakeOllama:
    stream_calls = []
    pieces = ["Respuesta ", "de ", "prueba"]
    delay = 0.01


@unittest.skipIf(QApplication is None, "PySide6 no está instalado")
class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        FakeOllama.stream_calls = []
        FakeOllama.pieces = ["Respuesta ", "de ", "prueba"]
        FakeOllama.delay = 0.01
        for path in (core.HISTORY_FILE, core.MEMORY_FILE):
            core.write_json(path, [])
        patches = [
            mock.patch("ollama.chat", side_effect=fake_chat),
            mock.patch("ollama.generate"),
            mock.patch("ollama.list", return_value=SimpleNamespace(models=[
                SimpleNamespace(model="capri:latest"), SimpleNamespace(model="gemma3:4b")])),
            mock.patch.dict(core.CONFIG, {"city": "", "model": "capri", "auto_search": True,
                                          "suggest_notes": True}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.window = chat.ChatWindow()
        self.addCleanup(self.window.close)

    # --- ayudas -----------------------------------------------------------
    def wait_for(self, cond, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            self.app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False

    def say(self, text):
        self.window.input.setText(text)
        self.window.send()
        self.assertTrue(self.wait_for(lambda: self.window.worker is None), "el hilo no terminó")
        self.app.processEvents()

    def log(self):
        return self.window.log.toPlainText()

    def last_prompt(self):
        return FakeOllama.stream_calls[-1]["messages"][-1]["content"]

    # --- pruebas ----------------------------------------------------------
    def test_charla_normal(self):
        self.say("hola, qué tal")
        self.assertIn("Capri: Respuesta de prueba", self.log())
        self.assertEqual([m["role"] for m in self.window.history], ["user", "assistant"])
        self.assertTrue(self.window.input.isEnabled())
        self.assertFalse(self.window.stop_button.isEnabled())
        self.assertEqual(core.load_history()[-1]["content"], "Respuesta de prueba")

    def test_la_hora_viaja_pero_no_se_guarda(self):
        self.say("hola, qué tal")
        self.assertIn("Dato del sistema", self.last_prompt())
        self.assertEqual(self.window.history[0]["content"], "hola, qué tal")

    def test_clima_automatico_usa_la_ciudad_de_config(self):
        core.CONFIG["city"] = "Fuenlabrada"
        with mock.patch.object(chat, "get_weather", return_value="Tiempo en Fuenlabrada. Ahora: 18 °C") as gw:
            self.say("qué tiempo hace hoy")
        gw.assert_called_once_with("Fuenlabrada")
        self.assertIn("Datos meteorológicos reales", self.last_prompt())
        self.assertIn("18 °C", self.last_prompt())
        self.assertEqual(self.window.history[0]["content"], "qué tiempo hace hoy")   # sin el contexto
        self.assertEqual(self.window.last_sources[0][0], "Open-Meteo")

    def test_clima_sin_ciudad_no_llama_al_modelo(self):
        with mock.patch.object(chat, "get_weather") as gw:
            self.say("qué tiempo hace hoy")
        gw.assert_not_called()
        self.assertIn("¿de qué ciudad?", self.log())
        self.assertEqual(FakeOllama.stream_calls, [])
        self.assertEqual(self.window.history, [])

    def test_clima_fallo_de_red(self):
        core.CONFIG["city"] = "Fuenlabrada"
        with mock.patch.object(chat, "get_weather", side_effect=OSError("sin red")):
            self.say("qué tiempo hace hoy")
        self.assertIn("no he podido consultar el tiempo: sin red", self.log())
        self.assertEqual(FakeOllama.stream_calls, [])
        self.assertEqual(self.window.history, [])

    def test_comando_tiempo_con_ciudad(self):
        with mock.patch.object(chat, "get_weather", return_value="Tiempo en Sevilla.") as gw:
            self.say("/tiempo Sevilla")
        gw.assert_called_once_with("Sevilla")
        self.assertIn("Pregunta del usuario: ¿Qué tiempo hace en Sevilla?", self.last_prompt())

    def test_busqueda_automatica_y_fuentes(self):
        results = [{"title": "Rockstar", "href": "https://r.example", "body": "19 de noviembre"}]
        with mock.patch.object(chat, "web_search", return_value=results) as ws:
            self.say("cuándo sale el gta 6")
        ws.assert_called_once_with("gta vi fecha lanzamiento")
        self.assertIn("19 de noviembre", self.last_prompt())
        self.say("dame las fuentes")
        self.assertIn("https://r.example", self.log())

    def test_busqueda_sin_resultados_no_inventa(self):
        with mock.patch.object(chat, "web_search", return_value=[]):
            self.say("/buscar algo rarísimo")
        self.assertIn("no he encontrado resultados", self.log())
        self.assertEqual(FakeOllama.stream_calls, [])
        self.assertEqual(self.window.history, [])

    def test_clasificador_caido_responde_igual(self):
        self.say("esto está roto")
        self.assertIn("Capri: Respuesta de prueba", self.log())

    def test_sugerencia_de_nota_aceptar(self):
        self.say("me llamo Alex y vivo en Madrid")
        self.assertEqual(self.window.pending_note, "Se llama Alex")
        self.assertIn("¿Anoto «Se llama Alex»", self.log())
        self.say("/si")
        self.assertEqual(core.load_memory(), ["Se llama Alex"])
        self.assertIsNone(self.window.pending_note)

    def test_sugerencia_de_nota_rechazar(self):
        self.say("me llamo Alex y vivo en Madrid")
        self.say("/no")
        self.assertEqual(core.load_memory(), [])
        self.assertIn("no la anoto", self.log())

    def test_no_sugiere_notas_si_esta_desactivado(self):
        core.CONFIG["suggest_notes"] = False
        self.say("me llamo Alex y vivo en Madrid")
        self.assertIsNone(self.window.pending_note)

    def test_nota_pendiente_se_descarta_al_seguir_hablando(self):
        self.say("me llamo Alex y vivo en Madrid")
        self.say("cuéntame un chiste")
        self.assertIsNone(self.window.pending_note)

    def test_comandos_de_libreta(self):
        self.say("/recuerda me gusta el synthwave")
        self.say("/memoria")
        self.assertIn("1. me gusta el synthwave", self.log())
        self.say("/olvida 1")
        self.assertEqual(core.load_memory(), [])

    def test_modelo_listar_y_cambiar(self):
        self.say("/modelo")
        self.assertIn("* capri:latest", self.log())
        self.say("/modelo gemma3:4b")
        self.assertEqual(core.CONFIG["model"], "gemma3:4b")
        self.say("hola")
        self.assertEqual(FakeOllama.stream_calls[-1]["model"], "gemma3:4b")
        self.say("/modelo inventado")
        self.assertIn("No tengo instalado «inventado»", self.log())
        self.assertEqual(core.CONFIG["model"], "gemma3:4b")

    def test_nueva_conversacion_conserva_la_libreta(self):
        self.say("/recuerda algo")
        self.say("hola")
        self.say("/nueva")
        self.assertEqual(self.window.history, [])
        self.assertEqual(core.load_memory(), ["algo"])

    def test_parar_guarda_lo_dicho(self):
        FakeOllama.pieces = ["uno "] * 200
        FakeOllama.delay = 0.02
        self.window.input.setText("hola")
        self.window.send()
        self.assertTrue(self.wait_for(lambda: "uno" in self.log()))
        self.window.stop()
        self.assertTrue(self.wait_for(lambda: self.window.worker is None))
        self.app.processEvents()
        self.assertIn("[parada]", self.log())
        self.assertEqual(self.window.history[-1]["role"], "assistant")
        self.assertLess(len(self.window.history[-1]["content"]), 200 * 4)

    def test_ollama_apagado_muestra_error_y_no_ensucia_el_historial(self):
        def boom(**kwargs):
            if kwargs.get("stream"):
                raise ConnectionError("Ollama no responde")
            return {"message": {"content": "NO"}}
        with mock.patch("ollama.chat", side_effect=boom):
            self.say("hola")
        self.assertIn("[error: Ollama no responde]", self.log())
        self.assertEqual(self.window.history, [])
        self.assertTrue(self.window.input.isEnabled())

    def test_historial_se_restaura_al_abrir(self):
        self.say("hola")
        again = chat.ChatWindow()
        self.addCleanup(again.close)
        self.assertIn("conversación anterior restaurada", again.log.toPlainText())

    def test_estilo_listar_y_cambiar(self):
        self.say("/estilo")
        self.assertIn("Estilo actual: neutral", self.log())
        self.say("/estilo descarado")
        self.assertEqual(core.CONFIG["style"], "descarado")
        self.say("hola")
        self.assertIn("descarado", self.last_prompt())
        self.say("/estilo inventado")
        self.assertIn("No conozco el estilo «inventado»", self.log())
        self.assertEqual(core.CONFIG["style"], "descarado")

    def test_proveedor_de_api_de_principio_a_fin(self):
        self.addCleanup(lambda: core.write_json(core.SECRETS_FILE, {}))
        self.say("/proveedor añadir or openrouter qwen/qwen3-8b")
        self.assertIn("Guardado «or»", self.log())
        self.say("/proveedor clave or sk-SECRETA")
        self.assertNotIn("sk-SECRETA", self.log())   # la clave no se escribe en el chat
        self.assertEqual(core.get_api_key("or"), "sk-SECRETA")
        self.say("/proveedor usar or")
        self.assertIn("se envían a ese proveedor", self.log())
        with mock.patch("capri_api.chat_stream", return_value=iter(["Hola ", "API"])) as cs:
            self.say("hola")
        self.assertIn("Capri: Hola API", self.log())
        self.assertEqual(FakeOllama.stream_calls, [])   # Ollama no genera la respuesta
        self.assertEqual(cs.call_args.args[1], "qwen/qwen3-8b")
        self.say("/proveedor usar local")
        self.say("hola otra vez")
        self.assertEqual(len(FakeOllama.stream_calls), 1)

    def test_diagnostico(self):
        self.say("/diagnostico")
        self.assertIn("Informe guardado en", self.log())
        self.assertTrue(list(core.DIAG_DIR.glob("diagnostico-*.txt")))

    def test_icono(self):
        with mock.patch.object(chat, "BASE", helpers.ROOT):   # la carpeta real con capri.ico
            self.assertFalse(chat.load_icon().isNull())
        with mock.patch.object(chat, "BASE", helpers.ROOT / "tests"):   # sin icono: no falla
            self.assertTrue(chat.load_icon().isNull())


if __name__ == "__main__":
    unittest.main()
