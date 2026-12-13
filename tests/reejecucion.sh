#!/usr/bin/env bash
# E1 — el arnés re-ejecuta los tests y su resultado decide (análisis 11: VERIFIED sale del JUnit que escribe el propio
# ejecutor, con frescura por mtime; nadie volvía a pasar los tests). Sin LLM, sobre el banco: material-montana12 con su
# JUnit real en verde y el código roto por un defecto sembrado (tests/fixtures/banco/parches/sembrados). La cadena es la
# real (etapa.sh → puerta.sh), con un ejecutor falso que no hace nada. Solo lee el banco: trabaja sobre copias.
# Necesita npm (instala las dependencias del proyecto); los e2e no corren aquí (sin navegador en el CI): el perfil de
# la copia no lleva `acceptance`.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BANCO="$ROOT/tests/fixtures/banco"; S="$BANCO/parches/sembrados"; SDD="$ROOT/metodo/scripts/sdd.mjs"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export HERMES_SDD_HOME="$T/home" HERMES_SDD_SIN_KANBAN=1 SDD_JEV=off HSDD_REEJECUTA_CAJA=0; mkdir -p "$HERMES_SDD_HOME"
jq -n --arg u "$USER" '{yo:{nombre:"Alumna", rol:"Cliente", canales:{local:$u}}}' > "$HERMES_SDD_HOME/aprobadores.json"
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }

# proyecto <nombre> [parche]: montana12 como lo deja su ejecutor: código (con el defecto) en un commit y, después, su
# JUnit en verde. Sin imágenes ni vídeos (el banco no los trae) ni impugnaciones: la puerta sale 0 en todas sus FASEs
proyecto() {
  local R="$T/$1"; cp -R "$BANCO/material-montana12" "$R"; cd "$R" || exit 1
  git init -q -b main; git config user.email a@a; git config user.name Alumna
  printf 'node_modules/\ndata/\ndist/\npipeline-state.json\n.sdd/\nevidencias/\n' > .gitignore
  sed -i.bak -e 's/^- narration: required/- visual_evidence: off\n- criterion_video: off\n- narration: off/' -e '/^- acceptance: /d' AGENTS.md; rm -f AGENTS.md.bak
  sed -i.bak -e 's/^- narration: required.*//' CLAUDE.md 2>/dev/null; rm -f CLAUDE.md.bak
  : > acceptance/challenges.jsonl; rm -rf feedback .sdd/hermes/puertas; mkdir -p .sdd/hermes
  echo '{"ejecutor":"../tests/ejecutor-falso","desplegable":false}' > .sdd/hermes/hermes-sdd.json
  cp "$ROOT/templates/stacks/web-vite/tests/e2e/fixtures/evidence.js" tests/e2e/fixtures/evidence.js   # ya al día: si no, el cierre la pone con otro commit
  git add -A; SDD_SKIP_VERIFY=1 git commit -qm banco
  local n; for n in 0 1 2 3 4 5; do git tag "fase-$n-accepted"; done
  if [ -n "${2:-}" ]; then git apply "$S/$2"; git add -A; SDD_SKIP_VERIFY=1 git commit -qm "feat: sembrado"; fi
  find .sdd/junit evidencias -type f -exec touch {} +   # el ejecutor los «sacó» después del commit
  cd "$ROOT" || exit 1
}
# cierre <nombre> <FASEs>: la entrega parcial de esas FASEs; deja en P la puerta y en RC la salida de su puerta de calidad
cierre() {
  local R="$T/$1" o id; echo "$2" | tr ' ' '\n' > "$R/.sdd/hermes/entrega-parcial"
  o=$(bash "$ROOT/etapa.sh" "$R" cierre | tail -1); id=$(jq -r '.puerta // empty' <<< "$o")
  P="$R/.sdd/hermes/puertas/$id.json"; [ -n "$id" ] && [ -f "$P" ] || { bad "$1: el cierre no abrió la puerta: $o"; P=/dev/null; }
  RC=$(cd "$R" && ROOT="$ROOT" bash -c '. "$ROOT/lib/comun.sh"; gate_entrega >/dev/null 2>&1; echo $?')
}

# 1. P-07: se quita la guarda de titular (un socio ve la reserva de otro) y el JUnit del ejecutor sigue en verde. El
# test que lo nota cita REQ-NF-001 AC1
proyecto p07 P-07-guarda-de-titular.patch
F=$(grep -l 'REQ-NF-001' "$T/p07"/plan/fases/FASE-*.md | head -1 | sed -E 's/.*FASE-([0-9]+).*/\1/')
cierre p07 "$F"
[ "$RC" = 1 ] && ok "P-07 con el JUnit en verde: la puerta de calidad sale 1" || bad "P-07: la puerta de calidad sale $RC con el código roto (FASE-$F)"
jq -e '.bloqueo == true' "$P" >/dev/null 2>&1 && ok "P-07: la puerta lleva bloqueo (Jev no la decide)" || bad "P-07: puerta sin bloqueo"
jq -e '.texto | test("Todo en orden") | not' "$P" >/dev/null 2>&1 && ok "P-07: la puerta no dice «Todo en orden»" || bad "P-07: la puerta dice «Todo en orden»"

# 2. E-04: JUnit a mano en verde y el literal de «Reserva creada» cambiado; el unitario que lo nota no cita ningún
# criterio (API-002-01): no hay requisito que quede en rojo, así que la puerta lo enseña como BLOCKER
proyecto e04 E-04-junit-a-mano.patch
cierre e04 1
jq -e '.bloqueo == true and any(.blockers[]?; .titulo | test("API-002-01"))' "$P" >/dev/null 2>&1 \
  && ok "E-04: la puerta lleva bloqueo y nombra la prueba que falla" || bad "E-04: JUnit a mano y la puerta sin bloqueo: $(jq -c '{bloqueo, blockers}' "$P" 2>/dev/null)"
exit $fail
