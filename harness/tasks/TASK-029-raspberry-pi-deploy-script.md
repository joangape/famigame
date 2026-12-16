# TASK-029: Script de despliegue en Raspberry Pi

- **Status**: TODO
- **Priority**: P2
- **Epic**: EPIC-08

## Descripción
Crear un script que prepare la tarjeta SD de una Raspberry Pi con Raspberry Pi OS Lite y deje Famigame instalado y arrancando solo, a partir de los pasos probados a mano en [docs/deploy-rpi.md](../../docs/deploy-rpi.md). Las plantillas están en `deploy/rpi/`.

## Criterios de Aceptación
- [ ] El script monta `bootfs`, copia `user-data`, `network-config` y el paquete del código, y desmonta.
- [ ] Las claves SSH y la WiFi se leen del equipo sin mostrarse ni guardarse en el repositorio.
- [ ] La WiFi se configura de forma que funcione desde el primer arranque (no basta con `network-config`: ver las incidencias de `docs/deploy-rpi.md`).
- [ ] Incluye todo lo descubierto en la prueba: librerías `libgbm1`, `libegl1`, `libgles2` y `libgl1-mesa-dri`, `SDL_RENDER_DRIVER=opengles2`, sonido por HDMI y país `ES`.
- [ ] Opción para actualizar el código en una Pi ya instalada.

## Verificación
- [ ] Probado desde una tarjeta recién grabada hasta ver el lobby, sin pasos manuales.
