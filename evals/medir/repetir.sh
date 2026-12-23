#!/usr/bin/env bash
# REPETIR UNA ETAPA (M3b): k ejecuciones de la misma etapa, con el arnés de un mismo commit, sobre k copias
# independientes de un proyecto. Para medir la varianza de una etapa (A/A) y comparar arnés contra arnés.
#
#   evals/medir/repetir.sh <proyecto> <commit> <etapa>[-N][,<etapa>[-N]…] <k>
#                          [--ejecutor caja|claude|…] [--modelo m] [--tope-usd x] [--salida dir] [--resultados fichero]
#                          [--despachador directo]
#
#   <proyecto>  un proyecto del banco (tests/fixtures/banco/<nombre>) o la ruta de un directorio de proyecto.
#   <commit>    el commit del arnés que se mide (p. ej. base-medicion-1): se extrae con git archive en un temporal y
#               corre SU etapa.sh; el repo del arnés no se toca (ni worktrees).
#   <etapa>     la de etapa.sh; las que llevan FASE, con guion: implementar-2, aceptar-1, huecos-3. Varias separadas
#               por comas (implementar-2,aceptar-2) forman una cadena: en cada repetición corren en orden sobre la
#               MISMA copia, y la siguiente solo si la anterior terminó «done» (como en el pipeline).
#
# Cada repetición:
# 1. Copia del proyecto en un temporal: con su .git si lo tiene; si no (el banco), un git como el de un proyecto real
#    (.sdd/, evidencias/ y pipeline-state.json ignorados, como los deja etapa.sh) con un commit y un tag
#    fase-N-accepted por cada FASE del plan. En su .sdd/hermes/hermes-sdd.json: el ejecutor (caja por defecto), sin
#    canales ni ejecutores por etapa, y --modelo (modelos.defecto) y --tope-usd (topes.etapa_usd) si se dan.
# 2. etapa.sh del commit medido sobre esa copia, con HERMES_SDD_HOME propio y desechable (las puertas que abra la
#    etapa se quedan ahí: ningún canal las ve ni se decide nada) y HERMES_SDD_SIN_KANBAN=1. El ejecutor «aplica» solo
#    sobre la copia; el proyecto de origen no se toca.
# 3. Lee la línea nueva de .sdd/hermes/etapas.jsonl de la copia (resultado, coste, turnos, minutos, versiones) y pasa
#    las comprobaciones duras de la etapa con las herramientas del commit medido:
#      tareas → sdd lint de tareas · plan → sdd lint --plan · implementar-N → duras_implementar (lib/comun.sh) y
#      sdd tasks status --require-done · aceptar-N → duras_implementar · las demás: null (sin comprobación dura).
# 4. Añade una línea por repetición a --resultados (evals/results.jsonl por defecto):
#    {fecha, medicion:"repetir", proyecto, etapa, fase, rep, k, paso, cadena, arnes, resultado, motivo, puerta:{id,tipo}|null,
#     coste_usd, turnos, minutos, segundos, ejecuciones, versiones:{claude_code, modelo, node, imagen, ejecutor},
#     duras:{ok, detalle}}
#    (una por etapa de la cadena; paso = su lugar en ella) y deja en --salida/rep-<r>/ (en una cadena de varias,
#    en rep-<r>/<paso>-<etapa>/): etapa.json (la línea de etapas.jsonl), salida.txt (stdout y stderr de etapa.sh),
#    duras.txt, base.txt (la historia de la copia al empezar), commits.txt (lo que la etapa commiteó en la copia),
#    pendiente.txt (lo que dejó sin commit), etapas-antes.txt (líneas de etapas.jsonl al empezar), estado.tgz (.sdd/
#    sin runs/ y acceptance/ al acabar: veredictos, impugnaciones, JUnit) y el final del .err de cada ejecución.
#
# --despachador directo (H10): la etapa no se lanza a mano sino como en producción con «despachador»: "directo": una
# tarjeta «Ejecuta: bash <arnés>/etapa.sh …» asignada a sdd-despacho, en un tablero propio de un HERMES_KANBAN_HOME
# desechable, que toma lib/despachador.py del commit medido con el Python de Hermes ($HERMES_PY_KANBAN, o el del
# shebang de `hermes`; y el PYTHONPATH que necesite para importar hermes_cli). Sin HERMES_SDD_SIN_KANBAN: la etapa ve su tarjeta y abre sus puertas en el
# HERMES_SDD_HOME desechable. La línea lleva además despachador y tarjeta:{status, resumen, bloqueo, segundos}; en
# rep-<r>/ queda tarjeta.json. Con la estación LLM no se puede hacer así: su terminal no deja pasar HERMES_SDD_HOME y
# las puertas irían a la instalación de verdad (y a su canal); esa comparación es evals/medir/despacho-aa.sh.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
uso() { sed -n '2,32p' "$0" | sed 's/^# \{0,1\}//'; }
die() { echo "repetir.sh: $*" >&2; exit 2; }
POS=(); EJ=caja; MODELO=""; TOPE=""; SAL=""; RESULT="$ROOT/evals/results.jsonl"; DESP=""
while [ $# -gt 0 ]; do
  case "$1" in
    --ejecutor) EJ=${2:-}; shift 2 ;;
    --modelo) MODELO=${2:-}; shift 2 ;;
    --tope-usd) TOPE=${2:-}; shift 2 ;;
    --salida) SAL=${2:-}; shift 2 ;;
    --resultados) RESULT=${2:-}; shift 2 ;;
    --despachador) DESP=${2:-}; shift 2 ;;
    -h|--help) uso; exit 0 ;;
    -*) die "argumento desconocido $1" ;;
    *) POS+=("$1"); shift ;;
  esac
