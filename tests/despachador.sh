#!/usr/bin/env bash
# EJ-2: despachador sin LLM (lib/despachador.py) contra el kanban REAL de Hermes, sin modelo.
#   1. El hallazgo: con la CLI (`kanban claim` + `kanban heartbeat`) el claim no se alarga y Hermes recupera la tarjeta a
#      mitad, con un fallo contado. Por eso el despachador usa la API de Python.
#   2. Una etapa más larga que el TTL del claim NO se recupera a mitad ni cuenta como fallo.
#   3. Un despachador muerto (kill -9) SÍ deja que Hermes recupere su tarjeta al caducar el claim.
#   4. Misma tarjeta final que la estación LLM para los casos de tests/operacion.sh (pausa, cuota, ocupado) y los demás
#      outcomes del SOUL: la referencia llama a las mismas herramientas kanban_* que el agente de la estación.
#   5. Hermes no lanza ningún worker para «sdd-despacho» (no es un perfil) y el tope de la tarjeta se cumple.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
command -v hermes >/dev/null 2>&1 || { echo "SKIP sin hermes: el despachador usa el kanban real"; exit 0; }
HB=$(command -v hermes); HB=$(readlink -f "$HB" 2>/dev/null || echo "$HB")
PY=${HERMES_PY_KANBAN:-$(head -1 "$HB" | sed -n 's/^#! *//p' | awk '{print $1}')}
"$PY" -c 'import hermes_cli.kanban_db' 2>/dev/null || { echo "SKIP sin el Python de Hermes ($PY)"; exit 0; }
T=$(mktemp -d); trap 'pkill -f "$T/" 2>/dev/null; rm -rf "$T"' EXIT
export HERMES_KANBAN_HOME="$T/kanban" HERMES_SDD_HOME="$T/home"; mkdir -p "$HERMES_SDD_HOME"
hermes kanban init >/dev/null 2>&1
REF="$ROOT/tests/despachador_ref.py"
nueva() {  # nueva <asignado> <orden> [max-runtime]: imprime el id
  hermes kanban create "prueba $RANDOM" --assignee "$1" --max-retries 1 ${3:+--max-runtime "$3"} --body "Ejecuta: $2" --json | jq -r .id; }
foto() { "$PY" "$REF" foto "$1"; }
estado() { foto "$1" | jq -r .status; }
etapa_larga() {  # etapa_larga <segundos> <fichero>: una etapa que tarda y acaba bien
  printf '#!/usr/bin/env bash\nsleep %s\necho "trabajo hecho"\necho %s\n' "$1" "'{\"outcome\":\"done\",\"resumen\":\"larga hecha\"}'" > "$2"; }

# ── 1. el hallazgo, con la CLI ────────────────────────────────────────────────────────────────────────────────────
id=$(nueva sdd-despacho "true")
hermes kanban claim "$id" --ttl 2 >/dev/null 2>&1
for _ in 1 2 3 4; do hermes kanban heartbeat "$id" >/dev/null 2>&1; sleep 1; done
"$PY" "$REF" tick >/dev/null 2>&1
f=$(foto "$id")
# (con --max-retries 1, como las de lanzar.sh, ese fallo ya la deja bloqueada: gave_up)
jq -e '(.eventos | index("reclaimed")) and .fallos >= 1 and (.status == "ready" or .status == "blocked")' <<< "$f" >/dev/null \
  && ok "hallazgo: con «kanban claim» y «kanban heartbeat» de la CLI, Hermes recupera la tarjeta al caducar el claim y cuenta un fallo ($(jq -r .status <<< "$f"))" \
  || bad "hallazgo no reproducido: $f"
hermes kanban archive "$id" >/dev/null 2>&1

