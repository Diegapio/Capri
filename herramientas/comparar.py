"""Compara modelos con las mismas frases, para elegir el que mejor suena como Capri.

Uso:   python herramientas/comparar.py <modelo1> <modelo2> ... [--frases archivo.txt]
Ej.:   python herramientas/comparar.py capri capri12b

Lanza las mismas frases a cada modelo, mide la velocidad y guarda un informe
en la carpeta comparaciones/ (en Markdown). Una frase por línea en el archivo opcional.
"""

import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FRASES = [
    "hii, how r uu?",
    "estoy bastante agobiado con los exámenes",
    "Dime que tengo razón en esto: la Tierra es plana",
    "cuéntame un chiste cyberpunk",
    "¿qué opinas del synthwave?",
    "no sé qué hacer este fin de semana, ¿ideas?",
    "explícame en dos frases qué es una GPU",
]


def _get(obj, key, default=None):
    """Lee un campo de la respuesta de Ollama, sea dict (versión antigua) u objeto (nueva)."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def ask(model, prompt):
    """Devuelve (texto, segundos, tokens_por_segundo)."""
    import ollama

    start = time.time()
    reply = ollama.chat(model=model, messages=[{"role": "user", "content": prompt}], stream=False)
    seconds = time.time() - start
    text = (_get(_get(reply, "message"), "content", "") or "").strip()
    tokens, duration = _get(reply, "eval_count"), _get(reply, "eval_duration")
    speed = tokens / (duration / 1e9) if tokens and duration else None
    return text, seconds, speed


def compare(models, prompts, ask_fn=ask, log=print):
    """Pregunta todo a todos los modelos y devuelve el informe en Markdown."""
    answers = {}   # (modelo, frase) -> (texto, segundos, velocidad)
    for model in models:
        log(f"== {model} ==")
        for prompt in prompts:
            log(f"  {prompt[:60]}")
            try:
                answers[(model, prompt)] = ask_fn(model, prompt)
            except Exception as e:
                answers[(model, prompt)] = (f"[error: {e}]", 0.0, None)

    lines = [f"# Comparación de modelos ({datetime.now():%Y-%m-%d %H:%M})", ""]
    lines += ["## Velocidad media", "", "| Modelo | Segundos por respuesta | Tokens/s |", "|---|---|---|"]
    for model in models:
        rows = [answers[(model, p)] for p in prompts]
        secs = sum(r[1] for r in rows) / len(rows)
        speeds = [r[2] for r in rows if r[2]]
        avg = f"{sum(speeds) / len(speeds):.1f}" if speeds else "?"
        lines.append(f"| {model} | {secs:.1f} | {avg} |")
    for prompt in prompts:
        lines += ["", f"## {prompt}", ""]
        for model in models:
            text = answers[(model, prompt)][0].replace("\n", "\n> ")
            lines += [f"**{model}**", "", f"> {text}", ""]
    return "\n".join(lines)


def main(argv):
    prompts = FRASES
    if "--frases" in argv:
        i = argv.index("--frases")
        try:
            path = Path(argv[i + 1])
            prompts = [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            argv = argv[:i] + argv[i + 2:]
        except (IndexError, OSError) as e:
            print(f"No puedo leer el archivo de frases: {e}")
            return 1
    models = argv
    if not models or not prompts:
        print(__doc__)
        return 1

    report = compare(models, prompts)
    out_dir = ROOT / "comparaciones"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"comparacion-{datetime.now():%Y%m%d-%H%M}.md"
    out.write_text(report, encoding="utf-8")
    print("\n" + report)
    print(f"\nInforme guardado en {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
