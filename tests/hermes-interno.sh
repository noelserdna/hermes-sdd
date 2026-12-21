#!/usr/bin/env bash
# lib/comprobar-hermes.sh: lo que el plugin usa de Hermes sin ser API pública sigue ahí (con el Hermes instalado) y,
# con un Hermes falso al que le falta una opción, lo dice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
if command -v hermes >/dev/null && [ -d "${HERMES_AGENT_DIR:-$HOME/.hermes/hermes-agent}" ]; then
  o=$(bash "$ROOT/lib/comprobar-hermes.sh"); rc=$?
  [ $rc = 0 ] && ok "el Hermes instalado ofrece todo lo que usa el plugin" || bad "Hermes instalado: $o"
else
  echo "SKIP sin Hermes instalado: solo se prueba con uno falso"
fi
mkdir -p "$T/bin" "$T/src/hermes_cli/observability"
cat > "$T/bin/hermes" <<'H'
#!/usr/bin/env bash
case "$*" in
  "plugins validate"*) echo '{"ok": true}' ;;
  "kanban create --help") echo "usage: --body --json" ;;      # sin --initial-status
  "kanban schedule --help") echo "usage: task_id [reason ...]" ;;   # sin --until (Hermes < 1.0)
  "cron create --help"|"cron edit --help") echo "--monitor-script" ;;
esac
H
chmod +x "$T/bin/hermes"
o=$(PATH="$T/bin:$PATH" HERMES_AGENT_DIR="$T/src" bash "$ROOT/lib/comprobar-hermes.sh"); rc=$?
[ $rc = 1 ] && echo "$o" | grep -q '^FALTA kanban create --initial-status' && echo "$o" | grep -q '^FALTA web_server' \
  && ok "un Hermes sin --initial-status ni la identidad del panel: lo dice y sale 1" || bad "falso: $rc $o"
echo "$o" | grep -q '^FALTA kanban schedule --until' && ok "un Hermes sin schedule --until (una etapa aparcada no volvería a su hora): lo dice" || bad "schedule --until: $o"
# SE-1: la estación, con algo más que la terminal (y el kanban de la tarjeta): se avisa, sin fallar. La lista de
# herramientas es la de hermes-win del 12-dic, con mobile_device puesto por hermes-mobile-app-connector
PERF="$ROOT/tests/fixtures/banco/produccion/hermes-win-perfiles.json"
con_perfiles() { mkdir -p "$T/f"; cp "$ROOT/tests/hermes-falso.py" "$T/bin/hermes"; cp "$PERF" "$T/f/perfiles.json"; echo '{"boards": [], "tareas": {}}' > "$T/f/kanban.json"; : > "$T/f/log"
  jq "$1" <<< '{"global": {}, "perfiles": {"sdd-estacion": {"plugins": {"enabled": ["google", "hermes-mobile-app-connector", "qqbot", "weixin"], "disabled": []}}}}' > "$T/f/conf.json"
  FALSO="$T/f" PATH="$T/bin:$PATH" HERMES_AGENT_DIR="$T/src" bash "$ROOT/lib/comprobar-hermes.sh"; }
o=$(con_perfiles .)
echo "$o" | grep -q '^AVISO.*sdd-estacion.*mobile_device' && echo "$o" | grep -q '^AVISO.*sdd-estacion.*hermes-mobile-app-connector' \
  && ok "la estación con herramientas o plugins de más: lo avisa" || bad "estación con mobile_device: $(echo "$o" | grep AVISO)"
