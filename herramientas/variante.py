"""Crea una variante de Capri con otro modelo base, para probar si va mejor.

Uso:   python herramientas/variante.py <modelo_base> <nombre_nuevo>
Ej.:   python herramientas/variante.py gemma3:12b capri12b

Copia tu Modelfile cambiando solo la línea FROM (la personalidad, los ejemplos y los
parámetros se mantienen), descarga el modelo base y crea el nuevo modelo en Ollama.
Después puedes cambiar a él desde el chat con /modelo capri12b.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def make_modelfile(base_model, name, source=None, target_dir=None):
    """Escribe Modelfile.<name> con otro FROM. Devuelve la ruta del archivo nuevo."""
    source = Path(source or ROOT / "Modelfile")
    lines = source.read_text(encoding="utf-8").splitlines()
    result, replaced = [], False
    for line in lines:
        if not replaced and line.strip().upper().startswith("FROM "):
            result.append(f"FROM {base_model}")
            replaced = True
        else:
            result.append(line)
    if not replaced:
        raise ValueError("el Modelfile no tiene ninguna línea FROM")
    out = Path(target_dir or source.parent) / f"Modelfile.{name}"
    # UTF-8 sin BOM y con saltos de línea \n, que es lo que espera Ollama
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(result) + "\n")
    return out


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 1
    base_model, name = argv
    try:
        out = make_modelfile(base_model, name)
    except (OSError, ValueError) as e:
        print(f"Error: {e}")
        return 1
    print(f"Creado {out.name}. Descargando {base_model} (puede tardar)...")
    try:
        subprocess.run(["ollama", "pull", base_model], check=True)
        subprocess.run(["ollama", "create", name, "-f", str(out)], check=True)
    except FileNotFoundError:
        print("No encuentro Ollama. Instálalo desde https://ollama.com")
        return 1
    except subprocess.CalledProcessError as e:
        print(f"Ollama ha fallado ({e}). Revisa el nombre del modelo base.")
        return 1
    print(f"\nListo. En el chat: /modelo {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
