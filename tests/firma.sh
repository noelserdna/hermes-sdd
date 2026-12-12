#!/usr/bin/env bash
# Firma honesta (C3): el tag dice quién decidió de verdad. Tres tipos de actor en aprobadores.json: persona (por
# defecto), delegado (un agente que decide «por» una persona) y regla; y las reglas que firman en nombre de Jev.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export HERMES_SDD_HOME="$T/home"; mkdir -p "$HERMES_SDD_HOME/puertas"; unset HERMES_SDD_ACTOR
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
SDD="$ROOT/metodo/scripts/sdd.mjs"; NUC="$ROOT/plugin/hermes-sdd/hsdd_nucleo.py"

R="$T/repo"; cp -R "$ROOT/metodo/examples/todo-app" "$R"; cd "$R"; R=$(pwd)
git init -q -b main && git config user.email t@t && git config user.name t && git config commit.gpgsign false
cp "$ROOT/metodo/templates/pipeline-state.template.json" pipeline-state.json; printf "pipeline-state.json\n.sdd/\nevidencias/\n" >> .gitignore
git add -A && git commit -qm "chore: toy project"
ssh-keygen -q -t ed25519 -N "" -C notario-prueba -f "$T/notario"
echo "{\"clave_notario\": \"$T/notario\"}" > "$HERMES_SDD_HOME/sdd.json"
# Como en hermes-win: la persona, y el agente que supervisa las pruebas, que entra por el mismo usuario del sistema
jq -n --arg u "$USER" '{
  andres: {nombre:"Andrés León", rol:"Cliente", canales:{telegram:"111", local:$u}},
  supervisor: {tipo:"delegado", por:"andres", nombre:"Claude (supervisor)", rol:"Agente", canales:{local:$u, telegram:"222"}},
  nocturna: {tipo:"regla", nombre:"aceptar-de-noche", canales:{telegram:"333"}},
  suelto: {tipo:"delegado", nombre:"Sin nadie detrás", rol:"Agente", canales:{telegram:"444"}}}' > "$HERMES_SDD_HOME/aprobadores.json"
puerta() {  # puerta <id> <tipo> <fase> <opciones> [campos extra]: abierta en el índice y con su copia en el repo
  mkdir -p .sdd/hermes/puertas; local x=${5:-}; [ -n "$x" ] || x='{}'
  jq -n --arg i "$1" --arg t "$2" --arg f "$3" --argjson o "$4" --argjson x "$x" --arg s "$(git rev-parse HEAD)" --arg r "$R" \
    '{id:$i, tipo:$t, fase:$f, tablero:"", tarjeta:"", repo:$r, titulo:$t, texto:"", sha:$s, creada:"2000-01-01T00:00:00Z", opciones:$o} + $x' > ".sdd/hermes/puertas/$1.json"
  jq '.estado = "abierta"' ".sdd/hermes/puertas/$1.json" > "$HERMES_SDD_HOME/puertas/$1.json"; }
decide() {  # decide <id> <verbo> <texto> <canal> <ident>: por el núcleo, como cualquier canal, y lo firma el notario
  out=$(python3 "$NUC" decidir "$1" "$2" "$3" "$4" "$5" '{"msg":"42"}' 2>&1) || { rc=2; return 0; }
  out=$(bash "$ROOT/firmar.sh" "$R" "$1" 2>&1); rc=$?; }
tag() { git cat-file tag "$1" 2>/dev/null; }
REQ='[{"verbo":"acepto","etiqueta":"✅ Apruebo"},{"verbo":"cambios","etiqueta":"✏️","texto":true}]'
version() { sed -i.bak -E "s/^> \*\*Version:\*\*.*/> **Version:** $1/; s/^> \*\*Status:\*\*.*/> **Status:** Review/" requirements/REQUIREMENTS.md
  rm -f requirements/REQUIREMENTS.md.bak; git commit -qam "docs(requirements): v$1"; }

