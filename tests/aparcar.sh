#!/usr/bin/env bash
# Etapas aparcadas (EJ-1): la hora de despertar que etapa.sh da a la estación (until), el repo ocupado («busy») que
# espera su turno con un tope de vueltas, y quien mira tarjetas aparcadas (el vigía, los tramos que se relanzan y
# «reintentar»). Con material-montana12 del banco y un kanban falso; el real, en tests/simulador.sh (aparcada).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap '{ kill "${OTRA:-}"; } 2>/dev/null; rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
export HERMES_SDD_HOME="$T/h" HERMES_SDD_SIN_WIKI=1 SDD_JEV=off; mkdir -p "$HERMES_SDD_HOME" "$T/bin"
R="$T/material-montana12"; cp -R "$ROOT/tests/fixtures/banco/material-montana12" "$R"; cd "$R"
git init -q -b main; git config user.email t@t; git config user.name t; git config commit.gpgsign false
printf '.sdd/\npipeline-state.json\nnode_modules\nevidencias/\n' > .gitignore
jq '.ejecutor = "../tests/ejecutor-falso" | .ejecutores = {} | .canales = []' .sdd/hermes/hermes-sdd.json > "$T/c" && mv "$T/c" .sdd/hermes/hermes-sdd.json
git add -A; git commit -qm banco
echo '[]' > "$T/cartas.json"
cat > "$T/bin/hermes" <<H
#!/usr/bin/env bash
case "\$*" in
  "kanban boards list --json") echo '[{"slug":"material-montana12"}]' ;;
  *" list --json") cat "$T/cartas.json" ;;
  *" list --assignee sdd-estacion --json") jq '[.[] | select(.assignee == "sdd-estacion")]' "$T/cartas.json" ;;   # como Hermes 1.0
  *" create "*) echo "\$*" >> "$T/creadas"; echo '{"id":"t_nueva"}' ;;
  *" archive "*) echo "\$5" >> "$T/archivadas" ;;
esac
exit 0
H
chmod +x "$T/bin/hermes"; export PATH="$T/bin:$PATH"
etapa() { bash "$ROOT/etapa.sh" "$R" "$@" 2>/dev/null | tail -1; }

# 1. repo ocupado: se aparca con hora, se cuenta, y tras N vueltas se bloquea; al conseguir el repo la cuenta se olvida
L="$R/.sdd/hermes/lock"; sleep 300 & OTRA=$!
ocupa() { mkdir -p "$L"; echo "$OTRA" > "$L/pid"; echo etapa > "$L/quien"; echo implementar-1 > "$L/run"; }
ocupa; antes=$(date +%s); o=$(etapa ux)
jq -e --argjson a "$antes" '.outcome == "scheduled" and ((.until | fromdate) - $a | . >= 600 and . <= 630) and (.reason | test("ejecución viva.*SCHEDULED_UNTIL="))' <<< "$o" >/dev/null 2>&1 \
  && ok "repo ocupado: se aparca y vuelve a los 10 min, con el motivo" || bad "ocupado: $o"
jq -e '.resultado == "busy"' <<< "$(tail -1 .sdd/hermes/etapas.jsonl)" >/dev/null && ok "en etapas.jsonl sigue constando como «busy» (no cuenta como reejecución)" || bad "registro: $(tail -1 .sdd/hermes/etapas.jsonl | jq -c .resultado)"
export HERMES_SDD_BUSY_VUELTAS=3
o2=$(etapa ux); o3=$(etapa ux); o4=$(etapa ux)
[ "$(printf '%s\n' "$o2" "$o3" "$o4" | jq -r .outcome | tr '\n' ' ')" = "scheduled scheduled busy " ] && jq -e '.reason | test("3 veces")' <<< "$o4" >/dev/null \
  && ok "a la cuarta con tope de 3 vueltas se bloquea y dice cuántas esperó" || bad "vueltas: $o2 $o3 $o4"
