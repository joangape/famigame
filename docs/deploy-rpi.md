# Despliegue de Famigame en una Raspberry Pi 3B+

Guía de cómo se desplegó Famigame en una Raspberry Pi y de todo lo que hubo que descubrir por el
camino. Sirve para repetirlo a mano y como especificación del script de la
[TASK-029](../harness/tasks/TASK-029-raspberry-pi-deploy-script.md).

**Estado (2026-12-15):** el juego arranca solo al encender la Pi, muestra el lobby por HDMI, los
móviles se conectan y se ha jugado una partida de sumo. Va a ~18 FPS
([TASK-028](../harness/tasks/TASK-028-raspberry-pi-performance.md)). El sonido por HDMI funciona
en una TV (2026-12-16); el monitor LG UltraGear no lo reproduce (§7.6).

Convenciones de esta guía: **[probado]** se ejecutó y funcionó; **[sin probar]** es una propuesta;
**[hipótesis]** es una causa probable que no se ha demostrado.

---

## 1. Requisitos

| Elemento | Lo usado |
|---|---|
| Placa | Raspberry Pi 3 Model B Plus Rev 1.3 (64 bits, 1 GB). Solo WiFi de 2,4 GHz en la 3B; la 3B+ admite también 5 GHz. |
| Sistema | Raspberry Pi OS **Lite de 64 bits**, Debian 13 «trixie», imagen de referencia 2026-12-11, kernel `6.18.65+rpt-rpi-v8`, Python 3.13.5. |
| Pantalla | Monitor LG UltraGear por HDMI (2560×1440 a 144 Hz nativo, ver §7.5). |
| Fuente | **5 V y 2,5 A como mínimo.** Con la usada hay avisos de bajo voltaje (`vcgencmd get_throttled` → `0x50005`). |
| Equipo de preparación | Linux con lector de tarjetas, `udisksctl`, `python3`, `ssh` y `nmcli`. **No hace falta root.** |
| Red en el primer arranque | **Internet** (para `apt` y `pip`), por cable o por WiFi. |

## 2. Cómo funciona

La imagen de Raspberry Pi OS (Trixie) trae **`cloud-init`**, que lee en el primer arranque los
ficheros `user-data`, `network-config` y `meta-data` de la partición `bootfs` (FAT, la primera de
la tarjeta). Así se puede preparar todo desde otro equipo sin tocar el sistema de ficheros ext4.

```
equipo de preparación                       Raspberry Pi
─────────────────────                       ────────────────────────────────────────────
bootfs/user-data      ──►  cloud-init  ──►  crea usuario, SSH, polkit, asound.conf,
bootfs/network-config                        servicios y el script de instalación
bootfs/famigame.tar.gz ─────────────────►   /boot/firmware/famigame.tar.gz
                                            famigame-install.service (reintenta hasta acabar):
                                              apt → venv → pip → habilita famigame.service → reinicia
                                            famigame.service → main.py --fullscreen (KMS/DRM)
```

### Ficheros en `bootfs`

| Fichero | Origen en el repo | Función |
|---|---|---|
| `user-data` | `deploy/rpi/user-data` | Usuario, SSH, ficheros del sistema, servicios y orden de instalar. `__SSH_KEYS__` se sustituye por las claves públicas. |
| `network-config` | `deploy/rpi/network-config` | Red del primer arranque: cable (DHCP) y, opcional, WiFi. |
| `famigame.tar.gz` | generado | `main.py`, `requirements.txt`, `src/` y `deploy/rpi/quiet-boot.sh`. |

Contenido de `user-data` (ver el fichero para el detalle):

- **Usuario `famigame`**: grupos `sudo, video, render, input, audio, netdev`; sin contraseña
  (`lock_passwd: true`), solo acceso SSH por clave (`ssh_pwauth: false`) y `sudo` sin contraseña.
  Hostname `famigame`.
- **`/etc/polkit-1/rules.d/50-famigame.rules`**: permite al usuario `famigame` gestionar
  NetworkManager sin sesión de escritorio (necesario para crear la WiFi propia `famigame_wifi`,
  TASK-013). **[sin probar en la Pi]**
- **`/etc/asound.conf`**: sonido por HDMI, tarjeta 1.
- **`/etc/systemd/system/famigame.service`**: arranca el juego en la consola `tty1`.
  `Environment=SDL_VIDEODRIVER=kmsdrm SDL_RENDER_DRIVER=opengles2 PYTHONUNBUFFERED=1`,
  `ExecStart=.venv/bin/python main.py --fullscreen`, `Restart=on-failure`.
