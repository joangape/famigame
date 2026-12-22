# EPIC-06: Nuevos Minijuegos

- **Status**: IN_PROGRESS
- **Priority**: P2

## Descripción
Ampliar el catálogo con diez minijuegos más sobre el motor de EPIC-05. Cada uno es independiente y se puede hacer en cualquier orden.

## Límites del mando a tener en cuenta
- La cruceta envía **una sola dirección** a la vez (no hay diagonales).
- Los botones avisan al pulsar y al soltar, así que se puede detectar «mantener pulsado».
- El Wi-Fi añade algo de retardo: los juegos de reacción rápida deben compensarlo (ver TASK-020).
- El móvil solo tiene los sonidos `hit` y `bump`; un sonido nuevo en el móvil requiere añadirlo a `src/web/app.js`.

## Tareas del Epic

- [ ] **[TASK-016: Suelo que se Hunde](../tasks/TASK-016-minigame-sinking-floor.md)** (IN_PROGRESS): Las baldosas se agrietan al pisarlas y caen poco después. Gana el último jugador que queda en pie.
- [ ] **[TASK-017: Pintar el Suelo](../tasks/TASK-017-minigame-paint-floor.md)** (IN_PROGRESS): Cada jugador pinta las celdas que pisa con su color. Gana quien tiene más superficie pintada al acabar el tiempo.
- [ ] **[TASK-018: Patata Caliente](../tasks/TASK-018-minigame-hot-potato.md)** (IN_PROGRESS): Un jugador lleva una bomba con cuenta atrás oculta y se la pasa a otro al tocarlo. Al explotar, quien la lleva queda eliminado.
- [ ] **[TASK-019: Sumo en la Plataforma](../tasks/TASK-019-minigame-sumo.md)** (IN_PROGRESS): Los jugadores se empujan dentro de un ring circular. Quien sale del ring queda eliminado.
- [ ] **[TASK-020: Reflejos](../tasks/TASK-020-minigame-reflexes.md)** (IN_PROGRESS): La tele muestra una señal y gana la ronda el primero que pulsa el botón correcto. Quien se adelanta queda fuera de esa ronda.
- [ ] **[TASK-021: Serpientes](../tasks/TASK-021-minigame-snakes.md)** (IN_PROGRESS): Cada jugador avanza sin parar dejando un rastro. Quien choca con un rastro o con el borde queda eliminado.
- [ ] **[TASK-022: Recolector](../tasks/TASK-022-minigame-catcher.md)** (IN_PROGRESS): Caen frutas y bombas del cielo y cada jugador las recoge con su cesta en su carril.
- [ ] **[TASK-023: Carrera de Memoria](../tasks/TASK-023-minigame-memory-race.md)** (IN_PROGRESS): La tele muestra una secuencia de flechas y botones que crece en cada ronda. Hay que repetirla sin fallar.
- [ ] **[TASK-024: Rey de la Colina](../tasks/TASK-024-minigame-king-of-the-hill.md)** (IN_PROGRESS): Aparece una zona en el mapa y suma puntos quien está dentro solo. La zona cambia de sitio cada pocos segundos.
- [ ] **[TASK-025: Pesca](../tasks/TASK-025-minigame-fishing.md)** (IN_PROGRESS): Cada jugador lanza el anzuelo y lo recoge en el momento justo para pescar. Los peces grandes dan más puntos.
- [ ] **[TASK-034: Minijuego Voleibol](../tasks/TASK-034-minigame-volleyball.md)** (TODO): Minijuego Voleibol.
