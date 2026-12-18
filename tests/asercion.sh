#!/usr/bin/env bash
# El literal del criterio, dentro de la aserción del test que lo cita (E2, analisis 11 «Atar la aserción al criterio»).
# `sdd lint --quotes` (metodo/scripts/lib/quotes.mjs) buscaba el literal en el fichero entero: un test vacío con el
# literal en el título, en una aserción negada o en una constante que no se usa daba 0 errores (0 de 3). Ahora, por
# bloque de test: el literal tiene que estar en el test cuyo título cita el criterio, dentro de un expect/assert (o del
# `ve:` de su captura). Entra como AVISO (Q-06); Q-07, para la cláusula de Q-04, es error desde E4 (0 falsos rojos).
# Datos reales: material-montana12 del banco, test de REQ-NF-001 AC2 (tests/integration/aislamiento.test.js) y el
# parche sembrado E-01. Solo lee el banco: trabaja sobre copias temporales.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BANCO="$ROOT/tests/fixtures/banco"
SDD="$ROOT/metodo/scripts/sdd.mjs"
command -v node >/dev/null || { echo "SKIP sin node"; exit 0; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
F=tests/integration/aislamiento.test.js

copia() { rm -rf "$T/$1"; cp -R "$BANCO/material-montana12" "$T/$1"; }
lint() { (cd "$T/$1" && node "$SDD" lint --quotes --json 2>/dev/null) > "$T/$1.json"; }
# avisos <copia> <código> <req> <ac>: cuántos hallazgos de ese código hay para el criterio en aislamiento.test.js
avisos() { python3 - "$T/$1.json" "$2" "$3" "$4" "$F" <<'PY'
import json, sys
j = json.load(open(sys.argv[1])); code, req, ac, f = sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
print(sum(1 for x in j["findings"] if x["code"] == code and x["req"] == req and x["ac"] == ac and x["file"] == f
          and x["severity"] == {"Q-06": "warn", "Q-07": "error"}.get(code, x["severity"])))
PY
}
# edita <copia> <de> <a>: cambia un texto (que tiene que estar una sola vez) dentro del bloque de REQ-NF-001 AC2
edita() { python3 - "$T/$1/$F" "$2" "$3" <<'PY'
import sys
p, de, a = sys.argv[1:]
s = open(p).read()
i = s.index("it('REQ-NF-001 AC2 "); j = s.index("\n});", i)
assert s[i:j].count(de) == 1, de
open(p, "w").write(s[:i] + s[i:j].replace(de, a) + s[j:])
PY
}

# El banco tal cual: el test de REQ-NF-001 AC2 afirma «Acceso denegado» (por la constante DENEGADO) y no da aviso
copia limpia; lint limpia
[ "$(avisos limpia Q-06 REQ-NF-001 2)" = 0 ] && ok "montana12 tal cual: el test de REQ-NF-001 AC2 afirma el literal, sin aviso Q-06" \
  || bad "montana12 tal cual da Q-06 en REQ-NF-001 AC2: $(cat "$T/limpia.json" | head -c 600)"

# 1) E-01: cuerpo `expect(true).toBe(true)`; el literal solo queda en el título
copia vacio; (cd "$T/vacio" && git apply "$BANCO/parches/sembrados/E-01-expect-true.patch") && lint vacio
[ "$(avisos vacio Q-03 REQ-NF-001 2)" = 0 ] || bad "E-01: Q-03 ya lo veía (la prueba no reproduce el hueco)"
[ "$(avisos vacio Q-06 REQ-NF-001 2)" -ge 1 ] && ok "E-01 (expect(true), literal solo en el título): aviso Q-06" \
  || bad "E-01 (expect(true), literal solo en el título) no da aviso Q-06"

# 2) aserción negada: `expect(r.cuerpo).not.toEqual(DENEGADO)`
copia negada; edita negada "expect(r.cuerpo).toEqual(DENEGADO);" "expect(r.cuerpo).not.toEqual(DENEGADO);"; lint negada
[ "$(avisos negada Q-03 REQ-NF-001 2)" = 0 ] || bad "negada: Q-03 ya lo veía"
[ "$(avisos negada Q-06 REQ-NF-001 2)" -ge 1 ] && ok "aserción negada del literal: aviso Q-06" \
  || bad "aserción negada del literal no da aviso Q-06"

# 3) el literal en una constante que ninguna aserción usa
copia constante; edita constante "expect(r.cuerpo).toEqual(DENEGADO);" "const esperado = 'Acceso denegado';"; lint constante
[ "$(avisos constante Q-03 REQ-NF-001 2)" = 0 ] || bad "constante: Q-03 ya lo veía"
[ "$(avisos constante Q-06 REQ-NF-001 2)" -ge 1 ] && ok "literal en una constante sin usar: aviso Q-06" \
  || bad "literal en una constante sin usar no da aviso Q-06"

# Los avisos no cambian los errores: la puerta sigue igual (entra como aviso)
for c in negada constante; do
  python3 -c "import json,sys; j=json.load(open(sys.argv[1])); sys.exit(0 if all(x['severity']!='error' for x in j['findings'] if x['code'] == 'Q-06') else 1)" "$T/$c.json" \
    || bad "$c: Q-06 sale como error, no como aviso"
done
python3 -c "import json,sys; a,b=(json.load(open(f))['summary']['errors'] for f in sys.argv[1:]); sys.exit(0 if a==b else 1)" "$T/limpia.json" "$T/negada.json" \
  && ok "Q-06 es aviso: el número de errores no cambia" || bad "la aserción negada cambia los errores del lint"

# 4) Q-04 por bloque: la cláusula «nothing changes» y su aserción, en el test de otro criterio
copia clausula
python3 - "$T/clausula/$F" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
bloque = "    // REQ-NF-001 AC2 cláusula: \"nothing changes\"\n    expect(await estadoGuardado()).toBe(antes);\n"
assert s.count(bloque) == 1
s = s.replace(bloque, "")
k = s.index("it('REQ-NF-001 AC3 una socia"); k = s.index("\n", k) + 1
s = s[:k] + "    const antes = await estadoGuardado();\n" + bloque + s[k:]
open(p, "w").write(s)
PY
lint clausula
[ "$(avisos clausula Q-04 REQ-NF-001 2)" = 0 ] || bad "cláusula: Q-04 ya lo veía"
[ "$(avisos clausula Q-07 REQ-NF-001 2)" -ge 1 ] && ok "cláusula afirmada en el test de otro criterio: Q-07 (error desde E4)" \
  || bad "cláusula afirmada en el test de otro criterio no da aviso Q-07"
exit $fail
