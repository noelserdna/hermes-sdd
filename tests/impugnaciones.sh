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

# 2. C2-descarte: descartar una duda sobre el propio criterio (SPEC-QUESTION) es decidir qué dice el criterio; si su
# texto no se reescribe, el VERIFIED queda con un literal que el software no cumple. En montana12: CH-011 (REQ-NF-001
# AC3 pide «Acceso denegado», la web dice «No tienes permiso para ver esta página»; descartada «se queda como está») y
# CH-001 (REQ-F-001 AC6, 30 minutos frente a «más de 30»). El ledger lo enseña (aviso) hasta que el texto cambia, y el
# notario, al descartar una así en una puerta, abre un cambio de requisitos mínimo con el criterio y lo decidido.
L=$(lista)
[ "$(jq -r '[.challenges[] | select(.req_change_pending) | .id] | join(",")' <<< "$L")" = "CH-001,CH-006,CH-011" ] \
  && ok "CH-001, CH-006 y CH-011: descartadas sin reescribir su criterio → cambio de requisito pendiente" \
  || bad "req_change_pending: $(jq -c '[.challenges[] | select(.state == "dismissed") | {id, category, req_change_pending}]' <<< "$L")"
G=$(node "$SDD" gate --json 2>/dev/null)
jq -e '[.req_changes_pending[]? | "\(.req) AC\(.ac) \(.challenge)"] | index("REQ-NF-001 AC3 CH-011") != null' <<< "$G" >/dev/null \
  && ok "la puerta (sdd gate --json) lista REQ-NF-001 AC3 por CH-011" || bad "gate req_changes_pending: $(jq -c '.req_changes_pending' <<< "$G")"
node "$SDD" gate >"$T/gate.txt" 2>&1
grep -q "REQ-NF-001 AC3" "$T/gate.txt" && grep -q "CH-011" "$T/gate.txt" \
  && ok "sdd gate en texto avisa del criterio por reescribir" || bad "gate texto: $(grep -i "rewrite\|reescrib" "$T/gate.txt" | head -2)"
sed -i.bak '296s/the system answers "Acceso denegado"/the system answers "No tienes permiso para ver esta página"/' requirements/REQUIREMENTS.md; rm -f requirements/REQUIREMENTS.md.bak
jq -e '.challenges[] | select(.id == "CH-011") | .state == "dismissed" and (.req_change_pending | not)' <<< "$(lista)" >/dev/null \
  && ok "reescrito el criterio (MODIFY), CH-011 deja de pedir cambio" || bad "CH-011 tras MODIFY: $(jq -c '.challenges[] | select(.id == "CH-011")' <<< "$(lista)")"
git checkout -q -- requirements/REQUIREMENTS.md

# el notario: «🗑 descarto CH-005 y CH-002» en la puerta de la FASE-1 → los dos descartados; CH-005 (SPEC-QUESTION,
# REQ-F-004 AC3) abre el cambio de requisitos con su criterio; CH-002 (WRONG-CAPTURE) no
export HERMES_SDD_HOME="$T/home"; mkdir -p "$HERMES_SDD_HOME"
ssh-keygen -q -t ed25519 -N "" -C notario-prueba -f "$T/notario"
echo "{\"clave_notario\": \"$T/notario\"}" > "$HERMES_SDD_HOME/sdd.json"
echo '{"andres": {"nombre": "Andrés León", "rol": "Cliente", "canales": {"telegram": "111"}}}' > "$HERMES_SDD_HOME/aprobadores.json"
git add -A; git commit -qm "estado de la sección 1"
mkdir -p .sdd/hermes/puertas .sdd/hermes/decisiones
jq -n --arg s "$(git rev-parse HEAD)" '{tipo:"fase", fase:"1", tablero:"", tarjeta:"", sha:$s, creada:"2000-01-01T00:00:00Z",
  opciones:[{"verbo":"descarto","etiqueta":"🗑","texto":true}]}' > .sdd/hermes/puertas/d1.json
jq -n --arg a "$(date -u +%Y-%m-%dT%H:%M:%SZ)" '{verbo:"descarto", texto:"CH-005 y CH-002: cada aviso se ve en la pantalla donde se produce, que es lo que hace la app",
  actor:{persona:"andres", canal:"telegram", id:"111"}, prueba:{msg:"42"}, at:$a}' > .sdd/hermes/decisiones/d1.json
jq --slurpfile d .sdd/hermes/decisiones/d1.json --arg r "$R" '.repo = $r | .estado = "decidida" | .decision = $d[0]' .sdd/hermes/puertas/d1.json > "$HERMES_SDD_HOME/d1.json"
mkdir -p "$HERMES_SDD_HOME/puertas"; mv "$HERMES_SDD_HOME/d1.json" "$HERMES_SDD_HOME/puertas/d1.json"
out=$(bash "$ROOT/firmar.sh" "$R" d1 2>&1); rc=$?
L=$(lista); PC=.sdd/hermes/cambio-por-respuestas-d1.txt
[ $rc -eq 0 ] && [ "$(jq -r '[.challenges[] | select(.id == "CH-005" or .id == "CH-002") | .state] | join(",")' <<< "$L")" = "dismissed,dismissed" ] \
  && ok "el notario descarta CH-005 y CH-002" || bad "descarto: rc=$rc $(printf '%s' "$out" | tail -3)"
grep -q "REQ-F-004 AC3" "$PC" 2>/dev/null && grep -q "CH-005" "$PC" && ! grep -q "CH-002" "$PC" \
  && ok "descartar CH-005 (duda sobre el criterio) abre un cambio de requisitos mínimo con REQ-F-004 AC3; CH-002 no" \
  || bad "cambio por el descarte: $(cat "$PC" 2>&1 | head -5)"

exit $fail
