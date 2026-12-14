# 🎮 Famigame

Sistema de minijuegos grupales estilo fiesta (party game) diseñado para ejecutarse en una **Raspberry Pi 3** conectada por HDMI a una pantalla o televisión, donde los jugadores utilizan sus smartphones como mandos a través de una aplicación web local escaneando un código QR.

---

## 🏗️ Arquitectura Técnica

```
                     ┌──────────────────────────────────────────────┐
                     │          Raspberry Pi 3 (Host)               │
                     │                                              │
                     │   ┌──────────────────────────────────────┐   │
                     │   │   Pygame-CE (SDL2 Nativo 60 FPS)     │───┼──► HDMI Out (TV)
                     │   │   - Pantalla de Lobby con QR         │   │    - Gráficos 2D
                     │   │   - Motor de Minijuegos              │   │    - Marcadores
                     │   └──────────────────────────────────────┘   │
                     │                      ▲                       │
                     │                      │ Cola de eventos       │
                     │                      ▼                       │
                     │   ┌──────────────────────────────────────┐   │
                     │   │   Servidor HTTP & WebSocket          │   │
                     │   │   (Python aiohttp / asyncio)         │   │
                     │   └──────────────────────────────────────┘   │
                     └──────────────────────┬───────────────────────┘
                                            │ Wi-Fi Local
                         ┌──────────────────┴──────────────────┐
                         ▼                                     ▼
                ┌──────────────────┐                  ┌──────────────────┐
                │ Smartphone 1     │                  │ Smartphone 2..N  │
                │ Webapp: D-Pad+AB │                  │ Webapp: D-Pad+AB │
                └──────────────────┘                  └──────────────────┘
```

1. **Host Display (Pantalla TV)**:
   - Desarrollada con **Pygame-CE** (Community Edition).
   - Acceso nativo acelerado por hardware a través de SDL2 (KMS/DRM o X11).
   - Consumo de memoria ultrabajo (~40 MB de RAM), garantizando 60 FPS estables sin saturar la Raspberry Pi 3.
2. **Servidor y Comunicación**:
   - Servidor HTTP embebido en Python (`aiohttp`) para entregar la interfaz del mando web.
   - Canal WebSocket persistente para transmisión bidireccional en tiempo real con latencia < 20 ms.
3. **Mando Móvil**:
   - Webapp pura en HTML5, CSS y JavaScript sin necesidad de instalar ninguna aplicación.
   - D-Pad táctil multidireccional + botones de acción A y B.
   - Soporte para vibración háptica (`navigator.vibrate`) y bloqueo de gestos/zoom del navegador.

---

## ⚙️ Inicialización del Proyecto

Las dependencias **no se instalan automáticamente** al ejecutar `main.py`. La primera vez que se clona el proyecto en una máquina (Raspberry Pi u ordenador de desarrollo) hay que crear un entorno virtual e instalar las librerías de [requirements.txt](requirements.txt) (`pygame-ce`, `aiohttp`, `qrcode`, `pillow`).

### Requisitos previos

- **Python 3** con el módulo `venv`. En Debian/Ubuntu/Raspberry Pi OS suele venir aparte; si `python3 -m venv` falla con un error sobre `ensurepip`, instala el paquete correspondiente a tu versión de Python:

  ```bash
  python3 --version                 # p.ej. Python 3.14.x
  sudo apt install python3.14-venv  # ajusta el número a tu versión
  ```

### Instalación (una sola vez por máquina)

Desde la raíz del proyecto:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

La carpeta `.venv/` está incluida en `.gitignore`, así que no se sube al repositorio.

### Uso en cada sesión

Activa el entorno virtual antes de ejecutar el proyecto en cada terminal nueva:

```bash
source .venv/bin/activate
python3 main.py
```

También puedes ejecutar el proyecto sin activar el entorno, llamando directamente a su intérprete: `.venv/bin/python main.py`.

Si se añaden dependencias nuevas a `requirements.txt`, vuelve a ejecutar `pip install -r requirements.txt` con el entorno activado.

### Tests (solo desarrollo)

Para ejecutar los tests hacen falta además `pytest` y `pytest-asyncio`, que están en [requirements-dev.txt](requirements-dev.txt) (este fichero ya incluye también `requirements.txt`):

```bash
pip install -r requirements-dev.txt
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m pytest
```

Las variables `SDL_*` permiten ejecutar los tests sin pantalla ni tarjeta de sonido. En la Raspberry Pi que solo hace de consola no hace falta instalar este fichero.

---

## 🖥️ Ejecución del Host (Pantalla HDMI)

Para iniciar la pantalla principal en la Raspberry Pi o en el entorno de desarrollo:

```bash
# Ejecución básica (resolución 720p optimizada para Raspberry Pi 3)
python3 main.py

# Ejecución en Full HD (1080p)
python3 main.py --fhd
# O especificando resolución personalizada:
python3 main.py --resolution 1920x1080

# Modo pantalla completa en la TV
python3 main.py --fullscreen --fhd

# Monitoreo de señales de mando en consola
python3 main.py --debug-gamepad
```

### Argumentos CLI Principales
| Argumento | Descripción |
|---|---|
| `--resolution <WIDTHxHEIGHT>` | Resolución de renderizado (p.ej. `1280x720`, `1920x1080`). Por defecto `1280x720`. |
| `--fhd` | Atajo rápido para resolución Full HD `1920x1080`. |
| `--fullscreen` | Inicia la ventana en modo pantalla completa (KMS/DRM o X11). |
| `--port <PORT>` | Puerto HTTP/WebSocket (por defecto `8080`). |
| `--host <HOST>` | Dirección de enlace de red (por defecto `0.0.0.0`). |
| `--debug-gamepad` | Imprime las señales de entrada de los mandos en tiempo real por consola. |
| `--frames <N>` | Ejecuta N fotogramas y finaliza limpiamente (útil para pruebas y CI). |

