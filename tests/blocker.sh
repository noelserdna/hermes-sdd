#!/usr/bin/env bash
# C1 — los BLOCKER de la revisión de código tienen consumidor (análisis 11: ninguna puerta leía
# feedback/IMPL-FEEDBACK-FASE-N.md; montana8 se entregó con 18 abiertos y «Todo en orden», montana7 con IF-0-006, de
# seguridad). Sin LLM, sobre el banco (tests/fixtures/banco): solo lee el banco y trabaja sobre copias temporales.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BANCO="$ROOT/tests/fixtures/banco"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }

# ── C1-comillas: «\\`» dentro de comillas dobles abre una sustitución de órdenes (parte del 28-nov): el prompt de aceptar
# perdía «sdd accept --fase N» y ejecutaba sdd en la máquina que lanza la etapa
mkdir -p "$T/bin"; printf '#!/bin/sh\ntouch "%s/ejecutado"\n' "$T" > "$T/bin/sdd"; chmod +x "$T/bin/sdd"
eval "$(sed -n '/^no_repitas() {/,/^}/p' "$ROOT/etapa.sh")"
FRASE=$(PATH="$T/bin:$PATH" no_repitas 3 2>/dev/null)
if [ ! -e "$T/ejecutado" ] && printf '%s' "$FRASE" | grep -qF '(`sdd accept --fase 3` lists no'; then
  ok "C1-comillas: no_repitas lleva «\`sdd accept --fase 3\`» en el prompt y no ejecuta sdd"
else bad "C1-comillas: no_repitas ejecutó sdd o perdió la orden: $(printf '%s' "$FRASE" | cut -c1-140)"; fi
L=$(grep -n '\\\\`' "$ROOT/etapa.sh" | cut -d: -f1 | paste -sd, -)
[ -z "$L" ] && ok "C1-comillas: ninguna «\\\\\`» en etapa.sh (también la entrega parcial de cierre)" || bad "C1-comillas: «\\\\\`» en etapa.sh:$L"

# ── C1-aceptar: la etapa aceptar lee los BLOCKER abiertos de feedback/IMPL-FEEDBACK-FASE-N.md y los pasa a la ronda
# adversarial como candidatos. Datos reales: montana7 (IF-0-006, seguridad, abierto en entrega-1 b9744e1), montana8
# (18 abiertos en entrega-1 f211491, IF-2-003 el día en UTC) y montana12 (5 en FASE-0)
TX="$ROOT/plugin/hermes-sdd/hsdd_textos.py"
proyecto() {  # proyecto <nombre> <carpeta de feedback del banco>: un repo de prueba con ese feedback/
  rm -rf "$T/$1"; mkdir -p "$T/$1/feedback"; cp "$2"/IMPL-FEEDBACK-FASE-*.md "$T/$1/feedback/"; echo "$T/$1"; }
M7=$(proyecto m7 "$BANCO/feedback/material-montana7"); M8=$(proyecto m8 "$BANCO/feedback/material-montana8")
M12=$(proyecto m12 "$BANCO/material-montana12/feedback")
B7=$(python3 "$TX" blockers "$M7" 0 2>&1)
jq -e 'any(.[]; .id == "IF-0-006" and .fichero == "feedback/IMPL-FEEDBACK-FASE-0.md" and .linea == 134 and (.frase | test("token de reenvío")))' <<< "$B7" >/dev/null 2>&1 \
  && ok "C1-aceptar: montana7 FASE-0 → IF-0-006 abierto, en feedback/IMPL-FEEDBACK-FASE-0.md:134, con su frase" || bad "C1-aceptar: montana7 IF-0-006: $(cut -c1-200 <<< "$B7")"
B8=$(python3 "$TX" blockers "$M8" 2>&1)
[ "$(jq 'length' <<< "$B8" 2>/dev/null)" = 18 ] && jq -e 'any(.[]; .id == "IF-2-003" and .linea == 58) and all(.[]; .id != "IF-2-001")' <<< "$B8" >/dev/null 2>&1 \
  && ok "C1-aceptar: montana8 → los 18 BLOCKER abiertos de la entrega (IF-2-003, el UTC, en :58; IF-2-001 cerrado con su Resolution no)" || bad "C1-aceptar: montana8: $(jq -c '[.[].id]' <<< "$B8" 2>&1 | cut -c1-300)"
