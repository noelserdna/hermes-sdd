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

exit $fail
