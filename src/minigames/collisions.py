"""Choques entre jugadores redondos en los que sí se puede empujar a otro."""

from __future__ import annotations

import math


def push_apart(a, b, min_distance: float, max_push: float) -> float:
    """
    Separa dos cuerpos con atributos `x` e `y` moviendo a cada uno la mitad del
    solapamiento, con un máximo de `max_push` por cuerpo. Así quien camina contra
    otro lo empuja a media velocidad, y dos que se enfrentan se frenan.
    Devuelve la distancia que había entre ellos antes de separarlos.
    """
    dx, dy = b.x - a.x, b.y - a.y
    distance = math.hypot(dx, dy)
    overlap = min_distance - distance
    if overlap > 0.0:
        nx, ny = (dx / distance, dy / distance) if distance > 1e-6 else (1.0, 0.0)
        push = min(overlap / 2, max_push)
        a.x -= nx * push
        a.y -= ny * push
        b.x += nx * push
        b.y += ny * push
    return distance


def drive(body, direction: tuple[float, float], h: float,
          accel: float, max_speed: float, brake: float) -> None:
    """
    Avanza `h` segundos un cuerpo con inercia (`x`, `y`, `vx`, `vy`). Con
    dirección acelera hasta `max_speed`; sin ella frena a ritmo `brake` (1/s).
    """
    speed = math.hypot(body.vx, body.vy)
    damping = math.exp(-brake * h)
    dx, dy = direction
    if dx or dy:
        body.vx += dx * accel * h
        body.vy += dy * accel * h
        # Andando no se pasa de la velocidad máxima, pero la inercia de una
        # embestida o de un golpe no se corta de golpe: se va frenando.
        limit = max(max_speed, speed * damping)
        new_speed = math.hypot(body.vx, body.vy)
        if new_speed > limit:
            body.vx *= limit / new_speed
            body.vy *= limit / new_speed
    else:
        body.vx *= damping
        body.vy *= damping
    body.x += body.vx * h
    body.y += body.vy * h


def bounce(a, b, min_distance: float, inv_a: float, inv_b: float,
           restitution: float) -> float:
    """
    Separa dos cuerpos con inercia que se solapan y los hace rebotar según la
    inversa de su masa. Devuelve la velocidad a la que se acercaban (0 si no chocan).
    """
    dx, dy = b.x - a.x, b.y - a.y
    distance = math.hypot(dx, dy)
    overlap = min_distance - distance
    if overlap <= 0.0:
        return 0.0
    nx, ny = (dx / distance, dy / distance) if distance > 1e-6 else (1.0, 0.0)
    share = overlap / (inv_a + inv_b)  # el más pesado se aparta menos
    a.x -= nx * share * inv_a
    a.y -= ny * share * inv_a
    b.x += nx * share * inv_b
    b.y += ny * share * inv_b
    approach = (a.vx - b.vx) * nx + (a.vy - b.vy) * ny
    if approach <= 0.0:
        return 0.0
    j = (1 + restitution) * approach / (inv_a + inv_b)
    a.vx -= j * inv_a * nx
    a.vy -= j * inv_a * ny
    b.vx += j * inv_b * nx
    b.vy += j * inv_b * ny
    return approach


class BumpTracker:
    """Avisa una sola vez por choque, no en cada fotograma mientras siguen pegados."""

    def __init__(self, cooldown: float = 0.3, slop: float = 6.0) -> None:
        self.cooldown = cooldown
        self.slop = slop  # separación para dar un contacto por terminado
        self._touching: set[frozenset[str]] = set()
        self._ready_at: dict[frozenset[str], float] = {}

    def update(
        self, a_id: str, b_id: str, distance: float, min_distance: float, now: float
    ) -> bool:
        """True si con esta distancia empieza un choque que hay que avisar."""
        pair = frozenset((a_id, b_id))
        if distance > min_distance + self.slop:
            self._touching.discard(pair)
            return False
        if distance > min_distance or pair in self._touching:
            return False
        self._touching.add(pair)
        if now < self._ready_at.get(pair, 0.0):
            return False
        self._ready_at[pair] = now + self.cooldown
        return True
