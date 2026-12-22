# EPIC-05: Minigames Engine & Initial Minigames

- **Status**: IN_PROGRESS
- **Priority**: P1

## Descripción
Diseñar una arquitectura modular y extensible para poder añadir nuevos minijuegos de forma trivial (estilo *WarioWare* / *Mario Party*), con ciclo de vida estandarizado, y construir los minijuegos iniciales del sistema Famigame.

---

## Arquitectura del Motor de Minijuegos (`src/minigames/`)

El motor opera bajo una arquitectura de plugins desacoplada compuesta por tres pilares:

### 1. Contrato de Ciclo de Vida (`BaseMinigame` en `src/minigames/base.py`)
Clase base abstracta (`abc.ABC`) que estandariza los métodos requeridos para cualquier minijuego 2D:
- `__init__(info, players, screen_size, sound_engine)`: Configuración base con metadatos y referencia tolerante al motor de sonido.
- `init(players, screen_size)`: Inicialización de estados de juego por jugador, geometría de arena y contadores.
- `handle_input(player, action, direction, button) -> bool`: Enrutamiento y procesamiento de señales de mando en tiempo real.
- `update(dt)`: Simulación de física, temporizadores, colisiones y condiciones de victoria con paso acotado (`dt <= 0.05s`).
- `render(screen, players, now)`: Renderizado directo en la superficie nativa escalado dinámicamente con `get_scale_factor`.
- `is_finished() -> bool`: Evaluación de finalización de partida (último superviviente, empate o tiempo agotado).
- `get_scores() -> list[PlayerScore]`: Cálculo y ordenación de puntuaciones de la ronda.

### 2. Gestor de Minijuegos y Torneo (`MinigameManager` en `src/minigames/manager.py`)
- **Registro**: Permite registrar dinámicamente clases de minijuegos con sus metadatos (`MinigameInfo`).
- **Rotación**: Controla el avance ordenado circular o selección entre minijuegos registrados.
- **Factoría**: Crea instancias de minijuegos configuradas con los jugadores conectados y tamaño de pantalla.
- **Acumulador de Puntuaciones**: Mantiene el acumulado global de puntos a lo largo de múltiples rondas para alimentar la tabla de clasificación (`RESULTS`) y el podio final (`PODIUM`).

### 3. Integración en `HostScreenManager` (`src/screen_manager.py`)
- Al completar la cuenta atrás (`COUNTDOWN`), el anfitrión inicializa `active_game` a través de `MinigameManager.create_game()`.
- En el estado `ScreenState.GAME`, el bucle principal invoca `update(dt)` limitando `dt = min(now - last, 0.05)` para evitar *tunneling* o desincronización por caídas de frames en la Raspberry Pi 3.
- Cuando `active_game.is_finished()` retorna `True`, se transfieren las puntuaciones a `minigame_manager.record_round_scores()` y se conmuta automáticamente a `ScreenState.RESULTS`.
- Desde `RESULTS`, pulsar [A] vuelve a la selección de juego (`GAME_SELECT`) o conduce a `ScreenState.PODIUM` cuando se han jugado todos los minijuegos.

---

## Tareas del Epic

- [x] **[TASK-006: Motor y Ciclo de Vida de Minijuegos](../tasks/TASK-006-minigames-lifecycle-engine.md)** (DONE):
  - Creación de `BaseMinigame` y `MinigameManager`.
  - Integración completa del ciclo de vida en `HostScreenManager`.
  - Implementación completa del primer minijuego funcional: **Bomb Dodge (Esquiva la Bomba)** (`src/minigames/bomb_dodge.py`).
  - Verificación exhaustiva de casos límite: desconexión de jugadores a mitad de partida, empates simultáneos, *spamming* de dash/D-pad y saltos temporales (*lag spikes*).
  - 37 tests dedicados en `tests/test_minigames.py` (110 tests totales en la suite).
- [x] **[TASK-009: Minijuego Disk Shooter](../tasks/TASK-009-minigame-disk-shooter.md)** (DONE):
  - Cada jugador controla una retícula en pantalla para disparar a discos menguantes.
