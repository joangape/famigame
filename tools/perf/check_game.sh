#!/usr/bin/env bash
# Comprueba que un minijuego se dibuja exactamente igual que en la referencia.
#
#   tools/perf/check_game.sh sumo        # un minijuego (id sin «game:»)
#   tools/perf/check_game.sh all         # todos los minijuegos y las pantallas genéricas
#   tools/perf/check_game.sh screens     # solo las pantallas genéricas, con 2, 4 y 8 jugadores
#
# Compara, con 2, 4 y 8 jugadores, 16 capturas por juego (fotogramas 40, 80, ... 640) contra
# tools/perf/out/campaign/base-p{2,4,8}/ (y base-screens/ con «all»), que se generaron con
# el código de main antes de optimizar. «screens» usa base-screens-p{2,4,8}/ (6 pantallas x 16). Sale con código 1 si algo difiere, y deja las
# máscaras de diferencias (negro = distinto) en la carpeta temporal que imprime.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  sed -n '2,10p' "$0"
  exit 2
fi

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
BASE=$ROOT/tools/perf/out/campaign
PY=$ROOT/.venv/bin/python
FRAMES=$(python3 -c "print(','.join(str(f) for f in range(40, 660, 40)))")
export SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
cd "$ROOT"

ID=$1
WORK=$(mktemp -d)
STATUS=0

for N in 2 4 8; do
  BEFORE=$BASE/base-p$N
  [[ $ID == screens ]] && BEFORE=$BASE/base-screens-p$N
  [[ -d $BEFORE ]] || { echo "Falta la referencia $BEFORE"; exit 2; }
  if [[ $ID == screens ]]; then
    TARGET=screens
    SRC=$BEFORE
  elif [[ $ID == all ]]; then
    TARGET=games
    SRC=$BEFORE
  else
    TARGET=game:$ID
    SRC=$WORK/before-p$N
    mkdir -p "$SRC"
    cp "$BEFORE"/game_"${ID}"_*.png "$SRC"/ 2>/dev/null || { echo "Sin referencia para el juego '$ID'"; exit 2; }
  fi
  $PY tools/perf/bench.py run $TARGET --players $N --snapshot "$WORK/after-p$N" --snapshot-frames "$FRAMES" > "$WORK/run-p$N.txt" 2>&1 \
    || { echo "Falló el banco de pruebas con $N jugadores:"; tail -15 "$WORK/run-p$N.txt"; exit 1; }
  printf "%s, %d jugadores: " "$ID" "$N"
  if $PY tools/perf/bench.py compare "$SRC" "$WORK/after-p$N" > "$WORK/cmp-p$N.txt" 2>&1; then
    echo "IGUAL ($(ls "$SRC" | wc -l) capturas)"
  else
    echo "DIFERENTE"; grep -vE "^IGUAL|pygame-ce" "$WORK/cmp-p$N.txt" | head -8; STATUS=1
  fi
done

if [[ $ID == all ]]; then
  $PY tools/perf/bench.py run screens --snapshot "$WORK/after-screens" > /dev/null 2>&1
  printf "pantallas genéricas: "
  if $PY tools/perf/bench.py compare "$BASE/base-screens" "$WORK/after-screens" > "$WORK/cmp-screens.txt" 2>&1; then
    echo "IGUAL"
  else
    echo "DIFERENTE"; grep -vE "^IGUAL|pygame-ce" "$WORK/cmp-screens.txt" | head -8; STATUS=1
  fi
fi

[[ $STATUS -eq 0 ]] && rm -rf "$WORK" || echo "Detalles en $WORK"
exit $STATUS