[ "$(python3 "$TX" blockers "$M12" 0 2>/dev/null | jq 'length')" = 5 ] && ok "C1-aceptar: montana12 FASE-0 → 5 abiertos (IF-0-7…11)" || bad "C1-aceptar: montana12 FASE-0"
# cerrar: con su motivo o pasándolo a impugnación; un RESOLVED sin motivo sigue abierto
F7="$M7/feedback/IMPL-FEEDBACK-FASE-0.md"; cp "$F7" "$T/f7"
abierto() { python3 "$TX" blockers "$M7" 0 2>/dev/null | jq -e --arg i "$1" 'any(.[]; .id == $i)' >/dev/null; }
estado7() {  # estado7 <estado> [resolución]: cambia el Status de IF-0-006 (y añade su Resolution) en la copia
  python3 - "$F7" "$1" "${2:-}" <<'PY'
import re, sys
p, st, res = sys.argv[1:]
t = open(p, encoding="utf-8").read()
i = t.index("### IF-0-006"); j = t.index("\n---", i)
b = re.sub(r"(\| \*\*Status\*\* +\| )OPEN( \|)", lambda m: m.group(1) + st + m.group(2), t[i:j], count=1)
if res:
    b += f"\n\n**Resolution:**\n> {res}\n"
open(p, "w", encoding="utf-8").write(t[:i] + b + t[j:])
PY
}
estado7 RESOLVED
grep -q '| RESOLVED |' "$F7" && abierto IF-0-006 && ok "C1-aceptar: RESOLVED sin «**Resolution:**» sigue abierto" || bad "C1-aceptar: RESOLVED sin motivo cuenta como cerrado"
cp "$T/f7" "$F7"; estado7 RESOLVED "login.js:28 liga el token al correo desde f10d92d (test REQ-NF-002 AC1)"
abierto IF-0-006 && bad "C1-aceptar: RESOLVED con su Resolution sigue abierto" || ok "C1-aceptar: RESOLVED con «**Resolution:**» queda cerrado"
cp "$T/f7" "$F7"; estado7 "CHALLENGED CH-004"
abierto IF-0-006 && bad "C1-aceptar: CHALLENGED CH-004 sigue abierto" || ok "C1-aceptar: «CHALLENGED CH-004» sigue su camino como impugnación"
cp "$T/f7" "$F7"; mkdir -p "$M7/acceptance"
echo '{"id":"IF-0-006","fichero":"feedback/IMPL-FEEDBACK-FASE-0.md","decision":"asumido","motivo":"x","por":"Andrés","puerta":"g1"}' > "$M7/acceptance/blockers.jsonl"
abierto IF-0-006 && bad "C1-aceptar: un BLOCKER decidido en una puerta sigue abierto" || ok "C1-aceptar: decidido en acceptance/blockers.jsonl no vuelve a salir"
rm -rf "$M7/acceptance"
P7=$(python3 "$TX" bloque-blockers "$M7" 0 2>&1)
printf '%s' "$P7" | grep -qF -- "- IF-0-006 (feedback/IMPL-FEEDBACK-FASE-0.md:134)" && printf '%s' "$P7" | grep -q "accept challenge add" \
  && printf '%s' "$P7" | grep -qF "**Resolution:**" && ok "C1-aceptar: el bloque para la ronda adversarial lista IF-0-006 con fichero:línea y dice cómo cerrarlo" || bad "C1-aceptar: bloque: $(cut -c1-200 <<< "$P7")"
grep -q 'bloque-blockers "$REPO" "$FASE"' "$ROOT/etapa.sh" && ok "C1-aceptar: etapa.sh pide el bloque en la ronda adversarial" || bad "C1-aceptar: etapa.sh no lee los BLOCKER"

