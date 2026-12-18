#!/usr/bin/env bash
# E2b-fechas: un test de criterio que compara con una fecha fija del calendario y no fija el reloj caduca. club
# (entregado, fuera del repo): su recorrido de la FASE-1 espera el cobro de 2026-11; fija el reloj del servidor (CLUB_NOW)
# pero no el del navegador, y su web calcula «hoy» con new Date(): desde diciembre falla, y ningún lint lo decía.
# `sdd lint --quotes` da Q-08 (aviso en E2b; error desde E4, con 0 falsos rojos en montana10-12) cuando un test de navegador de un criterio afirma una fecha del
# calendario, la web lee el reloj de verdad y nada fija el del navegador (page.clock, context.clock o similar).
# Sobre el banco: montana12 tal cual (servidor con MM_HOY, web sin reloj) no avisa; con el patrón de club en su web, sí.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
S="$ROOT/metodo/scripts/sdd.mjs"; B="$ROOT/tests/fixtures/banco"
lint() { (cd "$1" && node "$S" lint --quotes --json 2>/dev/null); }
q8() { lint "$1" | jq -c '[.findings[] | select(.code == "Q-08")]'; }

for p in material-montana10 material-montana11 material-montana12; do
  o=$(q8 "$B/$p")
  [ "$o" = "[]" ] && ok "$p (banco) tal cual: ningún Q-08 (el reloj de su web no decide las fechas que afirma)" || bad "$p: $o"
done

cp -R "$B/material-montana12" "$T/m12"
antes=$(lint "$T/m12" | jq -c '.summary.errors')
# el patrón de club (src/client/main.js): la web calcula «hoy» con el reloj del navegador
echo "export const hoyDelNavegador = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Madrid' }).format(new Date());" >> "$T/m12/src/ui/main.js"
r=$(lint "$T/m12")
o=$(jq -c '[.findings[] | select(.code == "Q-08")]' <<< "$r")
jq -e 'length > 0 and all(.[]; .severity == "error" and (.message | test("clock")))
       and any(.[]; .file == "tests/e2e/fase-1.spec.js" and .req == "REQ-F-003" and .ac == 1)' <<< "$o" >/dev/null 2>&1 \
  && ok "montana12 con la web leyendo new Date(): Q-08 en el recorrido que afirma «2026-12-05» (REQ-F-003 AC1), como error" || bad "con reloj en la web: $o"
[ "$(jq -c '.summary.errors' <<< "$r")" -gt "$antes" ] && ok "Q-08 cuenta en los errores del lint (bloquea desde E4)" || bad "errores: $antes → $(jq -c .summary.errors <<< "$r")"

# fijar el reloj del navegador en el fichero quita el aviso de ese fichero
echo "test.beforeEach(async ({ page }) => { await page.clock.setFixedTime(new Date('2026-11-22T10:00:00')); });" >> "$T/m12/tests/e2e/fase-1.spec.js"
o=$(q8 "$T/m12")
jq -e 'all(.[]; .file != "tests/e2e/fase-1.spec.js")' <<< "$o" >/dev/null 2>&1 \
  && ok "con page.clock.setFixedTime en el fichero, ese recorrido no avisa" || bad "con reloj fijo: $o"
exit $fail
