#!/usr/bin/env bash
# A/A DEL DESPACHO (H10): la misma tarjeta de etapa tomada por la estación LLM (perfil sdd-estacion, «llm») o por
# lib/despachador.py («directo»), sobre el kanban REAL de Hermes pero en un HERMES_KANBAN_HOME y un HERMES_SDD_HOME
# desechables: el gateway no ve esos tableros ni sus puertas.
#
#   evals/medir/despacho-aa.sh <llm|directo> <ocupado|espera> <k> [--salida dir] [--resultados fichero]
#
# Casos sin modelo de etapa y sin puerta (con kanban, una etapa que termina abre puerta, y la estación no deja pasar
# HERMES_SDD_HOME a su terminal: la puerta iría al índice de verdad y a Telegram):
#   ocupado  el repo tiene el candado de otra etapa viva → etapa.sh devuelve «busy» y lo aparca con hora
#            (scheduled, 1 de 12). Lo que se mide es cómo queda la tarjeta.
#   espera   el candado lo tiene una firma → etapa.sh espera (sleep 5) a que la firma acabe; mientras, se lee el
#            entorno con el que corre (nombres de variables y los valores de HOME, HERMES_HOME, HERMES_SDD_HOME,
#            HERMES_KANBAN_*, PATH) y se le manda TERM → «interrumpida» → failed sin puerta.
# La etapa es la del arnés INSTALADO (<instalación>/<versión>/etapa.sh): la guardia de la estación solo deja esa.
# Con «llm» lo lanza `hermes kanban dispatch` (un worker de sdd-estacion, con su modelo); con «directo», el
# despachador con $HERMES_PY_KANBAN (y PYTHONPATH si hace falta para importar hermes_cli).
# Lo que la etapa con «llm» escriba en reintentos.json de la instalación (no ve HERMES_SDD_HOME) se borra al acabar
# con `hsdd_nucleo vuelta <clave> fin`.
# Una línea JSON por repetición en --resultados: {fecha, medicion:"despacho-aa", modo, caso, rep, arnes, segundos (de
# crear la tarjeta a su estado final), status, bloqueo, resumen, until_s (scheduled_until - fin), comentarios, eventos,
# runs:[{outcome,status,segundos}], entorno (solo «espera»)}; en --salida/<modo>-<caso>-<r>/ la tarjeta entera.
set -uo pipefail
die() { echo "despacho-aa.sh: $*" >&2; exit 2; }
POS=(); SAL=""; RESULT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --salida) SAL=${2:-}; shift 2 ;;
    --resultados) RESULT=${2:-}; shift 2 ;;
    -h|--help) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) die "argumento desconocido $1" ;;
    *) POS+=("$1"); shift ;;
  esac
done
[ "${#POS[@]}" = 3 ] || die "uso: despacho-aa.sh <llm|directo> <ocupado|espera> <k>"
MODO=${POS[0]}; CASO=${POS[1]}; K=${POS[2]}
case "$MODO" in llm) ASIG=sdd-estacion ;; directo) ASIG=sdd-despacho ;; *) die "modo: llm o directo" ;; esac
case "$CASO" in ocupado|espera) ;; *) die "caso: ocupado o espera" ;; esac
case "$K" in ''|*[!0-9]*) die "k no es un número" ;; esac
command -v hermes >/dev/null && command -v jq >/dev/null || die "necesita hermes y jq"
INST="$HOME/.hermes/hermes-sdd"; V=$(basename "$(readlink "$INST/actual")") || die "no hay instalación"
HI="$INST/$V"; [ -f "$HI/etapa.sh" ] || die "no está $HI/etapa.sh"
if [ "$MODO" = directo ]; then
  PY=${HERMES_PY_KANBAN:-python3}; "$PY" -c 'import hermes_cli.kanban_db' 2>/dev/null || die "$PY no importa hermes_cli (PYTHONPATH)"
fi
T=$(mktemp -d /tmp/despacho-aa.XXXXXX)
export HERMES_KANBAN_HOME="$T/kh" HERMES_SDD_HOME="$T/sdd"; mkdir -p "$HERMES_KANBAN_HOME" "$HERMES_SDD_HOME"
SAL=${SAL:-$T/salida}; mkdir -p "$SAL"; RESULT=${RESULT:-$SAL/results.jsonl}
FIN_ESTADOS='done blocked scheduled archived'

