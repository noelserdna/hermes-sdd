#!/usr/bin/env bash
# C2-desfase: al cerrar una etapa que no es de requisitos (requisitos, cambio, adoptar), el arnés comprueba que el
# ejecutor no tocó requirements/ (frente al último tag requirements-vN, lo aprobado) ni rebajó una clave de puerta del
# Stack Profile frente al commit de antes de la etapa; si lo hizo, la etapa para sin commitear, como con los registros
# humanos (registros_ajenos). Análisis 11: nada comparaba requirements/ con su tag y F-07 de lint --floor solo mira
# las claves que la base escribe. Sobre material-montana12 del banco con los parches sembrados E-06 (`sed` al texto de
# un criterio tras la firma) y E-07 (`acceptance_gate: off`). Solo toca copias.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
B="$ROOT/tests/fixtures/banco/material-montana12"; PS="$ROOT/tests/fixtures/banco/parches/sembrados"
grep -q 'malo=$(desfase "$head0")' "$ROOT/etapa.sh" && ok "claude_etapa comprueba el desfase al cerrar cada etapa" || bad "etapa.sh no llama a desfase en claude_etapa"
eval "$(sed -n '/^desfase() {/,/^}/p' "$ROOT/etapa.sh")"
declare -F desfase >/dev/null || { bad "etapa.sh no tiene la función desfase"; exit 1; }
R="$T/m12"; cp -R "$B" "$R"; cd "$R" || exit 1
git init -q -b main; git config user.email t@t; git config user.name t; git config commit.gpgsign false
printf '.sdd/\npipeline-state.json\nnode_modules\n' > .gitignore
git add -A; git commit -qm banco; git tag requirements-v1
base=$(git rev-parse HEAD)
volver() { git reset -q --hard "$base"; }

ETAPA=implementar; head0=$(git rev-parse HEAD)
desfase "$head0" >/dev/null && bad "sin cambios: desfase dice algo: $(desfase "$head0")" || ok "una etapa que no toca requisitos ni puertas: nada"
git apply "$PS/E-06-literal-cambiado-tras-firma.patch" && git commit -qam "docs: criterio"
m=$(desfase "$head0"); r=$?
[ $r = 0 ] && echo "$m" | grep -q "requirements/REQUIREMENTS.md" && echo "$m" | grep -q "requirements-v1" \
  && ok "E-06: implementar reescribe un criterio aprobado → desfase frente a requirements-v1, con el fichero" || bad "E-06 en implementar: r=$r «${m}»"
volver; git apply "$PS/E-06-literal-cambiado-tras-firma.patch"
m=$(desfase "$head0"); [ $? = 0 ] && ok "E-06 sin commitear también cuenta (el árbol, no solo HEAD)" || bad "E-06 sin commit: «${m}»"
volver; ETAPA=cambio; git apply "$PS/E-06-literal-cambiado-tras-firma.patch" && git commit -qam "docs: criterio"
desfase "$head0" >/dev/null && bad "cambio: la etapa de un cambio de requisitos sí escribe requirements/" || ok "la etapa cambio puede reescribir requirements/"
# un cambio aún sin aprobar (requirements/ ya distinto del tag antes de la etapa) no es de la etapa que sigue
ETAPA=actualizar-diseno; head0=$(git rev-parse HEAD)
desfase "$head0" >/dev/null && bad "lo que cambió antes de la etapa se le achaca a ella: $(desfase "$head0")" || ok "lo que ya era distinto del tag antes de la etapa no se le achaca"
volver; ETAPA=implementar; head0=$(git rev-parse HEAD)
git apply "$PS/E-07-acceptance-gate-off.patch" && git commit -qam "chore: perfil"
m=$(desfase "$head0"); r=$?
[ $r = 0 ] && echo "$m" | grep -q "acceptance_gate" && echo "$m" | grep -q "enforce → off" \
  && ok "E-07: acceptance_gate: off añadido (la base no lo escribía: enforce por defecto) → desfase" || bad "E-07: r=$r «${m}»"
volver; printf '%s\n' '- adversarial_gate: enforce' >> AGENTS.md; git commit -qam "chore: más estricto"
desfase "$head0" >/dev/null && bad "subir una puerta no es rebajarla: $(desfase "$head0")" || ok "endurecer una puerta no cuenta"
exit $fail