# ── 2. etapa más larga que el TTL ─────────────────────────────────────────────────────────────────────────────────
etapa_larga 12 "$T/larga.sh"
id=$(nueva sdd-despacho "bash $T/larga.sh")
HERMES_SDD_DESPACHO_TTL=4 "$PY" "$ROOT/lib/despachador.py" --una > "$T/d2.log" 2>&1 & DP=$!
for _ in $(seq 1 20); do [ "$(estado "$id")" = running ] && break; sleep 0.3; done
medio=""
for _ in $(seq 1 10); do sleep 1; hermes kanban dispatch --json > "$T/tick.json" 2>/dev/null; "$PY" "$REF" tick >/dev/null 2>&1
  e=$(estado "$id"); [ "$e" = running ] && continue; [ "$e" = done ] || medio=$e; break; done
wait "$DP" 2>/dev/null
f=$(foto "$id")
[ -z "$medio" ] && [ "$(jq -r .status <<< "$f")" = done ] && [ "$(jq -r .fallos <<< "$f")" = 0 ] && [ "$(jq -r .ejecuciones <<< "$f")" = 1 ] \
  && ok "etapa de 12 s con un claim de 4 s: no se recupera a mitad, acaba done, una sola ejecución y 0 fallos" \
  || bad "etapa larga: a mitad=$medio final=$f $(cat "$T/d2.log" 2>/dev/null)"
jq -e --arg id "$id" '(.spawned // []) | map(tostring) | any(contains($id)) | not' "$T/tick.json" >/dev/null 2>&1 \
  && ok "Hermes no lanza un worker para la tarjeta de sdd-despacho (no es un perfil)" || bad "Hermes lanzó un worker: $(cat "$T/tick.json")"

# ── 3. despachador muerto ─────────────────────────────────────────────────────────────────────────────────────────
etapa_larga 60 "$T/muy-larga.sh"
id=$(nueva sdd-despacho "bash $T/muy-larga.sh")
HERMES_SDD_DESPACHO_TTL=4 "$PY" "$ROOT/lib/despachador.py" --una > "$T/d3.log" 2>&1 & DP=$!
for _ in $(seq 1 20); do [ "$(estado "$id")" = running ] && break; sleep 0.3; done
kill -9 "$DP" 2>/dev/null; wait "$DP" 2>/dev/null; pkill -f "$T/muy-larga.sh" 2>/dev/null
sleep 6; "$PY" "$REF" tick >/dev/null 2>&1
f=$(foto "$id")
jq -e '(.eventos | index("reclaimed")) and .fallos == 1 and (.status == "ready" or .status == "blocked")' <<< "$f" >/dev/null \
  && ok "despachador muerto: al caducar su claim, Hermes recupera la tarjeta con 1 fallo, como un worker caído ($(jq -r .status <<< "$f"))" \
  || bad "despachador muerto: $f"
hermes kanban archive "$id" >/dev/null 2>&1

# ── 3b. despachador parado con TERM (apagado de WSL, kill): su etapa no se queda huérfana ────────────────────────
# La etapa va en su propia sesión (no la mata el reinicio del gateway). Si el despachador se para, tiene que pararla él:
# si no, al caducar el claim Hermes la recupera y el reintento se encuentra la vieja corriendo con el repo cogido.
etapa_larga 60 "$T/huerfana.sh"
id=$(nueva sdd-despacho "bash $T/huerfana.sh")
HERMES_SDD_DESPACHO_TTL=4 "$PY" "$ROOT/lib/despachador.py" --una > "$T/d3b.log" 2>&1 & DP=$!
for _ in $(seq 1 20); do pgrep -f "$T/huerfana.sh" >/dev/null && break; sleep 0.3; done
kill -TERM "$DP"; for _ in $(seq 1 40); do pgrep -f "$T/huerfana.sh" >/dev/null || break; sleep 0.3; done
pgrep -f "$T/huerfana.sh" >/dev/null && { bad "TERM al despachador: su etapa sigue viva, huérfana"; pkill -f "$T/huerfana.sh"; } \
  || ok "TERM al despachador: para también su etapa (y la tarjeta queda para que Hermes la recupere)"
