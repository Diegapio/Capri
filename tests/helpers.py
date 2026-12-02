"""Preparación común de las pruebas: carpeta de datos temporal y ruta al código."""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Los datos de las pruebas (config, historial, libreta) van a una carpeta temporal,
# así nunca tocan tus archivos reales.
TMP = tempfile.mkdtemp(prefix="capri-test-")
os.environ["CAPRI_HOME"] = TMP
