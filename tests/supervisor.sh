#!/usr/bin/env bash
# El supervisor del ejecutor (executors/claude.sh) con un Claude falso: resultado, cuota, error, candado y huérfanos.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'pkill -f "$T" 2>/dev/null; rm -rf "$T"' EXIT
export TMPDIR="$T/"; export CLAUDE_BIN="$ROOT/evals/fake-claude.sh"; export HERMES_SDD_HOME="$T/home"
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
modo() { echo "$1" > "$T/fake-claude-mode"; }
R="$T/repo"; mkdir -p "$R"; git -C "$R" init -q
sup() { bash "$ROOT/executors/claude.sh" "$R" prueba "haz algo" | tail -1; }

modo ok; o=$(sup); [ "$(echo "$o" | jq -r .outcome)" = done ] && [ "$(echo "$o" | jq -r .session_id)" = s-1 ] && ok "done con session_id y coste" || bad "ok: $o"
ls "$R/.sdd/hermes/runs/"*-prueba.json >/dev/null 2>&1 && ok "guarda el run en su propio fichero" || bad "sin fichero de run"
ls "$R/.sdd/hermes/runs/"*-prueba.err >/dev/null 2>&1 && bad "deja un .err vacío" || ok "sin nada en stderr no deja un .err vacío (el taller acumuló 37)"
modo cuota; o=$(sup); [ "$(echo "$o" | jq -r .outcome)" = scheduled ] && [ "$(echo "$o" | jq -r .reset_at)" = 1791800000 ] && ok "cuota → scheduled con reset_at" || bad "cuota: $o"
jq -e '.until == "2026-10-12T10:13:20Z" and (.reason | endswith(" SCHEDULED_UNTIL=2026-10-12T10:13:20Z"))' <<< "$o" >/dev/null && ok "cuota → until ISO8601 con zona y el marcador SCHEDULED_UNTIL= en el reason" || bad "cuota sin until: $o"
[ "$(jq -r .reset_at "$HERMES_SDD_HOME/cuota.json" 2>/dev/null)" = 1791800000 ] && ok "anota la cuota para que esperen todos los proyectos" || bad "sin cuota.json"
modo error; o=$(sup); [ "$(echo "$o" | jq -r .outcome)" = failed ] && ok "error → failed" || bad "error: $o"
modo sinjson; o=$(sup); [ "$(echo "$o" | jq -r .outcome)" = failed ] && echo "$o" | grep -q "no auth" && ok "sin JSON → failed con el motivo" || bad "sinjson: $o"
grep -qs "no auth" "$R"/.sdd/hermes/runs/*-prueba.err && ok "con algo en stderr, el .err se queda" || bad "se borró un .err con contenido"
[ ! -d "$R/.sdd/hermes/lock" ] && ok "libera el candado al terminar" || bad "candado sin liberar"

# Candado: con una ejecución viva, la segunda sale "busy"
modo lento; bash "$ROOT/executors/claude.sh" "$R" larga "x" >/dev/null & S1=$!
sleep 2; o=$(sup); [ "$(echo "$o" | jq -r .outcome)" = busy ] && ok "segunda ejecución → busy" || bad "busy: $o"
# Matar el supervisor: el Claude de su grupo no debe quedar huérfano
kill -TERM $S1; sleep 2
pgrep -f "fake-claude.sh" >/dev/null && bad "quedó un Claude huérfano" || ok "al matar el supervisor muere su Claude"
[ ! -d "$R/.sdd/hermes/lock" ] && ok "candado liberado tras matar" || bad "candado tras kill"
# Candado huérfano (pid muerto) no bloquea
mkdir -p "$R/.sdd/hermes/lock"; echo 999999 > "$R/.sdd/hermes/lock/pid"
modo ok; o=$(sup); [ "$(echo "$o" | jq -r .outcome)" = done ] && ok "ignora un candado huérfano" || bad "huérfano: $o"
# H4c: Claude Code fuera de la caja no lee los secretos del arnés (ni .env ni auth.json) con sus herramientas: lo que se le
# pasa de verdad en --settings. Las rutas absolutas van con «//»
cat > "$T/ajustes.sh" <<'F'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do [ "$1" != --settings ] || printf '%s' "$2" > "$(dirname "$0")/ajustes.json"; shift; done
echo '{"result":"ok","session_id":"s-1","is_error":false}'
F
chmod +x "$T/ajustes.sh"
K=$(jq -r '.clave_notario | sub("^/home/andre"; $c)' --arg c "$T/casa" "$ROOT/tests/fixtures/banco/produccion/hermes-win-aprobaciones.json")
mkdir -p "$(dirname "$K")" "$T/otro"; echo SENUELO > "$T/otro/clave"; ln -s "$T/otro/clave" "$K"; echo SENUELO > "$T/home/caja-token"; jq -n --arg k "$K" '{clave_notario:$k}' > "$T/home/sdd.json"
CLAUDE_BIN="$T/ajustes.sh" sup >/dev/null
niega() { jq -e --arg r "Read($1)" '.permissions.deny | index($r)' "$T/ajustes.json" >/dev/null && ok "Claude no lee ${1#"/$T"}" || bad "Claude puede leer $1: $(jq -c .permissions "$T/ajustes.json")"; }
niega "/$K"; niega "/$(cd "$T/otro" && pwd -P)/clave"; niega "/$T/home/caja-token"; niega '~/.hermes/.env'; niega '~/.hermes/auth.json'
jq -e '.permissions.deny | (index("Edit(~/.hermes/**)") != null) and (map(select(startswith("Read(") and (test("metodo|\\*\\*\\)$")))) == [])' "$T/ajustes.json" >/dev/null && ok "sigue sin escribir en ~/.hermes, y el método sí lo lee" || bad "permisos: $(jq -c .permissions "$T/ajustes.json")"
echo '{}' > "$T/home/sdd.json"; CLAUDE_BIN="$T/ajustes.sh" sup >/dev/null; niega "/$HOME/.ssh/hermes-notario"
exit $fail