entorno() {  # entorno <pid>: nombres de variables y los valores que importan (nunca los de claves o tokens)
  local e; e=$(tr '\0' '\n' < "/proc/$1/environ" 2>/dev/null) || return 1
  jq -nc --arg e "$e" '($e | split("\n") | map(select(. != "") | capture("^(?<k>[^=]+)=(?<v>.*)$"))) as $l
    | {nombres: ($l | map(.k) | sort),
       valores: ($l | map(select(.k | test("^(HOME|HERMES_HOME|HERMES_SDD_HOME|HERMES_KANBAN_[A-Z_]+|HERMES_PROFILE|PATH|PWD)$")))
                 | map({(.k): .v}) | add)}'
}

for r in $(seq 1 "$K"); do
  B="aa-$MODO-$CASO-$r"; R="$T/r/$B"; D="$SAL/$MODO-$CASO-$r"; mkdir -p "$R/.sdd/hermes/lock" "$D"
  git -C "$R" init -q
  setsid nohup sleep 900 >/dev/null 2>&1 < /dev/null & DUENO=$!
  echo "$DUENO" > "$R/.sdd/hermes/lock/pid"
  [ "$CASO" = espera ] && echo firma > "$R/.sdd/hermes/lock/quien" || echo etapa > "$R/.sdd/hermes/lock/quien"
  hermes kanban boards create "$B" >/dev/null 2>&1 || die "no se pudo crear el tablero $B"
  ORDEN="bash $HI/etapa.sh $R plan"
  ID=$(hermes kanban --board "$B" create "Plan (despacho-aa)" --assignee "$ASIG" --workspace "dir:$R" --max-runtime 10m \
       --max-retries 1 --body "Ejecuta: $ORDEN" --json | jq -r .id)
  [ -n "$ID" ] && [ "$ID" != null ] || die "no se pudo crear la tarjeta"
  T0=$(date +%s.%N)
  if [ "$MODO" = llm ]; then hermes kanban --board "$B" dispatch --max 1 --json > "$D/dispatch.json" 2>&1
  else ( cd /tmp && "$PY" "$HI/lib/despachador.py" --board "$B" --una > "$D/despachador.log" 2>&1 ) & fi
  ENT=null; ST=""
  for _ in $(seq 1 600); do
    if [ "$CASO" = espera ] && [ "$ENT" = null ]; then
      P=$(pgrep -f "^bash $HI/etapa.sh $R plan" | head -1)
      if [ -n "$P" ] && grep -q "sleep" <(pgrep -P "$P" -a 2>/dev/null); then
        ENT=$(entorno "$P" || echo null); kill -TERM "$P" 2>/dev/null
      fi
    fi
    ST=$(hermes kanban --board "$B" show "$ID" --json 2>/dev/null | jq -r .task.status)
    case " $FIN_ESTADOS " in *" $ST "*) break ;; esac
    sleep 0.5
  done
  T1=$(date +%s.%N)
  kill "$DUENO" 2>/dev/null; wait 2>/dev/null
  hermes kanban --board "$B" show "$ID" --json > "$D/tarjeta.json" 2>/dev/null
  hermes kanban --board "$B" runs "$ID" --json > "$D/runs.json" 2>/dev/null
  if [ "$MODO" = llm ]; then   # la etapa no vio HERMES_SDD_HOME: su cuenta de «busy» quedó en la instalación
    ( cd /tmp && env -u HERMES_SDD_HOME python3 "$HI/plugin/hermes-sdd/hsdd_nucleo.py" vuelta "busy|$B|plan|" fin >/dev/null 2>&1 )
  fi
  L=$(jq -c --arg modo "$MODO" --arg caso "$CASO" --argjson r "$r" --arg v "$V" --argjson ent "$ENT" \
        --arg t0 "$T0" --arg t1 "$T1" --arg f "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --slurpfile runs "$D/runs.json" '
    . as $t | ($t1 | tonumber) as $fin
    | {fecha: $f, medicion: "despacho-aa", modo: $modo, caso: $caso, rep: $r, arnes: $v,
       segundos: ((($t1 | tonumber) - ($t0 | tonumber)) * 10 | round / 10),
       status: $t.task.status,
       bloqueo: ([$t.events[] | select(.kind == "blocked") | .payload] | last // null),
       resumen: ($t.latest_summary // $t.task.result // null),
       until_s: (if $t.task.scheduled_until then ($t.task.scheduled_until - ($fin | floor)) else null end),
       comentarios: ($t.comments | length), eventos: [$t.events[].kind],
       runs: [$runs[0][]? | {outcome, status, segundos: ((.ended_at // 0) - (.started_at // 0)), error}],
       entorno: $ent}' "$D/tarjeta.json") || L=$(jq -nc --arg modo "$MODO" --argjson r "$r" '{medicion:"despacho-aa", modo:$modo, rep:$r, error:"sin tarjeta"}')
  printf '%s\n' "$L" | tee -a "$RESULT"
done
echo "salida: $SAL" >&2
