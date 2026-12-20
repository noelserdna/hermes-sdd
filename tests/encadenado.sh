#!/usr/bin/env bash
# Encadenado idempotente: el notario puede repetir «lanzar.sh siguiente/cambio» tras caerse entre crear las tarjetas y
# apuntarlo en el acta. Con ORIGEN («puerta <id>») la segunda vez no crea tarjetas nuevas ni otro INT.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
R="$T/repo"; mkdir -p "$R/plan/fases" "$R/.sdd/hermes/puertas"; cd "$R"; git init -q -b main
git config user.email t@t; git config user.name t   # lanzar.sh commitea el INT con la identidad del repo (Linux sin global)
g() { git -c user.email=t@t -c user.name=t "$@"; }
touch plan/fases/FASE-0-x.md plan/fases/FASE-1-y.md; echo fina > .sdd/hermes/granularidad-plan
g add -A >/dev/null; g commit -qm init

# kanban falso que recuerda lo creado (título y cuerpo) y lo devuelve en list --json
mkdir -p "$T/bin"; echo '[]' > "$T/tarjetas.json"
cat > "$T/bin/hermes" <<H
#!/usr/bin/env bash
F="$T/tarjetas.json"
case "\$1 \$2" in
  "kanban boards") echo '[{"slug":"repo"}]'; exit 0 ;;
esac
[ "\$1" = kanban ] || exit 1
shift 3   # kanban --board <b>
case "\$1" in
  list)   # como el de Hermes 1.0.2: --assignee filtra; LISTA_FALLA: el kanban no responde («database is locked»)
    echo "\$*" >> "$T/listas"
    [ -n "\${LISTA_FALLA:-}" ] && { echo "database is locked" >&2; exit 1; }
    a=""; while [ \$# -gt 0 ]; do [ "\$1" = --assignee ] && a=\$2; shift; done
    jq --arg a "\$a" '[.[] | select(\$a == "" or .assignee == \$a)]' "\$F" ;;
  create)   # --idempotency-key: con una viva (no archivada) con esa clave, devuelve esa (kanban_db.create_task)
    shift; titulo=\$1; shift; cuerpo=""; clave=""; quien=""
    while [ \$# -gt 0 ]; do case "\$1" in --body) cuerpo=\$2 ;; --idempotency-key) clave=\$2 ;; --assignee) quien=\$2 ;; esac; shift; done
    ya=\$(jq -r --arg c "\$clave" 'if \$c == "" then empty else [.[] | select(.clave == \$c and .status != "archived")] | last | .id // empty end' "\$F")
    if [ -n "\$ya" ]; then echo "{\"id\":\"\$ya\"}"; exit 0; fi
    n=\$(( \$(jq length "\$F") + 1 ))
    jq --arg id "t\$n" --arg t "\$titulo" --arg b "\$cuerpo" --arg c "\$clave" --arg q "\${quien:-sdd-estacion}" '. + [{id:\$id, title:\$t, body:\$b, status:"todo", assignee:\$q, clave:\$c}]' "\$F" > "\$F.t" && mv "\$F.t" "\$F"
    echo "{\"id\":\"t\$n\"}" ;;
  archive) echo "\$2" >> "$T/archivadas" ;;
  *) exit 0 ;;
esac
H
chmod +x "$T/bin/hermes"; export PATH="$T/bin:$PATH"

echo '{"tipo":"plan"}' > .sdd/hermes/puertas/p1.json
ORIGEN="puerta p1" bash "$ROOT/lanzar.sh" siguiente "$R" p1 conforme >/dev/null
n1=$(jq length "$T/tarjetas.json")
ORIGEN="puerta p1" bash "$ROOT/lanzar.sh" siguiente "$R" p1 conforme >/dev/null
n2=$(jq length "$T/tarjetas.json")
[ "$n1" = 2 ] && [ "$n2" = 2 ] && ok "repetir el encadenado de una puerta no duplica sus tarjetas ($n1 → $n2)" || bad "duplicado: $n1 → $n2 $(jq -c '[.[].title]' "$T/tarjetas.json")"
jq -e '.[0].body | split("\n") | .[0] == "Origen: puerta p1 · Implementar FASE-0" and (.[1] | startswith("Ejecuta: bash "))' "$T/tarjetas.json" >/dev/null \
  && ok "la tarjeta lleva su origen antes de la línea Ejecuta" || bad "cuerpo: $(jq -c '.[0].body' "$T/tarjetas.json")"
