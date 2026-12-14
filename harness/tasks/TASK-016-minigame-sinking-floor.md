# TASK-016: Minijuego Suelo que se Hunde

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Las baldosas se agrietan al pisarlas y caen poco después. Gana el último jugador que queda en pie.

## Mecánica
- Rejilla de baldosas (p. ej. 16x9 de 64 u). Cada jugador se mueve libremente con la cruceta.
- Al pisar una baldosa pasa a **agrietada** y cae a los 0,8 s; una baldosa caída es un agujero.
- Quien tiene el centro sobre un agujero cae: animación de encogerse y queda eliminado.
- [A] salto corto (0,45 s, 2 s de recarga) para cruzar un agujero de una baldosa.
- Los jugadores chocan entre sí como en Bomb Dodge: se puede empujar a otros a un agujero.

## Implementación
- Estado: `tiles: dict[(c, r), TileState]` con `INTACT`, `CRACKED(t)` y `FALLEN`; jugadores con posición, velocidad y `airborne_until`.
- En `update`: marcar las baldosas bajo cada jugador en el suelo, avanzar los temporizadores y comprobar caídas solo si no está saltando.
- Para evitar partidas eternas, a partir de los 30 s caen baldosas al azar desde los bordes hacia dentro.
- Reutilizar la separación entre jugadores de `bomb_dodge.py` (sacarla a un helper común si hace falta).
- Dibujo: baldosas con grietas progresivas y sombra del jugador al saltar.
- Móvil: `bump` al chocar y vibración larga al caer.

## Fin y puntuación
- Último en pie o, a los 60 s, todos los supervivientes empatados.
- Puntos por orden de eliminación: 100, 60, 40 y 20; caer a la vez empata.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/sinking_floor.py`, con `SINKING_FLOOR_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_sinking_floor.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