- **`/etc/systemd/system/famigame-install.service`** y **`/usr/local/sbin/famigame-install`**:
  instalación que se **reintenta en cada arranque** hasta que existe `/var/lib/famigame-installed`.
- **`runcmd`**: activa SSH, habilita y lanza `famigame-install.service` (con `--no-block`, para
  no bloquear a `cloud-init`).

Qué hace `famigame-install`: espera hasta 5 min a tener DNS (si no hay, sale con error y el
mensaje «sin Internet»), muestra la IP, hace `apt-get install python3-venv dnsmasq-base libgbm1
libegl1 libgles2 libgl1-mesa-dri`, descomprime el código en `/home/famigame/famigame`, crea el
`venv`, instala `requirements.txt` con `PIP_CONFIG_FILE=/dev/null` y `--only-binary=:all:` (solo
ruedas de PyPI, sin compilar), habilita `famigame.service`, desactiva `getty@tty1`, activa el
arranque silencioso (§13) y reinicia.
Copia su registro a `bootfs/famigame-install.log`, legible desde otro equipo.

## 3. Preparar la tarjeta [probado]

Todos los comandos desde la raíz del repo, con la tarjeta ya grabada con Raspberry Pi Imager
(Raspberry Pi OS Lite 64 bits). Lo que se personalice en Imager **no se usó**: en la primera
prueba el usuario y la WiFi puestos en Imager no estaban en la tarjeta, que traía las plantillas
de fábrica (todo comentado). El script no debe depender de ello.

1. **Montar `bootfs`** y comprobar la imagen:

   ```bash
   lsblk -o NAME,SIZE,FSTYPE,LABEL            # p. ej. mmcblk0p1 = bootfs, mmcblk0p2 = rootfs
   udisksctl mount -b /dev/mmcblk0p1
   cat /run/media/$USER/bootfs/issue.txt       # versión de la imagen
   ```
   Una tarjeta nunca arrancada tiene `rootfs` de ~2,4 GB; se expande sola en el primer arranque.
2. **Copia de seguridad** de las plantillas originales: `user-data.orig`, `network-config.orig`.
3. **Paquete del código** (el repo no se clona en la Pi; así se despliega lo que hay en el árbol,
   también lo que aún no tiene commit):

   ```bash
   tar -czf /run/media/$USER/bootfs/famigame.tar.gz --exclude=__pycache__ \
     main.py requirements.txt src deploy/rpi/quiet-boot.sh
   ```
4. **`user-data`**: copiar `deploy/rpi/user-data` sustituyendo `__SSH_KEYS__` por una línea
   `      - <tipo> <clave>` (6 espacios) por cada clave pública de `~/.ssh/*.pub` (sin comentario).
5. **`network-config`**: copiar `deploy/rpi/network-config`. Con cable no hace falta nada más.
   Para WiFi ver §5.
6. **País de la WiFi** en `cmdline.txt` (una sola línea): `cfg80211.ieee80211_regdom=ES`
   (la imagen traía `DE`). Sin país la radio WiFi queda bloqueada.
7. **Desmontar**: `sync && udisksctl unmount -b /dev/mmcblk0p1`.

Lectura de la WiFi del equipo de preparación sin mostrarla, como se hizo:

```bash
N=$(nmcli -t -f NAME,TYPE connection show --active | grep ':802-11-wireless$' | head -1 | sed 's/:802-11-wireless$//')
SSID=$(nmcli -g 802-11-wireless.ssid connection show "$N")
nmcli -s -g 802-11-wireless-security.psk connection show "$N"   # contraseña, solo por tubería
```

## 4. Primer arranque

1. Conectar HDMI **con el monitor encendido** (ver §7.3) y, si se usa cable, el cable de red.
2. Encender. Se ve el arranque; después `== Instalando Famigame`, `== Red: <ip>` y la instalación.
3. La Pi reinicia sola y aparece el lobby con el QR.

Si no hay Internet, la instalación falla (`== ERROR: sin Internet`) y **se reintenta en el
siguiente arranque**: basta con conectar el cable y reiniciar. No es necesario volver a grabar.

Tiempos: lo medido es solo que la espera sin red dura ~5 min antes de rendirse. **No se midió el
tiempo de una instalación completa con red.**

## 5. WiFi

### Lo que se hizo [probado]: crear la conexión por SSH, con la Pi ya instalada y por cable

