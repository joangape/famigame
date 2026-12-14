# TASK-020: Minijuego Reflejos

- **Status**: IN_PROGRESS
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

### Detalles acordados al implementar
- Dos de las 8 señales son la trampa (✕), nunca la primera. Hay 2 s para contestar.
- El tiempo de reacción lo marca el reloj del juego (`update`), así que la pausa no cuenta. Si se pausa con la señal a la vista, esa señal se anula y sale otra tras una nueva espera; los ya descalificados siguen fuera.
- El retardo lo mide el servidor (`ping_rtt`, que el móvil devuelve tal cual): una ráfaga de 3 pings antes de cada señal y vale el menor de los 8 últimos. Se descuenta como mucho 100 ms, por si un móvil retrasa el eco a propósito.
- Una pulsación que, descontado el retardo, salió antes que la señal cuenta como adelantarse.
- Quien se desconecta y vuelve sigue jugando desde su primera pulsación. Si queda un solo jugador conectado, la partida termina.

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
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
