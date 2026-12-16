"""La herramienta de rendimiento (tools/perf/bench.py) sigue funcionando y es determinista."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pygame

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "tools" / "perf" / "bench.py"
ENV = {**os.environ, "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}


def _bench(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(BENCH), *args], cwd=ROOT, env=ENV, capture_output=True, text=True, timeout=120
    )


def _snapshot(folder: Path) -> None:
    result = _bench(
        "run", "lobby", "pause:sumo", "game:sumo", "--frames", "12", "--warmup", "2",
        "--snapshot", str(folder), "--snapshot-frames", "1,10",
    )
    assert result.returncode == 0, result.stderr
    assert "| game:sumo |" in result.stdout


def test_snapshots_are_deterministic_and_changes_are_detected(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    _snapshot(first)
    _snapshot(second)
    assert len(list(first.glob("*.png"))) == 6

    same = _bench("compare", str(first), str(second))
    assert same.returncode == 0, same.stdout

    image = second / "game_sumo_00010.png"
    surface = pygame.image.load(str(image))
    surface.fill((255, 0, 255), pygame.Rect(0, 0, 40, 40))
    pygame.image.save(surface, str(image))
    changed = _bench("compare", str(first), str(second))
    assert changed.returncode == 1
    assert "DISTINTO game_sumo_00010.png: 1600 píxeles" in changed.stdout


def test_unknown_target_fails_clearly():
    result = _bench("run", "game:no_existe", "--frames", "2", "--warmup", "0")
    assert result.returncode != 0
    assert "Minijuego desconocido" in result.stderr
