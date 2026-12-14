# TASK-013: Jugar sin red WiFi (punto de acceso propio)

- **Status**: IN_PROGRESS
- **Priority**: P1
- **Epic**: EPIC-01

## Descripción
Al arrancar, si no hay red, el equipo (con NetworkManager) crea la WiFi abierta `famigame_wifi` para los mandos. Se usa un punto de acceso (modo AP), no una red ad-hoc (IBSS), por compatibilidad con los móviles.

## Criterios de Aceptación
- [x] WiFi apagada: se enciende y se espera 60 s a una red conocida, con cuenta atrás en pantalla.
- [x] Sin red: se crea `famigame_wifi` sin contraseña; el lobby muestra su nombre y el QR apunta a ella.
- [x] WiFi encendida sin conexión: se crea directamente.
- [x] El lobby indica el modo (AdHoc o WLAN) y el SSID.
- [x] Pruebas con `nmcli` simulado en `tests/test_network.py`.

## Verificación
- [ ] Probado en una Raspberry Pi 3 con móviles Android e iOS.