### Ciclo de Estados de Pantalla (HostScreenManager)
El host gestiona el flujo visual completo mediante una máquina de estados desacoplada:
1. **Lobby**: Sala de espera con código QR generado en vivo y lista de avatares conectados con soporte de saludo e inicio por el capitán.
2. **Intro**: Pantalla de presentación de cada minijuego con título, instrucciones de 3 segundos y pistas de control.
3. **Countdown**: Cuenta atrás cinemática (3, 2, 1... ¡YA!) para preparar a los jugadores.
4. **Game**: Ejecución del minijuego activo con captura de eventos de mando en tiempo real y paso físico protegido (`dt <= 0.05s`).
5. **Leaderboard (Resultados)**: Tabla de clasificación tras cada minijuego mostrando puntos de ronda y acumulados.
6. **Podium**: Celebración final de los ganadores tras completar la serie de minijuegos.

---

## 🕹️ Motor de Minijuegos (`src/minigames/`)

Famigame cuenta con una arquitectura de plugins modular para minijuegos 2D coordinada por `HostScreenManager` y `MinigameManager`:

- **`BaseMinigame` (`src/minigames/base.py`)**: Clase base abstracta que define el contrato de ciclo de vida (`init`, `handle_input`, `update`, `render`, `is_finished`, `get_scores`).
- **`MinigameManager` (`src/minigames/manager.py`)**: Registro desacoplado, rotación ordenada o aleatoria de minijuegos y acumulador de puntuaciones multi-ronda para clasificaciones persistentes y podio final.
- **Física con Paso Temporal Protegido (*Delta Clamping*)**: La simulación física acota `dt <= 0.05s` (50 ms máximo por frame) para prevenir el efecto *tunneling* o desincronizaciones espaciales ante caídas de frames en la Raspberry Pi 3.
- **Renderizado Responsive Vectorial**: Todos los elementos del minijuego adaptan dinámicamente sus coordenadas, tamaños y radios a 720p y 1080p mediante `get_scale_factor`.

### Minijuego: Bomb Dodge (Esquiva la Bomba)
El primer minijuego funcional completo integrado en la plataforma:
- **Objetivo**: Sobrevivir en una arena neobrutalista delimitada mientras caen bombas del cielo con frecuencia acelerada (de 1.6s a 0.4s por bomba) durante una ronda de 45 segundos. Gana el último jugador en pie o quien más tiempo sobreviva.
- **Vidas y Duración**: Cada jugador dispone de 3 vidas (corazones). Recibir un impacto descuenta 1 corazón y activa una ventana de 1.5s de invulnerabilidad con parpadeo del avatar.
- **Advertencia Visual (*Telegraphing*)**: Las bombas proyectan sombras circulares crecientes en el suelo conforme caen desde el cielo, permitiendo anticipar el punto y radio de impacto.
- **Controles**:
  - **D-Pad**: Movimiento continuo en 8 direcciones dentro de los límites de la arena.
  - **Botón [A]**: *Dash* (impulso de evasión rápida en la dirección actual) con tiempo de recarga (*cooldown*) de 1.5s indicado mediante un medidor circular en el HUD de cada jugador.
- **Feedback Audiovisual (*Juice*)**: Detonaciones expansivas con onda expansiva, sacudida de pantalla (*screen shake*), parpadeo tras daño y efectos sonoros (`jump`, `hit`, `explosion`) generados en tiempo real por `SoundEngine`.
- **Puntuación de Ronda**: 1º puesto: 100 pts (+10 pts por corazón restante), 2º puesto: 60 pts (+10 pts por corazón), 3º puesto: 40 pts, 4º puesto: 20 pts.

---

## 📋 Sistema Embebido de Gestión (Harness)

El proyecto cuenta con un sistema de gestión de tareas, épicas y decisiones de arquitectura (ADRs) integrado en el repositorio:

```bash
# Ver el estado general del proyecto y avance por epics
python3 harness/harness.py status

# Listar todas las tareas registradas
python3 harness/harness.py list

# Filtrar tareas por estado
python3 harness/harness.py list --status TODO

# Ver detalle de una tarea
python3 harness/harness.py show TASK-003
```

Consulta [harness/README.md](file:///Users/josegarces/Coding_projects/famigame/harness/README.md) para más detalles.

---

## 🚀 Próximos Pasos (Backlog)

- **[TASK-003](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-003-server-websocket-hub.md)**: Servidor HTTP y Hub de WebSockets (DONE).
- **[TASK-004](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-004-mobile-dpad-controller.md)**: Mando Web Táctil (D-Pad + Botones A/B) (DONE).
- **[TASK-005](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-005-host-display-lobby-qr.md)**: Pantalla Host HDMI y Lobby con Código QR (DONE).
- **[TASK-008](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-008-full-hd-resolution-support.md)**: Soporte y Configuración de Resolución Full HD (1080p) (DONE).
- **[TASK-011](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-011-sound-effects-engine.md)**: Motor de Sonidos y Efectos de Audio (DONE).
- **[TASK-006](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-006-minigames-lifecycle-engine.md)**: Motor y Ciclo de Vida de Minijuegos (DONE).
- **[TASK-009](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-009-minigame-disk-shooter.md)**: Minijuego Disk Shooter (Disparo a Discos Menguantes).
- **[TASK-010](file:///Users/josegarces/Coding_projects/famigame/harness/tasks/TASK-010-minigame-treadmill-dash.md)**: Minijuego Treadmill Dash (Carrera de Obstáculos en la Cinta).