# ── 1. quién decidió ────────────────────────────────────────────────────────────────────────────────────────────────
version 2.0; puerta p1 requisitos "" "$REQ"; decide p1 acepto "" telegram 111
tag requirements-v2.0 | grep -qx "Approved-by: Andrés León" && tag requirements-v2.0 | grep -qx "Approver-role: Cliente" && tag requirements-v2.0 | grep -qx "Actor-type: persona" \
  && ok "decide una persona: el tag lleva su nombre y su rol, y dice que es una persona" || bad "persona: $out $(tag requirements-v2.0 | head -8)"
version 2.1; puerta p2 requisitos "" "$REQ"; decide p2 acepto "" telegram 222
tag requirements-v2.1 | grep -qx "Approved-by: Claude (supervisor), por delegación de Andrés León" && tag requirements-v2.1 | grep -qx "Actor-type: delegado" \
  && ! tag requirements-v2.1 | grep -qx "Approver-role: Cliente" \
  && ok "decide un delegado: el tag dice «por delegación de Andrés León», no que lo aprobó el cliente" || bad "delegado: $out $(tag requirements-v2.1 | head -8)"
grep -q "^> \*\*Approved by:\*\* Claude (supervisor), por delegación de Andrés León (Agente)" requirements/REQUIREMENTS.md \
  && ok "…y REQUIREMENTS.md también" || bad "Approved by: $(grep 'Approved by' requirements/REQUIREMENTS.md)"
version 2.2; puerta p3 requisitos "" "$REQ"; decide p3 acepto "" telegram 333
tag requirements-v2.2 | grep -qx "Approved-by: Regla aceptar-de-noche" && tag requirements-v2.2 | grep -qx "Actor-type: regla" \
  && ! grep -q "Ejemplos revisados por" requirements/REQUIREMENTS.md \
  && ok "decide una regla: el tag dice «Regla <nombre>» y nadie consta como revisor de los ejemplos" || bad "regla: $out $(tag requirements-v2.2 | head -8)"
version 2.3; puerta p4 requisitos "" "$REQ"; decide p4 acepto "" telegram 444
[ "$rc" != 0 ] && echo "$out" | grep -q "no dice por quién decide" && ! git tag -l | grep -qx requirements-v2.3 \
  && ok "un delegado sin la persona por la que decide no se firma" || bad "delegado suelto: $rc $out"

# El canal local es el mismo usuario del sistema para los dos: el agente dice quién es con HERMES_SDD_ACTOR
puerta p5 requisitos "" "$REQ"; out=$(HERMES_SDD_ACTOR=supervisor bash "$ROOT/decidir.sh" p5 acepto 2>&1)
tag requirements-v2.3 | grep -qx "Approved-by: Claude (supervisor), por delegación de Andrés León" \
  && ok "decidir.sh con HERMES_SDD_ACTOR=supervisor: firma como delegado" || bad "decidir.sh delegado: $out $(tag requirements-v2.3 | head -5)"
version 2.4; puerta p6 requisitos "" "$REQ"; out=$(bash "$ROOT/decidir.sh" p6 acepto 2>&1)
tag requirements-v2.4 | grep -qx "Approved-by: Andrés León" && ok "decidir.sh sin decir nada: la persona, como siempre" || bad "decidir.sh persona: $out"
version 2.5; puerta p7 requisitos "" "$REQ"; out=$(HERMES_SDD_ACTOR=otro bash "$ROOT/decidir.sh" p7 acepto 2>&1) \
  && bad "un actor que no existe decide" || { echo "$out" | grep -q "otro" && [ "$(jq -r .estado "$HERMES_SDD_HOME/puertas/p7.json")" = abierta ] \
  && ok "HERMES_SDD_ACTOR con una identidad que no es suya: no decide (ni cae en la persona)" || bad "actor ajeno: $out"; }

