#!/usr/bin/env bash
# Impugnaciones de la ronda adversarial que cierran de verdad (C2, análisis 11 §2), sobre una copia de
# material-montana12 del banco (datos reales; solo la copia se toca).
#  1. C2-stale: una impugnación cuyo código o captura citados cambiaron no se cierra sola («stale»): queda pendiente de
#     re-verificar y sigue contando para la puerta hasta que un verificador la resuelve con evidencia nueva o una
#     persona la descarta. En montana12, 9 de 12 se cerraron así sin que nadie comprobara nada; CH-012 (la copia
#     datos.json.bak que nunca se depura) era un defecto confirmado y no lo arregló nadie.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SDD="$ROOT/metodo/scripts/sdd.mjs"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
B="$ROOT/tests/fixtures/banco/material-montana12"
R="$T/material-montana12"; cp -R "$B" "$R"; cd "$R" || exit 1
git init -q -b main; git config user.email t@t; git config user.name t; git config commit.gpgsign false
printf '.sdd/\npipeline-state.json\nnode_modules\n' > .gitignore
git add -A; git commit -qm banco
lista() { node "$SDD" accept challenge list --json 2>/dev/null; }

# 1. C2-stale
L=$(lista)
[ "$(jq -r '[.challenges[] | select(.state == "stale")] | length' <<< "$L")" = 0 ] \
  && ok "ninguna impugnación de montana12 queda «stale» (cerrada sin comprobar)" \
  || bad "siguen stale: $(jq -c '[.challenges[] | select(.state == "stale") | .id]' <<< "$L")"
jq -e '.challenges[] | select(.id == "CH-012") | .state == "open" and (.recheck | test("depurar"))' <<< "$L" >/dev/null \
  && ok "CH-012 (copia .bak sin depurar) sigue abierta, pendiente de re-verificar y con el motivo" \
  || bad "CH-012: $(jq -c '.challenges[] | select(.id == "CH-012") | {state, recheck, stale_reason}' <<< "$L")"
[ "$(jq -r '.open' <<< "$L")" = 9 ] && [ "$(jq -r '.dismissed' <<< "$L")" = 3 ] \
  && ok "9 abiertas (pendientes de re-verificar) y 3 descartadas por persona" || bad "recuento: $(jq -c '{open, stale, resolved, dismissed}' <<< "$L")"
[ "$(jq -r '.must_open | sort | join(",")' <<< "$L")" = "REQ-F-002,REQ-F-003,REQ-F-004,REQ-F-005,REQ-F-008" ] \
  && ok "los Must con una impugnación pendiente cuentan como impugnados" || bad "must_open: $(jq -c .must_open <<< "$L")"
G=$(node "$SDD" gate --json 2>/dev/null)
[ "$(jq -r '.must_challenged' <<< "$G")" = 5 ] && jq -e '[.open_challenges[] | tostring] | any(test("CH-012"))' <<< "$G" >/dev/null \
  && ok "la puerta (sdd gate) las cuenta: 5 Must impugnados y CH-012 en la lista" || bad "gate: $(jq -c '{must_challenged, open_challenges}' <<< "$G")"
node "$SDD" accept challenge list >"$T/txt" 2>&1
grep -q "CH-012  recheck" "$T/txt" && grep -q "pendiente de re-verificar" "$T/txt" \
  && ok "la lista en texto la enseña como «recheck» con su motivo" || bad "texto: $(grep CH-012 "$T/txt" | cut -c1-160)"
# solo la cierra un verificador con evidencia nueva (resolve) o una persona (descarte)
node "$SDD" accept challenge resolve --challenge CH-012 --reason "tests/integration/depurar.test.js comprueba que la copia se depura" \
  --evidence tests/integration/depurar.test.js:1 --verifier verificador-FASE-5 >"$T/res" 2>&1
jq -e '.challenges[] | select(.id == "CH-012") | .state == "resolved"' <<< "$(lista)" >/dev/null \
  && ok "un verificador la resuelve citando la evidencia que cambió" || bad "resolve CH-012: $(head -c 300 "$T/res")"
node "$SDD" accept record challenge-dismissal --challenge CH-009 --reason "se ve en el panel" --by Ana --role Cliente >/dev/null 2>&1
jq -e '.challenges[] | select(.id == "CH-009") | .state == "dismissed"' <<< "$(lista)" >/dev/null \
  && ok "una persona la descarta" || bad "descarte CH-009: $(jq -c '.challenges[] | select(.id == "CH-009") | .state' <<< "$(lista)")"
# un requisito retirado (DEPRECATED) no pide aceptación: su impugnación sí queda stale y no cuenta
perl -0pi -e 's/(### REQ-F-002[^\n]*\n)/$1\n**Status**: DEPRECATED\n/' requirements/REQUIREMENTS.md
d=$(node "$SDD" req show REQ-F-002 --json 2>/dev/null | jq -r '.deprecated // empty')
if [ "$d" = true ]; then
  jq -e '.challenges[] | select(.id == "CH-010") | .state == "stale"' <<< "$(lista)" >/dev/null \
    && ok "la de un requisito retirado queda stale y no cuenta" || bad "CH-010 retirado: $(jq -c '.challenges[] | select(.id == "CH-010") | {state, recheck}' <<< "$(lista)")"
else
  echo "SALTA: no sé retirar REQ-F-002 en el texto del banco (req show deprecated=$d)"
fi
git checkout -q -- requirements/REQUIREMENTS.md

exit $fail