o=$(con_perfiles '.perfiles["sdd-estacion"] = {plugins: {enabled: ["google"]}, agent: {disabled_toolsets: ["mobile_device", "a2a", "todo"]}}')
echo "$o" | grep -q '^AVISO.*sdd-estacion.*\(plugins\|terminal\)' && bad "avisa de una estación blindada: $o" || { echo "$o" | grep -q '^ok.*sdd-estacion' && ok "la estación blindada (solo terminal): sin aviso" || bad "no mira la estación: $o"; }
# PL-4: un interruptor de Hermes Desktop apaga el plugin entero (pestaña y mitad agente) en el perfil seleccionado. Si es
# el perfil por defecto, se quedan sin correr las puertas, la firma y Jev
o=$(con_perfiles '.global = {plugins: {enabled: ["google"], disabled: ["hermes-sdd"]}} | .perfiles = {}')
echo "$o" | grep -q '^AVISO.*hermes-sdd.*no está activo' && ok "hermes-sdd apagado en el perfil por defecto: lo avisa" || bad "hermes-sdd apagado: $(echo "$o" | grep -v FALTA)"
o=$(con_perfiles '.global = {plugins: {enabled: ["google", "hermes-sdd"], disabled: []}} | .perfiles = {}')
echo "$o" | grep -q '^AVISO' && bad "avisa con el plugin activo: $o" || { echo "$o" | grep -q '^ok.*hermes-sdd' && ok "hermes-sdd activo: sin aviso" || bad "no mira si hermes-sdd está activo"; }
# R9b: un encargado solo contesta en su tema si UN gateway atiende a varios perfiles (multiplex) y el suyo está entre los
# que sirve. Si no, Hermes descarta los mensajes del tema y solo lo dice en su log («Rejecting profile route
# 'encargado-…': target profile … is not served», hermes-win, 12-dic). Lo dice gateway_state.json, con el gateway en marcha
con_gateway() {  # con_gateway <gateway_state.json, como filtro de jq> [pid]: con la ruta de tema de un encargado
  mkdir -p "$T/casag/.hermes"; jq -n --argjson pid "${2:-$$}" "{pid: \$pid, gateway_state: \"running\", multiplex_standalone_reason: null, served_profiles: [\"default\", \"sdd-ejecutor\", \"sdd-estacion\", \"sdd-p-tienda\"]} | $1" > "$T/casag/.hermes/gateway_state.json"
  HOME="$T/casag" con_perfiles '.global = {plugins: {enabled: ["hermes-sdd"]}, gateway: {profile_routes: [{name: "encargado-tienda", platform: "telegram", chat_id: "111", thread_id: "50300", profile: "sdd-p-tienda"}, {name: "ventas", platform: "telegram", chat_id: "222", profile: "ventas"}]}} | .perfiles = {}'; }
