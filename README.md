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

Para dejarlo instalado y arrancando solo en una Raspberry Pi, consulta [docs/deploy-rpi.md](docs/deploy-rpi.md).

### Argumentos CLI Principales
| Argumento | Descripción |
|---|---|
| `--resolution <WIDTHxHEIGHT>` | Resolución de renderizado (p.ej. `1280x720`, `1920x1080`). Por defecto `1280x720`. |
| `--fhd` | Atajo rápido para resolución Full HD `1920x1080`. |
| `--fullscreen` | Inicia la ventana en modo pantalla completa (KMS/DRM o X11). |
| `--intro` / `--no-intro` | Muestra u omite la animación de arranque. Por defecto, solo en pantalla completa. Se salta con cualquier botón o tecla. |
| `--port <PORT>` | Puerto HTTP/WebSocket (por defecto `8080`). |
| `--host <HOST>` | Dirección de enlace de red (por defecto `0.0.0.0`). |
| `--no-wifi-setup` | No toca la WiFi al arrancar (ver «Jugar sin una red WiFi»). |
| `--debug-gamepad` | Imprime las señales de entrada de los mandos en tiempo real por consola. |
| `--frames <N>` | Ejecuta N fotogramas y finaliza limpiamente (útil para pruebas y CI). |

### Jugar sin una red WiFi

Al arrancar, en cualquier equipo con NetworkManager (`nmcli`), el host prepara la red antes de mostrar el lobby. En los demás (por ejemplo macOS o Windows) no la toca.

| Situación al arrancar | Qué hace |
|---|---|
| Cable de red conectado | Usa la red del cable, sin tocar la WiFi. |
| WiFi conectada | La usa. |
| WiFi apagada | La enciende y espera 60 s (con cuenta atrás en pantalla) a una red conocida. |
| WiFi conectándose | Espera hasta 60 s a que termine. |
| WiFi encendida sin conexión | Crea el punto de acceso directamente. |

El lobby indica siempre el modo: **AdHoc** (WiFi propia) o **WLAN** (con el SSID). Mientras la WiFi propia está activa, el equipo se queda sin Internet por WiFi.

Si no hay red, crea **`famigame_wifi`**, abierta y sin contraseña (el equipo es `10.42.0.1`). El lobby indica a los jugadores que se conecten a ella antes de escanear el QR. Al cerrar el juego se apaga, para que el equipo pueda volver a su WiFi habitual.

Requisitos (en Raspberry Pi, Raspberry Pi OS Bookworm o posterior):
- NetworkManager (`nmcli`) y el paquete `dnsmasq-base`.
- País de la WiFi configurado (`sudo raspi-config` → *Localisation Options* → *WLAN Country*).
- Un usuario con permiso para gestionar la red. Si la pantalla muestra un error de autorización, revisa los permisos de polkit del usuario que lanza el juego.

Cualquiera al alcance puede unirse a una red abierta y llegar a los servicios del equipo (por ejemplo, SSH): no dejes contraseñas por defecto.

### Ciclo de Estados de Pantalla (HostScreenManager)
El host gestiona el flujo visual completo mediante una máquina de estados desacoplada:
1. **Lobby**: Sala de espera con código QR y lista de jugadores. Cuando el capitán acepta, la lista queda cerrada.
2. **Selección de juego**: Los juegos se muestran en cuadrícula, con las instrucciones del seleccionado. El capitán elige con la cruceta (izquierda/derecha recorren la lista, arriba/abajo cambian de fila) y [A]. Antes del primer juego puede volver al lobby con [B].
3. **Intro**: Presentación del minijuego con instrucciones y pistas de control.
4. **Countdown**: Cuenta atrás (3, 2, 1... ¡YA!).
5. **Game**: Minijuego activo, con paso físico protegido (`dt <= 0.05s`). El capitán puede pausarlo.
6. **Resultados**: Puntos de ronda y acumulados. Después se vuelve a la selección de juego.
7. **Podium**: Al haber jugado todos los minijuegos. Después se vuelve al lobby y se reinician los puntos.