# otra puerta (otro origen) sí crea su tramo; sin ORIGEN (a mano) también
echo '{"tipo":"plan"}' > .sdd/hermes/puertas/p2.json
ORIGEN="puerta p2" bash "$ROOT/lanzar.sh" siguiente "$R" p2 conforme >/dev/null
[ "$(jq length "$T/tarjetas.json")" = 4 ] && ok "otra puerta crea su propio tramo" || bad "otra puerta: $(jq length "$T/tarjetas.json")"
bash "$ROOT/lanzar.sh" reintentar "$R" requisitos >/dev/null
[ "$(jq length "$T/tarjetas.json")" = 5 ] && ok "sin origen (a mano) se crea siempre" || bad "sin origen: $(jq length "$T/tarjetas.json")"
# una tarjeta archivada con ese origen no cuenta (el tramo se rehízo)
jq 'map(if .id == "t1" or .id == "t2" then .status = "archived" else . end)' "$T/tarjetas.json" > "$T/x" && mv "$T/x" "$T/tarjetas.json"
ORIGEN="puerta p1" bash "$ROOT/lanzar.sh" siguiente "$R" p1 conforme >/dev/null
[ "$(jq length "$T/tarjetas.json")" = 7 ] && ok "si las del origen están archivadas, se crean de nuevo" || bad "archivadas: $(jq length "$T/tarjetas.json")"

# EJ-7: si el kanban no responde a «list» cuando el notario repite el encadenado, la búsqueda por «Origen:» no ve las
# tarjetas de la primera vez y el tramo se duplica (dos agentes, dos costes). Con --idempotency-key, Hermes 1.0 lo evita
# al crear. La búsqueda por «Origen:» se queda un ciclo para las tarjetas creadas sin clave.
echo '{"tipo":"plan"}' > .sdd/hermes/puertas/p3.json
ORIGEN="puerta p3" bash "$ROOT/lanzar.sh" siguiente "$R" p3 conforme >/dev/null
n1=$(jq length "$T/tarjetas.json")
LISTA_FALLA=1 ORIGEN="puerta p3" bash "$ROOT/lanzar.sh" siguiente "$R" p3 conforme >/dev/null 2>&1
n2=$(jq length "$T/tarjetas.json")
[ "$n2" = "$n1" ] && ok "EJ-7: repetir el encadenado con el kanban sin responder a «list» no duplica el tramo ($n1 → $n2)" \
  || bad "EJ-7: con «list» caído se duplica: $n1 → $n2 $(jq -c '[.[-4:][].title]' "$T/tarjetas.json")"
jq -e '[.[] | select(.body | startswith("Origen: puerta p3"))] | all(.clave | startswith("hermes-sdd|repo|puerta p3|"))' "$T/tarjetas.json" >/dev/null \
  && ok "EJ-7: las tarjetas con origen llevan su clave de idempotencia (tablero, origen y título)" || bad "EJ-7 clave: $(jq -c '[.[] | select(.body | startswith("Origen: puerta p3")) | .clave]' "$T/tarjetas.json")"
# las tarjetas viejas, sin clave: las sigue encontrando la búsqueda por «Origen:»
jq 'map(if (.body | startswith("Origen: puerta p3")) then .clave = "" else . end)' "$T/tarjetas.json" > "$T/x" && mv "$T/x" "$T/tarjetas.json"
ORIGEN="puerta p3" bash "$ROOT/lanzar.sh" siguiente "$R" p3 conforme >/dev/null
[ "$(jq length "$T/tarjetas.json")" = "$n1" ] && ok "EJ-7: una tarjeta vieja sin clave la encuentra aún la búsqueda por «Origen:»" || bad "EJ-7 viejas: $(jq length "$T/tarjetas.json")"
# EJ-7: lanzar.sh pide al kanban solo las tarjetas de la estación (list --assignee) en vez de filtrarlas con jq
: > "$T/listas"; bash "$ROOT/lanzar.sh" limpiar "$R" >/dev/null 2>&1; ORIGEN="puerta p3" bash "$ROOT/lanzar.sh" siguiente "$R" p3 conforme >/dev/null
[ -s "$T/listas" ] && ! grep -v -- '--assignee sdd-estacion' "$T/listas" | grep -q . \
  && ok "EJ-7: cada «list» de lanzar.sh va con --assignee sdd-estacion" || bad "EJ-7 list sin --assignee: $(grep -v -- '--assignee sdd-estacion' "$T/listas" | head -3 | tr '\n' '|')"
grep -q 'select(.assignee == "sdd-estacion"' "$ROOT/lanzar.sh" && bad "EJ-7: lanzar.sh aún filtra la estación con jq" || ok "EJ-7: lanzar.sh ya no filtra la estación con jq"

