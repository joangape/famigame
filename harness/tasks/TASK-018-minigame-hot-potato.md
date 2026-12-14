# TASK-018: Minijuego Patata Caliente

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Un jugador lleva una bomba con cuenta atrás oculta y se la pasa a otro al tocarlo. Al explotar, quien la lleva queda eliminado.

## Mecánica
- Ronda: la bomba aparece en un jugador al azar con un temporizador oculto de 10 a 20 s.
- Pasarla: al tocar a otro jugador, la bomba cambia de dueño. Hay 0,6 s de inmunidad para no devolverla al instante.
- Quien lleva la bomba corre un 10 % más rápido para poder alcanzar a los demás.
- [A] dash corto (2 s de recarga) para huir o para pasar la bomba.
- Al explotar se elimina a quien la lleva y empieza otra ronda con los que quedan.

## Implementación
- Estado: `holder_id`, `fuse_remaining`, `immune_until` por jugador y la lista de vivos.
- Transferencia en la misma pasada de colisiones entre jugadores (círculos iguales que se separan).
- Pistas sin revelar el tiempo: la mecha chisporrotea más rápido y la bomba parpadea en rojo en los últimos 3 s.
- Pausa de 2 s entre rondas con el eliminado en el centro.
- Móvil: vibración continua suave mientras llevas la bomba (un pulso por segundo) y `hit` al explotar.

## Fin y puntuación
- Cuando queda un solo jugador.
- Puntos por orden de eliminación: 100, 60, 40 y 20.
- Si se desconecta quien lleva la bomba, la bomba pasa al jugador vivo más cercano.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/hot_potato.py`, con `HOT_POTATO_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_hot_potato.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