# ── C1-puerta: lo que quede abierto sale en la puerta de FASE y de entrega con fichero:línea y su frase; la puerta no dice
# «Todo en orden», lleva bloqueo (Jev no la decide) y para aceptar ofrece ⚠️ asumirlos con un motivo, no ✅ a secas.
# Dato real: la puerta de la FASE-2 de montana8 (g1795120046c18b) dijo «Todo en orden» con IF-2-003 (el UTC) abierto
printf '| Requisito | Prioridad | Criterios | Veredicto | Pasan |\n|---|---|---|---|---|\n| REQ-F-003 Reservar material | Must | 3 | VERIFIED | 3/3 |\n| REQ-F-004 Cancelar | Must | 2 | VERIFIED | 2/2 |\n' > "$T/gate.md"
TF=$(python3 "$TX" puerta fase "$M8" --proyecto material-montana8 --fase 2 --gate-md "$T/gate.md" --rc 0 2>&1 | jq -r .texto 2>&1)
! printf '%s' "$TF" | grep -q "Todo en orden" && printf '%s' "$TF" | grep -qF "IF-2-003" && printf '%s' "$TF" | grep -qF "feedback/IMPL-FEEDBACK-FASE-2.md:58" \
  && printf '%s' "$TF" | grep -qF "IF-2-004" && ! printf '%s' "$TF" | grep -qF "IF-0-" \
  && ok "C1-puerta: montana8 FASE-2 con todo VERIFIED y IF-2-003 abierto → sin «Todo en orden», con sus 2 BLOCKER y fichero:línea" || bad "C1-puerta: texto de FASE-2 de montana8: $(printf '%s' "$TF" | head -4)"
TE=$(python3 "$TX" puerta entrega "$M8" --proyecto material-montana8 --gate-md "$T/gate.md" --rc 0 --fases-aceptadas "fase-0-accepted fase-1-accepted fase-2-accepted" 2>&1 | jq -r .texto 2>&1)
! printf '%s' "$TE" | grep -q "Todo en orden" && printf '%s' "$TE" | grep -q "18 fallos graves (BLOCKER)" && printf '%s' "$TE" | grep -qF "IF-2-003" \
  && ok "C1-puerta: la entrega de montana8 dice sus 18 BLOCKER abiertos (los de todas las FASEs)" || bad "C1-puerta: texto de entrega de montana8: $(printf '%s' "$TE" | head -4)"
# puerta.sh sobre un proyecto de verdad (el todo-app del método) con el feedback de la FASE-0 de montana7
export HERMES_SDD_HOME="$T/home"; mkdir -p "$HERMES_SDD_HOME"
R="$T/repo"; cp -R "$ROOT/metodo/examples/todo-app" "$R"
( cd "$R" && git init -q -b main && git config user.email t@t && git config user.name t && git config commit.gpgsign false \
  && cp "$ROOT/metodo/templates/pipeline-state.template.json" pipeline-state.json && printf "pipeline-state.json\n.sdd/\n" >> .gitignore \
  && mkdir -p feedback && cp "$BANCO/feedback/material-montana7/IMPL-FEEDBACK-FASE-0.md" feedback/ && git add -A && git commit -qm "chore: proyecto" )
G=$(cd "$R" && HERMES_SDD_SIN_KANBAN=1 SDD_JEV=off bash "$ROOT/puerta.sh" "$R" fase 0 2>"$T/puerta.err"); P="$R/.sdd/hermes/puertas/$G.json"
if [ -f "$P" ]; then
  # (el todo-app no pasa su puerta de calidad: no hay ✅; aceptar es 🟡 eximir, y su motivo vale para los BLOCKER)
  jq -e '.bloqueo == true and ([.blockers[]?.id] | index("IF-0-006")) and ([.opciones[].verbo] == ["ver","eximo","rechazo"])
         and (.opciones[] | select(.verbo == "eximo") | .etiqueta | test("BLOCKER"))' "$P" >/dev/null \
    && jq -r .texto "$P" | grep -qF "IF-0-006" && jq -r .texto "$P" | grep -qF "feedback/IMPL-FEEDBACK-FASE-0.md:134" \
    && ok "C1-puerta: puerta.sh fase 0 → bloqueo, IF-0-006 en la puerta con su :134, y 🟡 eximir dice que también asume los BLOCKER" \
    || bad "C1-puerta: puerta.sh fase 0: $(jq -c '{bloqueo, blockers: [.blockers[]?.id], opciones: [.opciones[] | .verbo + " " + .etiqueta]}' "$P")"
  python3 - "$ROOT/plugin/hermes-sdd" "$P" <<'PY' && ok "C1-puerta: Jev no puede decidir una puerta con BLOCKER abiertos" || bad "C1-puerta: Jev decidiría con BLOCKER abiertos"
