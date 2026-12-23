#!/usr/bin/env bash
# evals/medir/repetir.sh (M3b): k ejecuciones de una etapa sobre copias independientes de un proyecto del banco, con el
# arnés de un commit dado, sin tocar el banco ni abrir puertas de verdad. Sin modelo: el ejecutor es claude.sh con
# evals/fake-claude.sh. Comprueba que cada repetición corre el etapa.sh de ese commit sobre su propia copia, que deja
# una línea por repetición con sha del arnés, número de repetición, resultado, coste, turnos, minutos, versiones y las
# comprobaciones duras de la etapa (aquí, el error V-16 real de las tareas de material-montana11), y que la puerta que
# abriría la etapa se queda en un HERMES_SDD_HOME desechable.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
M="$ROOT/evals/medir/repetir.sh"
[ -f "$M" ] || { bad "no existe evals/medir/repetir.sh"; exit 1; }
git -C "$ROOT" rev-parse HEAD >/dev/null 2>&1 || { echo "SKIP sin git no hay commit que medir"; exit 0; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export TMPDIR="$T/" CLAUDE_BIN="$ROOT/evals/fake-claude.sh" HERMES_SDD_HOME="$T/home-real" SDD_JEV=off
echo ok > "$T/fake-claude-mode"
B="$ROOT/tests/fixtures/banco"; ANTES=$(cd "$B" && find . -type f -newer "$M" | wc -l)
SHA=$(git -C "$ROOT" rev-parse HEAD)

R="$T/r.jsonl"
bash "$M" material-montana11 HEAD tareas 2 --ejecutor claude --salida "$T/s" --resultados "$R" > "$T/out" 2>"$T/err" ||
  bad "sale con error: $(tail -3 "$T/err")"
[ "$(grep -c . "$R" 2>/dev/null)" = 2 ] && ok "una línea por repetición (k=2)" || bad "líneas en resultados: $(cat "$R" 2>/dev/null | head -c 300)"
jq -se --arg s "$SHA" 'map(.rep) == [1,2] and all(.[]; .medicion == "repetir" and .k == 2 and .arnes == $s and .proyecto == "material-montana11"
  and .etapa == "tareas" and .fase == null)' "$R" >/dev/null 2>&1 &&
  ok "cada línea lleva el sha del arnés, su número de repetición y k" || bad "identificación: $(head -1 "$R" 2>/dev/null)"
jq -se 'all(.[]; .resultado == "failed" and (.motivo | test("V-16")) and .coste_usd == 0.02 and .turnos == 6 and .minutos == 0
  and (.segundos | type) == "number" and .versiones.ejecutor == "claude" and .versiones.modelo != null and .versiones.node != null)' "$R" >/dev/null 2>&1 &&
  ok "resultado, coste, turnos, minutos y versiones salen de etapas.jsonl de la copia" || bad "medidas: $(head -1 "$R" 2>/dev/null)"
jq -se 'all(.[]; .duras.ok == false and (.duras.detalle | test("TASK-FASE-3.md:[0-9]+ V-16")))' "$R" >/dev/null 2>&1 &&
  ok "comprobaciones duras de la etapa tareas (sdd lint de tareas): el V-16 real del banco" || bad "duras: $(jq -c .duras "$R" 2>/dev/null | head -1)"
jq -se 'all(.[]; (.ejecuciones | length) == 2)' "$R" >/dev/null 2>&1 &&
  ok "copias independientes: la segunda repetición no ve las ejecuciones de la primera" || bad "ejecuciones: $(jq -c .ejecuciones "$R" 2>/dev/null)"
[ -s "$T/s/rep-1/etapa.json" ] && [ -s "$T/s/rep-2/etapa.json" ] && [ -s "$T/s/rep-2/salida.txt" ] &&
  ok "guarda por repetición la línea de etapas.jsonl y la salida de etapa.sh" || bad "salida: $(ls -R "$T/s" 2>/dev/null | head)"
# la copia del banco es como un proyecto real: la CLI del método (.claude/sdd) vendida en un commit. Sin ella, la caja la
# devuelve como fichero nuevo sin commit y la segunda llamada de la etapa (la reparación del lint de tareas) no se puede
# aplicar: «no se pudieron aplicar los cambios sin commit de la caja» (k=1 real, 2-dic, material-montana11 tareas)
grep -q 'vendor the method CLI' "$T/s/rep-1/base.txt" 2>/dev/null && [ -f "$T/s/rep-1/pendiente.txt" ] &&
  ! grep -q '\.claude/' "$T/s/rep-1/pendiente.txt" &&
  ok "la copia lleva .claude/sdd commiteada y no queda nada de .claude sin commit" || bad "base: $(cat "$T/s/rep-1/base.txt" 2>/dev/null | head -3) · pendiente: $(head -3 "$T/s/rep-1/pendiente.txt" 2>/dev/null)"

