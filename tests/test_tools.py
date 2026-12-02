"""Pruebas de las herramientas para probar modelos."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests import helpers  # noqa: F401

from herramientas import comparar, variante


class VarianteTests(unittest.TestCase):
    def test_solo_cambia_la_linea_from(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "Modelfile"
            src.write_text('FROM gemma3:4b\nPARAMETER temperature 0.7\nSYSTEM """\nHola ñ á\n"""\n', encoding="utf-8")
            out = variante.make_modelfile("gemma3:12b", "capri12b", source=src)
            data = out.read_bytes()
        self.assertEqual(out.name, "Modelfile.capri12b")
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"), "no debe llevar BOM")
        self.assertNotIn(b"\r\n", data)
        text = data.decode("utf-8")
        self.assertTrue(text.startswith("FROM gemma3:12b\n"))
        self.assertIn("PARAMETER temperature 0.7", text)
        self.assertIn("Hola ñ á", text)

    def test_sin_from_da_error(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "Modelfile"
            src.write_text("PARAMETER temperature 0.7\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                variante.make_modelfile("x", "y", source=src)

    def test_el_modelfile_real_tiene_from(self):
        with tempfile.TemporaryDirectory() as d:
            out = variante.make_modelfile("otro:1b", "prueba", target_dir=d)
            self.assertTrue(out.read_text(encoding="utf-8").startswith("FROM otro:1b"))


class CompararTests(unittest.TestCase):
    def test_informe(self):
        def fake_ask(model, prompt):
            return (f"{model} dice hola\nsegunda línea", 2.0, 30.0 if model == "a" else None)

        report = comparar.compare(["a", "b"], ["frase uno", "frase dos"], ask_fn=fake_ask, log=lambda *_: None)
        self.assertIn("| a | 2.0 | 30.0 |", report)
        self.assertIn("| b | 2.0 | ? |", report)
        self.assertIn("## frase uno", report)
        self.assertIn("> a dice hola\n> segunda línea", report)

    def test_un_error_no_rompe_el_informe(self):
        def fake_ask(model, prompt):
            raise RuntimeError("modelo no existe")

        report = comparar.compare(["a"], ["hola"], ask_fn=fake_ask, log=lambda *_: None)
        self.assertIn("[error: modelo no existe]", report)

    def test_lee_respuesta_en_ambos_formatos(self):
        self.assertEqual(comparar._get({"x": 1}, "x"), 1)
        self.assertEqual(comparar._get(SimpleNamespace(x=2), "x"), 2)


if __name__ == "__main__":
    unittest.main()
