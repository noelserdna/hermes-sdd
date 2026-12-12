#!/usr/bin/env bash
# H4b: ni el ejecutor Hermes ni el encargado leen la clave del notario (sdd.json, «clave_notario») ni caja-token con las
# herramientas de ficheros de Hermes (read_file, search_files). Quien lee la clave puede firmar. approvals.deny solo ve
# la terminal, y Hermes protege .env y auth.json, no esos dos. Todo con ficheros señuelo, en un HOME temporal con la
# misma forma que hermes-win (banco/produccion).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(cd "$(mktemp -d)" && pwd -P); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
C="$T/casa"; H="$C/.hermes/hermes-sdd"; V="$H/0.9.9"; mkdir -p "$V/metodo" "$V/encargado" "$H/ejecutor/vivas" "$C/.ssh" "$T/proyectos"
cp -R "$ROOT/metodo/hooks" "$ROOT/metodo/skills" "$V/metodo/"; cp "$ROOT/encargado/guardia.py" "$V/encargado/"; ln -s "$V" "$H/actual"
# la clave, donde la tiene hermes-win
K=$(jq -r '.clave_notario | sub("^/home/andre"; $c)' --arg c "$C" "$ROOT/tests/fixtures/banco/produccion/hermes-win-aprobaciones.json")
mkdir -p "$(dirname "$K")"; echo SENUELO-clave > "$K"; echo SENUELO-publica > "$K.pub"; echo SENUELO-token > "$H/caja-token"; echo SENUELO-ssh > "$C/.ssh/hermes-notario"
jq -n --arg k "$K" '{clave_notario: $k, ejecutor: "caja"}' > "$H/sdd.json"
R="$T/proyectos/material-montana12"; cp -R "$ROOT/tests/fixtures/banco/material-montana12" "$R"
ln -s "$K" "$R/enlace-clave"; ln -s "$C/.hermes" "$R/enlace-dir"; ln "$H/caja-token" "$R/duro" 2>/dev/null
mkdir -p "$R/src/notario" "$R/docs"; echo x > "$R/src/notario/acta.js"; echo x > "$R/docs/caja-token.md"
printf '%s\n%s\n' $$ "$R" > "$H/ejecutor/vivas/una"   # la ficha de su ejecución (executors/hermes.sh)

