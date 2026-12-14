# TASK-020: Minijuego Reflejos

- **Status**: TODO
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
La tele muestra una señal y gana la ronda el primero que pulsa el botón correcto. Quien se adelanta queda fuera de esa ronda.

## Mecánica
- 8 rondas. En cada una la pantalla está en espera un tiempo aleatorio (1,5 a 5 s) y luego aparece la señal.
- Señales: «A», «B» o una flecha, que indican qué pulsar. A veces sale una señal trampa (p. ej. un ✕) que no hay que pulsar.
- Gana la ronda el primero en pulsar lo correcto. Pulsar antes de tiempo, o lo incorrecto, descalifica para esa ronda.

## Implementación
- Estado por ronda: `phase` (`WAITING`, `SIGNAL`, `RESULT`), momento de la señal y respuestas `{player_id: (tiempo, entrada)}`.
- **Latencia del Wi-Fi**: medir el retardo de cada móvil con un ping de ida y vuelta al empezar y restar la mitad al tiempo de cada respuesta, para que la red no decida la ronda. Requiere añadir al servidor un mensaje de ping con eco (`ping_rtt`).
- Mostrar en pantalla los tiempos de reacción de cada uno tras cada ronda.
- Móvil: vibración al ganar la ronda y `hit` al descalificarse.

## Fin y puntuación
- Tras 8 rondas, por número de rondas ganadas; desempate por el mejor tiempo medio.
- Puntos: 100, 60, 40 y 20.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/reflexes.py`, con `REFLEXES_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_reflexes.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [ ] Mecánica y fin de partida descritos arriba.
- [ ] Desconexiones a mitad de partida sin errores.
- [ ] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
