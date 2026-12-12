#!/usr/bin/env bash
# executors/hermes.sh con sus topes (EJ-4): el de tiempo, el de gasto y la sesión real, también en el paso que lo usa en
# producción (los factores de la ruta, que corría sin topes y cuyo coste no llegaba a etapas.jsonl). El Hermes falso
# imita a la v1.0.2: `-z` es solo un cliente —el agente corre en el gateway y sigue aunque el cliente muera
# («Detached; accepted work continues at the gateway»)—, no admite --run-budget y pasa cada herramienta por la guardia
# del arnés (pre_tool_call, con session_id y sin el entorno de quien lo lanzó).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'pkill -f "$T/agente" 2>/dev/null; rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
export HOME="$T/casa" HERMES_SDD_SIN_WIKI=1 HERMES_SDD_SIN_KANBAN=1 SDD_JEV=off FALSO="$T"; unset HERMES_SDD_HOME
mkdir -p "$HOME/.hermes/hermes-sdd" "$T/bin"
cat > "$T/agente" <<A
#!/usr/bin/env bash
# el agente en el gateway: <sesión> <repo> <segundos>; cada 0,3 s intenta escribir en el repo
fin=\$((SECONDS + \$3))
while [ \$SECONDS -lt \$fin ]; do
  if jq -nc --arg s "\$1" '{hook_event_name:"pre_tool_call", tool_name:"terminal", tool_input:{command:"echo x >> trabajo.txt"}, session_id:\$s, cwd:"/", profile:"sdd-ejecutor"}' |
     env -i HOME="$HOME" PATH="\$PATH" bash "$ROOT/metodo/hooks/sdd-executor-deny.sh" > "$T/guardia" 2>/dev/null; then echo x >> "\$2/trabajo.txt"; else cp "$T/guardia" "$T/negado-\$1"; fi
  sleep 0.3
done
A
cat > "$T/bin/hermes" <<'H'
#!/usr/bin/env bash
echo "$*" >> "$FALSO/llamadas"
[ "${1:-}" = --version ] && { echo "Hermes Agent v1.0.2"; exit 0; }
uso=""; a=("$@"); for i in "${!a[@]}"; do case "${a[$i]}" in
  --run-budget*) echo "hermes: error: unrecognized arguments: --run-budget" >&2; exit 2 ;;
  --usage-file) uso=${a[$((i + 1))]} ;; esac; done
. "$FALSO/modo"   # SESION, DURA (s), COSTE, RC
perl -MPOSIX -e 'setsid(); exec @ARGV' bash "$FALSO/agente" "$SESION" "$PWD" "$DURA" >/dev/null 2>&1 &
[ "$DURA" -gt 20 ] && { while :; do sleep 1; done; }   # no termina: el cliente espera al agente
sleep 1; mkdir -p .sdd; echo '{"factors":{"external_customer":0.9,"sensitive_data":0.1,"multi_actor":0.8,"integrations":0.1,"ui_flows":0.9,"long_lived":0.6,"complex_state":0.3}}' > .sdd/route-answers.json
jq -n --arg s "$SESION" --argjson c "$COSTE" '{estimated_cost_usd:$c, model:"m", session_id:$s, completed:true, failed:false,
  auxiliary:{estimated_cost_usd:0.5}, total_including_auxiliary:{estimated_cost_usd:($c + 0.5)}}' > "$uso"
echo hecho; exit "$RC"
H
chmod +x "$T/bin/hermes" "$T/agente"; export PATH="$T/bin:$PATH"
modo() { printf 'SESION=%s\nDURA=%s\nCOSTE=%s\nRC=%s\n' "$1" "$2" "$3" "${4:-0}" > "$T/modo"; }
R="$T/material-montana12"; cp -R "$ROOT/tests/fixtures/banco/material-montana12" "$R"; cd "$R"
git init -q -b main; git config user.email t@t; git config user.name t; git config commit.gpgsign false
printf '.sdd/\npipeline-state.json\nnode_modules\nevidencias/\ntrabajo.txt\n' > .gitignore; git add -A; git commit -qm banco
ej() { bash "$ROOT/executors/hermes.sh" "$R" "$@" 2>/dev/null | tail -1; }

# 1. uno que acaba bien: el coste con lo auxiliar y la sesión de verdad (antes, «hermes» siempre)
modo s-uno 1 0.25; o=$(SDD_TOPE_USD=5 SDD_TOPE_MIN=1 ej prueba "haz algo")
jq -e '.outcome == "done" and .session_id == "s-uno" and .cost_usd == 0.75' <<< "$o" >/dev/null && ok "done con su session_id y su coste, incluido el auxiliar" || bad "bien: $o"
# 2. gasto por encima del tope
modo s-caro 1 6; o=$(SDD_TOPE_USD=5 SDD_TOPE_MIN=1 ej prueba "haz algo")
jq -e '.outcome == "failed" and .tope == "gasto" and .cost_usd == 6.5 and .session_id == "s-caro" and (.reason | test("6.5.*5.*topes"))' <<< "$o" >/dev/null \
  && ok "gastó más que SDD_TOPE_USD: failed con tope «gasto» y cuánto" || bad "gasto: $o"