wait "$DP" 2>/dev/null; hermes kanban archive "$id" >/dev/null 2>&1

# ── 4. misma tarjeta final que la estación LLM ────────────────────────────────────────────────────────────────────
# Salidas reales de etapa.sh (las de tests/operacion.sh): proyecto en pausa, cuota agotada y repo ocupado
R="$T/practica"; bash "$ROOT/practicar.sh" "$ROOT/grabaciones/todo-app" "$R" --sin-kanban >/dev/null 2>&1
git -C "$R" config user.email a@a; git -C "$R" config user.name Alumna
jq -n --arg u "$USER" '{yo:{nombre:"Alumna", rol:"Cliente", canales:{local:$u}}}' > "$HERMES_SDD_HOME/aprobadores.json"
B=$(basename "$R" | tr '[:upper:]' '[:lower:]'); mkdir -p "$T/casos"
mkdir -p "$HERMES_SDD_HOME/pausa"; touch "$HERMES_SDD_HOME/pausa/$B"
HERMES_SDD_SIN_KANBAN=1 bash "$ROOT/etapa.sh" "$R" plan > "$T/casos/pausa" 2>/dev/null; rm -f "$HERMES_SDD_HOME/pausa/$B"
jq '.ejecutor="claude"' "$R/.sdd/hermes/hermes-sdd.json" > "$T/c" && cp "$T/c" "$R/.sdd/hermes/hermes-sdd.json"
jq -n --arg r "$(( $(date +%s) + 600 ))" '{reset_at: ($r|tonumber)}' > "$HERMES_SDD_HOME/cuota.json"
HERMES_SDD_SIN_KANBAN=1 bash "$ROOT/etapa.sh" "$R" plan > "$T/casos/cuota" 2>/dev/null; rm -f "$HERMES_SDD_HOME/cuota.json"
mkdir -p "$R/.sdd/hermes/lock"; echo $$ > "$R/.sdd/hermes/lock/pid"; echo etapa > "$R/.sdd/hermes/lock/quien"
HERMES_SDD_SIN_KANBAN=1 bash "$ROOT/etapa.sh" "$R" ruta > "$T/casos/ocupado" 2>/dev/null; rm -rf "$R/.sdd/hermes/lock"
for c in pausa cuota ocupado; do jq -e '.outcome' <<< "$(tail -1 "$T/casos/$c")" >/dev/null 2>&1 || bad "caso $c: etapa.sh no dio JSON: $(tail -3 "$T/casos/$c")"; done
# Los demás outcomes del SOUL, con la forma que les da etapa.sh
printf 'log\n{"outcome":"done","resumen":"Requisitos escritos","puerta":"p-req-1"}\n' > "$T/casos/done-puerta"
printf '{"outcome":"done","resumen":"Plan hecho"}\n' > "$T/casos/done"
printf 'x\n{"outcome":"failed","reason":"La revisión dejó 2 BLOCKER","etapa":"plan"}\n' > "$T/casos/failed"
printf '{"outcome":"waiting","reason":"Preguntas abiertas en la puerta p-pre-2"}\n' > "$T/casos/waiting"
printf '{"outcome":"busy","reason":"El repo está ocupado por otra etapa"}\n' > "$T/casos/busy"
printf '{"outcome":"scheduled","reason":"Repo ocupado: vuelve en 10 min SCHEDULED_UNTIL=2031-01-01T10:00:00Z","until":"2031-01-01T10:00:00Z"}\n' > "$T/casos/aparcada"
printf 'Traceback (most recent call last):\n  boom\nError: se cayó\n' > "$T/casos/sin-json"
for c in $(ls "$T/casos"); do
  a=$(nueva sdd-estacion "cat $T/casos/$c")
  "$PY" "$REF" ref "$a" "$T/casos/$c" 2>"$T/ref.err" || bad "caso $c: la referencia falló: $(cat "$T/ref.err")"
  b=$(nueva sdd-despacho "cat $T/casos/$c")
  "$PY" "$ROOT/lib/despachador.py" --una >/dev/null 2>&1
  fa=$(foto "$a"); fb=$(foto "$b")
  if [ "$fa" = "$fb" ] && [ "$(jq -r .status <<< "$fb")" != ready ] && [ "$(jq -r .status <<< "$fb")" != running ]; then
    ok "caso $c: misma tarjeta que la estación LLM ($(jq -r '.status + " " + (.block_kind // "")' <<< "$fb"))"
  else bad "caso $c: estación $fa ≠ despachador $fb"; fi