```bash
# En el equipo de preparación: genera el fichero por tubería (la contraseña no va en argumentos)
... | ssh famigame@<ip> 'sudo install -m 600 -o root -g root /dev/stdin \
        /etc/NetworkManager/system-connections/famigame-wifi.nmconnection'
ssh famigame@<ip> 'sudo nmcli connection reload; sudo nmcli radio wifi on'
```

Contenido del `.nmconnection`: `[connection]` con `id=famigame-wifi`, un `uuid` nuevo,
`type=wifi`, `interface-name=wlan0`, `autoconnect=true`; `[wifi]` con `mode=infrastructure` y
`ssid`; `[wifi-security]` con `key-mgmt=wpa-psk` y `psk`; `[ipv4] method=auto`; `[ipv6]
method=auto`. Comprobación: `nmcli device` muestra `wlan0 connected` y `ping -I wlan0 1.1.1.1`
responde. Funcionó con una red de **5 GHz (canal 112, DFS) y WPA2/WPA3 mixto** en la 3B+.
Tras reiniciar sin cable volvió a conectar sola, con IP distinta.

### Lo que NO funcionó

- Poner la WiFi en `network-config` y **cambiar `instance_id` en `meta-data`** para que
  `cloud-init` lo reaplicase. **No sirve:** `/var/lib/cloud/data/instance-id` seguía siendo
  `nocloud` y los ficheros escritos por `cloud-init` conservaban la fecha del primer arranque.
  `cloud-init` solo aplica `user-data` y `network-config` **una vez**.
- Con la radio bloqueada: `nmcli radio` mostraba `wifi disabled` y `/var/lib/systemd/rfkill`
  tenía `wlan` a 1 (bloqueada). `nmcli radio wifi on` la desbloquea.

### Para el script [sin probar]

En una tarjeta recién grabada, `network-config` debería aplicarse en el primer arranque, pero **no
se ha comprobado** (la prueba se hizo después de un primer arranque ya consumido). Opciones:
(a) escribir la WiFi en `network-config` y verificarlo en una tarjeta nueva; (b) escribir el
`.nmconnection` desde `user-data` con `write_files` (permisos `0600`) más
`nmcli radio wifi on` en `runcmd`; (c) hacerlo por SSH tras el primer arranque, como arriba.
No guardar nunca la contraseña en el repo.

## 6. Encontrar la Pi en la red [probado]

`famigame.local` **no se resolvió** desde el equipo de preparación. Se buscó con un barrido y la
dirección MAC (las Pi 3B+ empiezan por `b8:27:eb`; otros prefijos de Raspberry Pi: `dc:a6:32`,
`e4:5f:01`, `2c:cf:67`, `d8:3a:dd`, `28:cd:c1`):

```bash
N=$(ip -4 -o addr show <interfaz> | awk '{print $4}'); P=${N%.*}
for i in $(seq 1 254); do ping -c1 -W1 $P.$i >/dev/null 2>&1 & done; wait
ip neigh show | grep -iE 'b8:27:eb|dc:a6:32|e4:5f:01|2c:cf:67|d8:3a:dd'
```

Cable y WiFi tienen MAC e IP distintas. La primera conexión SSH a una IP nueva exige aceptar la
clave del equipo (`-o StrictHostKeyChecking=accept-new`).

## 7. Incidencias y soluciones

### 7.1 La instalación falla por falta de red [probado]
`Temporary failure in name resolution` en `apt` y `pip`, y `No matching distribution found for
pygame-ce`. Causa: la Pi no tenía Internet. Se reintenta en el siguiente arranque. Ese primer
script, además, esperaba 5 min a la red y **seguía** igualmente en vez de parar con un mensaje.
Las mejoras posteriores del script (aviso «sin Internet», mostrar la IP) no llegaron a la Pi
probada porque `cloud-init` no reescribe los ficheros (§5); en una tarjeta nueva sí estarán.

### 7.2 Mensajes inofensivos
- `tar: ... time stamp ... is ... s in the future`: la Pi aún no tiene la hora (sin red/NTP).
- `sudo: unable to resolve host famigame`: falta el nombre en `/etc/hosts`.
- `Undervoltage detected!`: **no es inofensivo**, ver la fuente en §1.

