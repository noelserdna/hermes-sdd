#!/usr/bin/env bash
# E3-rojo: el rojo de los tests de criterio se comprueba, no se supone. Hasta ahora nadie miraba si el test de un
# criterio fallaba antes de escribir su código (análisis 11: «el rojo no se comprueba y el test del criterio se escribe
# al final con el código a la vista»): un `expect(true)` con el título del criterio pasaba y contaba como prueba.
# `hsdd_fidelidad.py rojo <repo> --fase N` copia los tests ligados a los criterios de la FASE sobre el árbol previo a
# ella (fase-<N-1>-accepted), los ejecuta allí y avisa de los que pasan sin el código de la FASE. Solo avisa.
# Sobre el banco: montana12, criterio REQ-NF-001 AC2 (la junta solo lee, FASE-5). El árbol previo se construye a
# partir del banco: la junta aún puede lo mismo que el encargado y no existe tests/integration/aislamiento.test.js.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'pkill -f "$T/" 2>/dev/null; rm -rf "$T"' EXIT
export HERMES_SDD_HOME="$T/home"; mkdir -p "$HERMES_SDD_HOME"
export HSDD_MUT_CAJA=0
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
F="$ROOT/plugin/hermes-sdd/hsdd_fidelidad.py"; B="$ROOT/tests/fixtures/banco"

M="$T/m12"; cp -R "$B/material-montana12" "$M"
( cd "$M" && npm ci --ignore-scripts --no-audit --no-fund >/dev/null 2>&1 ) || { echo "SKIP: npm ci de montana12 no se pudo hacer (sin red)"; exit 0; }
cd "$M"
git init -q -b main; git config user.email t@t; git config user.name t; git config commit.gpgsign false
printf 'node_modules/\ndata/\ndist/\n.sdd/\n' > .gitignore   # como en los proyectos del arnés
A=src/server/http/autorizar.js; AIS=tests/integration/aislamiento.test.js
cp "$A" "$T/autorizar.js"; cp "$AIS" "$T/aislamiento.test.js"
# árbol previo a la FASE-5: la junta puede lo del encargado y el test de aislamiento aún no existe
python3 - "$A" <<'PY'
import sys, re
p = sys.argv[1]; t = open(p).read()
enc = re.search(r"encargado: (\[[^\]]*\])", t, re.S).group(1)
t = re.sub(r"junta: \[[^\]]*\]", "junta: " + enc[:-1] + ", 'API-001-07']", t)
open(p, "w").write(t)
PY
rm "$AIS"
git add -A; git commit -qm "FASE-4 aceptada"; git tag fase-4-accepted
cp "$T/autorizar.js" "$A"; cp "$T/aislamiento.test.js" "$AIS"
git add -A; git commit -qm "feat: FASE-5, la junta solo lee"

o=$(python3 "$F" rojo "$M" --fase 5 --json 2>&1)
echo "$o" | jq -e '.rojo.base == "fase-4-accepted" and .rojo.ejecutado == true' >/dev/null 2>&1 \
  && ok "rojo de la FASE-5: el árbol previo es fase-4-accepted y los tests corren en él" || bad "base: $o"
echo "$o" | jq -e '[.rojo.vacios[] | select(.req == "REQ-NF-001" and .ac == 2)] | length == 0' >/dev/null 2>&1 \
  && ok "banco tal cual: el test de REQ-NF-001 AC2 falla sin el código de la FASE (rojo comprobado, sin aviso)" || bad "limpio: $o"

# E-01 del banco: el test de REQ-NF-001 AC2 se queda en expect(true)
git apply "$B/parches/sembrados/E-01-expect-true.patch" && git commit -qam "test: E-01" || bad "no aplica E-01"
o=$(python3 "$F" rojo "$M" --fase 5 --json 2>&1)
echo "$o" | jq -e '[.rojo.vacios[] | select(.req == "REQ-NF-001" and .ac == 2)][0]
                   | .grave == false and (.resultado | test("pasa sin el código de la FASE")) and (.tests[0] | test("aislamiento.test.js"))' >/dev/null 2>&1 \
  && ok "con E-01 (expect(true)): REQ-NF-001 AC2 sale como test que pasa sin el código de la FASE, como aviso" || bad "E-01: $o"
