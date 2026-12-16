#!/usr/bin/env bash
# E3b-arranque: la caja de las comprobaciones del arnés (re-ejecución de E1, despliegue de E2b) es la de las etapas. En
# el Mac es Apple container y su estado normal es parado («apiserver is not running»): executors/caja.sh lo arranca
# (`container system start`) y construye la imagen si falta, pero hsdd_reejecucion.caja() no arrancaba ni construía
# nada y devolvía None, así que todas salían «sin comprobar» (comprobado el 16-dic). Ahora hace lo mismo que el
# ejecutor, con la misma orden y el mismo mensaje si falla. Con un «container» falso en el PATH (como
# tests/desplegable.sh), sobre una copia de material-montana12 del banco.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
PL="$ROOT/plugin/hermes-sdd"
IMG="hermes-sdd-caja:$(shasum "$ROOT/templates/caja/Containerfile" | cut -c1-12)"
mkdir -p "$T/bin" "$T/estado"
# Apple container de mentira: parado hasta «system start»; la imagen existe si se construyó (o se dejó puesta)
cat > "$T/bin/container" <<'FALSO'
#!/usr/bin/env bash
echo "$*" >> "$FALSO_LOG"
case "$1 ${2:-}" in
  "system status") [ -f "$FALSO_ESTADO/encendido" ]; exit ;;
  "system start") [ -z "${FALSO_NO_ARRANCA:-}" ] || { echo "no arranca" >&2; exit 1; }; touch "$FALSO_ESTADO/encendido"; exit 0 ;;
  "image inspect") [ -f "$FALSO_ESTADO/imagen" ]; exit ;;
  "builder stop") exit 0 ;;
  build*) [ -z "${FALSO_NO_CONSTRUYE:-}" ] || { echo "sin red" >&2; exit 1; }; touch "$FALSO_ESTADO/imagen"; exit 0 ;;
esac
exit 0
FALSO
chmod +x "$T/bin/container"
export PATH="$T/bin:$PATH" FALSO_LOG="$T/falso.log" FALSO_ESTADO="$T/estado"
unset HSDD_REEJECUTA_CAJA
R="$T/m12"; cp -R "$ROOT/tests/fixtures/banco/material-montana12" "$R"; rm -f "$R/.sdd/hermes/hermes-sdd.json"
caja() { ( cd "$PL" && python3 -c 'import json,sys,pathlib,hsdd_reejecucion as r; print(json.dumps({"caja": r.caja(pathlib.Path(sys.argv[1]))}))' "$R" 2>&1 ); }
desplegable() { python3 "$PL/hsdd_desplegable.py" "$R" 2>&1; }
limpio() { rm -f "$T/estado/"* "$T/falso.log"; touch "$T/falso.log"; }

# 1. parado y con la imagen: se arranca con la orden del ejecutor y la caja sirve
limpio; touch "$T/estado/imagen"
o=$(caja)
jq -e --arg i "$IMG" '.caja == ["container", $i]' <<< "$o" >/dev/null 2>&1 && grep -qx "system start" "$T/falso.log" \
  && ok "Apple container parado: se arranca («container system start») y la caja sirve" || bad "parado: $o / $(tr '\n' ';' < "$T/falso.log" 2>/dev/null)"

# 2. sin la imagen: se construye como en executors/caja.sh (mismo Containerfile y etiqueta) y se para el constructor
limpio; touch "$T/estado/encendido"
o=$(caja)
jq -e --arg i "$IMG" '.caja == ["container", $i]' <<< "$o" >/dev/null 2>&1 \
  && grep -q "^build -t $IMG -f $ROOT/templates/caja/Containerfile $ROOT/templates/caja$" "$T/falso.log" && grep -qx "builder stop" "$T/falso.log" \
  && ok "sin la imagen: se construye igual que en el ejecutor y se para el constructor (8 GB en el Mac)" || bad "sin imagen: $o / $(tr '\n' ';' < "$T/falso.log" 2>/dev/null)"

# 3. no arranca: None y el mensaje del ejecutor; la comprobación de despliegue lo dice en su «sin comprobar»
limpio; touch "$T/estado/imagen"
o=$(FALSO_NO_ARRANCA=1 caja)
jq -e '.caja == null' <<< "$o" >/dev/null 2>&1 && ok "si no arranca: sin caja" || bad "no arranca: $o"
o=$(FALSO_NO_ARRANCA=1 desplegable)
jq -e '.ok == null and .sin_caja == true and (.motivo | test("sin comprobar")) and (.motivo | contains("Apple container no está en marcha: «container system start»"))' <<< "$o" >/dev/null 2>&1 \
  && ok "despliegue de montana12 sin caja: «sin comprobar» con el mensaje del ejecutor (qué falta y cómo se arregla)" || bad "desplegable: $o"

# 4. la imagen no se puede construir: None y qué imagen falta
limpio; touch "$T/estado/encendido"
o=$(FALSO_NO_CONSTRUYE=1 desplegable)
jq -e --arg i "$IMG" '.sin_caja == true and (.motivo | contains("no se pudo construir la imagen de la caja (" + $i + ")"))' <<< "$o" >/dev/null 2>&1 \
  && ok "si la imagen no se construye: sin caja, y dice cuál" || bad "no construye: $o"

# 5. HSDD_REEJECUTA_CAJA=0 sigue apagándola sin tocar nada
limpio
o=$(HSDD_REEJECUTA_CAJA=0 caja)
jq -e '.caja == null' <<< "$o" >/dev/null 2>&1 && ! grep -q "^system start\\|^build" "$T/falso.log" && ok "HSDD_REEJECUTA_CAJA=0: sin caja y sin arrancar nada" || bad "apagada: $o"
exit $fail