import sys, json; sys.path.insert(0, sys.argv[1]); import hsdd_nucleo as N
p = json.load(open(sys.argv[2]))
assert not N.puede_jev(p, {"modo": "auto"})[0]
PY
else bad "C1-puerta: puerta.sh fase 0 no abrió puerta: $(tail -3 "$T/puerta.err")"; fi
# con la puerta de calidad cumplida: ✅, 📝 y 🔍 se vuelven un solo ⚠️ asumir (con texto y en el paso de ✅)
eval "$(sed -n '/^ASUMO=/p; /^opciones_blocker() {/,/^}/p' "$ROOT/puerta.sh")"
O=$(opciones_blocker '[{"verbo":"ver","etiqueta":"▶ Ver demo","paso":1},{"verbo":"acepto","etiqueta":"✅ Aceptar","paso":2},{"verbo":"observaciones","etiqueta":"📝","texto":true,"paso":2},{"verbo":"revisado","etiqueta":"🔍","paso":2},{"verbo":"rechazo","etiqueta":"❌ Rechazar","texto":true,"paso":2}]' 2>&1)
jq -e '[.[].verbo] == ["ver","asumo","rechazo"] and (.[1].texto == true) and (.[1].paso == 2)' <<< "$O" >/dev/null 2>&1 \
  && ok "C1-puerta: con BLOCKER abiertos, ✅/📝/🔍 → ⚠️ asumir con motivo (ver, asumo, rechazo)" || bad "C1-puerta: opciones con BLOCKER: $O"
. "$ROOT/lib/transiciones.sh"
[ "$(trans_campo fase asumo como)" = acepto ] && [ "$(trans_campo entrega asumo como)" = acepto ] && [ "$(trans_campo fase asumo texto)" = true ] \
  && [ -n "$(trans_campo entrega asumo persona)" ] && ok "C1-puerta: «asumo» en la tabla de transiciones (fase y entrega: como acepto, con texto, solo persona)" || bad "C1-puerta: sin «asumo» en lib/transiciones.json"

# ── C1-firma: el notario no firma una aceptación con BLOCKER abiertos sin decisión: ✅ a secas se rechaza; ⚠️ asumo o
# 🟡 eximo (persona, con motivo) dejan cada uno firmado en acceptance/blockers.jsonl antes del tag, y desde ahí ya no
# salen como abiertos; ❌ rechazar los pasa a la implementación que rehace la FASE
cd "$R"
ssh-keygen -q -t ed25519 -N "" -C notario-prueba -f "$T/notario"
echo "{\"clave_notario\": \"$T/notario\"}" > "$HERMES_SDD_HOME/sdd.json"
echo '{"andres": {"nombre": "Andrés León", "rol": "Cliente", "canales": {"telegram": "111"}}}' > "$HERMES_SDD_HOME/aprobadores.json"
ahora() { date -u +%Y-%m-%dT%H:%M:%SZ; }
pta() {  # pta <id> <tipo> <fase> <opciones-json>: una puerta como la de puerta.sh, con los BLOCKER abiertos de ahora
  mkdir -p .sdd/hermes/puertas; rm -f "$HERMES_SDD_HOME/puertas/$1.json"
  jq -n --arg t "$2" --arg f "$3" --arg s "$(git rev-parse HEAD)" --argjson o "$4" \
    --argjson b "$(python3 "$TX" blockers "$R" $([ "$2" = fase ] && echo "$3") | jq -c '[.[] | {id, fase, fichero, linea, titulo, frase, estado}]')" \
    '{tipo:$t, fase:$f, tablero:"", tarjeta:"", sha:$s, creada:"2000-01-01T00:00:00Z", opciones:$o, bloqueo:true} + (if ($b | length) > 0 then {blockers:$b} else {} end)' > ".sdd/hermes/puertas/$1.json"; }