done
[ "${#POS[@]}" = 4 ] || { uso >&2; exit 2; }
PROY=${POS[0]}; COMMIT=${POS[1]}; ET=${POS[2]}; K=${POS[3]}
command -v jq >/dev/null || die "necesita jq"
case "$DESP" in
  "") ;;
  directo) command -v hermes >/dev/null || die "--despachador directo necesita hermes"
           PYK=${HERMES_PY_KANBAN:-$(head -1 "$(command -v hermes)" | sed -n 's/^#! *//p' | awk '{print $1}')}
           "${PYK:-python3}" -c 'import hermes_cli.kanban_db' 2>/dev/null || die "--despachador directo: ${PYK:-python3} no importa hermes_cli (HERMES_PY_KANBAN, PYTHONPATH)" ;;
  llm) die "--despachador llm: la terminal de la estación no deja pasar HERMES_SDD_HOME (las puertas irían a la instalación); usa evals/medir/despacho-aa.sh" ;;
  *) die "--despachador: directo" ;;
esac
case "$K" in ''|*[!0-9]*) die "k no es un número: $K" ;; esac
[ "$K" -ge 1 ] || die "k tiene que ser 1 o más"
case "$TOPE" in ''|*[0-9]*) ;; *) die "--tope-usd no es un número: $TOPE" ;; esac
IFS=, read -r -a PASOS <<< "$ET"; [ "${#PASOS[@]}" -ge 1 ] || die "falta la etapa"
separa() {  # separa <etapa>[-N] → ETAPA y FASE
  ETAPA=${1%%-[0-9]*}; FASE=""; [ "$ETAPA" != "$1" ] && FASE=${1#"$ETAPA"-}
  case "$FASE" in *[!0-9]*) die "etapa no válida: $1" ;; esac
  [ -n "$ETAPA" ] || die "etapa no válida: $1"
  case "$ETAPA" in implementar|aceptar|huecos) [ -n "$FASE" ] || die "$ETAPA lleva FASE: $ETAPA-N" ;; esac
}
for p in "${PASOS[@]}"; do separa "$p"; done
BANCO="$ROOT/tests/fixtures/banco"
if [ -d "$BANCO/$PROY" ] && [ "$PROY" = "$(basename "$PROY")" ]; then ORIG="$BANCO/$PROY"
elif [ -d "$PROY" ]; then ORIG=$(cd "$PROY" && pwd)
else die "no hay proyecto $PROY (ni en el banco ni como directorio)"; fi
NOMBRE=$(basename "$ORIG")
for p in "${PASOS[@]}"; do separa "$p"; [ -z "$FASE" ] || ls "$ORIG/plan/fases/FASE-$FASE-"*.md >/dev/null 2>&1 || die "$NOMBRE no tiene FASE-$FASE"; done
SHA=$(git -C "$ROOT" rev-parse --verify --quiet "$COMMIT^{commit}") || die "no encuentro el commit $COMMIT en $ROOT"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
H="$T/arnes/$SHA"; mkdir -p "$H"   # el directorio se llama como el commit: etapa.sh anota ese nombre como «arnes»
git -C "$ROOT" archive "$SHA" | tar -x -C "$H" || die "no se pudo extraer el arnés de $SHA"
[ -f "$H/etapa.sh" ] || die "$COMMIT no es un commit del arnés (falta etapa.sh)"
SAL=${SAL:-$T/salida}; mkdir -p "$SAL"; SAL=$(cd "$SAL" && pwd)
mkdir -p "$(dirname "$RESULT")"
G=(-c user.name=medir -c user.email=medir@localhost -c commit.gpgsign=false -c tag.gpgsign=false)
REAL_HOME="${HERMES_SDD_HOME:-$HOME/.hermes/hermes-sdd}"

