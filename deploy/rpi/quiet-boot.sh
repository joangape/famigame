#!/bin/bash
# Arranque silencioso de la Raspberry Pi: pantalla negra hasta que aparece el juego.
#
#   sudo quiet-boot.sh          activa el arranque silencioso (se puede repetir)
#   sudo quiet-boot.sh --undo   recupera los ficheros originales
#
# Los mensajes no se pierden: van a la consola 3 (Ctrl+Alt+F3) y a journalctl.
# Los originales quedan en la misma partición como *.famigame-orig, para poder
# recuperarlos desde otro equipo si la Pi no arrancara.
set -euo pipefail

BOOT=${BOOT_DIR:-/boot/firmware}
CMDLINE=$BOOT/cmdline.txt
CONFIG=$BOOT/config.txt
MARK="# Famigame: arranque silencioso"

# Sustituye un fichero de golpe: un corte de corriente no lo deja a medias.
replace() {
  cat >"$1.new"
  sync "$1.new"
  mv "$1.new" "$1"
}

case "${1:-}" in
  "") ;;
  --undo)
    for file in "$CMDLINE" "$CONFIG"; do
      [[ -f $file.famigame-orig ]] || continue
      replace "$file" <"$file.famigame-orig"
      rm "$file.famigame-orig"
    done
    sync
    echo "Arranque original recuperado. Se aplica al reiniciar."
    exit 0
    ;;
  *)
    sed -n '2,5p' "$0"
    exit 2
    ;;
esac

read -r -a words <"$CMDLINE" || true # el fichero puede no acabar en salto de línea
if [[ " ${words[*]} " != *" root="* ]]; then
  echo "ERROR: $CMDLINE no tiene «root=». No se cambia nada." >&2
  exit 1
fi

result=()
for word in "${words[@]}"; do
  case "$word" in
    console=tty1) result+=(console=tty3) ;;
    quiet | logo.nologo | loglevel=* | vt.global_cursor_default=* | systemd.show_status=*) ;;
    *) result+=("$word") ;;
  esac
done
result+=(quiet loglevel=3 logo.nologo vt.global_cursor_default=0 systemd.show_status=false)

for file in "$CMDLINE" "$CONFIG"; do
  [[ -f $file.famigame-orig ]] || cp "$file" "$file.famigame-orig"
done
sync

echo "${result[*]}" | replace "$CMDLINE"
if ! grep -qxF "$MARK" "$CONFIG"; then
  { cat "$CONFIG"; printf '\n[all]\n%s\ndisable_splash=1\n' "$MARK"; } | replace "$CONFIG"
fi
sync
echo "Arranque silencioso activado. Se aplica al reiniciar."