### 7.3 `pygame.error: kmsdrm not available` [probado]
Causa real: **no había monitor conectado** (`/sys/class/drm/card0-HDMI-A-1` → `disconnected`);
SDL no tiene salida de vídeo y da este mismo error. La Pi estaba junto al router sin pantalla.
Además, Raspberry Pi OS Lite no trae `libgbm1`, `libegl1` ni `libgles2`; se instalaron junto con
`libgl1-mesa-dri` y están en el script de instalación. No se comprobó si esas librerías eran por
sí solas imprescindibles. El `pygame-ce` de PyPI para ARM64 **sí** incluye `kmsdrm`
(comprobado en la rueda antes de desplegar).

Diagnóstico útil: con el servicio parado,

```bash
SDL_VIDEODRIVER=kmsdrm SDL_LOGGING="*=debug" python main.py --frames 60 --no-wifi-setup --port 0
cat /sys/class/drm/card0-HDMI-A-1/status
```

Los errores de Python **no salen** en `journalctl -u famigame`; hay que ejecutar a mano.

### 7.4 Pantalla en negro tras la consola de arranque [probado]
El juego corría, el servidor respondía y la Pi emitía imagen, pero el monitor mostraba negro.
Causa (con `SDL_LOGGING="*=debug"` y `LIBGL_DEBUG`): SDL creaba el renderizador **`opengl`**
(OpenGL de escritorio) sobre un contexto GLES y todas las llamadas fallaban
(`GL_INVALID_OPERATION`, `incompatible format = GL_BGRA`). Solución: **`SDL_RENDER_DRIVER=opengles2`**
(en el servicio). Con ella una prueba de colores se vio bien.

### 7.5 El monitor y los modos de vídeo
El monitor anuncia 2560×1440 a 144/120/60 Hz (leído de la EDID); la Pi 3 no puede emitir el
modo 1440p ni 4K, así que solo ofrece hasta 1080p. La consola de arranque usa **1920×1080 a
60 Hz** (148,5 MHz), y fue un falso sospechoso: el negro no venía de ahí. El juego arranca a
1280×720 (`--fullscreen` sin `--fhd`).

### 7.6 Sonido [probado]
La Pi tiene dos salidas: tarjeta 0 = toma de auriculares, tarjeta 1 = HDMI (`vc4hdmi`).
ALSA usa la 0 por defecto, así que sin configurar no sale por el monitor. Solución:
`/etc/asound.conf`:

```
defaults.pcm.card 1
defaults.ctl.card 1
```

Comprobado: `aplay` con un WAV por el dispositivo por defecto termina sin errores; con el juego en
marcha `/proc/asound/card1/pcm0p/sub0/status` está en `RUNNING` con el proceso del juego como
propietario (formato `IEC958_SUBFRAME_LE`, 44100 Hz); el volumen de la tarjeta 1 está al máximo;
el monitor anuncia LPCM de 32/44,1/48 kHz en `/proc/asound/card1/eld#0`; el motor de sonido
inicializa `pygame.mixer` sin errores.

**Resultado (2026-12-16):** con una TV por HDMI el sonido se oye. Con el monitor LG UltraGear no
se oía nada, ni siquiera la prueba de voz, aunque la Pi lo enviaba sin errores. **[hipótesis]** El
monitor no tiene altavoces: que anuncie audio en su EDID no garantiza que lo reproduzca (muchos
monitores solo lo sacan por su conector de auriculares).

Prueba de sonido, con el juego parado:

```bash
sudo systemctl stop famigame
speaker-test -D hdmi:CARD=vc4hdmi,DEV=0 -c 2 -t wav -l 2   # una voz dice «Front Left / Front Right»
sudo systemctl start famigame
```

Si la pantalla no tiene altavoces: conectar altavoces a su salida de auriculares, o a la toma de
3,5 mm de la Pi cambiando `/etc/asound.conf` a la tarjeta 0 (`defaults.pcm.card 0` y
`defaults.ctl.card 0`). **[sin probar]**

### 7.7 Rendimiento [probado, sin resolver]
~18 FPS a 720p en el lobby. Detalle y mediciones en la TASK-028. Se subió un cambio que guarda
el fondo estático en caché (`src/host_ui.py`), que da ~2 FPS más.

## 8. Comprobar una instalación [probado]

```bash
ssh famigame@<ip>
systemctl is-active famigame                  # active
ls /var/lib/famigame-installed                # existe
tail -n 20 /var/log/famigame-install.log
sudo journalctl -u famigame -b --no-pager
vcgencmd get_throttled                        # 0x0 = sin problemas de alimentación
nmcli device                                  # eth0 / wlan0 connected
cat /sys/class/drm/card0-HDMI-A-1/status      # connected
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/    # 200
```

## 9. Actualizar el código con la Pi instalada [probado]