copia() {  # copia <destino>
  cp -R "$ORIG" "$1" || return 1
  if [ ! -e "$1/.git" ]; then
    printf 'pipeline-state.json\n.sdd/\nevidencias/\nnode_modules/\n' >> "$1/.gitignore"
    ( cd "$1" && git init -q -b main && git add -A && git "${G[@]}" commit -qm "banco $NOMBRE" &&
      for f in plan/fases/FASE-*.md; do [ -f "$f" ] || continue; n=${f#plan/fases/FASE-}; n=${n%%-*}; git tag "fase-$n-accepted"; done ) || return 1
    # la CLI del método vendida y commiteada, como en un proyecto real (practicar.sh): si no, la caja la devuelve como
    # ficheros nuevos sin commit y la segunda llamada de la etapa ya no se puede aplicar encima
    bash "$H/metodo/scripts/install-git-hooks.sh" -C "$1" --quiet >/dev/null 2>&1 || return 1
    ( cd "$1" && git add .claude/sdd && { git diff --cached --quiet || git "${G[@]}" commit -qm "chore(sdd): vendor the method CLI of this harness"; } ) || return 1
  fi
  mkdir -p "$1/.sdd/hermes"
  local c="$1/.sdd/hermes/hermes-sdd.json"; [ -s "$c" ] || echo '{}' > "$c"
  jq --arg e "$EJ" --arg m "$MODELO" --arg t "$TOPE" '.ejecutor = $e | del(.ejecutores, .canales)
    | if $m != "" then .modelos = {defecto: $m} else . end | if $t != "" then .topes.etapa_usd = ($t | tonumber) else . end' \
    "$c" > "$c.tmp" && mv "$c.tmp" "$c"
}
duras() {  # en la copia; imprime lo que rompe y devuelve 0, o devuelve 2 si la etapa no tiene comprobación dura
  local SDD="$H/metodo/scripts/sdd.mjs" ROOT="$H"
  case "$ETAPA" in
    tareas) node "$SDD" lint --dir task 2>&1 | grep -E ' V-[0-9]+ ' ;;
    plan) node "$SDD" lint --plan 2>&1 | grep -E ' [A-Z]+-[0-9]+ ' | grep -vi warning ;;
    implementar|aceptar)
      ( . "$H/lib/comun.sh" >/dev/null 2>&1; duras_implementar )
      [ "$ETAPA" = implementar ] && { node "$SDD" tasks status --fase "$FASE" --require-done >/dev/null 2>&1 ||
        echo "sdd tasks status --fase $FASE --require-done: quedan tareas sin hacer"; } ;;
    *) return 2 ;;
  esac
  return 0
}

