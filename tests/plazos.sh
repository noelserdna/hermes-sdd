#!/usr/bin/env bash
# Un solo plazo (EJ-5): ninguna tarjeta puede tener más plazo que la herramienta que la ejecuta. Implementar, Aceptar,
# Cierre y Mantenimiento se crean con 120 min y la estación las corría con una herramienta de 90: el corte mataba
# etapa.sh sin outcome, sin línea en etapas.jsonl y sin puerta «fallo». Los números se leen de donde mandan: los
# --max-runtime de lanzar.sh, lo que instalar.sh escribe en los perfiles (con un Hermes falso), el SOUL instalado de
# la estación y el tope por ejecución de etapa.sh.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }

# 1. las tarjetas: el tercer argumento de «tarjeta <título> <padre> <plazo> <etapa>» en lanzar.sh, en segundos
L=$(grep -vE '^ *#' "$ROOT/lanzar.sh" | grep -oE ' ("[^" ]*"|-) [0-9]+[smh] "?[$A-Za-z-]+' | sed -E 's/.* ([0-9]+)([smh]) "?([$A-Za-z-]+)$/\1 \2 \3/' |
  awk '{m = ($2 == "h") ? 3600 : ($2 == "m") ? 60 : 1; print $1 * m, $3}' | sort -rn)
N=$(printf '%s\n' "$L" | grep -c .); MAX=$(printf '%s\n' "$L" | head -1 | cut -d' ' -f1)
# las llamadas con un plazo que esta expresión no sepa leer se verían aquí (no se puede comparar lo que no se lee)
TODAS=$(grep -vE '^ *#' "$ROOT/lanzar.sh" | grep -oE '(^|[^a-z_«])tarjeta "' | grep -c .)
[ "$N" -ge 20 ] && [ "$N" = "$TODAS" ] && ok "lee el plazo de las $N tarjetas que crea lanzar.sh (la más larga, $MAX s)" || bad "leo $N plazos de $TODAS llamadas a tarjeta en lanzar.sh"

# 2. los perfiles, como los deja instalar.sh
export HOME="$T/home"; H="$HOME/.hermes"; mkdir -p "$H" "$T/bin"; export HERMES_HOME="$H"; unset HERMES_SDD_HOME
cat > "$T/bin/hermes" <<'F'
#!/usr/bin/env bash
echo "$*" >> "$FALSO_LOG"
case "$*" in "profile list"*) ;; *"boards list"*) echo '[]' ;; --version) echo "Hermes Agent v1.0.2" ;; esac
exit 0
F
chmod +x "$T/bin/hermes"; : > "$T/log"
FALSO_LOG="$T/log" PATH="$T/bin:$PATH" bash "$ROOT/instalar.sh" > "$T/salida" 2>&1 || bad "instalar.sh: $(tail -3 "$T/salida")"
for p in sdd-estacion sdd-ejecutor; do
  for k in sequential_call concurrent_batch; do
    v=$(sed -nE "s/^-p $p config set timeouts\.tools\.$k ([0-9]+)$/\1/p" "$T/log" | tail -1)
    [ "${v:-0}" -gt "$MAX" ] && ok "$p: $k ($v s) deja terminar la tarjeta más larga ($MAX s)" || bad "$p: $k = ${v:-nada} s y hay tarjetas de $MAX s: $(printf '%s\n' "$L" | awk -v v="${v:-0}" '$1 >= v {print $2}' | sort -u | tr '\n' ' ')"
  done
  v=$(sed -nE 's/^TERMINAL_MAX_FOREGROUND_TIMEOUT=([0-9]+)$/\1/p' "$H/profiles/$p/.env" 2>/dev/null)
  [ "${v:-0}" -gt "$MAX" ] && ok "$p: la terminal admite $v s en primer plano" || bad "$p: TERMINAL_MAX_FOREGROUND_TIMEOUT = ${v:-nada} s y hay tarjetas de $MAX s"
done
# 3. lo que la estación pide a la terminal: el número de su SOUL, el mismo tope (por encima, Hermes la manda a segundo plano)
s=$(grep -oE '`timeout` [0-9]+' "$H/profiles/sdd-estacion/SOUL.md" 2>/dev/null | grep -oE '[0-9]+$')
[ "${s:-0}" -gt "$MAX" ] && [ "${s:-0}" = "${v:-x}" ] && ok "el SOUL de la estación pide ese mismo plazo ($s s)" || bad "el SOUL pide ${s:-nada} s; la terminal admite ${v:-nada} y hay tarjetas de $MAX s"
grep -q '{{' "$H/profiles/sdd-estacion/SOUL.md" && bad "el SOUL instalado lleva marcas sin sustituir" || ok "el SOUL instalado no lleva marcas sin sustituir"
# 4. el tope de una ejecución (SDD_TOPE_MIN) cabe en la herramienta y en la tarjeta más larga
E=$(sed -nE 's/.*SDD_TOPE_MIN=\$\(tope ejecucion_min ([0-9]+)\).*/\1/p' "$ROOT/etapa.sh" | sort -rn | head -1)
[ -n "$E" ] && [ $((E * 60)) -lt "$MAX" ] && [ $((E * 60)) -lt "${v:-0}" ] && ok "una ejecución ($E min) acaba antes que su tarjeta y que la herramienta" || bad "SDD_TOPE_MIN = ${E:-?} min"
exit $fail
