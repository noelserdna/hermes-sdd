#!/usr/bin/env bash
# Ejecutor HERMES nativo: la etapa la hace un agente de Hermes (perfil sdd-ejecutor) en lugar de Claude Code.
# Pensado para etapas ligeras (factores de la ruta, diagnósticos, revisiones); mismo contrato que claude.sh.
#
#   executors/hermes.sh <repo> <nombre> <prompt> [modelo]
#
# El perfil sdd-ejecutor (instalar.sh) tiene solo ficheros y terminal, las skills del método (skills.external_dirs),
# la guardia que deniega firmar en el dialecto de Hermes y las mismas prohibiciones (approvals.deny) que la estación.
# Si el prompt empieza por /sdd-<skill>, esa skill se precarga entera. El modelo, por etapa en hermes-sdd.json.
#
# Topes (los pasa etapa.sh; vacío o 0 = sin tope): SDD_TOPE_MIN corta la ejecución a su hora, como en claude.sh.
# SDD_TOPE_USD se mira al acabar: Hermes solo da el coste al cerrar el turno y no tiene tope de dinero propio.
# `hermes -z` (v1.0.2) es un cliente: el agente corre en el gateway y sigue aunque el cliente muera. Por eso cada
# ejecución viva tiene su ficha en ~/.hermes/hermes-sdd/ejecutor/vivas/ y la guardia (sdd-executor-deny.sh) apunta en
# ejecutor/sesiones/ a qué ejecución pertenece cada sesión: en cuanto la ejecución acaba, su sesión no vuelve a tocar nada.
# Por lo mismo, los límites de escritura (solo este repo) los pone la guardia con esa ficha y no HERMES_WRITE_SAFE_ROOT:
# Hermes la lee del entorno del gateway, que es uno para todos los proyectos; exportada aquí no llega a quien escribe.
#
# Última línea de stdout: JSON {outcome: done|failed|busy, reason, run, session_id, cost_usd, minutes, tope}
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO=$(cd "$1" && pwd); NOMBRE=$2; PROMPT=$3; MODELO=${4:-}
RUN="$(date +%Y%m%d-%H%M%S)-$NOMBRE"
DIR="$REPO/.sdd/hermes"; LOCK="$DIR/lock"; mkdir -p "$DIR/runs"
OUT="$DIR/runs/$RUN.txt"; ERR="$DIR/runs/$RUN.err"; USO="$DIR/runs/$RUN.json"
salir() { local x=${3:-}; [ -n "$x" ] || x='{}'
  local v=${VERSIONES:-}; jq -e 'type == "object"' <<< "$v" >/dev/null 2>&1 || v='{}'   # con qué se hizo (va a etapas.jsonl)
  jq -nc --arg o "$1" --arg r "$2" --arg run "$RUN" --argjson x "$x" --argjson v "$v" '{outcome:$o, reason:$r, run:$run} + $x + (if $v == {} then {} else {versiones:$v} end)'; exit 0; }

# Candado (lib/candado.sh): el de la etapa que nos lanzó o, a mano, uno propio
. "$ROOT/lib/candado.sh"
candado_tomar "$REPO" ejecutor "$RUN" || salir busy "ya hay una ejecución viva en este repo ($CANDADO_OTRO)"
REG="${HERMES_SDD_HOME:-$HOME/.hermes/hermes-sdd}/ejecutor"; FICHA="$REG/vivas/$RUN-$$"; CPID=""
parar() { [ -n "$CPID" ] || return 0; kill -TERM -- "-$CPID" 2>/dev/null; sleep 1; kill -KILL -- "-$CPID" 2>/dev/null; CPID=""; }
limpiar() { rm -f "$FICHA"; parar; [ -s "$ERR" ] || rm -f "$ERR"; candado_soltar; }   # sin .err vacíos en runs/
trap limpiar EXIT
trap 'exit 143' TERM INT HUP

