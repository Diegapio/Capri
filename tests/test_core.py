"""Pruebas de capri_core (sin interfaz y sin necesidad de tener Ollama encendido)."""

import json
import re
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from tests import helpers  # noqa: F401  (fija CAPRI_HOME antes de importar capri_core)

import capri_core as core


def fake_reply(text):
    return {"message": {"content": text}}


class QueryTests(unittest.TestCase):
    def test_clean_query_quita_signos(self):
        self.assertEqual(core.clean_query('¿qué significa "choom"?'), "qué significa choom")

    def test_keywords_quita_palabras_vacias(self):
        self.assertEqual(
            core.keywords("qué significa choom cuando hablan personajes de cyberpunk"),
            "significa choom personajes cyberpunk",
        )


class TimeAndNotesTests(unittest.TestCase):
    def test_now_text_formato(self):
        self.assertRegex(
            core.now_text(),
            r"^(lunes|martes|miércoles|jueves|viernes|sábado|domingo) \d{1,2} de [a-zé]+ de \d{4}, \d\d:\d\d$",
        )

    def test_system_note_incluye_libreta_y_ciudad(self):
        with mock.patch.object(core, "load_memory", return_value=["Se llama Alex"]), \
             mock.patch.dict(core.CONFIG, {"city": "Fuenlabrada, Madrid"}):
            note = core.system_note()
        self.assertIn("Se llama Alex", note)
        self.assertIn("Fuenlabrada, Madrid", note)

    def test_libreta_limite_y_persistencia(self):
        core.write_json(core.MEMORY_FILE, [])
        self.assertEqual(core.add_memory("uno"), 1)
        self.assertEqual(core.load_memory(), ["uno"])
        core.write_json(core.MEMORY_FILE, ["x"] * core.MAX_MEMORY_ITEMS)
        with self.assertRaises(ValueError):
            core.add_memory("de más")
        core.write_json(core.MEMORY_FILE, [])

    def test_historial_descarta_basura(self):
        core.write_json(core.HISTORY_FILE, [
            {"role": "user", "content": "hola"},
            {"role": "system", "content": "no"},
            {"role": "assistant", "content": 5},
            "texto suelto",
            {"role": "assistant", "content": "qué tal"},
        ])
        self.assertEqual([m["content"] for m in core.load_history()], ["hola", "qué tal"])
        core.write_json(core.HISTORY_FILE, [])


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def install_ddgs(self, fail_if):
        calls = self.calls

        class DDGS:
            def text(self, q, region=None, max_results=5):
                calls.append((q, region))
                if fail_if(q, region):
                    raise Exception("No results found.")
                return [{"title": "T", "href": "https://x", "body": "b"}]

        module = types.ModuleType("ddgs")
        module.DDGS = DDGS
        return mock.patch.dict(sys.modules, {"ddgs": module})

    def test_reintenta_con_variantes(self):
        with self.install_ddgs(lambda q, r: r == "es-es" or len(q.split()) > 5):
            results = core.web_search("qué significa choom cuando hablan personajes de cyberpunk")
        self.assertEqual(len(results), 1)
        self.assertEqual(self.calls[-1], ("significa choom personajes cyberpunk", "wt-wt"))

    def test_si_todo_falla_lanza_error(self):
        with self.install_ddgs(lambda q, r: True):
            with self.assertRaises(Exception):
                core.web_search("nada de nada")

    def test_contexto_sin_resultados_no_inventa(self):
        self.assertIn("no inventes", core.build_context("x", []))


GEO = {"results": [
    {"name": "Fuenlabrada", "latitude": 40.28, "longitude": -3.79, "admin1": "Madrid", "country": "España"},
]}
FORECAST = {
    "current": {"temperature_2m": 18.4, "apparent_temperature": 17.2, "relative_humidity_2m": 60,
                "precipitation": 0.0, "weather_code": 3, "wind_speed_10m": 12.3},
    "daily": {"time": ["2026-11-10", "2026-11-11", "2026-11-12"],
              "weather_code": [3, 61, 0],
              "temperature_2m_max": [19.1, 15.0, 17.6],
              "temperature_2m_min": [9.2, 8.8, 7.1],
              "precipitation_probability_max": [10, 80, 0]},
}


class WeatherTests(unittest.TestCase):
    def fake_get(self, url, params, timeout=8):
        self.last_params = params
        return GEO if "geocoding" in url else FORECAST

    def test_formato_del_tiempo(self):
        with mock.patch.object(core, "_get_json", side_effect=self.fake_get):
            text = core.get_weather("Fuenlabrada, Madrid")
        self.assertIn("Fuenlabrada (Madrid, España)", text)
        self.assertIn("18 °C", text)
        self.assertIn("nublado", text)
        self.assertIn("Mañana: mínima 9 °C, máxima 15 °C, lluvia ligera, probabilidad de lluvia 80 %", text)
        self.assertIn("Jueves", text)   # 2026-11-12 es jueves

    def test_usa_la_ciudad_de_config(self):
        with mock.patch.dict(core.CONFIG, {"city": "Fuenlabrada"}), \
             mock.patch.object(core, "_get_json", side_effect=self.fake_get):
            self.assertIn("Fuenlabrada", core.get_weather(""))

    def test_sin_ciudad_falla_con_mensaje(self):
        with mock.patch.dict(core.CONFIG, {"city": ""}):
            with self.assertRaises(LookupError):
                core.get_weather("")

    def test_lugar_inexistente(self):
        with mock.patch.object(core, "_get_json", return_value={}):
            with self.assertRaises(LookupError):
                core.get_weather("Zzzzzz")

    def test_pista_de_provincia_elige_bien(self):
        geo = {"results": [
            {"name": "Santiago", "latitude": 1, "longitude": 1, "admin1": "Chile", "country": "Chile"},
            {"name": "Santiago", "latitude": 2, "longitude": 2, "admin1": "Galicia", "country": "España"},
        ]}
        with mock.patch.object(core, "_get_json", return_value=geo):
            self.assertEqual(core.geocode("Santiago, Galicia")["latitude"], 2)