o=$(etapa ux); [ "$(jq -r .outcome <<< "$o")" = scheduled ] && ok "tras bloquearse, un reintento empieza la cuenta de nuevo" || bad "cuenta agotada para siempre: $o"
etapa ux >/dev/null; rm -rf "$L"; o=$(etapa ux); ocupa; a=$(etapa ux); b=$(etapa ux)
[ "$(jq -r .outcome <<< "$o")" != scheduled ] && [ "$(printf '%s\n' "$a" "$b" | jq -r .outcome | tr '\n' ' ')" = "scheduled scheduled " ] \
  && ok "en cuanto la etapa consigue el repo, la cuenta vuelve a cero" || bad "la cuenta no se olvida: $(jq -r .outcome <<< "$o") $a $b"
o=$(HERMES_SDD_SIN_KANBAN=1 etapa ux); [ "$(jq -r .outcome <<< "$o")" = busy ] && ok "sin kanban no hay tarjeta que aparcar: «busy», como antes" || bad "sin kanban: $o"
rm -rf "$L"; { kill "$OTRA"; wait "$OTRA"; } 2>/dev/null

# 2. la estación lo pasa tal cual
F=$(grep '^ *| `scheduled`' "$ROOT/profiles/sdd-estacion/SOUL.md")
echo "$F" | grep -q '`reason` = el campo `reason`' && echo "$F" | grep -q '`until` = el campo `until`' && ok "el SOUL manda pasar reason y until del JSON, sin reescribirlos" || bad "SOUL: $F"

# 3. el vigía mira la hora de la tarjeta, no la de la cuota
python3 - "$ROOT/plugin/hermes-sdd/hsdd_proyectos.py" "$R" > "$T/v" 2>&1 <<'PY'
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("hsdd_proyectos", sys.argv[1]); P = importlib.util.module_from_spec(spec); spec.loader.exec_module(P)
a = time.time()
t = lambda i, u: {"id": i, "title": i, "status": "scheduled", "assignee": "sdd-estacion", "scheduled_until": u}
print("\n".join(P.vigia(sys.argv[2], "material-montana12", [t("t_espera", int(a) + 500), t("t_pasada", int(a) - 900), t("t_reciente", int(a) - 60)], a)))
PY
grep "^APARCADA" "$T/v" | grep -q t_espera && bad "vigía: da por atascada una que aún espera su hora: $(grep t_espera "$T/v")" || ok "vigía: una aparcada que aún espera su hora no es un atasco"
grep "^APARCADA" "$T/v" | grep -q t_pasada && ! grep -q t_reciente "$T/v" && ok "vigía: la que pasó su hora hace más de 5 min sí" || bad "vigía: $(cat "$T/v")"

# 4. relanzar una FASE o reintentar una etapa cuenta con las aparcadas: si no, despertarían después y se harían dos veces
c() { jq -nc --arg i "$1" --arg s "$2" --arg e "$3" --arg r "$R" '{id:$i, title:$i, status:$s, assignee:"sdd-estacion", created_at:1, body:("Ejecuta: bash /x/etapa.sh " + $r + " " + $e)}'; }
{ c t_impl scheduled "implementar 1"; c t_acep todo "aceptar 1"; c t_otra scheduled "implementar 2"; } | jq -s . > "$T/cartas.json"
: > "$T/archivadas"; bash "$ROOT/lanzar.sh" rehacer "$R" 1 >/dev/null 2>&1
[ "$(sort "$T/archivadas" | tr '\n' ' ')" = "t_acep t_impl " ] && ok "relanzar la FASE archiva también su tarjeta aparcada (y solo la suya)" || bad "archivadas: $(tr '\n' ' ' < "$T/archivadas")"
: > "$T/creadas"; o=$(bash "$ROOT/lanzar.sh" reintentar "$R" implementar 2 2>&1)
[ ! -s "$T/creadas" ] && echo "$o" | grep -q "no se duplica" && ok "reintentar no duplica una etapa aparcada que va a volver" || bad "reintentar: $o $(cat "$T/creadas")"
exit $fail