# una etapa que termina en puerta: la puerta consta en la línea, pero no llega al HERMES_SDD_HOME de verdad
bash "$M" material-montana11 HEAD requisitos 1 --ejecutor claude --salida "$T/s2" --resultados "$R" > /dev/null 2>"$T/err2" ||
  bad "requisitos sale con error: $(tail -3 "$T/err2")"
L=$(tail -1 "$R")
jq -e '.etapa == "requisitos" and .resultado == "done" and .rep == 1 and .k == 1 and .puerta.tipo == "requisitos" and (.puerta.id | length) > 0' <<< "$L" >/dev/null 2>&1 &&
  ok "la puerta que abriría la etapa consta con su tipo" || bad "requisitos: $L"
[ -z "$(ls -A "$HERMES_SDD_HOME" 2>/dev/null)" ] && ok "nada en el HERMES_SDD_HOME de verdad (ninguna puerta abierta)" || bad "escribió en el HERMES_SDD_HOME real: $(ls -R "$HERMES_SDD_HOME" | head)"

# M4 (A/A de implementar + aceptar de una FASE): varias etapas encadenadas sobre la MISMA copia en cada repetición,
# en orden, una línea por etapa; la siguiente solo corre si la anterior terminó «done» (como en el pipeline)
R3="$T/r3.jsonl"
bash "$M" material-montana11 HEAD requisitos,tareas,plan 2 --ejecutor claude --salida "$T/s3" --resultados "$R3" > /dev/null 2>"$T/err3" ||
  bad "cadena sale con error: $(tail -3 "$T/err3")"
jq -se 'map([.rep, .paso, .etapa, .resultado]) == [[1,1,"requisitos","done"],[1,2,"tareas","failed"],[2,1,"requisitos","done"],[2,2,"tareas","failed"]]
  and all(.[]; .k == 2 and .cadena == "requisitos,tareas,plan")' "$R3" >/dev/null 2>&1 &&
  ok "cadena: una línea por etapa y repetición, en orden; tras un «failed» no corre la siguiente" ||
  bad "cadena: $(jq -c '[.rep, .paso, .etapa, .resultado, .cadena]' "$R3" 2>/dev/null | tr '\n' ' ')"
jq -se '(map(select(.etapa == "requisitos")) | all(.[]; (.ejecuciones | length) == 0 and (.motivo | test("ya escritos"))))
  and (map(select(.etapa == "tareas")) | all(.[]; (.ejecuciones | length) == 2 and (.motivo | test("V-16"))))' "$R3" >/dev/null 2>&1 &&
  ok "cada línea de la cadena es la de su etapa (no la de la anterior)" || bad "cadena, ejecuciones: $(jq -c '[.etapa, (.ejecuciones|length), .motivo]' "$R3" 2>/dev/null | tr '\n' ' ')"
# la misma copia: la segunda etapa empieza donde dejó la primera (su base es la de la primera más lo que commiteó, y
# su etapas.jsonl ya trae la línea de la primera)
{ cat "$T/s3/rep-1/1-requisitos/commits.txt" "$T/s3/rep-1/1-requisitos/base.txt"; } 2>/dev/null | cmp -s - "$T/s3/rep-1/2-tareas/base.txt" &&
  [ "$(cat "$T/s3/rep-1/2-tareas/etapas-antes.txt" 2>/dev/null)" = "$(( $(cat "$T/s3/rep-1/1-requisitos/etapas-antes.txt" 2>/dev/null || echo -9) + 1 ))" ] &&
  ok "la etapa siguiente corre sobre la misma copia que la anterior" || bad "cadena, copia: $(ls -R "$T/s3/rep-1" 2>/dev/null | tr '\n' ' ' | head -c 300)"
# lo que deja cada etapa en la copia (veredictos, impugnaciones, JUnit, fidelidad, puertas) se guarda: la copia se
# borra al terminar y sin esto un A/A de aceptar no puede comparar veredictos (M4, repetición 1 de montana11 F2)
for d in "$T/s3/rep-1/1-requisitos" "$T/s3/rep-2/2-tareas" "$T/s/rep-1"; do
  # el listado, primero entero: con pipefail, `tar | grep -q` falla en Linux (GNU tar recibe SIGPIPE cuando grep sale)
  L=$(tar -tzf "$d/estado.tgz" 2>/dev/null)
  grep -qx '\.sdd/hermes/etapas\.jsonl' <<< "$L" && grep -q '^acceptance/' <<< "$L" || { bad "estado: $d/estado.tgz no lleva .sdd/hermes/etapas.jsonl ni acceptance/"; continue; }
  ok "guarda el estado de la copia al acabar la etapa ($(basename "$(dirname "$d")")/$(basename "$d"))"