**Pausa**: el capitán la activa con el botón «Pausa» de su móvil (o la tecla `P` en el host). Ofrece reanudar, reiniciar el juego o salir al lobby.

**Lista cerrada**: no entran jugadores nuevos hasta volver al lobby. Quien ya estaba y pierde la conexión recupera su número y color al volver a conectarse (desde la siguiente ronda juega de nuevo). Si se desconectan todos, se vuelve al lobby.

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

### Minijuego: Caza los Discos (Disk Shooter)

Cada jugador mueve una retícula de su color con el D-Pad y dispara con **[A]** a discos que se mueven, rebotan y encogen. El primer disparo que alcanza un disco se lleva el punto y el móvil del jugador vibra. La partida dura 45 segundos o 35 discos. Al terminar, los puestos dan 100, 60, 40 y 20 puntos de torneo (0 si no se acierta ninguno).

---

### Minijuego: Carrera en la Cinta (Treadmill Dash)

Cada jugador corre por su carril sobre una cinta que va hacia atrás y avanza poco a poco hacia la meta. **[A]** (o Arriba) salta las cajas y **[B]** (o Abajo) agacha bajo las vigas. Un tropiezo aturde 1 segundo, durante el que la cinta arrastra al jugador y su móvil vibra. Gana el primero en llegar; a los 45 segundos, quien vaya más adelante.

---

### Minijuego: Partido de Fútbol

Los jugadores se reparten al azar en dos equipos, ROJO y AZUL (si son impares, uno tiene un jugador más). Con la cruceta se mueven; al chocar con la pelota la empujan y con **[A]** la chutan si está dentro de su zona de impacto, un círculo igual para todos. La pelota rebota en las bandas, no hay fuera. Gana el primer equipo que marque 3 goles.

---

### Minijuego: Pelea de Tanques

Todos contra todos. La cruceta funciona como un tanque: arriba avanza, abajo retrocede e izquierda/derecha giran. **[A]** dispara una ráfaga (1 de daño, 5 por segundo) y **[B]** un misil lento (4 de daño, uno cada 2 s). Cada tanque tiene 10 de vida. El mapa se genera en cada partida con paredes que paran los disparos. Gana el último tanque en pie.

---

### Minijuego: Suelo que se Hunde

Las baldosas que se pisan se agrietan y caen 0,8 s después, dejando un agujero; quien tiene el centro sobre uno queda eliminado. Con la cruceta se mueven y con **[A]** dan un salto corto (recarga de 2 s) que cruza un agujero de una baldosa y pasa por encima de los demás. En el suelo los jugadores chocan y se pueden empujar. Hay 1,5 s de margen al empezar y, desde los 30 s, el suelo se derrumba solo desde los bordes. Gana el último en pie; a los 60 s los supervivientes empatan. Puntos por orden de caída: 100, 60, 40 y 20.

---

### Minijuego: Pintar el Suelo

El suelo es una rejilla de 32x18 celdas y cada jugador pinta de su color las que pisa, aunque ya fueran de otro. Con la cruceta se mueven, **[A]** lanza una bomba de pintura de 3 celdas de radio (recarga de 6 s) y **[B]** hace un sprint al doble de velocidad durante 1,5 s (recarga de 5 s). No hay choques entre jugadores; si dos pisan la misma celda, es del que está más cerca de su centro. El marcador muestra el porcentaje de cada uno. A los 60 s gana quien tiene más celdas: 100, 60, 40 y 20 puntos. Quien se desconecta deja su pintura, pero queda el último sin puntos.

---

### Minijuego: Patata Caliente

Un jugador al azar lleva una bomba con una mecha oculta de 10 a 20 s y se la pasa a otro al tocarlo; quien la acaba de pasar no puede recibirla durante 0,6 s. Con la cruceta se mueven (quien lleva la bomba, un 10 % más rápido) y con **[A]** hacen un dash corto (recarga de 2 s). En los últimos 3 s la bomba parpadea en rojo y la mecha chisporrotea más rápido. El móvil de quien la lleva vibra una vez por segundo. Al explotar queda eliminado y, tras 2 s de pausa, empieza otra ronda. Gana el último en pie. Puntos por orden de eliminación: 100, 60, 40 y 20. Si se desconecta quien la lleva, pasa al jugador más cercano con la misma mecha.

