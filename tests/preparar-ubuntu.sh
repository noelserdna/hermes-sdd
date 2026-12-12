#!/usr/bin/env bash
# windows/preparar-ubuntu.sh instala el Hermes probado, no el último (SE-7): el instalador de Hermes recibe --commit con el
# de lib/comprobar-hermes.sh --probada. Aquí no se instala nada: apt, sudo, curl, docker… son de mentira, y el
# «instalador» que baja curl solo apunta con qué argumentos lo llaman. Se prueba desde un clon y suelto (curl | bash, que
# es como lo llama instalar.ps1: entonces el número sale del clon que hace el propio script).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
mkdir -p "$T/bin"; GIT=$(command -v git)
for c in apt-get docker usermod systemctl npx claude tee; do printf '#!/bin/sh\nexit 0\n' > "$T/bin/$c"; done
printf '#!/bin/sh\n[ "$1" = -E ] && shift\nexec "$@"\n' > "$T/bin/sudo"
printf '#!/bin/sh\n[ "$1" = -v ] && echo v22.0.0 || echo 22\n' > "$T/bin/node"
cat > "$T/bin/curl" <<'C'
#!/bin/sh
echo "curl $*" >> "$LOG"
echo 'echo "instalador $*" >> "$LOG"'
C
# git de verdad, salvo el clon del arnés: de esta copia, no de GitHub (con lo que haya sin commit)
cat > "$T/bin/git" <<G
#!/bin/sh
if [ "\$1" = clone ]; then for d in "\$@"; do :; done; mkdir -p "\$d" && cp -R "$ROOT/lib" "$ROOT/windows" "$ROOT/instalar.sh" "\$d/"; exit 0; fi
exec "$GIT" "\$@"
G
chmod +x "$T/bin/"*
read -r V C < <(bash "$ROOT/lib/comprobar-hermes.sh" --probada)
correr() { mkdir -p "$T/$1"; : > "$T/log"; env -i LOG="$T/log" HOME="$T/$1" USER=t PATH="$T/bin:/usr/bin:/bin" bash "$2" > "$T/salida" 2>&1; }

correr clon "$ROOT/windows/preparar-ubuntu.sh"; rc=$?
[ $rc = 0 ] && grep -q "^instalador .*--non-interactive" "$T/log" && ok "desde un clon: instala Hermes sin asistente" || bad "desde un clon: $rc $(tail -5 "$T/salida") / $(cat "$T/log")"
grep -q "^instalador .*--commit $C" "$T/log" && ok "desde un clon: el Hermes probado ($V, ${C:0:8})" || bad "desde un clon instala el Hermes que haya: $(grep '^instalador' "$T/log")"
cp "$ROOT/windows/preparar-ubuntu.sh" "$T/p.sh"
correr suelto "$T/p.sh"; rc=$?
[ $rc = 0 ] && [ -f "$T/suelto/hermes-sdd/instalar.sh" ] && ok "suelto: clona el arnés" || bad "suelto: $rc $(tail -5 "$T/salida")"
grep -q "^instalador .*--commit $C" "$T/log" && ok "suelto: el Hermes probado también" || bad "suelto instala el Hermes que haya: $(grep '^instalador' "$T/log")"
# la guía para hacerlo a mano, igual
grep 'hermes-agent.nousresearch.com/install.sh' "$ROOT/docs/windows.md" | grep -q -- '--commit' && ok "docs/windows.md: a mano, también el probado" || bad "docs/windows.md instala el último Hermes"
exit $fail