dec() {  # dec <id> <verbo> [texto] [canal]
  mkdir -p .sdd/hermes/decisiones; local c=${4:-telegram} p=andres i=111; [ "$c" = jev ] && { p=jev; i=x; }
  jq -n --arg v "$2" --arg x "${3:-}" --arg a "$(ahora)" --arg c "$c" --arg p "$p" --arg i "$i" \
    '{verbo:$v, texto:$x, actor:{persona:$p, canal:$c, id:$i}, prueba:{msg:"42"}, at:$a}' > ".sdd/hermes/decisiones/$1.json"
  local f="$HERMES_SDD_HOME/puertas/$1.json"; cp ".sdd/hermes/puertas/$1.json" "$f"
  jq --slurpfile d ".sdd/hermes/decisiones/$1.json" --arg r "$R" '.repo = $r | .estado = "decidida" | .decision = $d[0]' "$f" > "$f.t" && mv "$f.t" "$f"
  out=$(bash "$ROOT/firmar.sh" "$R" "$1" 2>&1); rc=$?; }
FASEOP='[{"verbo":"ver","etiqueta":"▶","paso":1},{"verbo":"eximo","etiqueta":"🟡","texto":true,"paso":2},{"verbo":"acepto","etiqueta":"✅","paso":2},{"verbo":"rechazo","etiqueta":"❌","texto":true,"paso":2}]'
git commit -q --allow-empty -m "test: antes de la demo"; sleep 1
mkdir -p evidencias/FASE-0; head -c 2000 /dev/urandom > evidencias/FASE-0/FASE-0-demo.mp4   # sin versionar, como las evidencias
pta b1 fase 0 "$FASEOP"; dec b1 acepto
[ $rc -ne 0 ] && echo "$out" | grep -q "BLOCKER" && [ ! -s acceptance/blockers.jsonl ] \
  && ok "C1-firma: ✅ a secas en una puerta con BLOCKER abiertos → rechazado, sin registrar nada" || bad "C1-firma: acepto con BLOCKER: $rc $out"
pta b2 fase 0 "$FASEOP"; dec b2 rechazo "arreglad el token de login"
[ $rc -eq 0 ] && grep -qF "IF-0-006" .sdd/hermes/feedback/implementar-0.txt 2>/dev/null && grep -qF "feedback/IMPL-FEEDBACK-FASE-0.md:134" .sdd/hermes/feedback/implementar-0.txt \
  && ok "C1-firma: ❌ rechazar pasa los BLOCKER abiertos a la implementación que rehace la FASE" || bad "C1-firma: rechazo sin BLOCKER en el feedback: $rc $out $(cat .sdd/hermes/feedback/implementar-0.txt 2>&1 | tail -3)"
N7=$(python3 "$TX" blockers "$R" 0 | jq length)
sleep 1; touch evidencias/FASE-0/FASE-0-demo.mp4   # el rechazo commiteó el diario: la demo, posterior
pta b3 fase 0 "$FASEOP"; dec b3 eximo "el token se arregla en la FASE-1; la demo no lo usa"
L=$(git show fase-0-accepted:acceptance/blockers.jsonl 2>/dev/null)
[ $rc -eq 0 ] && [ "$(printf '%s\n' "$L" | grep -c .)" = "$N7" ] \
  && printf '%s\n' "$L" | jq -se 'all(.[]; .decision == "asumido" and .puerta == "b3" and .por == "Andrés León" and (.motivo | test("FASE-1")) and (.fichero | startswith("feedback/"))) and any(.[]; .id == "IF-0-006" and .linea == 134)' >/dev/null \
  && [ "$(python3 "$TX" blockers "$R" 0 | jq length)" = 0 ] \
  && ok "C1-firma: 🟡 eximir firma los $N7 BLOCKER de la FASE-0 en acceptance/blockers.jsonl, dentro del tag fase-0-accepted, y ya no salen abiertos" \
  || bad "C1-firma: eximo: $rc $out | $(printf '%s' "$L" | head -2)"