# cambio de requisitos: el mismo origen reutiliza su INT (antes: INT-002, INT-003… y un commit por vez)
ORIGEN="puerta f7" bash "$ROOT/lanzar.sh" cambio "$R" "quiero otra cosa" >/dev/null
ORIGEN="puerta f7" bash "$ROOT/lanzar.sh" cambio "$R" "quiero otra cosa" >/dev/null
[ "$(ls intent | wc -l | tr -d ' ')" = 1 ] && [ "$(git log --oneline | grep -c 'docs(intent)')" = 1 ] && [ "$(cat .sdd/hermes/cambio-actual)" = INT-001 ] \
  && ok "repetir un cambio con el mismo origen no abre otro INT ni otro commit" || bad "cambio: $(ls intent) $(git log --oneline | head -3)"
[ "$(jq '[.[] | select(.title == "Cambio INT-001")] | length' "$T/tarjetas.json")" = 1 ] && ok "ni otra tarjeta de cambio" || bad "tarjeta cambio"
bash "$ROOT/lanzar.sh" cambio "$R" "otra petición distinta" >/dev/null
[ "$(ls intent | wc -l | tr -d ' ')" = 2 ] && ok "un cambio sin origen (/cambio) abre su INT" || bad "cambio sin origen: $(ls intent)"

# el commit del cambio lleva solo su fichero: lo que hubiera en el índice (una etapa, una persona a medias) se queda ahí
echo x > a-medias.txt; git add a-medias.txt
bash "$ROOT/lanzar.sh" cambio "$R" "con algo en el índice" >/dev/null
[ "$(git show --format= --name-only HEAD)" = intent/INT-003.md ] && [ "$(git diff --cached --name-only)" = a-medias.txt ] \
  && ok "el commit del cambio lleva solo su INT y no toca el índice" || bad "commit del cambio: $(git show --format= --name-only HEAD | tr '\n' ' ')"
git reset -q; rm -f a-medias.txt

# material-montana (C8): tras un cambio de requisitos con plan, la ruta ya confirmada no se vuelve a preguntar si la
# recomendada no pide etapas nuevas; si pide una que no tenía, sí. node falso solo para «sdd route --json».
REAL_NODE=$(command -v node)
cat > "$T/bin/node" <<N
#!/usr/bin/env bash
case " \$* " in *" route --json"*) cat "$T/ruta-nueva.json"; exit 0 ;; esac
exec "$REAL_NODE" "\$@"
N
chmod +x "$T/bin/node"
jq -n '{route: {confirmedBy: "Ana", stages: {"plan-architect": {run: true}, "ux-designer": {run: true}, "tech-designer": {run: false}}},
        stages: {"ux-designer": {status: "stale"}}}' > pipeline-state.json
echo '{"stages": {"plan-architect": {"run": true}, "ux-designer": {"run": true}, "tech-designer": {"run": false}}}' > "$T/ruta-nueva.json"
g tag requirements-v1.0 >/dev/null 2>&1; echo '{"tipo":"requisitos"}' > .sdd/hermes/puertas/r1.json
antes=$(jq length "$T/tarjetas.json")
bash "$ROOT/lanzar.sh" siguiente "$R" r1 aprobado >/dev/null 2>&1
nuevas=$(jq -c --argjson a "$antes" '[.[$a:][].title]' "$T/tarjetas.json")
[ "$nuevas" = '["Diseño visual y de uso","Dudas de diseño","Plan","Tareas"]' ] && ok "cambio con la ruta confirmada igual: sigue por sus etapas, sin la puerta «Ruta»" || bad "ruta confirmada: $nuevas"
# otra vuelta (p. ej. una respuesta a las dudas pidió un cambio): la cadena vieja Plan → Tareas en espera se archiva
viejas=$(jq -r --argjson a "$antes" '[.[$a:][] | select(.title == "Plan" or .title == "Tareas") | .id] | join(" ")' "$T/tarjetas.json"); rm -f "$T/archivadas"
bash "$ROOT/lanzar.sh" siguiente "$R" r1 aprobado >/dev/null 2>&1
vivos=$(for i in $viejas; do grep -qx "$i" "$T/archivadas" 2>/dev/null && echo "$i"; done | wc -l | tr -d ' ')
[ "$vivos" = 2 ] && ok "una cadena nueva archiva el Plan → Tareas que esperaba de la anterior" || bad "Plan/Tareas vivos: $vivos"
echo '{"stages": {"plan-architect": {"run": true}, "ux-designer": {"run": true}, "tech-designer": {"run": true}}}' > "$T/ruta-nueva.json"
echo '{"tipo":"requisitos"}' > .sdd/hermes/puertas/r2.json
antes=$(jq length "$T/tarjetas.json")
bash "$ROOT/lanzar.sh" siguiente "$R" r2 aprobado >/dev/null 2>&1
nuevas=$(jq -c --argjson a "$antes" '[.[$a:][].title]' "$T/tarjetas.json")
[ "$nuevas" = '["Ruta"]' ] && ok "si la ruta recomendada pide una etapa nueva, se vuelve a preguntar" || bad "ruta nueva: $nuevas"
rm -f "$T/bin/node" pipeline-state.json

