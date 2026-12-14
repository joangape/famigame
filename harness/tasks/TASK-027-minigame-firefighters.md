# TASK-027: Minijuego Bomberos

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-07

## Descripción
Una casa empieza a arder y el fuego se extiende habitación a habitación. Hay que cargar cubos en la boca de riego, pasarlos en cadena hasta el fuego para apagarlo y sacar a las mascotas atrapadas antes de que el fuego las alcance.

## Mecánica
- **Vista cenital** de una casa en una rejilla de unas 24 × 14 celdas, con paredes, puertas, muebles y una calle exterior. En la calle hay 1 o 2 **bocas de riego** y una **ambulancia veterinaria**.
- **Lo que lleva cada jugador**: nada, un cubo lleno o una mascota.
- **Mirada**: cada jugador mira en la última dirección que ha pulsado en la cruceta. Las acciones se aplican a la celda que tiene delante.
- **[A], agua** (prioridad en este orden):
  1. Junto a una boca de riego, con las manos vacías: mantener [A] 0,6 s para llenar un cubo, mostrado con una barra sobre el jugador. Cada boca llena un cubo cada vez.
  2. Con un cubo, si hay fuego en las 2 celdas de delante: se lanza el agua. Baja 2 niveles la celda más cercana que arde y 1 nivel sus vecinas laterales. El cubo se gasta y se queda con las manos vacías.
  3. Con un cubo, si hay un compañero con las manos vacías a menos de 1,2 celdas delante: se le pasa el cubo al instante. Esto es la **cadena de cubos**.
- **[B], mascotas**: junto a una mascota y con las manos vacías, se coge. Se suelta con [B] o al llegar a la ambulancia, que cuenta como rescate.
- **Velocidad**: 100 % con las manos vacías, 70 % con una mascota y 45 % con un cubo lleno. Pasar cubos en cadena tiene que salir más rápido que llevarlos andando.
- **Fuego** (autómata celular, un paso cada 0,5 s):
  - Cada celda tiene un nivel de fuego de 0 a 3 y un combustible que se agota mientras arde.
  - Una celda que arde sube un nivel cada 3 s hasta 3 y prende a sus 4 vecinas inflamables con probabilidad `p · nivel` por paso. `p` depende del material: suelo bajo, muebles alto, paredes y calle nunca.
  - Una celda sin combustible se queda **quemada** (no vuelve a arder y se dibuja ennegrecida).
  - `p` aumenta con el número de jugadores (`p = p0 · (0,6 + 0,1 · N)`) para que el reto escale.
  - Empiezan 2 o 3 focos lejos de las bocas de riego y de las mascotas, a una distancia mínima comprobada.
  - Generador con semilla, para que las pruebas sean deterministas.
- **Quemarse**: entrar en una celda de nivel 2 o más empuja al jugador fuera, lo deja aturdido 1 s y le hace soltar lo que lleve. El cubo se pierde y la mascota se queda en la celda. Vibra y suena `bump`.
- **Mascotas**: 3 a 5 (gatos y perros) en habitaciones distintas. Si su celda llega a nivel 3, la mascota **huye asustada**: desaparece con un humito, sin nada desagradable, y cuenta como no rescatada. Antes de eso, sus vecinas a nivel 2 la hacen parpadear como aviso.
- **Plantas**: 3 casas hechas a mano y se elige una al azar. En las pruebas se comprueba que desde las bocas de riego se llega a todas las mascotas.

## Fin y puntuación
- **Victoria**: no queda ninguna celda ardiendo y no queda ninguna mascota por rescatar (rescatadas o huidas).
- **Fin por tiempo**: a los **120 s**.
- El objetivo es rescatar a todas las mascotas y apagar el fuego. El progreso es `0,6 · mascotas rescatadas / total + 0,4 · fracción de la casa sin quemar`.
- **Estrellas** si se apaga el fuego:
  - 3: todas las mascotas rescatadas y más del 75 % de la casa intacta.
  - 2: todas las mascotas rescatadas.
  - 1: el resto.
- **Aportación individual**:
  - 1 punto por cada nivel de fuego apagado.
  - 0,5 por cada cubo pasado a un compañero.
  - 1 por cada cubo llenado.
  - 5 por cada mascota rescatada.
- Puntos de torneo según la puntuación cooperativa de EPIC-07. `get_team_result()` devuelve el titular («¡Fuego apagado!» o «¡La casa se ha quemado!»), las estrellas y los detalles (mascotas rescatadas y porcentaje de casa salvada).