# la entrega: los de la FASE-1 de montana7 siguen abiertos; ⚠️ asumo de Jev no vale, sin motivo no vale, con motivo se firma
cp "$BANCO/feedback/material-montana7/IMPL-FEEDBACK-FASE-1.md" feedback/; git add feedback && git commit -qm "docs(feedback): FASE-1"; sleep 1; touch evidencias/FASE-0/FASE-0-demo.mp4
ENTOP='[{"verbo":"asumo","etiqueta":"⚠️","texto":true},{"verbo":"rechazo","etiqueta":"❌","texto":true}]'
pta b4 entrega "" "$ENTOP"; dec b4 asumo "lo asumo" jev
[ $rc -ne 0 ] && echo "$out" | grep -q "no Jev" && ok "C1-firma: ⚠️ asumir BLOCKER no lo firma Jev" || bad "C1-firma: Jev asume: $rc $out"
pta b5 entrega "" "$ENTOP"; dec b5 asumo ""
[ $rc -ne 0 ] && ok "C1-firma: ⚠️ asumir sin motivo → rechazado" || bad "C1-firma: asumo sin texto: $out"
pta b6 entrega "" "$ENTOP"; N1=$(jq '.blockers | length' .sdd/hermes/puertas/b6.json); dec b6 asumo "son de robustez y no tocan los datos del cliente"
L=$(git show entrega-1:acceptance/blockers.jsonl 2>/dev/null)
[ $rc -eq 0 ] && [ "$N1" -gt 0 ] && [ "$(printf '%s\n' "$L" | jq -s '[.[] | select(.puerta == "b6")] | length')" = "$N1" ] \
  && [ "$(python3 "$TX" blockers "$R" | jq length)" = 0 ] && git log -1 --format=%B entrega-1 | grep -q "Gate-Id: b6" \
  && ok "C1-firma: ⚠️ asumir en la entrega firma sus $N1 BLOCKER (FASE-1) en el tag entrega-1: 0 sin decisión" || bad "C1-firma: asumo en la entrega: $rc $out"
cd "$ROOT"

# ── C1-contador: la medida del encargo, «BLOCKER sin decisión en el tag de entrega» (evals/medir/contadores.sh).
# montana8 real (su feedback en entrega-1): 18; el proyecto de arriba, entregado con ⚠️ asumo firmado: 0
M8G="$T/m8g"; mkdir -p "$M8G/.sdd" && cp -R "$M8/feedback" "$M8G/" && ( cd "$M8G" && git init -q -b main && git config user.email t@t \
  && git config user.name t && git config commit.gpgsign false && git add feedback && git commit -qm entrega && git tag entrega-1 )
C=$(bash "$ROOT/evals/medir/contadores.sh" --json --indice "" "$M8G" "$R" 2>&1)
jq -e '(.proyectos[] | select(.proyecto == "m8g") | .blocker.entregas[0].sin_decision) == 18
       and (.proyectos[] | select(.proyecto == "repo") | .blocker.entregas | map(.sin_decision) | last) == 0
       and .totales.blocker_sin_decision_en_entrega == 18' <<< "$C" >/dev/null 2>&1 \
  && ok "C1-contador: BLOCKER sin decisión en el tag de entrega: montana8 18, el entregado con ⚠️ asumo 0" \
  || bad "C1-contador: $(jq -c '[.proyectos[] | {proyecto, e: .blocker.entregas}], .totales.blocker_sin_decision_en_entrega' <<< "$C" 2>&1 | head -c 400)"

exit $fail