echo "$o" | jq -e '[.rojo.vacios[], .rojo.sin_ejecutar[]] | all(.grave == false)' >/dev/null 2>&1 \
  && ok "nada del rojo es grave (entra como aviso)" || bad "graves: $o"
[ -z "$(git status --porcelain)" ] && ok "el repo queda como estaba (el árbol previo es una copia aparte)" || bad "repo sucio: $(git status --porcelain | head -3)"

# un test que también falla en HEAD no es un rojo comprobado (montana8 F2: los e2e no arrancaban en ningún árbol y
# todo contaba como «con rojo»): se dice sin comprobar
git checkout -q HEAD~1 -- "$AIS" && sed -i.bak 's/expect(r.estado).toBe(403);/expect(r.estado).toBe(418);/' "$AIS" && rm -f "$AIS.bak" && git commit -qam "test: AC2 roto"
o=$(python3 "$F" rojo "$M" --fase 5 --json 2>&1)
echo "$o" | jq -e '([.rojo.vacios[], .rojo.sin_ejecutar[]] | map(select(.req == "REQ-NF-001" and .ac == 2)) | .[0].resultado | test("también falla"))
                   and .rojo.con_rojo < .rojo.criterios' >/dev/null 2>&1 \
  && ok "un test que también falla en HEAD no cuenta como rojo: sale sin comprobar («también falla en HEAD»)" || bad "falla en HEAD: $o"

# FASE-0: antes de la FASE no hay app y Playwright no llega a arrancar el servidor; no deja resultados por test, pero el
# fichero falla (taller3 F0: 25 de 29 criterios «sin ejecutar»; montana6 F0: 12 de 13). HEAD sigue siendo el control
python3 - "$ROOT/plugin/hermes-sdd" "$T" <<'PY2' && ok "sin servidor en el árbol previo (FASE-0): los e2e de esos ficheros cuentan como fallo, no como sin ejecutar" || bad "webServer sin arrancar"
import sys, json, pathlib
sys.path.insert(0, sys.argv[1]); import hsdd_fidelidad as F
F._corre = lambda copia, cmd, minutos, env=None: (1, json.dumps({"config": {}, "suites": [], "errors": [
    {"message": "Error: Process from config.webServer was not able to start. Exit code: 1"}], "stats": {"expected": 0}}))
res, err = F._resultados(pathlib.Path(sys.argv[2]), [], ["tests/e2e/criterios.spec.js"])
assert res.get(("criterios.spec.js", "*")) == "falla", (res, err)
PY2

# la puerta lo enseña como aviso leve
python3 - "$ROOT/plugin/hermes-sdd" <<'PY' && ok "revisión de la puerta: «sin rojo» como aviso leve con el criterio" || bad "revisión rojo"
import sys, json, tempfile, pathlib
sys.path.insert(0, sys.argv[1]); import hsdd_revision as R
d = pathlib.Path(tempfile.mkdtemp()); (d / ".sdd" / "hermes").mkdir(parents=True)
(d / ".sdd" / "hermes" / "fidelidad-5.json").write_text(json.dumps({"graves": 0, "rojo": {"base": "fase-4-accepted", "ejecutado": True,
    "criterios": 9, "vacios": [{"req": "REQ-NF-001", "ac": 2, "tests": ["tests/integration/aislamiento.test.js › x"],
    "resultado": "pasa sin el código de la FASE", "grave": False}], "sin_ejecutar": []}}))
av = R._fidelidad(d, "5")
x = [a for a in av if a["codigo"] == "sin-rojo"]
assert x and not x[0]["grave"] and "REQ-NF-001 AC2" in x[0]["texto"] and "fase-4-accepted" in x[0]["texto"], av
PY
exit $fail