o=$(SDD_TOPE_USD='' ej prueba "haz algo"); [ "$(jq -r .outcome <<< "$o")" = done ] && ok "sin tope de gasto no corta" || bad "sin tope: $o"
# 3. uno que no termina: se corta a su hora, con outcome, y su agente ya no puede tocar nada
modo s-eterno 300 1; : > trabajo.txt; t0=$SECONDS
( SDD_TOPE_USD=5 SDD_TOPE_MIN=0.1 ej prueba "no acabes nunca" > "$T/eterno" ) & E=$!
for _ in $(seq 1 100); do kill -0 $E 2>/dev/null || break; sleep 0.2; done
if kill -0 $E 2>/dev/null; then bad "sigue vivo a los $((SECONDS - t0)) s con un tope de 6 s"; pkill -f "$T/bin/hermes" 2>/dev/null; pkill -f "$ROOT/executors/hermes.sh $R" 2>/dev/null; fi
wait $E 2>/dev/null; o=$(cat "$T/eterno")
jq -e '.outcome == "failed" and .tope == "tiempo" and (.reason | test("tope de tiempo"))' <<< "$o" >/dev/null 2>&1 && ok "el que no termina acaba en failed con tope «tiempo» ($((SECONDS - t0)) s)" || bad "eterno: $o"
[ "$(jq -r '.session_id' <<< "$o" 2>/dev/null)" = s-eterno ] && ok "y con su sesión, aunque Hermes no llegó a dar el informe de uso" || bad "sesión del cortado: $(jq -c .session_id <<< "$o" 2>/dev/null)"
! pgrep -f "$T/bin/hermes" >/dev/null && [ ! -d .sdd/hermes/lock ] && ok "su cliente muere y el candado se suelta" || bad "restos: $(pgrep -fl "$T/bin/hermes") $(ls .sdd/hermes/lock 2>/dev/null)"
[ -s trabajo.txt ] && pgrep -f "$T/agente s-eterno" >/dev/null || bad "el agente falso no llegó a trabajar: la prueba no dice nada"
n=$(wc -l < trabajo.txt); sleep 2; [ "$(wc -l < trabajo.txt)" = "$n" ] && ok "el agente que sigue en el gateway ya no toca el repo (la guardia lo para)" || bad "el agente cortado siguió escribiendo: $n → $(wc -l < trabajo.txt)"
jq -e '.reason | test("terminó|tope")' "$T/negado-s-eterno" >/dev/null 2>&1 && ok "y se le dice que su etapa ya acabó" || bad "sin motivo: $(cat "$T/negado-s-eterno" 2>/dev/null)"
# 4. otra ejecución después: la suya trabaja y la cortada sigue parada
modo s-dos 3 0.1; n=$(wc -l < trabajo.txt); o=$(SDD_TOPE_MIN=1 ej prueba "otra")
[ "$(jq -r .outcome <<< "$o")" = done ] && [ ! -f "$T/negado-s-dos" -o "$(wc -l < trabajo.txt)" -gt "$n" ] && ok "la ejecución siguiente trabaja" || bad "siguiente: $o"
sleep 3; n=$(wc -l < trabajo.txt); sleep 1.5; pgrep -f "$T/agente s-eterno" >/dev/null && [ "$(wc -l < trabajo.txt)" = "$n" ] && ok "y la cortada no revive con ella" || bad "la cortada revive: $n → $(wc -l < trabajo.txt)"
pkill -f "$T/agente" 2>/dev/null

# 4b. SE-5: mientras dura, write_file y patch solo dentro de su repo. Hermes tiene HERMES_WRITE_SAFE_ROOT, pero la lee del
#     entorno del proceso que escribe (agent/file_safety.py), el gateway, que sirve a todos los proyectos: puesta en el cliente
#     `hermes -z` no llega. Lo hace la guardia, que sabe de qué ejecución es cada sesión
modo s-raiz 12 0.1; ( SDD_TOPE_MIN=1 ej prueba "escribe" > "$T/raiz" ) & E=$!
for _ in $(seq 1 50); do [ -s "$HOME/.hermes/hermes-sdd/ejecutor/sesiones/s-raiz" ] && break; sleep 0.2; done
ln -s "$T" enlace-fuera; mkdir -p src
escribe() {  # escribe <sesión> <herramienta> <campo> <valor>: el código de la guardia (2 = denegado)
  jq -nc --arg s "$1" --arg t "$2" --arg k "$3" --arg v "$4" '{hook_event_name:"pre_tool_call", tool_name:$t, tool_input:({content:"x"} + {($k):$v}), session_id:$s, cwd:"/", profile:"sdd-ejecutor"}' |
    env -i HOME="$HOME" PATH="$PATH" bash "$ROOT/metodo/hooks/sdd-executor-deny.sh" > "$T/escribe" 2>/dev/null; echo $?; }