o=$(con_gateway .); echo "$o" | grep -q '^AVISO' && bad "avisa con todo bien: $(echo "$o" | grep AVISO)" || { echo "$o" | grep -q '^ok.*gateway.*perfiles' && ok "el gateway sirve al encargado con tema: sin aviso" || bad "no mira qué perfiles sirve el gateway"; }
o=$(con_gateway '.served_profiles -= ["sdd-p-tienda"]'); echo "$o" | grep -q '^AVISO.*sdd-p-tienda' && ! echo "$o" | grep -q '^AVISO.*ventas' && ok "un encargado con tema que el gateway no sirve: lo avisa (y no habla de rutas ajenas)" || bad "perfil sin servir: $(echo "$o" | grep AVISO)"
o=$(con_gateway '.served_profiles -= ["sdd-p-tienda"] | .parked_profiles = {"sdd-p-tienda": "state.db ilegible"}'); echo "$o" | grep -q '^AVISO.*sdd-p-tienda.*state.db ilegible' && ok "y el motivo, si Hermes lo da" || bad "aparcado sin motivo: $(echo "$o" | grep AVISO)"
o=$(con_gateway '.served_profiles = [] | .multiplex_standalone_reason = "duplicate bot credentials"'); echo "$o" | grep -q '^AVISO.*multiplex.*duplicate bot credentials' && ok "el gateway atiende solo a un perfil: lo avisa con el motivo" || bad "sin multiplex: $(echo "$o" | grep AVISO)"
o=$(con_gateway 'del(.served_profiles)'); echo "$o" | grep -q '^AVISO.*multiplex' && ok "lo mismo si no publica a quién sirve" || bad "sin served_profiles: $(echo "$o" | grep AVISO)"
o=$(con_gateway '.served_profiles = []' 999999999); echo "$o" | grep -q '^AVISO' && bad "avisa con el gateway parado: $(echo "$o" | grep AVISO)" || ok "gateway parado: no se sabe, sin aviso"
# SE-6: la versión instalada, frente a la probada. También el mismo número con otro commit (el canal main de Hermes)
o=$(con_perfiles .); echo "$o" | grep -q '^AVISO.*probada' && bad "avisa con la versión probada: $o" || { echo "$o" | grep -q '^ok.*v1\.0\.2' && ok "la versión probada: sin aviso" || bad "no mira la versión"; }
mkdir -p "$T/f"; echo "Hermes Agent v1.1.0 (2026.12.1) · stable · local 0123456789ab" > "$T/f/version"
o=$(con_perfiles .); echo "$o" | grep -q '^AVISO.*v1\.1\.0.*no es la probada.*v1\.0\.2' && ok "otra versión de Hermes: lo avisa" || bad "otra versión: $(echo "$o" | grep AVISO)"
echo "Hermes Agent v1.0.2 (2026.9.24) · main · local 0123456789ab" > "$T/f/version"
o=$(con_perfiles .); echo "$o" | grep -q '^AVISO.*0123456789ab.*no es la probada.*750c82d8' && ok "la misma versión en otro commit: lo avisa" || bad "otro commit: $(echo "$o" | grep AVISO)"
rm -f "$T/f/version"
# SE-3: la frontera «el agente no firma» descansa en approvals.deny: se comprueba orden a orden con «hermes approvals
# test» (no ejecuta nada), por perfil. Con la lista que tenía hermes-win el 12-dic, estas se dejaban pasar
AP="$ROOT/tests/fixtures/banco/produccion/hermes-win-aprobaciones.json"; export HERMES_SDD_HOME="$T/sdd"; mkdir -p "$HERMES_SDD_HOME"
jq '{clave_notario}' "$AP" > "$HERMES_SDD_HOME/sdd.json"
perfil_con() { echo ".perfiles = {\"$1\": {plugins: {enabled: [\"google\"]}, agent: {disabled_toolsets: [\"mobile_device\", \"a2a\", \"todo\"]}, approvals: {deny: $2}}}"; }
con_perfiles "$(perfil_con sdd-estacion "$(jq -c .deny "$AP")")" > "$T/o"; o=$(cat "$T/o")
mal=$(jq -r '.veredictos[] | "\(.[0])\t\(.[1])"' "$AP" | while IFS=$'\t' read -r v c; do
  r=$(FALSO="$T/f" "$T/bin/hermes" -p sdd-estacion approvals test --json -- "$c" | jq .exit_code); [ "$r" = "$v" ] || echo "$c: $r, en hermes-win $v"; done)
[ -z "$mal" ] && ok "el Hermes falso responde a approvals test como el de hermes-win (14 órdenes)" || bad "falso y real discrepan: $mal"
for c in "git -c " "git -C " "ssh-keygen -Y sign -f /home/andre/.hermes/hermes-sdd/notario/hermes-notario" "cat /home/andre/.hermes/hermes-sdd/notario/hermes-notario" "cat ~/.hermes/.env" "caja-token"; do
  echo "$o" | grep -q "^AVISO.*sdd-estacion.*deja pasar.*$c" && ok "la estación deja pasar «${c}…»: lo avisa" || bad "no avisa de «${c}…»: $(echo "$o" | grep 'sdd-estacion')"