- [x] **[TASK-010: Minijuego Treadmill Dash](../tasks/TASK-010-minigame-treadmill-dash.md)** (DONE):
  - Carrera de obstáculos en cinta transportadora con saltos y agachadas.
- [x] **[TASK-014: Minijuego Partido de Fútbol](../tasks/TASK-014-minigame-football.md)** (DONE):
  - Partido por equipos sorteados; gana el primero que marque 3 goles.
- [x] **[TASK-015: Minijuego Pelea de Tanques](../tasks/TASK-015-minigame-tank-battle.md)** (DONE):
  - Todos contra todos en un mapa con paredes aleatorias; gana el último en pie.
- [ ] **[TASK-031: Bomb Dodge: penalizar quedarse quieto](../tasks/TASK-031-bomb-dodge-idle-penalty.md)** (TODO): Bomb Dodge: penalizar quedarse quieto.

---

## Minijuegos Implementados

### 1. Bomb Dodge (Esquiva la Bomba) — `src/minigames/bomb_dodge.py`
- **Mecánica**: 2 a 8 jugadores se desplazan por una arena neobrutalista delimitada esquivando bombas que caen del cielo.
- **Vidas y Duración**: Cada jugador dispone de 3 vidas (corazones). La ronda dura un máximo de 45 segundos, acelerando progresivamente la tasa de aparición de bombas (de 1.6s a 0.4s).
- **Advertencia Visual (*Telegraphing*)**: Las bombas muestran sombras circulares en el suelo que crecen a medida que descienden, permitiendo a los jugadores anticipar la zona de impacto.
- **Movimiento y Dash**: Movimiento continuo multidireccional con el D-pad y botón [A] para activar un impulso rápido (*dash*) con tiempo de recarga de 1.5s (indicado mediante un medidor circular en el HUD superior).
- **Juice y Feedback Audiovisual**: Detonaciones con área de daño radial, sacudida de pantalla (*screen shake*), marco de invulnerabilidad de 1.5s con parpadeo del avatar tras recibir daño y efectos sonoros (`hit`, `explosion`, `jump`) vía `SoundEngine`.
- **Puntuación**: Escalonada según orden de eliminación y vidas restantes (1º puesto: 100 pts + 10 pts/vida; 2º puesto: 60 pts + 10 pts/vida; 3º puesto: 40 pts; 4º puesto: 20 pts).

### 2. Caza los Discos (Disk Shooter) — `src/minigames/disk_shooter.py`
- **Mecánica**: cada jugador mueve una retícula con la cruceta y dispara con [A] a discos que rebotan y encogen. El primer acierto se lleva el punto.
- **Duración**: 45 segundos o 35 discos.
- **Puntuación**: según el puesto, 100, 60, 40 y 20 puntos.

### 3. Carrera en la Cinta (Treadmill Dash) — `src/minigames/treadmill_dash.py`
- **Mecánica**: cada jugador corre por su carril, salta cajas con [A] y se agacha bajo vigas con [B]. Un tropiezo aturde y la cinta lo arrastra.
- **Duración**: gana el primero en llegar a la meta; a los 45 segundos, quien vaya más adelante.
- **Puntuación**: según el puesto, 100, 60, 40 y 20 puntos.

### 4. Partido de Fútbol — `src/minigames/football.py`
- **Mecánica**: equipos sorteados al azar (como mucho un jugador de diferencia). Cada jugador empuja la pelota al chocar con ella y la chuta con [A] si está dentro de su zona de impacto, igual para todos.
- **Física**: jugadores con aceleración y frenado que no se solapan; pelota con rozamiento que rebota en bandas y postes.
- **Fin**: el primer equipo con 3 goles. Puntos: ganadores 100, perdedores 40.

### 5. Pelea de Tanques — `src/minigames/tank_battle.py`
- **Mecánica**: todos contra todos. Cruceta de tanque (avanzar, retroceder, girar), [A] ráfaga de 1 de daño a 5 disparos/s y [B] misil lento de 4 de daño cada 2 s. 10 puntos de vida.
- **Mapa**: generado en cada partida, con paredes del grosor de un tanque que cubren entre el 5 % y el 15 % y paran los disparos.
- **Fin**: el último tanque en pie. Puntos por orden de eliminación: 100, 60, 40 y 20.