---

### Minijuego: Sumo en la Plataforma

Los jugadores se empujan dentro de un ring circular y quien tiene el centro fuera queda eliminado. Con la cruceta se mueven con inercia, **[A]** embiste hacia la última dirección (recarga de 1,5 s) y **[B]** planta al jugador durante 0,8 s: no se puede mover, pero pesa el triple (recarga de 2,5 s). Los choques rebotan y quien va más rápido empuja más. Desde los 30 s el ring encoge hasta desaparecer. El móvil suena en cada choque y vibra al caer. Gana el último dentro; puntos por orden de eliminación: 100, 60, 40 y 20.

### Minijuego: Reflejos

Son 8 rondas: tras una espera al azar (de 1,5 a 5 s) la tele muestra **A**, **B** o una flecha, y gana la ronda quien antes pulse eso. Quien se adelanta o se equivoca queda fuera de la ronda (suena `hit` en su móvil), y dos veces sale una **✕** trampa en la que no hay que pulsar nada. Para que el Wi-Fi no decida, el servidor mide el ping de cada móvil (mensaje `ping_rtt`) y descuenta medio viaje de su tiempo, hasta 100 ms. Tras cada ronda se ven los tiempos de todos y el móvil ganador vibra. Gana quien más rondas acumula (a igualdad, el mejor tiempo medio); puntos: 100, 60, 40 y 20.

---

### Minijuego: Serpientes

Cada jugador sale desde el borde de una rejilla de 64x36 celdas, avanza sin parar (12 celdas por segundo, tras 1 s de margen) y deja un rastro permanente; quien choca con un rastro o con el borde queda eliminado. La cruceta solo gira (sin media vuelta) y guarda el giro siguiente y uno más. **[A]** es un turbo al doble de velocidad durante 1 s (recarga de 4 s) y **[B]** prepara un salto de 0,5 s que pasa por encima del primer rastro de una celda que haya delante (recarga de 6 s). Si dos cabezas entran a la vez en la misma celda, caen las dos. Desde los 90 s la velocidad aumenta. El móvil vibra al chocar. Gana la última serpiente; puntos por orden de eliminación: 100, 60, 40 y 20.

---

### Minijuego: Recolector

Cada jugador mueve una cesta en su carril (izquierda/derecha) y recoge lo que cae: fruta (+1), estrella dorada (+3) y bombas (−2, y la cesta queda aturdida 1 s sin moverse ni recoger). La lluvia es la misma en todos los carriles y cada vez cae más seguido y más rápido. El móvil vibra con la dorada y suena con la bomba. A los 45 s gana quien tiene más puntos: 100, 60, 40 y 20 puntos de torneo. Quien se desconecta queda el último sin puntos.

---

### Minijuego: Carrera de Memoria

La tele enseña una secuencia de flechas, **A** y **B**, cada símbolo con su sonido, y después todos la repiten a la vez desde el móvil. Cada ronda es un elemento más larga y hay 3 s + 1 s por elemento; quien falla o no llega queda eliminado (suena `hit`). En la cruceta cada flecha es una pulsación: hay que levantar el dedo entre una y otra. La tele muestra cuántos lleva cada uno en casillas, sin revelar cuáles, y el móvil vibra al completar la ronda. Si se pausa, la secuencia se enseña otra vez. Gana el último que queda; si fallan todos en la misma ronda, empatan (tope de 20 rondas). Puntos por la ronda alcanzada: 100, 60, 40 y 20.

---

### Minijuego: Rey de la Colina