```bash
tar -cz --exclude=__pycache__ main.py requirements.txt src deploy/rpi/quiet-boot.sh |
  ssh famigame@<ip> 'tar -xz -C famigame && sudo systemctl restart famigame'
```

Los jugadores recordados están en `~/.local/share/famigame/players.json`, fuera de la carpeta del
código, así que actualizar no los borra.

Si cambia `requirements.txt`: `famigame/.venv/bin/pip install -r famigame/requirements.txt` en la Pi.
Para probar a mano un cambio hay que **parar el servicio** antes (`sudo systemctl stop famigame`),
porque dos procesos no pueden usar a la vez la pantalla ni el sonido.

## 10. Estado final de la Pi probada

- `/etc/systemd/system/famigame.service` es la de la **primera** instancia y **no** lleva
  `SDL_RENDER_DRIVER`; esa variable la aporta `/etc/systemd/system/famigame.service.d/override.conf`.
  En una tarjeta nueva, `user-data` ya la incluye en el servicio y el `override.conf` sobra.
- `/etc/asound.conf` y `famigame-wifi.nmconnection` se crearon por SSH.
- Paquetes añadidos a mano: `libgbm1 libegl1 libgles2 libgl1-mesa-dri`.
- `/usr/local/sbin/famigame-install` es la versión inicial: no tiene el aviso «sin Internet» ni muestra la IP.
- `getty@tty1` desactivado, `famigame` y `famigame-install` habilitados.

## 11. Pendiente de comprobar

- [x] Que el sonido se oye por HDMI (en una TV).
- [ ] Creación de la WiFi propia `famigame_wifi` sin red conocida (TASK-013) y regla de polkit.
- [ ] Una instalación completa de una tarjeta nueva, de principio a fin, sin pasos manuales.
- [ ] `network-config` con WiFi en una tarjeta nueva (§5).
- [ ] Alimentación sin avisos de bajo voltaje (`0x0`).
- [ ] Móviles Android e iOS por el QR (se probó el sumo, sin detallar dispositivos).
- [ ] Rendimiento de cada minijuego (TASK-028).

## 12. Notas para escribir el script (TASK-029)

- Orden: montar `bootfs` → copias `.orig` → paquete → `user-data` con las claves → `network-config`
  → `cmdline.txt` (país) → `sync` → desmontar. Todo sin root.
- Las claves SSH y la WiFi se leen del equipo y no se escriben en el repo ni se muestran.
- Detectar la tarjeta por la etiqueta `bootfs` y comprobar que es una imagen de Raspberry Pi OS
  (`issue.txt`) antes de escribir.
- Debe haber monitor conectado y encendido en la primera prueba de vídeo; el script puede avisar.
- Opción de actualizar el código en una Pi ya instalada (§9) y de localizarla en la red (§6).
- Datos aprendidos que no hay que olvidar: país `ES`, librerías de vídeo, `SDL_RENDER_DRIVER=opengles2`,
  `/etc/asound.conf` y reintento de la instalación en cada arranque.

## 13. Arranque silencioso [probado]

`deploy/rpi/quiet-boot.sh` deja la pantalla en negro hasta la animación del juego. En una tarjeta
nueva lo ejecuta la instalación. En una Pi ya instalada, después de actualizar el código (§9):

```bash
ssh famigame@<ip> 'sudo bash famigame/deploy/rpi/quiet-boot.sh && sudo reboot'
ssh famigame@<ip> 'sudo bash famigame/deploy/rpi/quiet-boot.sh --undo && sudo reboot'   # deshacer
```

- **`cmdline.txt`**: pasa la consola de `tty1` a `tty3` y añade `quiet loglevel=3 logo.nologo
  vt.global_cursor_default=0 systemd.show_status=false`.
- **`config.txt`**: añade `disable_splash=1` (sin la pantalla arcoíris).
- **Diagnóstico**: los mensajes siguen en `journalctl -b` y en la consola 3 (`Ctrl+Alt+F3`).
- **Si la Pi no arranca**: en otro equipo, copiar en `bootfs` `cmdline.txt.famigame-orig` sobre
  `cmdline.txt` y `config.txt.famigame-orig` sobre `config.txt`.
- `--undo` recupera los ficheros tal como estaban al activarlo: se pierden los cambios posteriores.

Medido el 2026-12-25 desde que arranca el kernel: el servicio se lanza a los ~52 s y el juego abre
el sonido, justo antes de la animación, a los ~63 s. Ese es el tiempo aproximado en negro.