class RouterTests(unittest.TestCase):
    def decide(self, answer, text="algo"):
        messages = [{"role": "user", "content": text}]
        with mock.patch.object(core.ollama, "chat", return_value=fake_reply(answer)):
            return core.decide_action(messages)

    def test_no(self):
        self.assertIsNone(self.decide("NO"))

    def test_buscar(self):
        self.assertEqual(self.decide("BUSCAR: precio RTX 4060\nblabla"), ("search", "precio RTX 4060"))

    def test_buscar_sin_consulta_usa_el_mensaje(self):
        self.assertEqual(self.decide("BUSCAR:", "cuándo sale GTA VI?"), ("search", "cuándo sale GTA VI"))

    def test_clima_con_y_sin_lugar(self):
        self.assertEqual(self.decide("CLIMA: Sevilla"), ("weather", "Sevilla"))
        self.assertEqual(self.decide("CLIMA:"), ("weather", ""))
        self.assertEqual(self.decide("CLIMA: hoy"), ("weather", ""))   # "hoy" no es un lugar

    def test_respuesta_rara_no_busca(self):
        self.assertIsNone(self.decide("Bah, qué pregunta"))

    def test_error_del_modelo_no_busca(self):
        messages = [{"role": "user", "content": "hola"}]
        with mock.patch.object(core.ollama, "chat", side_effect=RuntimeError("caído")):
            self.assertIsNone(core.decide_action(messages))

    def test_el_clasificador_ignora_la_personalidad(self):
        messages = [{"role": "user", "content": "hola"}]
        with mock.patch.object(core.ollama, "chat", return_value=fake_reply("NO")) as chat:
            core.decide_action(messages)
        kwargs = chat.call_args.kwargs
        self.assertEqual(kwargs["messages"][0]["role"], "system")
        self.assertEqual(kwargs["options"]["temperature"], 0)

    def test_pregunta_de_seguimiento_lleva_contexto(self):
        messages = [
            {"role": "user", "content": "qué tiempo hace en Sevilla"},
            {"role": "assistant", "content": "Sol y 25 grados"},
            {"role": "user", "content": "y mañana?"},
        ]
        with mock.patch.object(core.ollama, "chat", return_value=fake_reply("CLIMA: Sevilla")) as chat:
            core.decide_action(messages)
        self.assertIn("Sevilla", chat.call_args.kwargs["messages"][1]["content"])


class NoteTests(unittest.TestCase):
    def extract(self, answer, existing=()):
        with mock.patch.object(core.ollama, "chat", return_value=fake_reply(answer)):
            return core.extract_note("me llamo Alex y vivo en Madrid", existing)

    def test_filtro_barato(self):
        self.assertTrue(core.maybe_personal("me llamo Alex y estudio informática"))
        self.assertFalse(core.maybe_personal("qué tiempo hace hoy en Madrid"))
        self.assertFalse(core.maybe_personal("/recuerda me llamo Alex"))
        self.assertFalse(core.maybe_personal("tengo"))   # demasiado corto

    def test_propone_nota(self):
        self.assertEqual(self.extract("NOTA: Se llama Alex"), "Se llama Alex")

    def test_nada(self):
        self.assertIsNone(self.extract("NADA"))

    def test_no_repite_lo_ya_anotado(self):
        self.assertIsNone(self.extract("NOTA: Se llama Alex", existing=["Se llama Alex"]))

    def test_descarta_notas_absurdas(self):
        self.assertIsNone(self.extract("NOTA: " + "x" * 300))


class ModelTests(unittest.TestCase):
    def test_lista_con_librería_nueva(self):
        response = SimpleNamespace(models=[SimpleNamespace(model="capri:latest"), SimpleNamespace(model="gemma3:4b")])
        with mock.patch.object(core.ollama, "list", return_value=response):
            self.assertEqual(core.list_models(), ["capri:latest", "gemma3:4b"])

    def test_lista_con_librería_antigua(self):
        response = {"models": [{"name": "gemma3:4b"}, {"model": "capri:latest"}]}
        with mock.patch.object(core.ollama, "list", return_value=response):
            self.assertEqual(core.list_models(), ["capri:latest", "gemma3:4b"])

    def test_resolver_nombre_sin_etiqueta(self):
        names = ["capri:latest", "gemma3:4b"]
        self.assertEqual(core.resolve_model("capri", names), "capri:latest")
        self.assertEqual(core.resolve_model("gemma3:4b", names), "gemma3:4b")
        self.assertIsNone(core.resolve_model("otro", names))


class ConfigTests(unittest.TestCase):
    def test_config_se_crea_con_valores_por_defecto(self):
        data = json.loads(core.CONFIG_FILE.read_text(encoding="utf-8"))
        for key in core.DEFAULT_CONFIG:
            self.assertIn(key, data)

    def test_guardar_config(self):
        with mock.patch.dict(core.CONFIG, {"model": "otro"}):
            self.assertTrue(core.save_config())
            self.assertEqual(json.loads(core.CONFIG_FILE.read_text(encoding="utf-8"))["model"], "otro")
        core.save_config()


if __name__ == "__main__":
    unittest.main()
