#!/usr/bin/env bash
# La comprobación de despliegue, DENTRO de la caja (la imagen de executors/caja.sh, sin token ni acceso a ~/.hermes).
# La lanza plugin/hermes-sdd/hsdd_desplegable.py sobre una copia limpia del commit; no decide nada: deja en /salida lo
# que pasó y hsdd_desplegable.py lo lee. Todo lo que ejecuta lo escribió el agente (scripts de ciclo de vida de npm, el
# build, npm start y la orden del README para la primera cuenta): por eso no corre en el anfitrión (E2b).
#
# Entorno: INSTALAR (orden), BUILD (1 si hay build), PASO (orden del primer acceso, o vacío), PUERTO, ESPERA_BUILD,
# ESPERA_PASO, ESPERA_ARRANQUE (segundos). PROYECTO y SALIDA: /proyecto y /salida si no se dicen.
# Escribe en SALIDA: <paso>.log y <paso>.rc (instalar, build, acceso), start.log, http (código HTTP, o nada),
# start.fin (si npm start terminó solo) y escucha (/proc/net/tcp* o lsof: quién escucha en el puerto).
set -u
P=${PROYECTO:-/proyecto}; S=${SALIDA:-/salida}
cd "$P" || exit 1
export CI=1
TO=$(command -v timeout || command -v gtimeout || true)
paso() {  # paso <nombre> <segundos> <orden de bash> [VAR=valor…]
  local n=$1 s=$2 o=$3; shift 3
  env "$@" ${TO:+"$TO" -k 5 "$s"} bash -c "$o" > "$S/$n.log" 2>&1 < /dev/null
  echo $? > "$S/$n.rc"
  [ "$(cat "$S/$n.rc")" = 0 ]
}
paso instalar "${ESPERA_BUILD:-300}" "$INSTALAR" || exit 0
if [ "${BUILD:-0}" = 1 ]; then paso build "${ESPERA_BUILD:-300}" "npm run build" NODE_ENV=production HOST=0.0.0.0 || exit 0; fi
# la primera cuenta, como diría el README, antes de arrancar (como quien la instala)
[ -n "${PASO:-}" ] && paso acceso "${ESPERA_PASO:-120}" "$PASO"
# npm start en su propio grupo de procesos (set -m), para pararlo entero al acabar
set -m
NODE_ENV=production HOST=0.0.0.0 PORT="$PUERTO" npm start > "$S/start.log" 2>&1 < /dev/null &
PID=$!
set +m
t0=$(date +%s)
while [ $(( $(date +%s) - t0 )) -lt "${ESPERA_ARRANQUE:-40}" ]; do
  kill -0 "$PID" 2>/dev/null || { : > "$S/start.fin"; break; }
  c=$(curl -s -o /dev/null -m 3 -w '%{http_code}' "http://127.0.0.1:$PUERTO/" 2>/dev/null)
  if [ -n "$c" ] && [ "$c" != 000 ]; then echo "$c" > "$S/http"; break; fi
  sleep 1
done
if [ -s "$S/http" ]; then
  if [ -r /proc/net/tcp ]; then cat /proc/net/tcp /proc/net/tcp6 > "$S/escucha" 2>/dev/null
  elif command -v lsof >/dev/null; then lsof -nP "-iTCP:$PUERTO" -sTCP:LISTEN > "$S/escucha.lsof" 2>/dev/null; fi
fi
kill -TERM -- "-$PID" 2>/dev/null; sleep 1; kill -KILL -- "-$PID" 2>/dev/null
exit 0