# reintentar --de: la ejecución viva de la tarjeta vieja (etapa.sh con el candado, esperando a la caja) se para antes de
# crear la nueva; si no, la nueva choca con su candado (material-montana2, M5b)
VIVA=$(sleep 60 >/dev/null 2>&1 & echo $!)
mkdir -p "$R/.sdd/hermes/lock"; echo "$VIVA" > "$R/.sdd/hermes/lock/pid"; echo etapa > "$R/.sdd/hermes/lock/quien"
echo seguridad > "$R/.sdd/hermes/lock/run"; date +%s > "$R/.sdd/hermes/lock/desde"
TZ=UTC LC_ALL=C ps -o lstart= -p "$VIVA" | tr -s ' ' | sed 's/^ //; s/ $//' > "$R/.sdd/hermes/lock/arranque"
HERMES_SDD_ESPERA_PARADA=5 bash "$ROOT/lanzar.sh" reintentar "$R" seguridad --de t3 >/dev/null 2>&1
sleep 1; ! kill -0 "$VIVA" 2>/dev/null && ok "reintentar --de para la ejecución viva de esa etapa" || { bad "la ejecución vieja sigue viva"; kill "$VIVA"; }
OTRA=$(sleep 60 >/dev/null 2>&1 & echo $!); echo "$OTRA" > "$R/.sdd/hermes/lock/pid"; echo implementar-2 > "$R/.sdd/hermes/lock/run"
TZ=UTC LC_ALL=C ps -o lstart= -p "$OTRA" | tr -s ' ' | sed 's/^ //; s/ $//' > "$R/.sdd/hermes/lock/arranque"
HERMES_SDD_ESPERA_PARADA=1 bash "$ROOT/lanzar.sh" reintentar "$R" seguridad --de t3 >/dev/null 2>&1
kill -0 "$OTRA" 2>/dev/null && ok "pero no toca la de otra etapa" || bad "paró otra etapa"
kill "$OTRA" 2>/dev/null; rm -rf "$R/.sdd/hermes/lock"

# EJ-7 con el kanban de verdad (Hermes probado, si está): con «list» caído, repetir el encadenado no duplica
REAL=$(PATH=${PATH#"$T/bin:"} command -v hermes || true)
if [ -n "$REAL" ] && [ "$("$REAL" --version 2>/dev/null | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | head -1)" = "$(bash "$ROOT/lib/comprobar-hermes.sh" --probada | cut -d' ' -f1)" ]; then
  mkdir -p "$T/real/bin"; export HERMES_KANBAN_HOME="$T/real/kanban"; "$REAL" kanban init >/dev/null 2>&1
  cat > "$T/real/bin/hermes" <<H
#!/usr/bin/env bash
case " \$* " in *" list "*) [ -n "\${LISTA_FALLA:-}" ] && { echo "database is locked" >&2; exit 1; } ;; esac
exec "$REAL" "\$@"
H
  chmod +x "$T/real/bin/hermes"
  R2="$T/real/proyecto"; mkdir -p "$R2/plan/fases" "$R2/.sdd/hermes/puertas"; touch "$R2/plan/fases/FASE-0-x.md"
  git -C "$R2" init -q -b main; echo '{"tipo":"plan"}' > "$R2/.sdd/hermes/puertas/p1.json"
  "$REAL" kanban boards create proyecto --default-workdir "$R2" >/dev/null 2>&1
  cuenta() { "$REAL" kanban --board proyecto list --json 2>/dev/null | jq length; }
  PATH="$T/real/bin:${PATH#"$T/bin:"}" ORIGEN="puerta p1" bash "$ROOT/lanzar.sh" siguiente "$R2" p1 conforme >/dev/null 2>&1; n1=$(cuenta)
  PATH="$T/real/bin:${PATH#"$T/bin:"}" LISTA_FALLA=1 ORIGEN="puerta p1" bash "$ROOT/lanzar.sh" siguiente "$R2" p1 conforme >/dev/null 2>&1; n2=$(cuenta)
  [ "${n1:-0}" -gt 0 ] && [ "$n2" = "$n1" ] && ok "EJ-7 (Hermes real): con «list» caído, repetir el encadenado no duplica ($n1 → $n2)" || bad "EJ-7 (Hermes real): $n1 → $n2"
  unset HERMES_KANBAN_HOME
else
  echo "SKIP sin el Hermes probado: EJ-7 no se comprueba con el kanban de verdad"
fi

# el número de entrega queda fijado en el acta (al reanudar no se cuenta otra vez)
grep -q 'entrega_n // empty' "$ROOT/firmar.sh" && ok "firmar.sh fija el número de la entrega en el acta" || bad "entrega_n"
exit $fail