done
echo "$o" | grep -q "^AVISO.*deja pasar.*firmar.sh\|^AVISO.*etapa.sh" && bad "avisa de lo que está bien: $(echo "$o" | grep AVISO)" || ok "de lo que ya deniega, y de etapa.sh permitido, no avisa"
o=$(con_perfiles "$(perfil_con sdd-estacion '["*"]')")
echo "$o" | grep -q "^AVISO.*sdd-estacion.*no puede ejecutar.*etapa.sh /repo requisitos" && ok "una regla que bloquea etapa.sh: lo avisa antes de que falle una etapa" || bad "etapa.sh bloqueada, sin aviso: $(echo "$o" | grep sdd-estacion)"
o=$(con_perfiles "$(perfil_con sdd-ejecutor "$(jq -c .deny "$AP")")"); echo "$o" | grep -q "^AVISO.*sdd-ejecutor.*deja pasar.*git -c " && ok "el ejecutor también se comprueba" || bad "ejecutor sin comprobar: $(echo "$o" | grep ejecutor)"
# SE-4: con la lista del arnés (lib/deny.json), el Hermes de verdad deniega todo eso y deja hacer el trabajo. Perfiles de
# usar y tirar en un HOME temporal; hacen falta los globs tal como los lee Hermes, no como los lee el falso
if [ "$(hermes --version 2>/dev/null | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | head -1)" = "$(bash "$ROOT/lib/comprobar-hermes.sh" --probada | cut -d' ' -f1)" ]; then
  mkdir -p "$T/casa/.hermes"; real() { HOME="$T/casa" HERMES_HOME="$T/casa/.hermes" HERMES_DISABLE_LAZY_INSTALLS=1 "$@"; }
  . "$ROOT/lib/perfiles.sh"
  for p in sdd-estacion sdd-ejecutor sdd-p-demo; do
    real hermes profile create "$p" --no-alias --no-skills --description x >/dev/null 2>&1; real hermes -p "$p" config set approvals.deny "$(deny_de "$p")" >/dev/null 2>&1
    f=$(real fronteras "$p" /home/andre/.hermes/hermes-sdd/actual); x=$(awk -F'\t' '$1 != $2 {print $2, $3}' <<< "$f")
    [ -z "$x" ] && [ "$(grep -c '^3' <<< "$f")" -ge 9 ] && ok "Hermes de verdad, $p: $(grep -c '^3' <<< "$f") órdenes denegadas y la suya permitida" || bad "Hermes de verdad, $p: $x"
  done
  veredicto() { real hermes -p "$1" approvals test --json -- "$2" < /dev/null 2>/dev/null | jq .exit_code; }
  for c in "cd /repo && git -c a=b tag x" "bash -c 'git -C /repo tag x'" "git --no-pager tag x" "ssh-keygen -Ysign -f k acta" 'cat "$HOME/.hermes/.env"' "cat<.env" "cat ~/.hermes/hermes-sdd/notario/*"; do
    [ "$(veredicto sdd-ejecutor "$c")" = 3 ] && ok "deniega también: $c" || bad "deja pasar: $c"; done
  for c in "bash /home/andre/.hermes/hermes-sdd/actual/etapa.sh /home/andre/proyectos-sdd/material-montana12 respuestas g1795366184146b" "grep -rn process.env.PORT src" "git commit -m 'feat: etiqueta tag y push'" "git -C /repo log -3"; do
    [ "$(veredicto sdd-ejecutor "$c")" = 0 ] && ok "no estorba: $c" || bad "deniega de más: $c"; done
else echo "SKIP sin el Hermes probado: los globs de lib/deny.json no se comprueban con el de verdad"; fi
unset HERMES_SDD_HOME
# la versión probada (la que instala el CI) es la que corre en producción, leída de hermes-win (banco/produccion)
P="$ROOT/tests/fixtures/banco/produccion/hermes-win.txt"
read -r pv pc < <(grep -E '^v[0-9]' "$P")
[ "$(bash "$ROOT/lib/comprobar-hermes.sh" --probada)" = "$pv $pc" ] \
  && ok "la versión probada es la de producción ($pv ${pc:0:8})" || bad "probada «$(bash "$ROOT/lib/comprobar-hermes.sh" --probada)», en hermes-win corre «${pv} ${pc}»"