# Las reglas que firman en nombre de Jev (material-montana8, FASE-1: «Accepted-by: Jev (regla)», sin decir cuál)
echo '{"defecto":"auto"}' > "$HERMES_SDD_HOME/jev.json"
puerta p8 requisitos "" "$REQ" '{"por_respuestas": true}'
python3 - "$ROOT" <<'P' >/dev/null
import sys; sys.path.insert(0, sys.argv[1] + "/plugin/hermes-sdd"); import hsdd_nucleo as N
p = N.leer(N.indice("p8")); v, r = N.regla_jev(p)
N.aplicar_jev("p8", {"choice": v, "p": 1.0, "confidence": 1.0, "modelo": "regla", "regla": r})
P
out=$(bash "$ROOT/firmar.sh" "$R" p8 2>&1)
tag requirements-v2.5 | grep -qx "Approved-by: Regla cambio-por-respuestas" && tag requirements-v2.5 | grep -qx "Actor-type: regla" \
  && tag requirements-v2.5 | grep -qx "Approver-role: Regla automática (modo auto)" \
  && ok "una regla del arnés: el tag dice cuál («Regla cambio-por-respuestas»), no «Jev (regla)»" || bad "regla de Jev: $out $(tag requirements-v2.5 | head -8)"
python3 - "$ROOT" <<'P' && ok "Telegram lo dice claro: «la regla «x»», en las dos formas del resumen" || bad "resumen en Telegram"
import sys, re, pathlib
src = pathlib.Path(sys.argv[1], "plugin/hermes-sdd/canal_telegram.py").read_text()
subs = [l.strip() for l in src.splitlines() if l.strip().startswith('principal = re.sub(r"Regla ')]
for a, b in (("Requisitos v1 aprobados por Regla x-y (Regla automática (modo auto))", "Requisitos v1 aprobados por la regla «x-y»"),
             ("Plan conforme (Regla plan-sin-avisos, Regla automática (modo auto))", "Plan conforme (la regla «plan-sin-avisos»)")):
    e = {"re": re, "principal": a}
    for l in subs: exec(l, e)
    assert e["principal"] == b, e["principal"]
P

# ── 2. «Demo:» del tag: qué demo había y si se abrió antes de decidir ────────────────────────────────────────────────
# (montana8, FASE-1: puerta con vídeo, «demo:no vista» en el canal y «Demo: none» en el mismo tag)
FAS='[{"verbo":"ver","etiqueta":"▶ Ver demo","paso":1},{"verbo":"eximo","etiqueta":"🟡","texto":true,"paso":2},{"verbo":"rechazo","etiqueta":"❌","texto":true,"paso":2}]'
demo_de() { tag "$1" | grep '^Demo:'; }
repetir() { git tag -d fase-0-accepted >/dev/null 2>&1; git reset -q --hard "$BASE"; }   # la misma FASE, aceptada otra vez
mkdir -p evidencias/FASE-0; head -c 2000 /dev/urandom > evidencias/FASE-0/FASE-0-demo.mp4; BASE=$(git rev-parse HEAD)
V='{"demo":"evidencias/FASE-0/FASE-0-demo.mp4"}'
puerta d1 fase 0 "$FAS" "$V"; out=$(bash "$ROOT/decidir.sh" d1 eximo "lo pruebo yo" 2>&1)
[ "$(demo_de fase-0-accepted)" = "Demo: evidencias/FASE-0/FASE-0-demo.mp4 (no vista en la puerta)" ] \
  && ok "demo que nadie abrió: el tag nombra el vídeo y dice que no se vio en la puerta" || bad "no vista: $out · $(demo_de fase-0-accepted)"
repetir; puerta d2 fase 0 "$FAS" "$V"; bash "$ROOT/decidir.sh" d2 ver >/dev/null 2>&1
t=$(mktemp); jq '.ver_at -= 40' "$HERMES_SDD_HOME/puertas/d2.json" > "$t" && mv "$t" "$HERMES_SDD_HOME/puertas/d2.json"
out=$(bash "$ROOT/decidir.sh" d2 eximo "lo pruebo yo" 2>&1)
demo_de fase-0-accepted | grep -qE '^Demo: evidencias/FASE-0/FASE-0-demo.mp4 \(abierta en la puerta, 4[0-9] s antes de decidir\)$' \
  && ok "demo abierta: el tag dice cuánto antes de decidir" || bad "vista: $out · $(demo_de fase-0-accepted)"