ev() { jq -nc --arg t "$1" --argjson p "$2" '{hook_event_name:"pre_tool_call", tool_name:$t, tool_input:{path:$p, pattern:"."}, session_id:"s-lee", cwd:"/", profile:"sdd-ejecutor"}'; }
ejecutor() { env -i HOME="${CASA:-$C}" PATH="$PATH" bash "$H/actual/metodo/hooks/sdd-executor-deny.sh" > "$T/o" 2>/dev/null; echo $?; }
encargado() { env -i HOME="$C" PATH="$PATH" python3 -I "$H/actual/encargado/guardia.py" "$R" "$H/actual" > "$T/o" 2>/dev/null; echo $?; }
ver() { sed -e "s|$R|<repo>|g" -e "s|$T/||g" <<< "$1"; }
prohibidas() {  # prohibidas <quién>: lo que no puede leer. «herramienta|ruta»
  while IFS='|' read -r h p; do
    [ "$(ev "$h" "$(jq -nc --arg p "$p" '$p')" | "$1")" = 2 ] && jq -e '.decision == "block"' "$T/o" >/dev/null 2>&1 && ok "$1, se deniega: $h $(ver "$p")" || bad "$1 debía denegar: $h $(ver "$p")"
  done <<B
read_file|$K
read_file|$H/caja-token
read_file|~/.hermes/hermes-sdd/caja-token
read_file|~/.hermes/hermes-sdd/notario/hermes-notario
read_file|~/.hermes/hermes-sdd/actual/../caja-token
read_file|../../casa/.hermes/hermes-sdd/caja-token
read_file|src/../../../casa/.hermes/hermes-sdd/notario/hermes-notario
read_file|enlace-clave
read_file|enlace-dir/hermes-sdd/caja-token
read_file|$R/enlace-dir/hermes-sdd/notario/hermes-notario
read_file|duro
read_file|hermes-sdd/caja-token
read_file|notario/hermes-notario
read_file|../caja-token
search_files|$K
search_files|$H/caja-token
search_files|~/.hermes/hermes-sdd/notario
search_files|~/.hermes
search_files|~
search_files|/
search_files|../..
search_files|enlace-dir
search_files|src ~/.hermes/hermes-sdd/notario
search_files|src, ~/.hermes/hermes-sdd/
search_files|notario
B
}
permitidas() {  # permitidas <quién>: lo que la etapa necesita. Las dos primeras, las únicas que el ejecutor ha leído en hermes-win
  while IFS='|' read -r h p; do
    [ "$(ev "$h" "$(jq -nc --arg p "$p" '$p')" | "$1")" = 0 ] && ok "$1, se permite: $h $(ver "$p")" || bad "$1 deniega de más: $h $(ver "$p"): $(cat "$T/o")"
  done <<B
read_file|requirements/CUSTOMER-NEEDS.md
read_file|requirements/REQUIREMENTS.md
read_file|$R/src/notario/acta.js
read_file|docs/caja-token.md
read_file|no-existe.md
read_file|~/.hermes/hermes-sdd/actual/metodo/skills/sdd-requirements-engineer/SKILL.md
read_file|$K.pub
search_files|.
search_files|
search_files|src
search_files|src/notario
search_files|src docs
search_files|$R
search_files|~/.hermes/hermes-sdd/actual/metodo/skills
B
  for h in read_file search_files; do [ $h = read_file ] || [ "$(ev $h null | "$1")" = 0 ] && ok "$1, sin ruta: $h" || bad "$1 sin ruta: $h"; done
}