Una zona circular aparece en la arena y salta a otro sitio cada 8 s; 2 s antes se ve dónde saldrá. Solo suma (1 punto por segundo) quien está dentro sin compañía: con dos o más la zona queda disputada. Con la cruceta se mueven con inercia y con **[A]** se lanzan hacia la última dirección para echar a los demás (recarga de 1,5 s). El móvil vibra suavemente con cada punto y suena en cada choque. Gana el primero que llega a 20 puntos o, a los 60 s, quien más tiempo acumule: 100, 60, 40 y 20 puntos de torneo (0 para quien no haya puntuado nada). Quien se desconecta queda el último sin puntos.

---

### Minijuego: Pesca

Cada jugador pesca desde su muelle en un estanque común: con la cruceta mueve la caña y manteniendo **[A]** carga el lanzamiento (cuanto más, más hondo). Cuando un pez muerde, el móvil vibra y suena, y hay 0,5 s para pulsar **[A]** (más medio ping, hasta 100 ms, como en Reflejos); pulsar sin picada espanta a los peces durante 1,5 s. Se recoge a golpes de **[A]**: si la tensión llega al máximo se rompe el sedal, y **[B]** lo afloja a cambio de perder algo de recogida. Esperando, **[B]** saca el anzuelo para lanzar de nuevo. Pez pequeño 1, mediano 3, grande 6 y bota 0; los grandes nadan más hondo. A los 90 s gana quien tiene más puntos: 100, 60, 40 y 20 puntos de torneo (0 para quien no haya puntuado). Quien se desconecta queda el último sin puntos.

---

### Juegos cooperativos

En los juegos marcados con **COOP** todos forman un solo equipo: ganan o pierden juntos. Los puntos de torneo son una base igual para todos (50 más 10 por estrella si se cumple el objetivo; si no, hasta 20 según lo conseguido) y un extra según la aportación de cada uno (20, 15, 10 y 5 al resto; 0 a quien no aporta nada). La pantalla de resultados muestra además un cartel con las estrellas del equipo. La parte común está en `src/minigames/coop.py`.

---

### Minijuego: La Mudanza (cooperativo)

Entre todos hay que llevar un sofá hasta el camión. Manteniendo **[A]** junto a un asa se agarra y la cruceta empuja desde ella: hace falta que empuje hacia el mismo lado algo menos de la mitad del grupo, y empujando en sentidos opuestos desde los extremos el sofá gira. Por las puertas estrechas solo cabe de frente, y quien se quedaría dentro de una pared se suelta. Cada golpe fuerte contra una pared cuenta: con 0-1 golpes son 3 estrellas, con 2-4 son 2 y con 5 o más, 1. Si el sofá llega con más de 40 s por delante se puede cargar además una estantería, que da una estrella más (hasta 3). Hay 120 s y tres casas distintas.

---

### Minijuego: Bomberos (cooperativo)

Una casa empieza a arder y el fuego se extiende habitación a habitación; con más jugadores, más deprisa. Con las manos vacías, manteniendo **[A]** junto a una boca de riego se llena un cubo. Con el cubo, **[A]** lo lanza si hay fuego en las dos celdas de delante o, si no, lo pasa al compañero que esté justo delante con las manos vacías (la cadena de cubos, mucho más rápida que ir andando con él). **[B]** coge y suelta mascotas, que hay que llevar a la ambulancia veterinaria antes de que el fuego las alcance y huyan. Pisar fuego fuerte aturde 1 s y hace soltar lo que se lleva. Ganan todos si en 120 s no queda fuego ni mascotas por salvar y se conserva al menos media casa: 1 estrella, 2 si se rescatan todas y 3 si además se salva más del 75 % de la casa. Hay tres casas distintas.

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

Consulta [harness/README.md](harness/README.md) para más detalles.

---

## 🚀 Próximos Pasos (Backlog)