SKILL=$(printf '%s' "$PROMPT" | sed -nE '1s#^/(sdd-[a-z-]+).*#\1#p')
TEXTO=$(printf '%s' "$PROMPT" | sed -E '1s#^/sdd-[a-z-]+[^—]*— *##')
ARGS=(-p sdd-ejecutor --accept-hooks -t file,terminal --usage-file "$USO" -z "$TEXTO")
[ -n "$SKILL" ] && ARGS+=(-s "$SKILL")
[ -n "$MODELO" ] && ARGS+=(-m "$MODELO")
VERSIONES=$(jq -nc --arg h "$(hermes --version 2>/dev/null | head -1)" --arg n "$(node -v 2>/dev/null || true)" --arg m "$MODELO" \
  '{hermes: (if $h == "" then null else $h end), node: (if $n == "" then null else $n end), modelo: (if $m == "" then null else $m end)}' 2>/dev/null || echo '{}')
INICIO=$(date +%s)
cd "$REPO"
mkdir -p "$REG/vivas" "$REG/sesiones" && printf '%s\n%s\n' $$ "$REPO" > "$FICHA"   # quién vive y dónde puede escribir
find "$REG/sesiones" -type f -mtime +30 -delete 2>/dev/null
SDD_PLUGIN_ROOT="$ROOT/metodo" CLAUDE_PLUGIN_ROOT="$ROOT/metodo" SDD_EXECUTOR=hermes \
  perl -e 'setpgrp(0,0); exec @ARGV' hermes "${ARGS[@]}" > "$OUT" 2> "$ERR" &
CPID=$!
extra() {  # coste (con el de las tareas auxiliares) y sesión del informe de uso; sin informe, la sesión que apuntó la guardia
  local u s; u=$(jq -c 'select(type == "object")' "$USO" 2>/dev/null); [ -n "$u" ] || u='{}'
  s=$(grep -lxF "$(basename "$FICHA")" "$REG/sesiones/"* 2>/dev/null | head -1)
  jq -nc --argjson u "$u" --arg s "${s##*/}" --argjson m $(( ($(date +%s) - INICIO) / 60 )) '
    {session_id: ($u.session_id // (if $s == "" then null else $s end)), minutes: $m,
     cost_usd: ($u.total_including_auxiliary.estimated_cost_usd? // $u.estimated_cost_usd // $u.cost_usd // $u.total_cost_usd // 0 | tonumber? // 0)}'
}
TOPE_S=$(awk -v m="${SDD_TOPE_MIN:-0}" 'BEGIN {printf "%d", m * 60}')
while kill -0 "$CPID" 2>/dev/null; do
  if [ "$(ps -o ppid= -p $$ | tr -d ' ')" = 1 ]; then echo "padre desaparecido: se detiene la etapa" >> "$ERR"; exit 1; fi
  if [ "$TOPE_S" -gt 0 ] && [ $(( $(date +%s) - INICIO )) -ge "$TOPE_S" ]; then
    echo "superó el tope de ${SDD_TOPE_MIN} min: se detiene" >> "$ERR"; rm -f "$FICHA"; parar
    salir failed "la ejecución superó su tope de tiempo (${SDD_TOPE_MIN} min): para darle más, sube topes.ejecucion_min" "$(extra | jq -c '. + {tope:"tiempo"}')"
  fi
  sleep 2 & wait $!   # espera interrumpible: una señal llega al trap al instante
done
wait "$CPID"; RC=$?; CPID=""
EXTRA=$(extra)
if [ -n "${SDD_TOPE_USD:-}" ] && jq -e --arg t "$SDD_TOPE_USD" '.cost_usd > ($t | tonumber)' <<< "$EXTRA" >/dev/null 2>&1; then
  salir failed "la ejecución gastó $(jq -r '.cost_usd * 100 | round / 100' <<< "$EXTRA") \$, más que su tope (${SDD_TOPE_USD} \$): para seguir, sube topes.etapa_usd o topes.proyecto_usd" "$(jq -c '. + {tope:"gasto"}' <<< "$EXTRA")"
fi
[ "$RC" = 0 ] || salir failed "hermes salió con $RC: $(tail -c 300 "$ERR" | tr '\n' ' ')" "$EXTRA"
salir done "ok" "$EXTRA"
