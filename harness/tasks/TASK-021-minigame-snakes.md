# TASK-021: Minijuego Serpientes

- **Status**: TODO
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Cada jugador avanza sin parar dejando un rastro. Quien choca con un rastro o con el borde queda eliminado.

## Mecánica
- Movimiento en rejilla (p. ej. 64x36 celdas) a velocidad constante. La cruceta solo cambia la dirección y no se puede dar media vuelta.
- El rastro es permanente durante la partida.
- [A] **turbo**: 1 s al doble de velocidad (4 s de recarga).
- [B] **salto**: saltar por encima de un rastro de una celda (6 s de recarga).
- Salida en el borde, repartidos y mirando hacia dentro.

## Implementación
- Simulación por pasos de rejilla a ritmo fijo (p. ej. 12 pasos/s), no por píxeles, para que las colisiones sean exactas.
- La dirección elegida se guarda en un búfer de un giro, para no perder pulsaciones rápidas entre dos pasos.
- Choque frontal en la misma celda y el mismo paso: ambos eliminados, empatados.
- Dibujo: superficie en caché con los rastros y cabeza con el avatar.
- Móvil: vibración larga al chocar.

## Fin y puntuación
- Último superviviente; si dura más de 90 s, la velocidad aumenta.
- Puntos por orden de eliminación: 100, 60, 40 y 20; caer a la vez empata.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/snakes.py`, con `SNAKES_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_snakes.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [ ] Mecánica y fin de partida descritos arriba.
- [ ] Desconexiones a mitad de partida sin errores.
- [ ] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