done
# H10: --despachador directo, la etapa la toma lib/despachador.py desde su tarjeta (como en producción con «directo»),
# en un kanban desechable; con el kanban de verdad de Hermes si está
PYK=""; command -v hermes >/dev/null 2>&1 && PYK=${HERMES_PY_KANBAN:-$(head -1 "$(command -v hermes)" | sed -n 's/^#! *//p' | awk '{print $1}')}
if [ -n "$PYK" ] && "$PYK" -c 'import hermes_cli.kanban_db' 2>/dev/null; then
  RD="$T/rd.jsonl"
  HERMES_PY_KANBAN="$PYK" bash "$M" material-montana11 HEAD tareas 1 --ejecutor claude --despachador directo --salida "$T/sd" \
    --resultados "$RD" > /dev/null 2>"$T/errd" || bad "--despachador directo sale con error: $(tail -3 "$T/errd")"
  L=$(tail -1 "$RD" 2>/dev/null)
  jq -e '.despachador == "directo" and .resultado == "failed" and (.motivo | test("V-16")) and (.ejecuciones | length) == 2
    and .tarjeta.status == "blocked" and .tarjeta.bloqueo.kind == "capability" and (.tarjeta.bloqueo.reason | test("V-16"))' <<< "$L" >/dev/null 2>&1 &&
    ok "--despachador directo: la etapa sale de su tarjeta (misma medida que a mano) y la tarjeta queda bloqueada con su motivo" ||
    bad "--despachador directo: $L"
  [ -s "$T/sd/rep-1/tarjeta.json" ] && ok "--despachador directo: guarda la tarjeta" || bad "sin tarjeta.json"
  [ -z "$(ls -A "$HERMES_SDD_HOME" 2>/dev/null)" ] && ok "--despachador directo: nada en el HERMES_SDD_HOME de verdad" ||
    bad "--despachador directo escribió en el HERMES_SDD_HOME real: $(ls -R "$HERMES_SDD_HOME" | head)"
  hermes kanban boards list 2>/dev/null | grep -q 'copia-1' && bad "--despachador directo: creó su tablero en el kanban de verdad" ||
    ok "--despachador directo: su tablero no está en el kanban de verdad"
else
  echo "SKIP --despachador directo: sin hermes o sin su Python ($PYK)"
fi
bash "$M" material-montana11 HEAD tareas 1 --despachador llm --salida "$T/x" --resultados "$T/x.jsonl" > /dev/null 2>&1 &&
  bad "acepta --despachador llm" || ok "--despachador llm: rechazado (las puertas irían a la instalación de verdad)"
bash "$M" material-montana11 HEAD tareas,implementar 1 --salida "$T/x" --resultados "$T/x.jsonl" > /dev/null 2>&1 && bad "acepta implementar sin FASE en una cadena" || ok "cadena con implementar sin FASE: rechazada"

bash "$M" material-montana11 HEAD tareas 0 --salida "$T/x" --resultados "$T/x.jsonl" > /dev/null 2>&1 && bad "acepta k=0" || ok "rechaza k=0"
bash "$M" material-montana99 HEAD tareas 1 --salida "$T/x" --resultados "$T/x.jsonl" > /dev/null 2>&1 && bad "acepta un proyecto que no existe" || ok "rechaza un proyecto que no existe"
bash "$M" material-montana11 no-es-un-commit tareas 1 --salida "$T/x" --resultados "$T/x.jsonl" > /dev/null 2>&1 && bad "acepta un commit que no existe" || ok "rechaza un commit que no existe"
bash "$M" material-montana11 HEAD implementar 1 --salida "$T/x" --resultados "$T/x.jsonl" > /dev/null 2>&1 && bad "acepta implementar sin FASE" || ok "implementar sin FASE (implementar-N): rechazado"
[ ! -s "$T/x.jsonl" ] && ok "los rechazos no escriben resultados" || bad "un rechazo escribió en resultados"
[ "$(cd "$B" && find . -type f -newer "$M" | wc -l)" = "$ANTES" ] && ok "el banco no se toca" || bad "algo escribió en el banco"
[ -z "$(git -C "$ROOT" worktree list | sed 1d)" ] && ok "no deja worktrees en el repo del arnés" || bad "worktrees: $(git -C "$ROOT" worktree list)"
exit $fail
