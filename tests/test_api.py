"""Pruebas de capri_api y de lo que capri_core añade en 0.3.0 (proveedores, estilos, diagnóstico).

No necesitan red, ni Ollama encendido, ni ventana.
"""

import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from tests import helpers  # noqa: F401  (fija CAPRI_HOME antes de importar capri_core)

import capri_api
import capri_core as core


class FakeResponse(io.BytesIO):
    """Respuesta HTTP simulada: iterable por líneas y usable con 'with'."""

    def __init__(self, lines):
        super().__init__("".join(line + "\n" for line in lines).encode("utf-8"))


def sse(piece):
    return "data: " + json.dumps({"choices": [{"delta": {"content": piece}}]})


class UrlTests(unittest.TestCase):
    def test_https_valida(self):
        self.assertEqual(capri_api.validate_base_url("https://openrouter.ai/api/v1/"),
                         "https://openrouter.ai/api/v1")

    def test_http_solo_en_este_pc(self):
        self.assertEqual(capri_api.validate_base_url("http://127.0.0.1:13305/api/v1"),
                         "http://127.0.0.1:13305/api/v1")
        with self.assertRaises(ValueError):
            capri_api.validate_base_url("http://ejemplo.com/v1")

    def test_basura(self):
        for bad in ("", "openrouter", "ftp://x.com", "https://"):
            with self.assertRaises(ValueError):
                capri_api.validate_base_url(bad)


class StreamTests(unittest.TestCase):
    def run_stream(self, lines, key="sk-secreta"):
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse(lines)) as uo:
            pieces = list(capri_api.chat_stream("https://api.ejemplo.com/v1", "m", [], key=key))
        return pieces, uo

    def test_junta_los_trozos_y_envia_la_clave(self):
        pieces, uo = self.run_stream([sse("Ho"), "", ": keep-alive", sse("la"), "data: [DONE]", sse("no")])
        self.assertEqual(pieces, ["Ho", "la"])
        request = uo.call_args[0][0]
        self.assertEqual(request.full_url, "https://api.ejemplo.com/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-secreta")
        self.assertTrue(json.loads(request.data)["stream"])

    def test_ignora_lineas_raras(self):
        pieces, _ = self.run_stream(["data: {no es json", 'data: {"choices": []}', sse("ok")])
        self.assertEqual(pieces, ["ok"])

    def test_sin_clave_en_servidor_remoto(self):
        with self.assertRaises(capri_api.ApiError):
            list(capri_api.chat_stream("https://api.ejemplo.com/v1", "m", [], key=""))

    def test_servidor_local_no_pide_clave(self):
        with mock.patch("urllib.request.urlopen", return_value=FakeResponse([sse("hi")])) as uo:
            pieces = list(capri_api.chat_stream("http://localhost:13305/api/v1", "m", []))
        self.assertEqual(pieces, ["hi"])
        self.assertIsNone(uo.call_args[0][0].get_header("Authorization"))

    def test_error_http_no_filtra_la_clave(self):
        error = urllib.error.HTTPError("u", 401, "x", {}, io.BytesIO(b'{"error": "clave invalida"}'))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(capri_api.ApiError) as ctx:
                list(capri_api.chat_stream("https://api.ejemplo.com/v1", "m", [], key="sk-secreta"))
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("sk-secreta", str(ctx.exception))

    def test_sin_conexion(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("sin red")):
            with self.assertRaises(capri_api.ApiError) as ctx:
                list(capri_api.chat_stream("https://api.ejemplo.com/v1", "m", [], key="k"))
        self.assertIn("sin red", str(ctx.exception))


class ProviderTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(core.CONFIG, {"provider": "local", "providers": {}, "style": "neutral"})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: core.write_json(core.SECRETS_FILE, {}))
        core.write_json(core.SECRETS_FILE, {})
        os.environ.pop("CAPRI_KEY_OR", None)

    def test_añadir_con_preset_y_activar(self):
        url = core.add_provider("or", "openrouter", "qwen/qwen3-8b")
        self.assertEqual(url, capri_api.PRESETS["openrouter"])
        self.assertIsNone(core.active_provider())   # añadir no activa
        core.set_provider("or")
        self.assertEqual(core.active_provider(),
                         {"name": "or", "base_url": url, "model": "qwen/qwen3-8b"})
        self.assertEqual(core.DEFAULT_CONFIG["providers"], {})   # no se ensucia la plantilla

    def test_nombres_y_urls_invalidos(self):
        for name in ("local", "con espacio", "", "a/b"):
            with self.assertRaises(ValueError):
                core.add_provider(name, "openrouter", "m")
        with self.assertRaises(ValueError):
            core.add_provider("x", "http://ejemplo.com/v1", "m")
        with self.assertRaises(ValueError):
            core.add_provider("x", "openrouter", "")

    def test_usar_uno_inexistente(self):
        with self.assertRaises(KeyError):
            core.set_provider("nada")

    def test_claves(self):
        core.set_api_key("or", "sk-1")
        self.assertEqual(core.get_api_key("or"), "sk-1")
        with mock.patch.dict(os.environ, {"CAPRI_KEY_OR": "sk-env"}):
            self.assertEqual(core.get_api_key("or"), "sk-env")   # el entorno manda
        core.set_api_key("or", "")
        self.assertEqual(core.get_api_key("or"), "")

    def test_quitar_borra_la_clave_y_vuelve_a_local(self):
        core.add_provider("or", "openrouter", "m")
        core.set_api_key("or", "sk-1")
        core.set_provider("or")
        core.remove_provider("or")
        self.assertEqual(core.CONFIG["provider"], "local")
        self.assertEqual(core.get_api_key("or"), "")
        with self.assertRaises(KeyError):
            core.remove_provider("or")

    def test_configuracion_rota_vuelve_a_local(self):
        core.CONFIG["provider"] = "fantasma"
        self.assertIsNone(core.active_provider())

    def test_cambiar_modelo_del_proveedor(self):
        core.add_provider("or", "openrouter", "uno")
        core.set_provider("or")
        core.set_provider_model("dos")
        self.assertEqual(core.active_provider()["model"], "dos")

    def test_chat_stream_local_usa_ollama(self):
        chunks = [{"message": {"content": "a"}}, {"message": {"content": "b"}}]
        with mock.patch.object(core.ollama, "chat", return_value=iter(chunks)) as oc:
            self.assertEqual("".join(core.chat_stream([{"role": "user", "content": "hi"}])), "ab")
        self.assertTrue(oc.call_args.kwargs["stream"])

    def test_chat_stream_con_api_no_toca_ollama(self):
        core.add_provider("or", "openrouter", "m")
        core.set_provider("or")
        core.set_api_key("or", "sk-1")
        with mock.patch.object(core.ollama, "chat") as oc, \
             mock.patch("urllib.request.urlopen", return_value=FakeResponse([sse("x")])):
            self.assertEqual(list(core.chat_stream([])), ["x"])
        oc.assert_not_called()

    def test_warmup_con_api_no_carga_nada(self):
        core.add_provider("or", "openrouter", "m")
        core.set_provider("or")
        with mock.patch.object(core.ollama, "generate") as gen:
            core.warmup()
        gen.assert_not_called()


class StyleTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(core.CONFIG, {"style": "neutral"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_resolver_nombres_y_alias(self):
        self.assertEqual(core.resolve_style("Wild"), "descarado")
        self.assertEqual(core.resolve_style("romántico"), "romantico")
        self.assertEqual(core.resolve_style("business"), "profesional")
        self.assertIsNone(core.resolve_style("inventado"))

    def test_neutral_no_añade_nada(self):
        self.assertNotIn("Estilo de conversación", core.system_note())

    def test_estilo_viaja_en_la_nota(self):
        core.CONFIG["style"] = "profesional"
        self.assertIn("profesional", core.system_note())

    def test_valor_invalido_cae_a_neutral(self):
        core.CONFIG["style"] = "???"
        self.assertEqual(core.style_text(), "")


class DiagnosticTests(unittest.TestCase):
    def test_no_filtra_claves_ni_datos_personales(self):
        with mock.patch.dict(core.CONFIG, {"provider": "local", "providers": {}, "city": "Fuenlabrada"}):
            core.add_provider("or", "openrouter", "m")
            core.set_api_key("or", "sk-MUY-SECRETA")
            self.addCleanup(lambda: core.write_json(core.SECRETS_FILE, {}))
            core.write_json(core.MEMORY_FILE, ["Se llama Alex"])
            self.addCleanup(lambda: core.write_json(core.MEMORY_FILE, []))
            core.write_json(core.HISTORY_FILE, [{"role": "user", "content": "mi secreto"}])
            self.addCleanup(lambda: core.write_json(core.HISTORY_FILE, []))
            with mock.patch.object(core.ollama, "list", side_effect=ConnectionError("apagado")):
                report = core.build_diagnostic()
        for private in ("sk-MUY-SECRETA", "Se llama Alex", "mi secreto", "Fuenlabrada"):
            self.assertNotIn(private, report)
        self.assertIn("clave: sí", report)
        self.assertIn("notas en la libreta: 1", report)
        self.assertIn("no responde (ConnectionError)", report)

    def test_se_guarda_en_la_carpeta_de_informes(self):
        with mock.patch.object(core.ollama, "list", side_effect=ConnectionError("apagado")):
            path = core.save_diagnostic()
        self.assertEqual(path.parent, core.DIAG_DIR)
        self.assertIn("Capri " + core.__version__, path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
