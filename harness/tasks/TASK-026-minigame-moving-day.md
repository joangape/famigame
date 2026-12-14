# TASK-026: Minijuego La Mudanza

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-07

## Descripción
Entre todos hay que llevar un sofá por los pasillos de una casa hasta el camión de mudanzas. El sofá pesa demasiado para una sola persona: solo se mueve si varios lo agarran y empujan hacia el mismo lado. Para girarlo en las esquinas hay que empujar en sentidos opuestos desde los extremos.

## Mecánica
- **Vista cenital** de una planta con pasillos, puertas y esquinas en L. El sofá es un rectángulo de unos 3 × 1 diámetros de jugador. El camión es una zona marcada en el extremo opuesto.
- **Agarrar**: el sofá tiene 8 asas, 3 en cada lado largo y 1 en cada extremo. Un jugador que está junto a un asa libre y **mantiene [A]** la agarra y queda pegado a ella. Al soltar [A] la suelta. Cada asa admite un solo jugador.
- **Empujar**: con la cruceta, cada jugador que agarra ejerce una fuerza fija `F` en esa dirección, aplicada en su asa:
  - La fuerza total `ΣF` desplaza el sofá.
  - El par `Σ r × F` (con `r`, la posición del asa respecto al centro) lo gira.
  - Dos jugadores en los extremos empujando en sentidos opuestos lo hacen girar sin moverlo.
- **Peso según el número de jugadores**:
  - Rozamiento estático: `F_s = 0,4 · N · F`, siendo `N` los jugadores conectados. Si la fuerza total no lo supera y el sofá está parado, no se mueve, así que hace falta que empuje aproximadamente la mitad del grupo.
  - Lo mismo para el giro, con `τ_s = 0,4 · N · F · (L/2)`.
  - Mínimo `F_s = 1,2 · F`, para que con 2 jugadores no baste uno solo.
  - En movimiento, el rozamiento dinámico es la mitad del estático, con amortiguación fuerte para que se pare en cuanto dejan de empujar.
- **Dinámica**: masa `m` e inercia `I = m(L² + W²)/12`. Integración semiimplícita con `dt` acotado a 0,05 s y 4 subpasos.
- **Paredes**:
  - Choque del rectángulo girado contra las paredes (alineadas con los ejes) por SAT.
  - Si un subpaso provoca un choque, se deshace y se prueban por separado el movimiento en X, en Y y el giro, para que el sofá resbale por la pared en vez de quedarse clavado.
  - Un choque a más de cierta velocidad cuenta como **golpe**: un sonido `bump`, vibración a quien lo agarra y una marca visible en el sofá.
- **Jugadores agarrados**: su posición es la del asa transformada por el sofá. Si el movimiento metería a alguno en una pared, se suelta solo («¡Se te escapa!» y vibración) y el sofá sigue.
- **Jugadores libres**: se mueven como en Fútbol (aceleración y frenado), chocan entre ellos con `collisions.push_apart` y no atraviesan paredes ni el sofá.
- **Mapas**: 3 plantas hechas a mano en una rejilla. Al menos una tiene una puerta más estrecha que el largo del sofá, que obliga a girarlo, y otra tiene una columna en medio de una sala. Se elige una al azar y se comprueba en pruebas que todas se pueden resolver.
- **Segundo mueble (opcional)**: si entregan el sofá con más de 40 s por delante, aparece una estantería (2 × 1, 4 asas) en la casa y se suma al objetivo.

## Fin y puntuación
- **Victoria**: el rectángulo del sofá está entero dentro del camión. Tras 2 s de celebración termina la partida.
- **Derrota**: se acaban los **120 s**. El progreso es la fracción del camino recorrida, medida por la distancia que queda hasta el camión sobre un camino precalculado por los centros de los pasillos.
- **Estrellas** si ganan: 3 con 0-1 golpes, 2 con 2-4 y 1 con 5 o más. Cada mueble extra entregado suma 1, hasta un máximo de 3.
- **Aportación individual**: el trabajo útil, la suma de `max(0, F_i · v_sofá) · dt` mientras se agarra. Empujar en contra no puntúa.
- Puntos de torneo según la puntuación cooperativa de EPIC-07. `get_team_result()` devuelve el titular («¡Mudanza completada!» o «¡El camión se ha ido sin el sofá!»), las estrellas y los detalles (golpes y tiempo).

## Dibujo
- Paredes de casa (suelo de madera y baldosa), sofá con cojines y dos tonos y camión con la puerta trasera abierta.
- Las asas libres se ven como puntos claros. Al agarrar una, se pinta el brazo del jugador hacia el sofá.
- Una flecha tenue en el centro del sofá indica la fuerza total actual, para que el grupo vea si empuja bien.
- Un indicador «¡Pesa mucho!» cuando hay jugadores empujando pero no superan el rozamiento estático.
- El contador de tiempo y el de golpes arriba.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/moving_day.py`, con `MOVING_DAY_INFO` (`cooperative=True`) registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Si es la primera tarea de EPIC-07 en hacerse, crea la infraestructura común del epic.
- Unidades lógicas de 1280x720, escaladas al dibujar.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`: suelta el asa. `N` se recalcula y el sofá pesa menos.
- `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Pruebas (`tests/test_minigame_moving_day.py`)
- Un jugador solo no mueve el sofá con 2 o más conectados, y la mitad del grupo sí.
- Dos jugadores en extremos opuestos empujando en sentidos contrarios lo giran sin desplazarlo.
- El sofá no atraviesa paredes a velocidad máxima y resbala al empujarlo en diagonal contra una.
- Cada asa admite un solo jugador, y al soltar [A] el jugador queda libre.
- Un jugador agarrado que chocaría con una pared se suelta solo.
- Los golpes solo cuentan por encima del umbral de velocidad.
- Victoria al entrar entero en el camión. Derrota por tiempo, con el progreso bien calculado.
- Cada mapa se puede resolver: un guion de empujes lleva el sofá hasta el camión.
- Puntuación: base igual para todos, extras por aportación y 0 para los desconectados.
- Desconexiones a mitad de partida sin errores.
- Render a 720p y 1080p con 2 y 8 jugadores.

## Decisiones tomadas al implementarlo
- **Un solo jugador conectado** (tras desconexiones): no se aplica el mínimo de `1,2 · F`, o no podría mover el sofá nunca.
- **Masa** proporcional al número de conectados (mínimo 2), para que la velocidad no dependa del tamaño del grupo.
- **Estantería**: pesa la mitad (`F_s = 0,2 · N · F`, con el mismo mínimo). Con solo 4 asas y el peso completo, 8 jugadores no podrían girarla.
- **Si no da tiempo a la estantería**, la mudanza sigue contando como completada: solo se pierde la estrella extra.
- **Aportación**: el trabajo se mide con la velocidad del asa (`v + ω × r`), así que girar también puntúa.
- **Par**: se calcula con el asa en el borde del mueble. Quien va agarrado queda 16 unidades por fuera y choca con las paredes con un radio algo menor (15 en vez de 20), para que quepan los dos lados por una puerta.
- **Medidas**: jugador de radio 20, sofá de 132 × 44, puertas de 120 y pasillos de 160 o más.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Infraestructura cooperativa de EPIC-07, si no existe ya.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