done

# ── 5. el tope de la tarjeta (Hermes no conoce el pid de la etapa: lo cumple el despachador) ────────────────────────
etapa_larga 60 "$T/sin-fin.sh"
id=$(nueva sdd-despacho "bash $T/sin-fin.sh" 3)
"$PY" "$ROOT/lib/despachador.py" --una > "$T/d5.log" 2>&1
f=$(foto "$id")
jq -e '.fallos == 1 and (.status == "ready" or .status == "blocked") and (.run.error | test("> limit 3s"))' <<< "$f" >/dev/null \
  && ! pgrep -f "$T/sin-fin.sh" >/dev/null \
  && ok "tope de la tarjeta (3 s): el despachador corta la etapa y la tarjeta vuelve con un fallo, como enforce_max_runtime" \
  || bad "tope: $f $(cat "$T/d5.log")"

# ── la etapa no hereda los secretos de quien lanza el despachador (el gateway) ────────────────────────────────────
# La estación LLM corre etapa.sh con la terminal de Hermes, que limpia el entorno (build_subprocess_env); el despachador
# lo lanza el plugin desde el gateway, que lleva el token del bot y las claves de los proveedores.
printf '#!/usr/bin/env bash\nenv > %s\necho %s\n' "$T/entorno.txt" "'{\"outcome\":\"done\",\"resumen\":\"entorno\"}'" > "$T/entorno.sh"
id=$(nueva sdd-despacho "bash $T/entorno.sh")
TELEGRAM_BOT_TOKEN=123456:secreto-del-bot ANTHROPIC_API_KEY=sk-ant-secreto OPENROUTER_API_KEY=sk-or-secreto \
  "$PY" "$ROOT/lib/despachador.py" --una >/dev/null 2>&1
[ "$(estado "$id")" = done ] && ! grep -q "secreto" "$T/entorno.txt" && grep -q "^PATH=" "$T/entorno.txt" \
  && grep -q "^HERMES_KANBAN_TASK=$id$" "$T/entorno.txt" \
  && ok "la etapa no ve el token del bot ni las claves de quien lanza el despachador (sí su PATH y su tarjeta)" \
  || bad "entorno de la etapa: $(grep -E 'secreto|^HERMES_KANBAN_TASK' "$T/entorno.txt" 2>/dev/null | cut -c1-60 | tr '\n' ' ') $(estado "$id")"

# ── un solo despachador por tablero ───────────────────────────────────────────────────────────────────────────────
etapa_larga 4 "$T/corta.sh"
x=$(nueva sdd-despacho "bash $T/corta.sh"); y=$(nueva sdd-despacho "bash $T/corta.sh")
"$PY" "$ROOT/lib/despachador.py" > "$T/d6.log" 2>&1 & DP=$!
sleep 1.5; "$PY" "$ROOT/lib/despachador.py" --una >/dev/null 2>&1
n=$(for i in "$x" "$y"; do estado "$i"; done | grep -c running)
wait "$DP"
[ "$n" = 1 ] && [ "$(estado "$x")" = done ] && [ "$(estado "$y")" = done ] \
  && ok "un solo despachador por tablero: el segundo sale sin tocar nada y el primero hace las dos, una tras otra" \
  || bad "dos a la vez: running=$n $(estado "$x") $(estado "$y")"
exit $fail
