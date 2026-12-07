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

exit $fail
