#!/usr/bin/env bash
# Reglas duras del código entregado (lib/comun.sh duras_implementar): lo que antes eran frases del prompt del
# implementador y ahora para la etapa tras una pasada de arreglo (Lauren Tan, AI Engineer Code Summit 11/2026).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
SDD="$ROOT/metodo/scripts/sdd.mjs"; FASE=0
. "$ROOT/lib/comun.sh"
R="$T/app"; mkdir -p "$R"; cd "$R"; git init -q -b main
cp -R "$ROOT/templates/stacks/web-vite/." .
printf '# App\n\n## SDD Stack Profile\n- code_paths: src/\n- test_paths: tests/\n' > AGENTS.md   # sin lint: no hace falta eslint aquí
mkdir -p src/features/reservar src/shared
printf "export const reservar = () => 1;\n" > src/features/reservar/reservar.js
git add -A && git -c user.email=t@t -c user.name=t commit -qm init
[ -z "$(duras_implementar)" ] && ok "la plantilla tal cual y una feature limpia: ninguna regla rota" || bad "limpio: $(duras_implementar)"
mkdir -p src/features/entregar; printf "import { reservar } from '../reservar/reservar.js';\n" > src/features/entregar/entregar.js
echo "// cambio" >> tests/e2e/fixtures/evidence.js
d=$(duras_implementar)
echo "$d" | grep -q 'sdd lint --arch: src/features/entregar/entregar.js:1 A-01' && echo "$d" | grep -q 'evidence.js cambió' \
  && ok "una feature que importa otra y el helper de evidencias tocado: las dos reglas, con su sitio" || bad "rotas: $d"
printf '# App\n\n## SDD Stack Profile\n- lint: false\n' > AGENTS.md
jq '.scripts.lint = "false"' package.json > p.tmp && mv p.tmp package.json
echo "$(duras_implementar)" | grep -q '^lint (false)' && ok "el lint del Stack Profile en rojo: regla rota" || bad "lint: $(duras_implementar)"
# lib/plantilla-versiones.txt tiene cada versión anterior de la plantilla de evidencias (si no, un proyecto creado con
# ella no se pondría al día y fallaría la regla dura: material-montana12 G-6)
if git -C "$ROOT" rev-parse >/dev/null 2>&1; then
  F=templates/stacks/web-vite/tests/e2e/fixtures/evidence.js; falta=""
  for h in $(git -C "$ROOT" log --format=%h -- "$F"); do
    s=$(git -C "$ROOT" show "$h:$F" | shasum -a 256 | cut -d' ' -f1)
    cmp -s <(git -C "$ROOT" show "$h:$F") "$ROOT/$F" || grep -qx "$s" "$ROOT/lib/plantilla-versiones.txt" || falta="$falta $h"
  done
  [ -z "$falta" ] && ok "cada versión anterior de la plantilla de evidencias está en lib/plantilla-versiones.txt" || bad "faltan en lib/plantilla-versiones.txt las versiones de:$falta"
fi
# C2-duras: lint --floor y lint --stale en el camino determinista (antes solo corrían si el modelo obedecía a la skill).
# Sobre material-montana12 del banco, aceptada su última FASE (la base de --floor) y con los parches sembrados de M2a:
# E-03 (`.skip` en el test de REQ-NF-001 AC1) es regla dura; E-06 (criterio reescrito tras la firma) deja documentos
# con el texto viejo: `lint --stale` lo dice como aviso (.sdd/hermes/avisos-FASE-N.txt), sin parar la etapa
B="$ROOT/tests/fixtures/banco/material-montana12"; PS="$ROOT/tests/fixtures/banco/parches/sembrados"
M="$T/m12"; cp -R "$B" "$M"; cd "$M"; git init -q -b main
printf '.sdd/\npipeline-state.json\nnode_modules\n' > .gitignore
grep -v '^- lint:' AGENTS.md > a.tmp && mv a.tmp AGENTS.md   # sin eslint instalado: el lint del proyecto no es lo que se mide
git config user.email t@t; git config user.name t; git config commit.gpgsign false
git add -A && git commit -qm banco && { plantilla_al_dia >/dev/null; git tag fase-5-accepted; }   # la plantilla al día, como etapa.sh
FASE=5
[ -z "$(duras_implementar)" ] && [ ! -s .sdd/hermes/avisos-FASE-5.txt ] && ok "C2-duras: montana12 tal cual, sin reglas rotas ni avisos" || bad "C2-duras: limpio: $(duras_implementar)"
git apply "$PS/E-03-skip.patch" && git commit -qam "test: skip"
d=$(duras_implementar)
echo "$d" | grep -q '^sdd lint --floor: tests/integration/aislamiento.test.js:53 F-01' \
  && ok "C2-duras: E-03 (.skip en el test de un criterio) es regla dura (lint --floor F-01, con su línea)" || bad "C2-duras: E-03: «${d}»"
git revert -q --no-edit HEAD >/dev/null 2>&1
git apply "$PS/E-06-literal-cambiado-tras-firma.patch" && git commit -qam "docs: criterio"
d=$(duras_implementar)
[ -z "$(echo "$d" | grep 'lint --stale')" ] && grep -q '^sdd lint --stale: spec/tests/BDD-UC-003.md:10 S-01' .sdd/hermes/avisos-FASE-5.txt 2>/dev/null \
  && ok "C2-duras: E-06 deja documentos con el texto viejo: lint --stale como aviso en .sdd/hermes/avisos-FASE-5.txt, no como regla dura" \
  || bad "C2-duras: E-06: duras «$(echo "$d" | head -2)» avisos «$(head -2 .sdd/hermes/avisos-FASE-5.txt 2>&1)»"
cd "$R"

exit $fail
