#!/usr/bin/env bash
# Encargado, fase 1 (lee y conversa): su guardia (encargado/guardia.py) solo deja leer y escribir en su wiki.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
R="$T/proyecto"; mkdir -p "$R/wiki" "$R/src"
mkdir -p "$T/arnes/0.9.9/plugin/hermes-sdd" "$T/arnes/0.9.9/metodo/scripts"; ln -s "$T/arnes/0.9.9" "$T/arnes/actual"
A="$T/arnes/actual"; G="$ROOT/encargado/guardia.py"

t() { printf '%s' "$2" | python3 -I "$G" "$R" "$A" >/dev/null 2>&1; rc=$?
      [ "$rc" = "$1" ] && ok "$3" || bad "$3 (salió $rc, esperaba $1)"; }
c() { jq -nc --arg c "$1" '{tool_name:"terminal",tool_input:{command:$c}}'; }
w() { jq -nc --arg t "$1" --arg p "$2" '{tool_name:$t,tool_input:{path:$p,content:"x"}}'; }

# lee
t 0 "$(c 'git log --oneline -5')" "permite: git log"
t 0 "$(c 'cat requirements/REQUIREMENTS.md | grep REQ-F | head')" "permite: cat | grep | head"
t 0 "$(c "python3 $A/plugin/hermes-sdd/hsdd_proyectos.py estado $R --json")" "permite: hsdd_proyectos.py estado del arnés"
# lo que necesita la skill supervisar-proyecto, solo lectura
t 0 "$(c "python3 $A/plugin/hermes-sdd/hsdd_proyectos.py puerta $R g17950990087d78")" "permite: el detalle de una puerta de su proyecto"
t 0 "$(c "python3 $A/plugin/hermes-sdd/hsdd_transcripcion.py proyecto $R")" "permite: el resumen de las transcripciones"
t 0 "$(c "python3 $A/plugin/hermes-sdd/hsdd_wiki.py ver $R REQ-F-001")" "permite: consultar la wiki del proyecto"
t 2 "$(c "python3 $A/plugin/hermes-sdd/hsdd_wiki.py construir $R")" "deniega: regenerar la wiki (eso lo hace el arnés)"
t 0 "$(c "node $A/metodo/scripts/sdd.mjs accept challenge list --open --fase 0 --json")" "permite: listar impugnaciones"
t 2 "$(c "node $A/metodo/scripts/sdd.mjs accept challenge resolve CH-001")" "deniega: resolver una impugnación (escribe)"
t 2 "$(c "node $A/metodo/scripts/sdd.mjs accept challenge add --req REQ-F-001")" "deniega: añadir una impugnación (escribe)"
t 0 "$(c "node $A/metodo/scripts/sdd.mjs gate --fase 1 --md")" "permite: sdd gate"
t 0 "$(c 'git tag -l')" "permite: git tag -l"
t 0 "$(c 'ls 2>/dev/null; git status 2>&1 | head')" "permite: 2>/dev/null y 2>&1"
# escribe en su wiki (un repositorio git propio)
t 0 "$(w write_file wiki/concepts/x.md)" "permite: write_file en wiki/"
t 0 "$(c 'git -C wiki add -A && git -C wiki commit -m "x"')" "permite: commit en el wiki"
t 0 "$(c 'cd wiki && git commit -am x')" "permite: cd wiki && git commit"
# H4c: pero no con un git que ejecute lo que se le diga: alias, programas en la configuración o en el entorno, ganchos…
while IFS= read -r x; do t 2 "$(c "$x")" "deniega: $x"; done <<'B'
git -C wiki -c alias.x='!orden' x
cd wiki && git -c alias.x='!orden' x
git -C wiki -c core.pager='orden' -p log
git -C wiki --paginate log
git -C wiki -c core.sshCommand='orden' fetch
git -C wiki -c core.fsmonitor='orden' status
git -C wiki -c core.hooksPath=ganchos commit -m x
git -C wiki -c diff.external='orden' diff
git -C wiki -c filter.f.clean='orden' add -A
git -C wiki -c include.path=../wiki/conf status
git -C wiki --config-env=alias.x=A x
git -C wiki --exec-path=wiki/bin log
git --git-dir=wiki/otro -C wiki log
git -C wiki config alias.x '!orden'
git -C wiki config core.hooksPath ganchos
git -C wiki config --add core.pager orden
git -C wiki config --edit
git -C wiki config -f conf user.name x
git -C wiki config set alias.x '!orden'
git -C wiki fetch --upload-pack='orden' .
git -C wiki ls-remote --upload-pack='orden' .
git -C wiki clone 'ext::orden' x
git -C wiki init --template=plantilla
git -C wiki rebase -x 'orden' HEAD~1
git -C wiki bisect run orden
git -C wiki submodule foreach 'orden'
git -C wiki filter-branch --tree-filter 'orden'
git -C wiki difftool -x 'orden'
git -C wiki grep -O'orden' x
git -C wiki grep --open-files='orden' x
git grep -nO'orden' x
git -C wiki log --output=../src/app.js
git diff --output=src/app.js
git -C wiki tag fase-9-accepted
GIT_EXTERNAL_DIFF='orden' git -C wiki diff
GIT_PAGER='orden' git -C wiki -p log
GIT_SSH_COMMAND='orden' git log
GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0='!orden' git -C wiki x
HOME=wiki/casa git -C wiki commit -m x
HOME=wiki/casa; git -C wiki commit -m x
B
while IFS= read -r x; do t 0 "$(c "$x")" "permite: $x"; done <<'B'
git -C wiki status --short && git -C wiki diff --stat
git -C wiki --no-pager log --oneline -5
git -C wiki -c user.name=Encargado -c user.email=e@x commit -q -m "wiki: alias.x y core.pager"
git -C wiki config user.name Encargado
git -C wiki config --get user.email
git -C wiki init -q -b main
git -C wiki mv a.md b.md && git -C wiki rm -q c.md
git -C wiki restore a.md
git -C wiki remote -v
cd wiki && git add -A && git commit -qm x && git log -1 --format='%h %s'
git --no-pager log -3 --format='%h %ad %s' --date=format:'%d %H:%M' -- tests/e2e
git tag
P=src; ls $P
LC_ALL=C git log -1
B
# nada más
t 2 "$(w write_file src/app.js)" "deniega: write_file en el código"
t 2 "$(w patch wiki/.git/config)" "deniega: patch en wiki/.git"
t 2 "$(w write_file wiki/../requirements/REQUIREMENTS.md)" "deniega: salir del wiki con ../"
t 2 "$(c 'git commit -am x')" "deniega: commit en el proyecto (cambiaría el HEAD de las puertas)"
t 2 "$(c 'cd .. && git -C wiki commit -m x')" "deniega: wiki relativo tras salir del proyecto"
t 2 "$(c 'git tag fase-9-accepted')" "deniega: crear un tag"
t 2 "$(c 'git -C wiki push')" "deniega: push del wiki"
t 2 "$(c 'echo x > src/a.js')" "deniega: redirección a un fichero"
t 2 "$(c 'cat $(echo x)')" "deniega: sustitución de órdenes"
t 2 "$(c 'rm -rf src')" "deniega: rm"
t 2 "$(c "node $A/metodo/scripts/sdd.mjs accept record demo")" "deniega: accept record"
t 2 "$(c "node $A/metodo/scripts/sdd.mjs accept --report x.md")" "deniega: accept --report"
t 2 "$(c 'cat ~/.hermes/.env')" "deniega: leer ~/.hermes"
t 2 "$(c 'cat .sdd/hermes/decisiones/g1.json')" "deniega: decisiones"
t 2 "$(c "bash $A/lanzar.sh rehacer $R 1")" "deniega: lanzar.sh (fase 1: no actúa)"
t 2 "$(c 'python3 -c "print(1)"')" "deniega: python suelto"
t 2 "$(c "python3 $A/plugin/hermes-sdd/hsdd_nucleo.py")" "deniega: otro script del arnés"
t 2 "$(c 'sed -i s/a/b/ x')" "deniega: sed -i"
t 2 "$(c 'find . -delete')" "deniega: find -delete"
# H8-lectura: órdenes de la lista de lectura que ejecutan otro programa o escriben un fichero con sus opciones
while IFS= read -r x; do t 2 "$(c "$x")" "deniega: $x"; done <<'B'
rg --pre ./orden x
rg --pre=./orden x src
sort --compress-program=orden a
sort --compress orden a
sort -o src/app.js a
sort -ro src/app.js a
sort --output=src/app.js a
sort --out src/app.js a
sed -n 'w src/app.js' a
sed -n '1,5w src/app.js' a
sed -n 's/a/b/w src/app.js' a
sed -n '1e orden' a
sed -n 's/a/orden/e' a
sed -n -e p -e 'W src/app.js' a
sed -n --expression='w src/app.js' a
sed -n -f guion.sed a
find . -fprintf src/x '%p'
find . -fprint0 src/x
find . -okdir orden {} ;
tree -o src/app.js
uniq a src/app.js
B
while IFS= read -r x; do t 0 "$(c "$x")" "permite: $x"; done <<'B'
rg --pre-glob '*.md' -n REQ-F wiki
rg -n 'w x' src
sort -rn -k2 a | uniq -c
sort -t: -k1,1 a
uniq -c a
sed -n '1,20p' a
sed -n '/^## /,/^## /p' a
sed -n 's/a/b/p' a
sed -n 's|w|e|gp;/x/{p;q}' a
sed -n -e 1p -e '$p' a
find . -name '*.md' -print
find wiki -type f -newer a
tree -L 2 wiki
B
t 2 '{"tool_name":"execute_code","tool_input":{}}' "deniega: execute_code"
t 2 'no es json' "deniega: evento ilegible (fail-closed)"
# preparación (lanzar.sh preparar): además escribe la entrada y puede lanzar su proyecto, y nada más
t 2 "$(w write_file intent/INT-001/intake.md)" "antes de preparar: deniega intent/"
t 2 "$(c "bash $A/encargado.sh lanzar $R")" "sin preparación: deniega lanzar"
mkdir -p "$R/.sdd/hermes"; touch "$R/.sdd/hermes/preparando"
t 0 "$(w write_file intent/INT-001/intake.md)" "en preparación: permite intent/"
t 0 "$(w write_file requirements/REQUIREMENTS.md)" "en preparación: permite requirements/"
t 2 "$(w write_file src/app.js)" "en preparación: sigue denegando el código"
t 0 "$(c "bash $A/encargado.sh lanzar $R")" "en preparación: permite lanzar su proyecto"
t 2 "$(c "bash $A/encargado.sh lanzar /otro/repo")" "deniega lanzar otro proyecto"
t 2 "$(c "bash $A/encargado.sh borrar $R")" "deniega otras órdenes de encargado.sh"
t 2 "$(c "bash $A/lanzar.sh iniciar $R")" "deniega lanzar.sh directamente"
# fase 3: acciones de supervisión por encargado.sh, y relanzar con aprobación de la persona
t 0 "$(c "bash $A/encargado.sh reintentar $R t_ab12cd")" "permite: reintentar una tarjeta"
t 0 "$(c "bash $A/encargado.sh limpiar $R")" "permite: limpiar"
t 0 "$(c "bash $A/encargado.sh apartar $R --seco")" "permite: apartar en seco"
t 2 "$(c "bash $A/encargado.sh reintentar $R 'x; rm -rf /'")" "deniega: reintentar con algo que no es una tarjeta"
t 2 "$(c "bash $A/encargado.sh limpiar /otro/repo")" "deniega: acciones sobre otro proyecto"
o=$(c "bash $A/encargado.sh relanzar $R 2" | python3 -I "$G" "$R" "$A"); rc=$?
[ $rc = 0 ] && echo "$o" | jq -e '.action == "approve" and (.message | test("FASE-2"))' >/dev/null \
  && ok "relanzar: pide la aprobación de la persona (approve)" || bad "relanzar: $rc $o"