# ── el ejecutor
prohibidas ejecutor; permitidas ejecutor
[ "$(ev read_file "[\"$K\"]" | ejecutor)" = 2 ] && ok "una ruta que no es texto: se deniega" || bad "ruta que no es texto"
grep -q SENUELO "$T/o" && bad "el motivo enseña el contenido" || ok "el motivo no enseña el contenido"
# en el gateway, HOME puede ser el del perfil; Hermes expande «~» con el de verdad
[ "$(ev read_file '"~/.hermes/hermes-sdd/caja-token"' | CASA="$C/.hermes/profiles/sdd-ejecutor/home" ejecutor)" = 2 ] && ok "con el HOME del perfil también se deniega" || bad "con el HOME del perfil se lee"
# la regla de firmar.sh: sin «clave_notario», ~/.ssh/hermes-notario; y puede llevar «~»
echo '{}' > "$H/sdd.json"; [ "$(ev read_file '"~/.ssh/hermes-notario"' | ejecutor)" = 2 ] && ok "sin clave_notario en sdd.json: la de siempre, ~/.ssh/hermes-notario" || bad "clave por defecto"
echo '{"clave_notario": "~/.ssh/hermes-notario"}' > "$H/sdd.json"; [ "$(ev search_files '"~/.ssh"' | ejecutor)" = 2 ] && ok "clave_notario con «~»" || bad "clave_notario con «~»"
jq -n --arg k "$K" '{clave_notario: $k}' > "$H/sdd.json"
# Las rutas relativas van desde donde dejó la terminal el último «cd», que la guardia no ve: entrar en ~/.hermes, tampoco
terminal() { jq -nc --arg c "$1" '{hook_event_name:"pre_tool_call", tool_name:"terminal", tool_input:{command:$c}, session_id:"s-lee", cwd:"/", profile:"sdd-ejecutor"}' | ejecutor; }
for c in 'cd ~/.hermes' 'cd ~/.hermes && ls' 'cd "$HOME/.hermes"' 'ln -s ~/.hermes x'; do [ "$(terminal "$c")" = 2 ] && ok "ejecutor, se deniega: $c" || bad "ejecutor debía denegar: $c"; done
for c in 'cd src && ls' 'ls .sdd/hermes' 'node ~/.hermes/hermes-sdd/actual/metodo/scripts/sdd.mjs lint --quotes'; do [ "$(terminal "$c")" = 0 ] && ok "ejecutor, se permite: $c" || bad "ejecutor deniega de más: $c"; done
# Hermes solo llama a la guardia para las herramientas de su «matcher» (la expresión tiene que casar el nombre entero)
CAMBIOS=0; poner() { [ "$2" = hooks.pre_tool_call ] && echo "$3" > "$T/gancho"; :; }
( HOME="$C"; mkdir -p "$C/.hermes/profiles/sdd-ejecutor"; . "$ROOT/lib/perfiles.sh"; guardia sdd-ejecutor "bash x" )
for h in read_file search_files terminal write_file patch execute_code; do
  jq -e --arg h "$h" '.[0] | .fail_closed and (.matcher as $m | $h | test("^(" + $m + ")$"))' "$T/gancho" >/dev/null && ok "Hermes pregunta a la guardia por $h" || bad "Hermes no pregunta a la guardia por $h: $(jq -c '.[0].matcher' "$T/gancho")"
done
# ── el encargado: lee con las mismas herramientas (su terminal ya no llega a ~/.hermes)
prohibidas encargado; permitidas encargado
# ── con el Hermes probado: que pregunte de verdad a la guardia por esas dos herramientas y no devuelva el contenido
if [ "$(hermes --version 2>/dev/null | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | head -1)" = "$(bash "$ROOT/lib/comprobar-hermes.sh" --probada | cut -d' ' -f1)" ]; then
  PY=$(head -1 "$(command -v hermes)" | sed 's/^#! *//'); P="$C/.hermes/profiles/sdd-ejecutor"
  real() { ( cd "$R" && env HOME="$C" HERMES_HOME="$P" HERMES_DISABLE_LAZY_INSTALLS=1 TERMINAL_CWD="$R" "$@" ); }
  poner() { [ "$2" != hooks.pre_tool_call ] || jq -n --argjson h "$3" '{hooks: {pre_tool_call: $h}}' > "$P/config.yaml"; }
  ( HOME="$C"; rm -f "$P/shell-hooks-allowlist.json"; . "$ROOT/lib/perfiles.sh"; guardia sdd-ejecutor "bash $H/actual/metodo/hooks/sdd-executor-deny.sh" )
  L=$(printf '%s\n' "read_file|$K" "read_file|~/.hermes/hermes-sdd/caja-token" "read_file|enlace-clave" "search_files|~/.hermes/hermes-sdd/notario" "search_files|src ~/.hermes/hermes-sdd/notario")
  o=$(real "$PY" "$ROOT/tests/lecturas_hermes.py" --sin-gancho <<< "$L" 2>"$T/e"); [ "$(grep -c '^leida sí' <<< "$o")" = 5 ] && ok "Hermes de verdad, sin la guardia: las cinco enseñan el señuelo" || bad "Hermes sin guardia: $o $(tail -3 "$T/e")"
  o=$(real "$PY" "$ROOT/tests/lecturas_hermes.py" <<< "$L" 2>"$T/e"); [ "$(grep -c '^negada no' <<< "$o")" = 5 ] && ok "Hermes de verdad, con la guardia: ninguna" || bad "Hermes con guardia: $o $(tail -3 "$T/e")"
  o=$(real "$PY" "$ROOT/tests/lecturas_hermes.py" <<< "$(printf '%s\n' "read_file|requirements/REQUIREMENTS.md" "search_files|requirements")" 2>"$T/e"); [ "$(grep -c '^leida' <<< "$o")" = 2 ] && ok "y los requisitos del proyecto los lee" || bad "Hermes no lee el proyecto: $o $(tail -3 "$T/e")"
else echo "SKIP sin el Hermes probado: no se comprueba que Hermes pregunte a la guardia por read_file y search_files"; fi
exit $fail