while IFS='|' read -r h k v; do
  [ "$(escribe s-raiz "$h" "$k" "$v")" = 2 ] && grep -q "fuera del proyecto" "$T/escribe" && ok "fuera del repo, se deniega: $h $(head -c 60 <<< "${v##*/tmp*/}" | tr '\n' ' ')" || bad "debía denegar $h $v"
done <<B
write_file|path|$T/fuera.txt
write_file|path|../otro-proyecto/app.js
write_file|path|~/notas.md
write_file|path|enlace-fuera/x.txt
write_file|path|$R-copia/app.js
patch|path|$T/fuera.txt
B
[ "$(escribe s-raiz patch patch "$(printf '*** Begin Patch\n*** Update File: src/a.js\n@@\n+x\n*** Add File: %s/fuera.txt\n+x\n*** End Patch' "$T")")" = 2 ] && ok "un parche de varios ficheros con uno fuera: se deniega" || bad "parche con un fichero fuera"
[ "$(escribe s-raiz patch patch "$(printf '*** Begin Patch\n*** Move File: src/a.js -> %s/a.js\n*** End Patch' "$T")")" = 2 ] && ok "un parche que mueve un fichero fuera: se deniega" || bad "parche que mueve fuera"
# lo que el ejecutor ha escrito de verdad en hermes-win (sus 5 write_file, todos iguales), y lo normal en una etapa
for v in .sdd/route-answers.json src/nuevo/app.js "$R/src/app.js" ./docs/../src/x.js; do [ "$(escribe s-raiz write_file path "$v")" = 0 ] && ok "dentro del repo, se permite: ${v#"$T/"}" || bad "deniega de más: $v"; done
[ "$(escribe s-raiz patch patch "$(printf '*** Begin Patch\n*** Update File: src/a.js\n@@\n+x\n*** End Patch')")" = 0 ] && ok "un parche dentro del repo: se permite" || bad "parche dentro"
wait $E; rm -f enlace-fuera; [ "$(escribe s-a-mano write_file path "$T/fuera.txt")" = 0 ] && ok "una sesión a mano, sin ejecución viva, no se limita" || bad "sesión a mano"
pkill -f "$T/agente" 2>/dev/null

# 5. en producción: los factores de la ruta, con los topes del proyecto, y su coste y su sesión en etapas.jsonl
jq '.ejecutores = {ruta: "hermes"} | .canales = [] | .topes = {etapa_usd: 2, ejecucion_min: 0.1}' .sdd/hermes/hermes-sdd.json > "$T/c" && mv "$T/c" .sdd/hermes/hermes-sdd.json
rm -f .sdd/route-answers.json; : > "$T/llamadas"
ruta() { bash "$ROOT/etapa.sh" "$R" ruta 2>/dev/null | tail -1; }
modo s-ruta 1 0.25; o=$(ruta); l=$(tail -1 .sdd/hermes/etapas.jsonl)
grep -q -- '-p sdd-ejecutor' "$T/llamadas" || bad "la ruta no pasó por el ejecutor Hermes: $o"
jq -e '.etapa == "ruta" and .resultado == "done" and .coste_usd == 0.75 and .sesiones == ["s-ruta"] and (.ejecuciones | length) == 1' <<< "$l" >/dev/null \
  && ok "ruta: coste y sesión reales en etapas.jsonl" || bad "ruta: $o $(jq -c '{resultado, coste_usd, sesiones, ejecuciones}' <<< "$l")"
modo s-ruta2 1 3; o=$(ruta)
jq -e '.outcome == "failed" and .tope == "gasto"' <<< "$o" >/dev/null && ok "ruta: por encima de topes.etapa_usd, la etapa para y lo dice" || bad "ruta cara: $o"
# 6. el aviso de cierre de Hermes (al 80 % del presupuesto): por configuración del perfil, que -z sí lee
grep -q 'agent.run_budget_seconds' "$ROOT/instalar.sh" && ! grep -vE '^ *#' "$ROOT/executors/hermes.sh" | grep -q -- '--run-budget' \
  && ok "el presupuesto de tiempo va en el perfil (agent.run_budget_seconds): -z rechaza --run-budget" || bad "presupuesto de tiempo del perfil"
exit $fail
