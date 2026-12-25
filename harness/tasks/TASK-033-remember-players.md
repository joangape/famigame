# TASK-033: Recordar jugadores en la Pi

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-02

## Descripción
La Pi guarda los nombres de los jugadores que se han conectado y el mando ofrece un desplegable para elegir uno o registrar otro nuevo. El nombre es único e identifica al jugador. En esta iteración solo se recuerda el nombre; color y forma se siguen asignando por orden de llegada.

## Especificación

### Nombres
- Máximo 16 caracteres, sin espacios al principio ni al final.
- Dos nombres son iguales si coinciden al ignorar mayúsculas, tildes y espacios sobrantes («José» = « jose »). La ñ es distinta de la n. Se muestra el nombre tal como se registró.
- No hay jugadores sin nombre. El servidor ofrece un nombre genérico libre («Jugador N»), que se ve como placeholder y se aplica si el usuario acepta sin escribir. Una vez aceptado, se registra como cualquier otro.

### Entrada desde el mando
- **Jugador nuevo**: si el nombre ya está registrado, el servidor lo rechaza, esté o no conectado ese jugador. El mensaje indica que lo elija en la lista si es suyo o que lo cambie (por ejemplo, con un sufijo).
- **Jugador conocido**: se elige en el desplegable. Si ya está conectado desde otro dispositivo, aparece marcado como conectado y no se puede elegir; el servidor también lo rechaza. El usuario espera o reintenta.
- El desplegable va del más reciente al más antiguo e incluye «Soy nuevo…», que muestra el campo de texto. Sin jugadores guardados se muestra directamente el campo.
- En un móvil que ya jugó, su último nombre aparece ya seleccionado. Si la Pi no lo conoce, aparece escrito en el campo de jugador nuevo.
- Sin PIN: cualquiera puede elegir un jugador conocido que no esté conectado.
- Si dos móviles registran el mismo nombre a la vez, entra el primero y el segundo recibe el rechazo. Si era un nombre genérico, se le ofrece otro.
- Con la partida en curso solo vuelven quienes ya estaban, y no se registran nombres nuevos.

### Protocolo
- `join` indica si el jugador es nuevo o conocido.
- `join_rejected` incluye un motivo legible por el cliente: nombre ya registrado, jugador ya conectado, jugador desconocido o partida en curso.
- El mando obtiene del servidor los jugadores conocidos, cuáles están conectados y el nombre genérico ofrecido. La lista se mantiene al día mientras la pantalla de entrada está abierta.

### Persistencia
- El nombre se guarda al entrar con éxito, no al escribirlo.
- Fichero JSON fuera de la carpeta del código, para que sobreviva a las actualizaciones, con un formato ampliable (TASK-036 y TASK-037).
- Está en `~/.local/share/famigame/players.json` (se cambia con `--players-file`). El orden de la lista es la antigüedad: no se guardan fechas, porque la Pi sin red no tiene la hora.
- Escritura atómica, para que un corte de corriente no lo corrompa. Si está dañado, se aparta y el juego arranca con la lista vacía.
- Un fallo al guardar no impide jugar.

## Fuera de alcance
- Borrar y renombrar jugadores: [TASK-036](TASK-036-manage-players.md).
- Puntuaciones, histórico y podio histórico: [TASK-037](TASK-037-player-history.md).
- Recordar color y forma.

## Criterios de Aceptación
- [x] Los nombres persisten tras reiniciar la Pi y tras actualizar el código.
- [x] El mando muestra un desplegable con los jugadores conocidos y permite registrar uno nuevo.
- [x] Registrar como nuevo un nombre existente se rechaza, también si solo cambian mayúsculas, tildes o espacios.
- [x] Un jugador ya conectado aparece marcado y no puede entrar desde otro dispositivo.
- [x] Aceptar sin escribir aplica y registra el nombre genérico ofrecido.
- [x] Un móvil que ya jugó muestra su nombre seleccionado y entra con un toque.
- [x] Quien se desconecta en plena partida puede volver a ella.
- [x] Un fichero dañado o que no se puede escribir no impide jugar.
- [x] Pruebas de persistencia, de comparación de nombres y del protocolo.

## Verificación
- [ ] Probado con dos móviles reales y la Pi, incluido un reinicio.