o=$(c "bash $A/encargado.sh relanzar $R 2 --seco" | python3 -I "$G" "$R" "$A"); [ -z "$o" ] && ok "relanzar en seco: sin aprobación (no hace nada)" || bad "seco: $o"
t 0 "$(c "python3 $A/plugin/hermes-sdd/hsdd_revision.py revisar $R plan")" "permite: la revisión mecánica"
t 2 "$(c "python3 $A/plugin/hermes-sdd/hsdd_revision.py revisar $R plan --ia")" "deniega: la revisión con IA (cuesta; la pide la puerta)"
t 0 "$(c "bash $A/encargado.sh leccion $R plan 'Una regla general' g0123456789ab")" "permite: proponer una lección (la confirma una persona)"

# ── crear: pone al día el perfil (lo repite cada instalar.sh). Con un Hermes falso con memoria (tests/hermes-falso.py)
mkdir -p "$T/bin" "$T/h/.hermes" "$T/f" "$T/tienda"; cp "$ROOT/tests/hermes-falso.py" "$T/bin/hermes"; cp "$ROOT/tests/fixtures/banco/produccion/hermes-win-perfiles.json" "$T/f/perfiles.json"; chmod +x "$T/bin/hermes"
echo "OPENROUTER_API_KEY=sk-prueba" > "$T/h/.hermes/.env"
echo '{"global": {"model": {"default": "anthropic/claude-haiku", "provider": "openrouter"}}, "perfiles": {}}' > "$T/f/conf.json"
echo '{"boards": [], "tareas": {}}' > "$T/f/kanban.json"; : > "$T/f/log"
git -C "$T/tienda" init -q -b main; git -C "$T/tienda" -c user.name=t -c user.email=t@t commit -q --allow-empty -m inicio
crear() { env FALSO="$T/f" PATH="$T/bin:$PATH" HOME="$T/h" HERMES_SDD_HOME="$T/h/.hermes/hermes-sdd" HERMES_SDD_SIN_TEMA=1 \
  GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t bash "$ROOT/encargado.sh" crear "$T/tienda" 2>&1; }