- **[TASK-003](harness/tasks/TASK-003-server-websocket-hub.md)**: Servidor HTTP y Hub de WebSockets (DONE).
- **[TASK-004](harness/tasks/TASK-004-mobile-dpad-controller.md)**: Mando Web Táctil (D-Pad + Botones A/B) (DONE).
- **[TASK-005](harness/tasks/TASK-005-host-display-lobby-qr.md)**: Pantalla Host HDMI y Lobby con Código QR (DONE).
- **[TASK-008](harness/tasks/TASK-008-full-hd-resolution-support.md)**: Soporte y Configuración de Resolución Full HD (1080p) (DONE).
- **[TASK-011](harness/tasks/TASK-011-sound-effects-engine.md)**: Motor de Sonidos y Efectos de Audio (DONE).
- **[TASK-006](harness/tasks/TASK-006-minigames-lifecycle-engine.md)**: Motor y Ciclo de Vida de Minijuegos (DONE).
- **[TASK-009](harness/tasks/TASK-009-minigame-disk-shooter.md)**: Minijuego Disk Shooter (Disparo a Discos Menguantes) (DONE).
- **[TASK-010](harness/tasks/TASK-010-minigame-treadmill-dash.md)**: Minijuego Treadmill Dash (Carrera de Obstáculos en la Cinta) (DONE).
- **[TASK-012](harness/tasks/TASK-012-game-select-pause-podium.md)**: Selección de Juego, Pausa y Podio Final (DONE).
- **[TASK-013](harness/tasks/TASK-013-wifi-hotspot.md)**: Jugar sin red WiFi con punto de acceso propio (IN_PROGRESS, pendiente de probar en Raspberry Pi 3).
- **[TASK-014](harness/tasks/TASK-014-minigame-football.md)**: Minijuego Partido de Fútbol (DONE).
- **[TASK-015](harness/tasks/TASK-015-minigame-tank-battle.md)**: Minijuego Pelea de Tanques (DONE).
- **[TASK-016](harness/tasks/TASK-016-minigame-sinking-floor.md)**: Minijuego Suelo que se Hunde (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-017](harness/tasks/TASK-017-minigame-paint-floor.md)**: Minijuego Pintar el Suelo (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-018](harness/tasks/TASK-018-minigame-hot-potato.md)**: Minijuego Patata Caliente (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-019](harness/tasks/TASK-019-minigame-sumo.md)**: Minijuego Sumo en la Plataforma (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-020](harness/tasks/TASK-020-minigame-reflexes.md)**: Minijuego Reflejos (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-021](harness/tasks/TASK-021-minigame-snakes.md)**: Minijuego Serpientes (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-022](harness/tasks/TASK-022-minigame-catcher.md)**: Minijuego Recolector (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-023](harness/tasks/TASK-023-minigame-memory-race.md)**: Minijuego Carrera de Memoria (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-024](harness/tasks/TASK-024-minigame-king-of-the-hill.md)**: Minijuego Rey de la Colina (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-025](harness/tasks/TASK-025-minigame-fishing.md)**: Minijuego Pesca (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-026](harness/tasks/TASK-026-minigame-moving-day.md)**: Minijuego cooperativo La Mudanza (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-027](harness/tasks/TASK-027-minigame-firefighters.md)**: Minijuego cooperativo Bomberos (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-030](harness/tasks/TASK-030-controller-bigger-buttons.md)**: Botones del mando más grandes, incluida la cruceta (DONE).
- **[TASK-031](harness/tasks/TASK-031-bomb-dodge-idle-penalty.md)**: Bomb Dodge: penalizar quedarse quieto (TODO).
- **[TASK-032](harness/tasks/TASK-032-podium-longer.md)**: Mostrar el podio por más tiempo (DONE, descartada).
- **[TASK-033](harness/tasks/TASK-033-remember-players.md)**: Recordar jugadores en la Pi, con desplegable en el mando (DONE).
- **[TASK-034](harness/tasks/TASK-034-minigame-volleyball.md)**: Minijuego Voleibol (TODO).
- **[TASK-035](harness/tasks/TASK-035-minigame-build-house.md)**: Minijuego cooperativo Construir la casa (TODO).
- **[TASK-036](harness/tasks/TASK-036-manage-players.md)**: Borrar y renombrar jugadores (IN_PROGRESS, pendiente de probar con móviles reales).
- **[TASK-037](harness/tasks/TASK-037-player-history.md)**: Histórico de jugadores y podio histórico (TODO).
