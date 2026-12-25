# TASK-030: Botones del mando más grandes

- **Status**: DONE
- **Priority**: P2
- **Epic**: EPIC-02

## Descripción
Agrandar los controles del mando web, incluida la cruceta. Antes las celdas de la cruceta medían 58 px y los botones A y B 72 px (`src/web/style.css`).

- Un 50% más grandes: celdas de 87 px y botones de 108 px. Si la pantalla no da para tanto, se reducen lo justo para caber.
- Zona táctil de A y B mucho mayor que el círculo: se reparten a medias todo el espacio que deja libre la cruceta.
- A y B vibran con dos pulsos cortos (`navigator.vibrate([45, 40, 35])`; iOS no lo admite).
- En apaisado, la cruceta va a la izquierda y A/B a la derecha.

## Criterios de Aceptación
- [x] Cruceta, A y B más grandes en vertical y en horizontal.
- [x] Caben sin solaparse ni hacer scroll en pantallas estrechas.
- [x] A y B con zona táctil ampliada y vibración extra corta.
- [x] Probado con móviles reales.
