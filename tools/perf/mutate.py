#!/usr/bin/env python3
"""Prueba de mutación de las claves de caché, en paralelo.

Comprueba que las pruebas de equivalencia realmente protegen una caché: quita de la clave
cada campo, uno a uno, y exige que alguna prueba falle. Cada mutación se ejecuta en su propia
copia temporal del repositorio, así que se pueden lanzar varias a la vez (por defecto, una por
núcleo) sin pisarse y sin tocar el árbol de trabajo.

    python tools/perf/mutate.py src/screens.py tests/test_select_scene_cache.py \\
        --key "w, h, self.selected_index, frozenset(self.played_ids), bool(players)" \\
        --key "g.id, g.title, g.instructions, g.cooperative"

- `--key TEXTO`: el texto exacto (una sola vez en el fichero) de los elementos de una tupla de
  clave, separados por comas. Se genera una mutación por elemento, quitándolo. Se puede repetir
  para claves anidadas (cada tupla interior va en su propio --key).
- `--mut "ANTES=>DESPUÉS"`: mutación a medida (texto exacto, una sola vez en el fichero).
- Resultado de cada mutación: MUERTA (alguna prueba falla: bien), SUPERVIVIENTE (ninguna
  prueba falla: hay que decidir si es equivalente, p. ej. un campo derivado de otro de la
  clave, o si falta una prueba) o ERROR (la mutación no se pudo ejecutar).
- Sale con código 1 si hay supervivientes, para que no pasen inadvertidos.
- `--list` solo muestra las mutaciones que se harían.

Ver .agents/skills/fps-optimization/SKILL.md.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
COPY = ("src", "tests", "tools", "main.py", "requirements.txt", "assets")


def split_top_level(text: str) -> list[str]:
    """Divide por comas de primer nivel, respetando paréntesis, cadenas y comentarios."""
    parts: list[str] = []
    depth = 0
    quote = ""
    cur: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            cur.append(ch)
            if ch == "\\":
                cur.append(text[i + 1])
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch == "#":
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        elif ch in "([{":
            depth += 1
            cur.append(ch)
        elif ch in ")]}":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return [" ".join(p.split()) for p in parts if p.strip()]


def build_mutations(source: str, keys: list[str], muts: list[str]) -> list[tuple[str, str]]:
    """Devuelve (descripción, fuente mutado)."""
    out: list[tuple[str, str]] = []
    for key in keys:
        if source.count(key) != 1:
            raise SystemExit(f"--key aparece {source.count(key)} veces (debe ser 1): {key[:70]!r}")
        elements = split_top_level(key)
        if len(elements) < 2:
            raise SystemExit(f"--key necesita al menos 2 elementos separados por comas: {key[:70]!r}")
        for i, element in enumerate(elements):
            rest = elements[:i] + elements[i + 1:]
            out.append((f"sin  {element}", source.replace(key, ", ".join(rest))))
    for mut in muts:
        if "=>" not in mut:
            raise SystemExit(f"--mut debe tener la forma ANTES=>DESPUÉS: {mut!r}")
        before, after = mut.split("=>", 1)
        if source.count(before) != 1:
            raise SystemExit(f"--mut: el texto aparece {source.count(before)} veces (debe ser 1): {before[:70]!r}")
        out.append((f"cambia {before.strip()[:60]} => {after.strip()[:40]}", source.replace(before, after)))
    return out


def run_in_copy(target: str, mutated: str | None, tests: list[str], timeout: int) -> tuple[str, float, str]:
    """Ejecuta las pruebas en una copia temporal. Devuelve (estado, segundos, cola de la salida)."""
    work = Path(tempfile.mkdtemp(prefix="mutate-"))
    start = time.time()
    try:
        for name in COPY:
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, work / name, ignore=shutil.ignore_patterns("__pycache__", "out"))
            elif src.is_file():
                shutil.copy2(src, work / name)
        if mutated is not None:
            (work / target).write_text(mutated)
        env = {**os.environ, "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy", "PYTHONDONTWRITEBYTECODE": "1"}
        cmd = [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *tests]
        try:
            proc = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return "ERROR", time.time() - start, "tiempo agotado"
        tail = "\n".join(proc.stdout.strip().splitlines()[-3:])
        if proc.returncode == 0:
            return "SUPERVIVIENTE" if mutated is not None else "OK", time.time() - start, tail
        if proc.returncode == 1:
            return "MUERTA" if mutated is not None else "FALLA", time.time() - start, tail
        return "ERROR", time.time() - start, tail
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Prueba de mutación de claves de caché, en paralelo")
    ap.add_argument("file", help="fichero que se muta (p. ej. src/screens.py)")
    ap.add_argument("tests", nargs="+", help="ficheros de prueba que deben detectar cada mutación")
    ap.add_argument("--key", action="append", default=[], help="texto de los elementos de una tupla de clave")
    ap.add_argument("--mut", action="append", default=[], help="mutación a medida ANTES=>DESPUÉS")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--timeout", type=int, default=900, help="segundos máximos por mutación")
    ap.add_argument("--list", action="store_true", help="solo lista las mutaciones")
    args = ap.parse_args()

    target = Path(args.file)
    source = (ROOT / target).read_text()
    mutations = build_mutations(source, args.key, args.mut)
    if not mutations:
        raise SystemExit("No hay mutaciones: usa --key o --mut")
    print(f"{len(mutations)} mutaciones de {target} contra {', '.join(args.tests)}")
    if args.list:
        for i, (desc, _) in enumerate(mutations, 1):
            print(f"  {i:2d}. {desc}")
        return 0

    t0 = time.time()
    status, secs, tail = run_in_copy(str(target), None, args.tests, args.timeout)
    print(f"sin mutar: {status} ({secs:.0f} s)")
    if status != "OK":
        print(tail)
        print("Las pruebas deben pasar sin mutar; no tiene sentido seguir.")
        return 2

    results: list[tuple[int, str, str, float, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(run_in_copy, str(target), mutated, args.tests, args.timeout): (i, desc)
            for i, (desc, mutated) in enumerate(mutations, 1)
        }
        for fut in concurrent.futures.as_completed(futures):
            i, desc = futures[fut]
            state, secs, tail = fut.result()
            results.append((i, desc, state, secs, tail))
            print(f"  {i:2d}. {state:13s} {secs:5.0f} s  {desc}", flush=True)

    survivors = [r for r in results if r[2] == "SUPERVIVIENTE"]
    errors = [r for r in results if r[2] == "ERROR"]
    killed = sum(1 for r in results if r[2] == "MUERTA")
    print(f"\n{killed} muertas, {len(survivors)} supervivientes, {len(errors)} con error "
          f"({time.time() - t0:.0f} s en total)")
    for i, desc, _, _, _ in sorted(survivors):
        print(f"  SUPERVIVIENTE {i:2d}: {desc}")
    for i, desc, _, _, tail in sorted(errors):
        print(f"  ERROR {i:2d}: {desc}\n    {tail[-200:]}")
    return 1 if survivors or errors else 0


if __name__ == "__main__":
    sys.exit(main())