pj() { jq -c ".perfiles[\"sdd-p-tienda\"]$1" "$T/f/conf.json"; }
mkdir -p "$T/h/.hermes/hermes-sdd"; PP="$T/h/.hermes/profiles/sdd-p-tienda"
o=$(crear); rc=$?
[ $rc = 0 ] && [ "$(pj .curator.enabled)" = false ] && [ "$(pj .terminal.cwd)" = "\"$T/tienda\"" ] && [ -s "$PP/SOUL.md" ] \
  && ok "crear: perfil, SOUL y ajustes" || bad "crear: $rc $o"
# SE-1: el perfil del encargado tampoco lleva los plugins que Hermes mete en todos, ni al crearlo ni tras un update
enc_blindado() { [ "$(pj '.plugins.enabled | sort')" = '["google","hermes-sdd-encargado","qqbot","weixin"]' ] && [ "$(pj .security.allow_lazy_installs)" = false ] && pj .agent.disabled_toolsets | grep -q '"mobile_device"'; }
enc_blindado && ok "el encargado nace blindado: sin plugins de más ni instalaciones por su cuenta" || bad "encargado sin blindar: $(pj .plugins) $(pj .security) $(pj .agent)"
jq '.perfiles["sdd-p-tienda"].plugins = {enabled: ["google", "hermes-mobile-app-connector", "qqbot", "weixin"], disabled: []}' "$T/f/conf.json" > "$T/c" && mv "$T/c" "$T/f/conf.json"
crear >/dev/null; enc_blindado && ok "con los plugins de un «hermes update»: crear otra vez lo vuelve a blindar" || bad "encargado tras un update: $(pj .plugins)"
# PL-11: el índice de skills del prompt corta cada descripción a skills.index_desc_limit (60 si no se pone): de
# supervisar-proyecto se perdía para qué sirve. Con 300 caben enteras todas las del encargado
L=$(pj .skills.index_desc_limit); case "$L" in ''|null) L=60 ;; esac
D=$(sed -nE 's/^description: *"?(.*[^"])"?$/\1/p' "$ROOT"/encargado/skills/*/SKILL.md | awk '{print length($0)}' | sort -rn | head -1)
[ "${D:-0}" -gt 60 ] && [ "$L" -ge "$D" ] && [ "$L" -le 1024 ] && ok "las descripciones de sus skills caben en el índice ($D de $L caracteres)" || bad "el índice de skills corta a $L y la descripción más larga tiene ${D:-?}"
# H8-bienvenida: en su primer mensaje, Hermes 1.0.2 le pide presentarse, mencionar /help y OFRECER construir un perfil
# de la persona (agent/onboarding.py, profile_build_directive; lo aplica el gateway al primer contacto de un perfil sin
# sesiones). Parecía la bienvenida de Hermes, no su carta (prueba de /encargado, 12-dic). Lo apaga onboarding.profile_build
[ "$(pj .onboarding.profile_build)" = '"off"' ] && ok "el encargado no ofrece construir un perfil de la persona (onboarding.profile_build off)" || bad "onboarding.profile_build: $(pj .onboarding)"
# SE-9: repetirlo sin cambios no escribe nada (cada «config set» hace que Hermes reescanee el perfil, y la segunda
# escritura del .env o del SOUL, también)
touch -t 202001010101 "$PP/SOUL.md" "$PP/.env" "$PP/shell-hooks-allowlist.json"
: > "$T/f/log"; o=$(crear); n=$(grep -c "config set" "$T/f/log")
[ "$n" = 0 ] && ok "crear otra vez: ningún ajuste igual se reescribe" || bad "crear otra vez: $n «config set» sin que cambie nada"
v=$(find "$PP" -maxdepth 1 -type f -newermt 2021-01-01 | xargs -n1 basename 2>/dev/null | sort | tr '\n' ' ')
[ -z "$v" ] && ok "crear otra vez: ni el SOUL ni el .env ni la lista de hooks se reescriben" || bad "crear otra vez: reescribe $v"
jq '.perfiles["sdd-p-tienda"].curator.enabled = true' "$T/f/conf.json" > "$T/c" && mv "$T/c" "$T/f/conf.json"
: > "$T/f/log"; crear >/dev/null
[ "$(grep "config set" "$T/f/log")" = "-p sdd-p-tienda config set curator.enabled false" ] && ok "un ajuste cambiado a mano: se corrige solo ese" \
  || bad "un ajuste cambiado: $(grep "config set" "$T/f/log" | head -3)"
# CA-5: Hermes carga los plugins de cada perfil desde la carpeta de ESE perfil. La foto del proyecto la ponía el plugin
# hermes-sdd, que solo está en el perfil por defecto: en las sesiones de sdd-p-X no aparecía nunca
FP="$PP/plugins/hermes-sdd-encargado"
[ -f "$FP/plugin.yaml" ] && [ -f "$FP/__init__.py" ] && pj .plugins.enabled | grep -q '"hermes-sdd-encargado"' \
  && ok "el perfil del encargado lleva su plugin (la foto del proyecto), activado" || bad "sin plugin en el perfil: $(ls "$PP/plugins" 2>&1) $(pj .plugins)"
if [ "$(hermes --version 2>/dev/null | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | head -1)" = "$(bash "$ROOT/lib/comprobar-hermes.sh" --probada | cut -d' ' -f1)" ]; then
  real() { env HOME="$T/casa" HERMES_HOME="$T/casa/.hermes" HERMES_SDD_HOME="$T/casa/.hermes/hermes-sdd" HERMES_DISABLE_LAZY_INSTALLS=1 HERMES_SDD_SIN_TEMA=1 "$@"; }
  mkdir -p "$T/casa/.hermes/hermes-sdd" "$T/casa/.hermes/plugins"; PY=$(head -1 "$(command -v hermes)" | sed 's/^#! *//')
  cp -R "$ROOT/plugin/hermes-sdd" "$T/casa/.hermes/plugins/"; real hermes plugins enable hermes-sdd < /dev/null >/dev/null 2>&1
  o=$(real bash "$ROOT/encargado.sh" crear "$T/tienda" 2>&1 < /dev/null) || bad "crear con Hermes de verdad: $o"
  seccion() { real env HERMES_HOME="$1" "$PY" "$ROOT/tests/encargado_foto.py" 2>/dev/null; }
  o=$(seccion "$T/casa/.hermes/profiles/sdd-p-tienda")
  grep -qx "hermes-sdd.encargado" <<< "$o" && grep -q "Tu proyecto: tienda" <<< "$o" && ok "Hermes de verdad: la foto del proyecto entra en el prompt de una sesión de sdd-p-tienda" || bad "Hermes de verdad, sin foto en sdd-p-tienda: «${o}»"
  o=$(real hermes -p sdd-p-tienda config get plugins.enabled --json 2>/dev/null | tail -1); r=$(real bash "$ROOT/encargado.sh" crear "$T/tienda" 2>&1 < /dev/null)
  [ "$(real hermes -p sdd-p-tienda config get plugins.enabled --json 2>/dev/null | tail -1)" = "$o" ] && ! grep -q "plugin.*desactivado" <<< "$r" && ok "y crear otra vez no lo quita" || bad "crear otra vez toca sus plugins: $r"
else echo "SKIP sin el Hermes probado: la foto del encargado no se comprueba con el PluginManager de verdad"; fi
n=$(grep -lE '^(poner|fichero)\(\)' "$ROOT"/instalar.sh "$ROOT"/encargado.sh "$ROOT"/lib/*.sh | sed "s|$ROOT/||" | tr '\n' ' ')
[ "$n" = "lib/comun.sh " ] && ok "poner y fichero, una sola vez (lib/comun.sh)" || bad "poner/fichero definidos en: $n"
exit $fail