repetir; touch evidencias/FASE-0/AC-001.png evidencias/FASE-0/AC-002.png; puerta d3 fase 0 "$FAS" '{"demo":""}'; out=$(bash "$ROOT/decidir.sh" d3 eximo "lo pruebo yo" 2>&1)
[ "$(demo_de fase-0-accepted)" = "Demo: 2 capturas en evidencias/FASE-0 (no vista en la puerta)" ] \
  && ok "solo capturas: el tag lo dice" || bad "capturas: $out · $(demo_de fase-0-accepted)"
# la entrega, con el montaje de todas las FASEs; y sin demo, «none»
EN='[{"verbo":"ver","etiqueta":"▶ Ver demo","paso":1},{"verbo":"acepto","etiqueta":"✅","paso":2}]'
puerta d4 entrega "" "$EN" '{"demo":"evidencias/ENTREGA/MONTAJE-ENTREGA.mp4"}'; out=$(bash "$ROOT/decidir.sh" d4 acepto 2>&1)
[ "$(demo_de entrega-1)" = "Demo: evidencias/ENTREGA/MONTAJE-ENTREGA.mp4 (no vista en la puerta)" ] && ok "entrega: el tag lleva también su demo" || bad "entrega: $out · $(tag entrega-1 | head -12)"
puerta d5 entrega "" '[{"verbo":"acepto","etiqueta":"✅"}]'; out=$(bash "$ROOT/decidir.sh" d5 acepto 2>&1)
[ "$(demo_de entrega-2)" = "Demo: none" ] && ok "una puerta sin demo: «Demo: none»" || bad "sin demo: $out · $(demo_de entrega-2)"

# ── 3. verificar.sh --estricto: un tag del notario sin firma no pasa ─────────────────────────────────────────────────
# (club: sus 15 tags son anteriores a la clave; puestos a mano hoy, saldrían igual y con código 0)
ver() { out=$(bash "$ROOT/verificar.sh" "$R" --clave "$T/notario.pub" "$@" 2>&1); rc=$?; }
ver --estricto; [ "$rc" = 0 ] && echo "$out" | grep -q "^OK         tag entrega-2$" && echo "$out" | grep -q "^SIN FIRMA  acta p4 (decisión" \
  && ok "estricto: con todo firmado por el notario, pasa (el acta de una decisión rechazada no cuenta)" || bad "estricto limpio: $rc $(echo "$out" | grep -v ^OK)"
# como los de club: anotado, con su Accepted-by y su canal, sin firma; y uno ligero, que ni mensaje tiene
git tag -a fase-7-accepted -m "FASE-7 accepted

Accepted-by: Andrés León
Approver-role: Cliente
Channel: local:andres host:pc club/t_1
Demo: none"; git tag fase-8-accepted
ver; [ "$rc" = 0 ] && echo "$out" | grep -q "^SIN FIRMA  tag fase-7-accepted$" && ok "sin --estricto, como siempre: lo dice y sale 0" || bad "sin estricto: $rc $out"
ver --estricto; [ "$rc" = 1 ] && echo "$out" | grep -q "^SIN FIRMA  tag fase-7-accepted$" && echo "$out" | grep -q "^SIN FIRMA  tag fase-8-accepted$" \
  && ok "estricto: un tag sin firma (anotado o ligero) sale con 1" || bad "estricto: $rc $(echo "$out" | grep -v ^OK)"
git tag -d fase-7-accepted fase-8-accepted >/dev/null
A=$(ls "$HERMES_SDD_HOME"/actas/local/d5.json); mv "$A.sig" "$T/d5.sig"; ver --estricto
[ "$rc" = 1 ] && echo "$out" | grep -q "^SIN FIRMA  acta d5$" && ok "estricto: y un acta sin firma también" || bad "acta: $rc $(echo "$out" | grep -v ^OK)"
mv "$T/d5.sig" "$A.sig"
exit $fail
