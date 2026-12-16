#!/usr/bin/env python3
"""Banco de pruebas de rendimiento de Famigame.

Ejecuta una pantalla genérica o un minijuego durante N fotogramas, con jugadores
simulados, reloj sintético (1/60 s por fotograma) y aleatoriedad con semilla, y mide
por separado el tiempo de update, render y presentación (flip). Puede perfilar con
cProfile y guardar capturas para comprobar que una optimización no cambia la imagen.

Uso típico (desde la raíz del repo):

    python tools/perf/bench.py list
    python tools/perf/bench.py run lobby game:sumo --frames 600 --profile
    python tools/perf/bench.py run game:sumo --snapshot /tmp/antes
    python tools/perf/bench.py compare /tmp/antes /tmp/despues

En la Raspberry Pi se lanza con tools/perf/run_on_pi.sh. Ver
.agents/skills/fps-optimization/SKILL.md.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import itertools
import json
import os
import pstats
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FPS = 60
GENERIC_TARGETS = ["lobby", "select", "intro", "countdown", "results", "podium"]


def _seed_everything(seed: int) -> None:
    """Hace deterministas los random.Random() sin semilla que crean los juegos."""
    original = getattr(random, "_famigame_original_Random", random.Random)
    random._famigame_original_Random = original  # type: ignore[attr-defined]
    counter = itertools.count()

    class SeededRandom(original):  # type: ignore[misc, valid-type]
        def __init__(self, x=None):  # noqa: ANN001
            super().__init__(seed * 1_000_003 + next(counter) if x is None else x)

    random.Random = SeededRandom  # type: ignore[misc]
    random.seed(seed)


def _restore_random() -> None:
    original = getattr(random, "_famigame_original_Random", None)
    if original is not None:
        random.Random = original  # type: ignore[misc]


def _prepare_environment(args: argparse.Namespace) -> None:
    if "SDL_VIDEODRIVER" not in os.environ and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        os.environ["SDL_VIDEODRIVER"] = "dummy"
    if not args.sound:
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")


def _players(n: int):
    from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

    return [
        Player(
            id=f"bench{i}",
            number=i,
            name=f"Jugador {i}",
            color=PLAYER_COLORS[(i - 1) % len(PLAYER_COLORS)],
            shape=PLAYER_SHAPES[(i - 1) % len(PLAYER_SHAPES)],
            connected_at=float(i),
            last_ping_at=0.0,
            is_capitan=(i == 1),
        )
        for i in range(1, n + 1)
    ]


class Bots:
    """Entradas pseudoaleatorias y reproducibles, como si jugaran personas."""

    DIRECTIONS = ["up", "down", "left", "right", "up-left", "up-right", "down-left", "down-right", "none"]

    def __init__(self, players, seed: int) -> None:
        self.players = players
        self.rng = random.Random(seed)
        self.next_change = {p.id: 0 for p in players}
        self.held: dict[str, str | None] = {p.id: None for p in players}

    def step(self, manager, frame: int) -> None:
        for p in self.players:
            if frame < self.next_change[p.id]:
                continue
            self.next_change[p.id] = frame + self.rng.randint(10, 40)
            manager.handle_input(p, "direction_change", direction=self.rng.choice(self.DIRECTIONS))
            held = self.held[p.id]
            if held is not None:
                manager.handle_input(p, "release", button=held)
                self.held[p.id] = None
            if self.rng.random() < 0.5:
                button = self.rng.choice(["a", "a", "b"])
                manager.handle_input(p, "press", button=button)
                self.held[p.id] = button


def _enter(manager, target: str, players, now: float) -> None:
    """Lleva el gestor de pantallas al estado que se quiere medir."""
    from src.screens import PlayerScore

    registered = {info.id: info for info in manager.minigame_manager.get_registered()}
    first = next(iter(registered.values()))
    scores = [
        PlayerScore(player=p, round_score=100 - 20 * i, total_score=300 - 40 * i, rank=i + 1)
        for i, p in enumerate(players)
    ]
    manager.paused = False
    if target == "lobby":
        manager.reset_to_lobby()
    elif target == "select":
        manager.open_game_select()
    elif target == "intro":
        manager.start_minigame(first, now=now)
    elif target == "countdown":
        manager.start_minigame(first, now=now)
        manager.start_countdown(now=now)
    elif target == "results":
        manager.finish_minigame(scores)
    elif target == "podium":
        manager.show_podium(scores)
    elif target.startswith(("game:", "pause:")):
        kind, game_id = target.split(":", 1)
        if game_id not in registered:
            raise SystemExit(f"Minijuego desconocido: {game_id}. Usa 'list'.")
        manager.start_minigame(registered[game_id], now=now)
        manager.start_game(now=now, players=players)
        if kind == "pause":
            manager.toggle_pause()
    else:
        raise SystemExit(f"Objetivo desconocido: {target}. Usa 'list'.")


def _expected_state(target: str) -> str:
    return {
        "lobby": "lobby",
        "select": "game_select",
        "intro": "intro",
        "countdown": "countdown",
        "results": "results",
        "podium": "podium",
    }.get(target, "game")


def _stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)

    def pct(p: float) -> float:
        return ordered[min(len(ordered) - 1, int(round(p * (len(ordered) - 1))))]

    return {
        "mean": statistics.fmean(ordered),
        "p50": pct(0.50),
        "p95": pct(0.95),
        "p99": pct(0.99),
        "max": ordered[-1],
    }


def _expand_targets(names: list[str], manager) -> list[str]:
    ids = [info.id for info in manager.minigame_manager.get_registered()]
    out: list[str] = []
    for name in names:
        if name == "screens":
            out += GENERIC_TARGETS
        elif name == "games":
            out += [f"game:{i}" for i in ids]
        elif name == "all":
            out += GENERIC_TARGETS + ["pause:" + ids[0]] + [f"game:{i}" for i in ids]
        else:
            out.append(name)
    return out


def run_target(target: str, args: argparse.Namespace, screen, players) -> dict:
    import pygame

    from src.audio import SoundEngine, get_sound_engine
    from src.screen_manager import HostScreenManager

    _seed_everything(args.seed)
    sound = get_sound_engine() if args.sound else SoundEngine(auto_init=False)
    manager = HostScreenManager("http://192.168.1.10:8080", sound_engine=sound)
    t0 = 1_000_000.0  # reloj sintético: independiente de la velocidad de la máquina
    _enter(manager, target, players, t0)
    manager._last_update_time = t0
    expected = _expected_state(target)
    bots = Bots(players, args.seed) if target.startswith("game:") else None
    snapshot_frames = {int(f) for f in args.snapshot_frames.split(",")} if args.snapshot else set()
    if args.snapshot:
        Path(args.snapshot).mkdir(parents=True, exist_ok=True)

    profiler = cProfile.Profile() if args.profile else None
    update_ms: list[float] = []
    render_ms: list[float] = []
    flip_ms: list[float] = []
    total_ms: list[float] = []
    restarts = 0
    wall_start = None

    for frame in range(args.warmup + args.frames):
        measuring = frame >= args.warmup
        if measuring and wall_start is None:
            wall_start = time.perf_counter()
            if profiler is not None:
                profiler.enable()
        now = t0 + frame / FPS
        a = time.perf_counter()
        if bots is not None:
            bots.step(manager, frame)
        manager.update(now)
        b = time.perf_counter()
        manager.render(screen, players, now)
        c = time.perf_counter()
        pygame.display.flip()
        d = time.perf_counter()
        pygame.event.pump()
        if frame in snapshot_frames:
            safe = target.replace(":", "_")
            pygame.image.save(screen, str(Path(args.snapshot) / f"{safe}_{frame:05d}.png"))
        if measuring:
            update_ms.append((b - a) * 1000)
            render_ms.append((c - b) * 1000)
            flip_ms.append((d - c) * 1000)
            total_ms.append((d - a) * 1000)
        if manager.state.value != expected:
            restarts += 1
            _enter(manager, target, players, now)

    if profiler is not None:
        profiler.disable()
    wall = time.perf_counter() - (wall_start or time.perf_counter())
    total = _stats(total_ms)
    result = {
        "target": target,
        "frames": args.frames,
        "players": len(players),
        "resolution": "x".join(map(str, screen.get_size())),
        "driver": pygame.display.get_driver(),
        "render_driver": os.environ.get("SDL_RENDER_DRIVER", ""),
        "fps": args.frames / wall if wall > 0 else 0.0,
        "frame_ms": total,
        "update_ms": _stats(update_ms),
        "render_ms": _stats(render_ms),
        "flip_ms": _stats(flip_ms),
        "restarts": restarts,
    }
    if profiler is not None:
        out = io.StringIO()
        st = pstats.Stats(profiler, stream=out)
        st.sort_stats(args.sort).print_stats(args.top)
        result["profile"] = out.getvalue()
    return result


def _print_result(r: dict) -> None:
    f, u, rd, fl = r["frame_ms"], r["update_ms"], r["render_ms"], r["flip_ms"]
    print(
        f"\n== {r['target']}  ({r['players']} jugadores, {r['resolution']}, "
        f"vídeo {r['driver']} {r['render_driver']}, reinicios {r['restarts']})"
    )
    print(f"   FPS sin límite: {r['fps']:.1f}")
    print("   ms/fotograma     media    p50    p95    p99    máx")
    for name, s in (("total", f), ("update", u), ("render", rd), ("flip", fl)):
        print(
            f"   {name:12s} {s['mean']:8.2f} {s['p50']:6.2f} {s['p95']:6.2f} {s['p99']:6.2f} {s['max']:7.2f}"
        )
    if "profile" in r:
        print(r["profile"])


def _markdown_table(results: list[dict]) -> str:
    lines = [
        "| Objetivo | FPS | total p50/p95 ms | update | render | flip |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r['target']} | {r['fps']:.1f} | {r['frame_ms']['p50']:.1f} / {r['frame_ms']['p95']:.1f} "
            f"| {r['update_ms']['mean']:.1f} | {r['render_ms']['mean']:.1f} | {r['flip_ms']['mean']:.1f} |"
        )
    return "\n".join(lines)


def cmd_run(args: argparse.Namespace) -> int:
    _prepare_environment(args)
    import pygame

    from src.screen_manager import HostScreenManager

    w, h = (int(v) for v in args.resolution.split("x"))
    pygame.init()
    flags = pygame.FULLSCREEN if args.fullscreen else 0
    screen = pygame.display.set_mode((w, h), flags)
    pygame.mouse.set_visible(False)
    players = _players(args.players)

    _seed_everything(args.seed)
    probe = HostScreenManager("http://192.168.1.10:8080")
    targets = _expand_targets(args.targets, probe)

    results = []
    try:
        for target in targets:
            r = run_target(target, args, screen, players)
            _print_result(r)
            results.append(r)
    finally:
        _restore_random()

    print("\n" + _markdown_table(results))
    if args.json:
        payload = {
            "date": time.strftime("%Y-%m-%d %H:%M"),
            "host": os.uname().nodename,
            "label": args.label,
            "results": results,
        }
        Path(args.json).write_text(json.dumps(payload, indent=2, ensure_ascii=False))
        print(f"\nResultados guardados en {args.json}")
    pygame.quit()
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    _prepare_environment(args)
    import pygame

    from src.screen_manager import HostScreenManager

    pygame.init()
    pygame.display.set_mode((320, 180))
    manager = HostScreenManager("http://192.168.1.10:8080")
    print("Pantallas genéricas: " + ", ".join(GENERIC_TARGETS))
    print("Minijuegos (game:<id>, pause:<id>):")
    for info in manager.minigame_manager.get_registered():
        print(f"  game:{info.id}")
    print("Grupos: screens, games, all")
    pygame.quit()
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    import pygame

    pygame.init()
    pygame.display.set_mode((1, 1))
    before, after = Path(args.before), Path(args.after)
    names = sorted(p.name for p in before.glob("*.png"))
    if not names:
        print(f"No hay capturas en {before}")
        return 2
    worst = 0.0
    failed = False
    diff_dir = after / "diff"
    for name in names:
        other = after / name
        if not other.exists():
            print(f"FALTA   {name}")
            failed = True
            continue
        a = pygame.image.load(str(before / name)).convert()
        b = pygame.image.load(str(other)).convert()
        if a.get_size() != b.get_size():
            print(f"TAMAÑO  {name}: {a.get_size()} != {b.get_size()}")
            failed = True
            continue
        diff = pygame.PixelArray(a).compare(pygame.PixelArray(b), distance=args.distance)
        surf = diff.make_surface()
        del diff
        different = pygame.mask.from_threshold(surf, (0, 0, 0), (1, 1, 1, 255)).count()
        pct = 100.0 * different / (a.get_width() * a.get_height())
        worst = max(worst, pct)
        status = "IGUAL  " if different == 0 else ("PARECIDO" if pct <= args.tolerance else "DISTINTO")
        if different:
            diff_dir.mkdir(exist_ok=True)
            pygame.image.save(surf, str(diff_dir / name))
        if pct > args.tolerance:
            failed = True
        print(f"{status} {name}: {different} píxeles distintos ({pct:.3f} %)")
    print(f"\nPeor diferencia: {worst:.3f} % (tolerancia {args.tolerance} %)")
    if diff_dir.exists():
        print(f"Máscaras de diferencias (negro = distinto) en {diff_dir}")
    pygame.quit()
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Banco de pruebas de rendimiento de Famigame")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="Lista los objetivos que se pueden medir")
    p_list.add_argument("--sound", action="store_true", help=argparse.SUPPRESS)
    p_list.set_defaults(func=cmd_list)

    p_run = sub.add_parser("run", help="Mide uno o varios objetivos")
    p_run.add_argument("targets", nargs="+", help="lobby, select, intro, countdown, results, podium, game:<id>, pause:<id>, screens, games, all")
    p_run.add_argument("--frames", type=int, default=600, help="Fotogramas medidos (por defecto 600 = 10 s de juego)")
    p_run.add_argument("--warmup", type=int, default=60, help="Fotogramas iniciales que no se miden")
    p_run.add_argument("--players", type=int, default=4, help="Jugadores simulados (por defecto 4)")
    p_run.add_argument("--resolution", default="1280x720")
    p_run.add_argument("--fullscreen", action="store_true", help="Pantalla completa (usar en la Pi)")
    p_run.add_argument("--seed", type=int, default=1234)
    p_run.add_argument("--sound", action="store_true", help="Con sonido real (por defecto, silencio)")
    p_run.add_argument("--profile", action="store_true", help="Perfil cProfile de los fotogramas medidos")
    p_run.add_argument("--sort", default="tottime", help="Orden del perfil: tottime o cumulative")
    p_run.add_argument("--top", type=int, default=25, help="Líneas del perfil")
    p_run.add_argument("--snapshot", metavar="DIR", help="Guarda capturas PNG en DIR")
    p_run.add_argument("--snapshot-frames", default="30,150,330,630", help="Fotogramas a capturar (contando el calentamiento)")
    p_run.add_argument("--json", metavar="FICHERO", help="Guarda los resultados en JSON")
    p_run.add_argument("--label", default="", help="Etiqueta para el JSON (p. ej. 'antes' o 'despues')")
    p_run.set_defaults(func=cmd_run)

    p_cmp = sub.add_parser("compare", help="Compara dos carpetas de capturas")
    p_cmp.add_argument("before")
    p_cmp.add_argument("after")
    p_cmp.add_argument("--tolerance", type=float, default=0.0, help="%% máximo de píxeles distintos (por defecto 0)")
    p_cmp.add_argument("--distance", type=float, default=0.0, help="Distancia de color tolerada por píxel, 0-1")
    p_cmp.set_defaults(func=cmd_compare)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
