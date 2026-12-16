#!/usr/bin/env bash
# Ejecuta tools/perf/bench.py en la Raspberry Pi con el código del árbol de trabajo actual.
#
# Uso (desde la raíz del repo):
#   tools/perf/run_on_pi.sh famigame@192.168.1.40 run lobby game:sumo --fullscreen --profile
#   tools/perf/run_on_pi.sh famigame@192.168.1.40 run games --fullscreen --json out/games.json
#
# - Copia main.py, requirements.txt, src/ y tools/ a ~/famigame-bench en la Pi (no toca el
#   juego instalado en ~/famigame) y usa su entorno virtual.
# - Para famigame.service mientras mide (no pueden usar la pantalla dos procesos) y lo
#   vuelve a arrancar al terminar, también si falla o se interrumpe.
# - Lo que se escriba en out/ (rutas relativas: --json out/x.json, --snapshot out/capturas)
#   se trae a tools/perf/out/pi/ en este equipo.
# - Para localizar la Pi en la red: docs/deploy-rpi.md, apartado 6.
set -euo pipefail

if [[ $# -lt 2 ]]; then
  sed -n '2,15p' "$0"
  exit 2
fi

HOST=$1
shift
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
REMOTE=famigame-bench
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST")

echo "== Copiando el código a $HOST:~/$REMOTE"
(cd "$ROOT" && tar -cz --exclude=__pycache__ --exclude='tools/perf/out' main.py requirements.txt src tools) |
  "${SSH[@]}" "rm -rf ~/$REMOTE && mkdir -p ~/$REMOTE/out && tar -xz -C ~/$REMOTE"

ARGS=$(printf '%q ' "$@")
echo "== Midiendo en la Pi: bench.py $*"
set +e
"${SSH[@]}" "
  trap 'sudo systemctl start famigame 2>/dev/null' EXIT
  sudo systemctl stop famigame 2>/dev/null
  cd ~/$REMOTE
  SDL_VIDEODRIVER=kmsdrm SDL_RENDER_DRIVER=opengles2 PYTHONUNBUFFERED=1 \
    ~/famigame/.venv/bin/python tools/perf/bench.py $ARGS
" 2> >(grep -v 'unable to resolve host' >&2)
STATUS=$?
set -e

if "${SSH[@]}" "test -n \"\$(ls -A ~/$REMOTE/out 2>/dev/null)\""; then
  mkdir -p "$ROOT/tools/perf/out/pi"
  scp -q -r -o BatchMode=yes "$HOST:$REMOTE/out/." "$ROOT/tools/perf/out/pi/"
  echo "== Resultados copiados a tools/perf/out/pi/"
fi
exit $STATUS
