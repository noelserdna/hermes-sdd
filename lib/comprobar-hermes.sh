#!/usr/bin/env bash
# ¿Sigue el Hermes instalado ofreciendo lo que el plugin usa sin ser API pública? Hermes publica a menudo (este
# arnés empezó con la 0.21.6 y va por la 1.0.2) y estas piezas pueden cambiar sin aviso: al actualizar, esto lo dice antes
# de que falle una puerta. Lo corren instalar.sh (en cada instalación) y la batería (tests/hermes-interno.sh). Sale 1 si
# algo falta; sin Hermes, 0 («no se sabe»). Las líneas AVISO son cosas que mirar y no cambian la salida.
#
#   lib/comprobar-hermes.sh [--plugin <dir>]
#   lib/comprobar-hermes.sh --probada      versión y commit de Hermes con los que se ha probado el arnés (el CI instala esa)
set -uo pipefail
# La versión probada: la que corre el arnés en producción (hermes-win, v1.0.2 desde el 11-dic) y con
# la que pasó la batería. Al subirla, que sea tras una batería en verde con la nueva (el CI la instala por este commit,
# no por el tag, que podría moverse) y con tests/fixtures/banco/produccion/hermes-win.txt al día (tests/hermes-interno.sh).
HERMES_PROBADA=v1.0.2
HERMES_PROBADA_COMMIT=750c82d8c6ea29fe0d431cd71d4baef86692eb64
[ "${1:-}" = --probada ] && { echo "$HERMES_PROBADA $HERMES_PROBADA_COMMIT"; exit 0; }
PLUGIN="$(cd "$(dirname "$0")/.." && pwd)/plugin/hermes-sdd"
[ "${1:-}" = --plugin ] && PLUGIN=$2
command -v hermes >/dev/null || { echo "SIN HERMES: no se comprueba"; exit 0; }
SRC=${HERMES_AGENT_DIR:-$HOME/.hermes/hermes-agent}
mal=0
chk() {  # chk <qué> <orden que sale 0 si está>
  if eval "$2" >/dev/null 2>&1; then echo "ok    $1"; else echo "FALTA $1"; mal=1; fi
}
# 0. La versión: otra que la probada no es un fallo, pero hay que saberlo (un «hermes update» la cambia). El commit, porque
#    el canal main de Hermes lleva el mismo número que la última versión publicada
v=$(hermes --version 2>/dev/null | head -1)
vn=$(grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' <<< "$v" | head -1); vc=$(sed -nE 's/.*local ([0-9a-f]{7,40}).*/\1/p' <<< "$v")
if [ "$vn" = "$HERMES_PROBADA" ] && { [ -z "$vc" ] || [ "${HERMES_PROBADA_COMMIT#"$vc"}" != "$HERMES_PROBADA_COMMIT" ]; }; then echo "ok    Hermes $vn, la versión probada"
else echo "AVISO Hermes ${vn:-de versión desconocida}${vc:+ ($vc)} no es la probada con el arnés ($HERMES_PROBADA, ${HERMES_PROBADA_COMMIT:0:12}): pasa bash tests/todo.sh antes de fiarte"; fi
# 1. El manifiesto y la carga del plugin, como los valida Hermes
chk "hermes plugins validate" "hermes plugins validate '$PLUGIN' --json | jq -e '.ok == true'"
# 2. Opciones de la CLI que no están en la documentación de Hermes
chk "kanban create --initial-status (puertas como tarjetas bloqueadas)" "hermes kanban create --help | grep -q -- --initial-status"
chk "kanban schedule --until (una etapa aparcada vuelve sola a su hora)" "hermes kanban schedule --help | grep -q -- --until"
chk "cron create --monitor-script (vigía del encargado)" "hermes cron create --help | grep -q -- --monitor-script"
chk "cron edit --monitor-script" "hermes cron edit --help | grep -q -- --monitor-script"
# 3. Internos que lee el código del plugin (si cambian de nombre, el panel daría 403 o el bucle no sabría dónde corre)
if [ -d "$SRC" ]; then
  chk "web_server: request.state.session / native_http_principal / app.state.auth_required (identidad del panel)" \
    "grep -q 'request.state, \"native_http_principal\"' '$SRC/hermes_cli/web_server.py' && grep -q 'auth_required' '$SRC/hermes_cli/web_server.py' && grep -rq 'state.session' '$SRC/hermes_cli/'"
  chk "observability.shared_metrics_process.current_process_kind (¿corre en el gateway?)" \
    "grep -q '^def current_process_kind' '$SRC/hermes_cli/observability/shared_metrics_process.py'"
  chk "hermes_constants.get_hermes_home (dónde está models_dev_cache.json)" \
    "grep -q '^def get_hermes_home' '$SRC/hermes_constants.py'"
  chk "grant nativo con subject y token_principal (identidad de Desktop y de un token con login activo)" \
    "grep -q \"'subject': subject\" '$SRC/gateway/runtime_bootstrap.py' && grep -q 'state.token_principal' '$SRC/hermes_cli/dashboard_auth/token_auth.py'"
  chk "hooks del kanban on_kanban_worker_exited, on_kanban_worker_stale_claim y on_kanban_dispatch_tick (señal temprana de reintentos y avisos; sin ellos queda el sondeo)" \
    "grep -q '\"on_kanban_worker_exited\", \"on_kanban_worker_stale_claim\"' '$SRC/hermes_cli/plugins.py' && grep -q '\"on_kanban_task_updated\", \"on_kanban_dispatch_tick\"' '$SRC/hermes_cli/plugins.py'"
  chk "gateway: SIGUSR1 reinicia al quedar libre, y restart.is_gateway_supervisor_process (activar el tema de un encargado)" \
    "grep -q 'SIGUSR1' '$SRC/gateway/run_bootstrap.py' && grep -q '^def is_gateway_supervisor_process' '$SRC/gateway/restart.py'"
fi
# 4. El plugin, activo en el perfil por defecto: un interruptor de Hermes Desktop lo apaga entero (PL-4)
if hermes -p default config get plugins --json 2>/dev/null | tail -1 |
    jq -e '((.enabled // []) | index("hermes-sdd")) and ((.disabled // []) | index("hermes-sdd") | not)' >/dev/null 2>&1; then
  echo "ok    hermes-sdd activo en el perfil por defecto"
else echo "AVISO hermes-sdd no está activo en el perfil por defecto: sin él no hay puertas, firma ni Jev (hermes plugins enable hermes-sdd)"; fi
#    Y el gateway, si está en marcha: los encargados contestan en su tema solo si atiende a varios perfiles (multiplex) y el
#    suyo está entre los que sirve; si no, Hermes descarta sus mensajes y solo lo dice en su log (R9)
GW=$(cat "$HOME/.hermes/gateway_state.json" 2>/dev/null || true); pid=$(jq -r 'select(.gateway_state == "running") | .pid // empty' <<< "$GW" 2>/dev/null || true)
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
  if ! jq -e '((.served_profiles // []) | length > 0) and (.multiplex_standalone_reason == null)' <<< "$GW" >/dev/null; then
    x=$(jq -r '.multiplex_standalone_reason // empty' <<< "$GW")
    echo "AVISO el gateway atiende a un solo perfil (multiplex inactivo${x:+: $x}): ningún encargado contesta en su tema de Telegram (mira hermes gateway status)"
  else
    x=$(hermes config get gateway.profile_routes --json 2>/dev/null | tail -1 | jq -r --argjson g "$GW" \
      '[.[]? | .profile // empty | select(startswith("sdd-p-"))] | unique[] | select(. as $p | $g.served_profiles | index($p) | not) | . + (($g.parked_profiles // {})[.] // "" | if . == "" then "" else " (\(.))" end)' 2>/dev/null || true)
    if [ -z "$x" ]; then echo "ok    el gateway sirve a varios perfiles, y a todos los encargados con tema"
    else while IFS= read -r r; do echo "AVISO el gateway no sirve al perfil ${r}, que tiene un tema de Telegram: lo que se escriba ahí se pierde (reinicia el gateway; si sigue, hermes profile list)"; done <<< "$x"; fi
  fi
fi
# 5. Los perfiles de trabajo (si existen): sin plugins fuera de la lista del arnés, y la estación solo con la terminal.
#    El kanban lo añade Hermes al worker en cada tarjeta: «tools list» lo da por apagado, y encendido también vale
. "$(dirname "$0")/perfiles.sh"
for p in $(hermes profile list 2>/dev/null | grep -oE '(^|[ ◆])sdd-(estacion|ejecutor|p-[a-z0-9-]+)' | tr -d ' ◆' | sort -u); do
  x=$(plugins_de_mas "$p" | paste -sd' ' -)
  if [ -n "$x" ]; then echo "AVISO el perfil $p tiene plugins fuera de la lista del arnés: $x (los quita bash instalar.sh)"; else echo "ok    perfil $p: sin plugins de más"; fi
  x=$(modos_abiertos "$p")   # «approvals test» no los mira
  [ -z "$x" ] || echo "AVISO el perfil $p aprueba solo lo peligroso cuando no hay nadie: $x (los repone en deny bash instalar.sh)"
  if guardia_puesta "$p"; then echo "ok    perfil $p: con su guardia, aprobada"
  else echo "AVISO el perfil $p no tiene su guardia o Hermes no la ejecutaría (sin aprobar o abierta si falla): la pone bash instalar.sh"; fi
  # La frontera del notario, orden a orden (SE-3). Un 2 («pediría aprobación») no vale: el ejecutor corre con `hermes -z`,
  # que lo aprueba todo solo. Sin respuesta (-), no se sabe: también se dice
  f=$(fronteras "$p" "$(cd "$(dirname "$0")/.." && pwd)"); x=$(awk -F'\t' '$1 != $2' <<< "$f")
  if [ -z "$x" ]; then echo "ok    perfil $p: no puede firmar, publicar ni leer las claves ($(grep -c '^3' <<< "$f") órdenes) y sí hacer su trabajo"
  else while IFS=$'\t' read -r e r o; do
    if [ "$r" = - ]; then echo "AVISO el perfil $p: «hermes approvals test» no responde a: $o"
    elif [ "$e" = 3 ]; then echo "AVISO el perfil $p deja pasar una orden prohibida ($r, no 3): $o (bash instalar.sh repone sus reglas)"
    else echo "AVISO el perfil $p no puede ejecutar su orden ($r, no 0): $o (mira approvals.deny y hermes -p $p config check)"; fi
  done <<< "$x"; fi
  [ "$p" = sdd-estacion ] || continue
  h=$(herramientas_de "$p" | sort | paste -sd' ' -)
  case "$h" in
    terminal|"kanban terminal") echo "ok    perfil $p: solo la terminal y el kanban" ;;
    *) echo "AVISO el perfil $p debería tener solo terminal y kanban, y tiene: ${h:-nada} (quita lo de un plugin bash instalar.sh; lo demás, hermes -p $p tools disable <nombre>)" ;;
  esac
done
exit $mal