for r in $(seq 1 "$K"); do
  C="$T/copia-$r"; HS="$T/home-$r"; mkdir -p "$HS"
  copia "$C" || die "no se pudo preparar la copia $r"
  # lo que el ejecutor necesita de la instalación (token de la caja en Linux, perfil de modelos), copiado: nada vuelve
  for f in caja-token sdd.json; do [ -f "$REAL_HOME/$f" ] && cp -p "$REAL_HOME/$f" "$HS/"; done
  n=0
  for p in "${PASOS[@]}"; do
  n=$((n + 1)); separa "$p"
  D="$SAL/rep-$r"; [ "${#PASOS[@]}" -gt 1 ] && D="$D/$n-$p"; mkdir -p "$D"
  rm -f "$C"/.sdd/hermes/runs/*.err 2>/dev/null
  ANTES=$(cat "$C/.sdd/hermes/etapas.jsonl" 2>/dev/null | grep -c . || true); echo "$ANTES" > "$D/etapas-antes.txt"
  HEAD0=$(git -C "$C" rev-parse HEAD); git -C "$C" log --oneline > "$D/base.txt" 2>/dev/null
  TARJ=null
  if [ -z "$DESP" ]; then
    ( cd "$C" && HERMES_SDD_HOME="$HS" HERMES_SDD_SIN_KANBAN=1 bash "$H/etapa.sh" "$C" "$ETAPA" ${FASE:+"$FASE"} ) > "$D/salida.txt" 2>&1
    OUT=$(grep '^{' "$D/salida.txt" | tail -1)
  else   # la tarjeta, como la crea lanzar.sh, y el despachador (su registro: «título → última línea de la etapa»)
    B=$(basename "$C"); T0=$(date +%s)
    export HERMES_KANBAN_HOME="$T/kanban"; mkdir -p "$HERMES_KANBAN_HOME"
    hermes kanban boards list 2>/dev/null | grep -qw "$B" || hermes kanban boards create "$B" >/dev/null 2>&1
    TID=$(hermes kanban --board "$B" create "$p (repetir)" --assignee sdd-despacho --workspace "dir:$C" --max-runtime 120m \
          --max-retries 1 --body "Ejecuta: bash $H/etapa.sh $C $ETAPA${FASE:+ $FASE}" --json | jq -r .id)
    ( cd "$C" && HERMES_SDD_HOME="$HS" "$PYK" "$H/lib/despachador.py" --board "$B" --una ) > "$D/salida.txt" 2>&1
    hermes kanban --board "$B" show "$TID" --json > "$D/tarjeta.json" 2>/dev/null
    OUT=$(sed -n 's/^.* → //p' "$HS/despacho/$B.log" 2>/dev/null | tail -1)
    TARJ=$(jq -c --argjson s "$(( $(date +%s) - T0 ))" '{status: .task.status, resumen: (.latest_summary // .task.result),
      bloqueo: ([.events[] | select(.kind == "blocked") | .payload] | last // null), segundos: $s}' "$D/tarjeta.json" 2>/dev/null) || TARJ=null
    [ -n "$TARJ" ] || TARJ=null
  fi
  jq -e . >/dev/null 2>&1 <<< "$OUT" || OUT='{}'
  LINEA=$(tail -n +"$((ANTES + 1))" "$C/.sdd/hermes/etapas.jsonl" 2>/dev/null | tail -1)
  jq -e . >/dev/null 2>&1 <<< "$LINEA" || LINEA='{}'
  printf '%s\n' "$LINEA" > "$D/etapa.json"
  git -C "$C" log --oneline "$HEAD0..HEAD" > "$D/commits.txt" 2>/dev/null
  git -C "$C" status --porcelain > "$D/pendiente.txt" 2>/dev/null
  for f in "$C"/.sdd/hermes/runs/*.err; do [ -f "$f" ] && tail -c 4000 "$f" > "$D/$(basename "$f")"; done
  # lo que dejó la etapa (veredictos, impugnaciones, JUnit, fidelidad, puertas): la copia se borra al terminar
  ( cd "$C" && tar -czf "$D/estado.tgz" --exclude '.sdd/hermes/runs' .sdd $(ls -d acceptance 2>/dev/null) ) 2>/dev/null || true
  PID=$(jq -r '.puerta // empty' <<< "$OUT"); [ -n "$PID" ] || PID=$(jq -r '.puerta // empty' <<< "$LINEA")
  PUERTA=null
  [ -n "$PID" ] && PUERTA=$(jq -c --arg id "$PID" '{id: $id, tipo: (.tipo // null)}' "$C/.sdd/hermes/puertas/$PID.json" 2>/dev/null ||
    jq -nc --arg id "$PID" '{id: $id, tipo: null}')
  DURAS=$(cd "$C" && duras 2>/dev/null); rc=$?
  printf '%s\n' "$DURAS" > "$D/duras.txt"
  if [ $rc = 2 ]; then DJ='{"ok":null,"detalle":"sin comprobación dura para esta etapa"}'
  else DJ=$(jq -nc --arg d "$DURAS" '{ok: ($d == ""), detalle: (if $d == "" then null else $d end)}'); fi
  L=$(jq -nc --argjson l "$LINEA" --argjson o "$OUT" --argjson p "$PUERTA" --argjson d "$DJ" --arg proy "$NOMBRE" --arg et "$ETAPA" \
    --arg desp "$DESP" --argjson tarj "$TARJ" \
    --arg fase "$FASE" --argjson r "$r" --argjson k "$K" --argjson paso "$n" --arg cad "$ET" --arg sha "$SHA" --arg f "$(date -u +%Y-%m-%dT%H:%M:%SZ)" '
    {fecha: $f, medicion: "repetir", proyecto: $proy, etapa: $et, fase: (if $fase == "" then null else ($fase | tonumber) end),
     rep: $r, k: $k, paso: $paso, cadena: $cad, arnes: $sha, resultado: ($l.resultado // $o.outcome // null), motivo: ($l.motivo // $o.reason // null),
     puerta: $p, coste_usd: ($l.coste_usd // null), turnos: ($l.turnos // null), minutos: ($l.minutos // null),
     segundos: ($l.segundos // null), ejecuciones: ($l.ejecuciones // []),
     versiones: {claude_code: ($l.claude_code // null), modelo: ($l.modelo // null), node: ($l.node // null),
                 imagen: ($l.imagen // null), ejecutor: ($l.ejecutor // null)},
     duras: $d} + (if $desp == "" then {} else {despachador: $desp, tarjeta: $tarj} end)') || die "no se pudo componer la línea de la repetición $r ($p)"
  printf '%s\n' "$L" >> "$RESULT" || die "no se pudo escribir en $RESULT"
  printf '%s\n' "$L"
  [ "$(jq -r .resultado <<< "$L")" = done ] || break   # como el pipeline: tras un fallo no corre la siguiente etapa
  done
done