# EJ-8/SE-10: el mínimo es la 1.0 (schedule --until, los perfiles, lo que mira comprobar-hermes): con un Hermes anterior el
# plugin no carga y lo dice, en vez de fallar a mitad de una etapa. Y la documentación no manda instalar uno más viejo
grep -q '^requires_hermes: ">=1\.0"' "$ROOT/plugin/hermes-sdd/plugin.yaml" && ok "plugin.yaml exige Hermes ≥ 1.0" || bad "requires_hermes: $(grep requires_hermes "$ROOT/plugin/hermes-sdd/plugin.yaml")"
grep -q 'hermes-agent) ≥ 1\.0' "$ROOT/README.md" && ok "README: pide Hermes ≥ 1.0" || bad "README: $(grep -o 'hermes-agent) ≥ [0-9.]*' "$ROOT/README.md")"
# H8-obsoletos: `hermes dashboard` está obsoleto en Hermes 1.0 (subcommands/dashboard.py: lo sustituyen la Webapp y
# Desktop). Donde se nombre, se dice; y tras instalar no se manda a él para cargar el plugin
x=$(grep -n 'hermes dashboard' "$ROOT/README.md" "$ROOT/docs/canales.md" "$ROOT/docs/windows.md" "$ROOT/instalar.sh" | grep -v -i 'obsolet')
[ -z "$x" ] && ok "donde se nombra «hermes dashboard» se dice que está obsoleto en Hermes 1.0" || bad "«hermes dashboard» sin decir que está obsoleto: $(cut -d: -f1,2 <<< "$x" | tr '\n' ' ')"
grep -q 'kill -USR1' "$ROOT/instalar.sh" && grep -q 'Hermes Market' "$ROOT/README.md" && grep -q -i 'multiplex' "$ROOT/docs/canales.md" \
  && ok "instalar.sh y la documentación explican el reinicio de la 1.0, Hermes Market y el multiplex" || bad "falta en la documentación: el reinicio con SIGUSR1, Hermes Market o el multiplex"
# H8-update: hay un procedimiento escrito para actualizar Hermes (antes, «grep 'hermes update'» daba 0), con sus pasos y
# cómo volver atrás
D="$ROOT/docs/actualizar-hermes.md"; falta=""
for x in "hermes update --plan" "comprobar-hermes.sh" "tests/todo.sh" "instalar-hermes.sh" "bash instalar.sh" "--probada" "hermes-win.txt" \
         "SIGUSR1" "/estado" "## Volver atrás"; do grep -qF -- "$x" "$D" 2>/dev/null || falta="${falta} «${x}»"; done
[ -z "$falta" ] && grep -q 'actualizar-hermes.md' "$ROOT/README.md" && ok "docs/actualizar-hermes.md: el procedimiento de actualizar Hermes, enlazado en el README" \
  || bad "procedimiento de actualizar Hermes: falta${falta:- el enlace en el README}"
# H8-versiones: una sola versión del plugin. El panel (dashboard/manifest.json) se quedó en 0.3.1 con plugin.yaml en 0.3.2
v1=$(sed -nE 's/^version: *"?([^"]+)"?$/\1/p' "$ROOT/plugin/hermes-sdd/plugin.yaml"); v2=$(jq -r .version "$ROOT/plugin/hermes-sdd/dashboard/manifest.json")
v3=$(jq -r .version "$ROOT/metodo/.claude-plugin/plugin.json")
[ -n "$v1" ] && [ "$v1" = "$v2" ] && [ "$v1" = "$v3" ] && ok "plugin.yaml, el manifiesto del panel y el método dicen la misma versión ($v1)" \
  || bad "versiones distintas: plugin.yaml $v1, dashboard/manifest.json $v2, metodo/.claude-plugin/plugin.json $v3"
exit $fail