## Dibujo
- Llamas animadas cuyo tamaño y color dependen del nivel (amarillo, naranja y rojo), humo en partículas y celdas quemadas en gris oscuro.
- Al lanzar un cubo, una salpicadura azul y vapor donde baja el fuego.
- El jugador se dibuja con su color, un casco y un indicador de lo que lleva y hacia dónde mira.
- Las mascotas, en formas simples (orejas y cola), con un aviso «!» cuando el fuego se acerca.
- Arriba, el tiempo, las mascotas rescatadas y el porcentaje de la casa que arde.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/firefighters.py`, con `FIREFIGHTERS_INFO` (`cooperative=True`) registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Si es la primera tarea de EPIC-07 en hacerse, crea la infraestructura común del epic.
- Unidades lógicas de 1280x720, escaladas al dibujar.
- El autómata del fuego va en una clase `FireGrid` independiente y fácil de probar.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`: la mascota que llevaba se queda en su celda y el cubo se pierde. `N` no se recalcula a mitad de partida, para no cambiar el ritmo del fuego.
- `drain_haptics` y `drain_sounds` (efectos del móvil: `hit` al apagar o rescatar, `bump` al quemarse).
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Pruebas (`tests/test_minigame_firefighters.py`)
- `FireGrid`: con la misma semilla se propaga igual. No cruza paredes ni la calle. Sube de nivel, se queda sin combustible y queda quemada.
- Llenar el cubo requiere mantener [A] 0,6 s junto a la boca de riego. Soltar antes no llena el cubo.
- Lanzar el agua baja 2 niveles la celda objetivo y 1 sus laterales, y gasta el cubo.
- Pasar un cubo a un compañero con las manos vacías que está delante funciona. A uno que ya lleva algo, no.
- Velocidades según lo que se lleva.
- Quemarse: empuje, aturdimiento y se suelta lo que se lleva.
- Una mascota llevada a la ambulancia cuenta como rescatada. La que alcanza nivel 3 huye.
- Victoria al apagar el fuego y fin por tiempo, con el progreso y las estrellas bien calculados.
- Los focos iniciales respetan la distancia mínima en todas las plantas y en muchas semillas.
- Puntuación: base igual para todos, extras por aportación y 0 para los desconectados.
- Desconexiones a mitad de partida sin errores.
- Render a 720p y 1080p con 2 y 8 jugadores.

## Decisiones tomadas al implementarlo
- **Casa quemada**: si el fuego se consume solo (o casi), con las mascotas huidas, se cumpliría la condición de victoria sin hacer nada. Por eso, para ganar tiene que quedar al menos el **50 % de la casa intacta**.
- **Intacta** es la parte inflamable que ni está quemada ni está ardiendo.
- **Celda mojada**: la que se apaga no puede volver a prender en 6 s. Sin esto, las vecinas la reencienden al momento.
- **Titulares**: además de los dos previstos, «¡Se acabó el tiempo!» cuando no queda fuego pero faltan mascotas. Sigue sin ser victoria.
- **Cubo pasado**: puntúa una vez por persona y cubo, para que pasárselo de ida y vuelta no sume.
- **Focos**: 2 con 2-3 jugadores y 3 con 4 o más, a 8 celdas o más de las bocas, 3,5 de las mascotas y 4 entre sí.
- **Mascotas**: 3 con 2-3 jugadores, 4 con 4-5 y 5 con 6 o más.
- **Muebles** sólidos: no se pisan, pero arden y el agua pasa por encima. Las paredes paran el agua.
- **Boca de riego**: basta con estar al lado, sin mirarla. Al coger una mascota vale cualquier dirección.
- **Puertas** de una celda: quien las encara un poco descentrado se desliza hasta caber, y los jugadores apenas se frenan entre sí para que no se atasquen.
- **Fuego**: `p0` de 0,022 (suelo) y 0,06 (muebles) por paso y nivel; aguanta 22 s ardiendo el suelo y 34 s los muebles.
- **Equilibrio** medido con un autopiloto sin cadena de cubos (32 partidas por caso): gana el 60-70 % de las partidas con 2 jugadores, el 90 % con 3 y casi todas con 5 y 8. Sin tocar nada, se pierde siempre. Falta ajustarlo con gente de verdad.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Infraestructura cooperativa de EPIC-07, si no existe ya.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
