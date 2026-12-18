#!/usr/bin/env bash
# E3-logica: mutantes de lógica sobre las líneas de src/ que tocó la FASE. Los mutantes de hsdd_fidelidad solo
# cambiaban textos visibles (análisis 11: 0 hallazgos en 302); ninguno tocaba reglas (límites, > frente a >=, guardas
# de permiso o de titular), que es donde estaban el borde de los 30 minutos y el UTC de montana8. Ahora se muta cada
# comparador (borde), cada guarda `if (…) throw/return` (permiso, titular, return temprano) y cada constante numérica
# de esas líneas, se pasan los tests de los criterios de la FASE y se avisa de los que sobreviven. Con tope de tiempo:
# lo que no da tiempo a ejecutar se cuenta y se dice. Solo avisa.
# Sobre el banco: montana12, src/server/servicios/sesiones.js (FASE-0). La caducidad es `> limite` («con exactamente el
# límite sigue viva», Q-spec-auditor-001). El mutante `>=` es el parche sembrado del borde de 30 minutos (P-06, rehecho en
# montana12 en E4); el único test de REQ-F-001 AC6 avanza 31 minutos, así que sobrevive y tiene que salir.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'pkill -f "$T/" 2>/dev/null; rm -rf "$T"' EXIT
export HERMES_SDD_HOME="$T/home"; mkdir -p "$HERMES_SDD_HOME"
export HSDD_MUT_CAJA=0
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
F="$ROOT/plugin/hermes-sdd/hsdd_fidelidad.py"; B="$ROOT/tests/fixtures/banco"
SES="$B/material-montana12/src/server/servicios/sesiones.js"

# 1. qué se muta en una línea (líneas reales del banco)
python3 - "$ROOT/plugin/hermes-sdd" "$SES" "$B/material-montana12/src/server/servicios/prestamos.js" <<'PY' && ok "mutaciones de una línea: comparador (borde), guarda (permiso, titular, return temprano) y constante; nada en textos, comentarios ni flechas" || bad "mutaciones de una línea"
import sys; sys.path.insert(0, sys.argv[1]); import hsdd_fidelidad as F
ses = open(sys.argv[2]).read().split("\n")
l8 = ses[7]; assert "> limite" in l8, l8
m = F._mutaciones_linea(l8)
assert ("comparador", l8.replace("> limite", ">= limite")) in m, m
assert not any("=>=" in n or "=> " not in n for _, n in m), m           # la flecha `(s) =>` no se toca
assert all("con exactamente el límite sigue viva" in n for _, n in m), m  # ni el comentario
g = "      if (!s) return null;"
assert ("guarda", "      if (false) return null;") in F._mutaciones_linea(g), F._mutaciones_linea(g)
pr = open(sys.argv[3]).read().split("\n")
l68, l69 = pr[67], pr[68]   # la guarda de titular de cancelar (P-07 la quita)
assert ("comparador", l68.replace("r.accountId === ctx", "r.accountId !== ctx")) in F._mutaciones_linea(l68), F._mutaciones_linea(l68)
assert ("guarda", l69.replace("if (!reserva)", "if (false)")) in F._mutaciones_linea(l69), F._mutaciones_linea(l69)
c = "  const limite = idleMinutes * 60000;"
assert ("constante", "  const limite = idleMinutes * 60001;") in F._mutaciones_linea(c), F._mutaciones_linea(c)
assert F._mutaciones_linea("  return error('a > b, 3 de 5');") == [], F._mutaciones_linea("  return error('a > b, 3 de 5');")
assert F._mutaciones_linea("  // si x > 30 se cierra") == []
assert F._mutaciones_linea("import { a } from './v2/b.js';") == []
PY

# 2. con tope: lo que no da tiempo se cuenta (ejecución simulada)
python3 - "$ROOT/plugin/hermes-sdd" "$T/sim" <<'PY' && ok "tope de tiempo: los mutantes que no caben salen como «sin ejecutar», contados; los que sobreviven, como aviso con fichero y línea" || bad "tope de tiempo"
import sys, subprocess, pathlib, time
sys.path.insert(0, sys.argv[1]); import hsdd_fidelidad as F
R = pathlib.Path(sys.argv[2]); (R / "src").mkdir(parents=True); (R / "tests").mkdir()
g = lambda *a: subprocess.run(["git", "-C", str(R), *a], check=True, capture_output=True)
g("init", "-q", "-b", "main"); g("config", "user.email", "t@t"); g("config", "user.name", "t"); g("config", "commit.gpgsign", "false")
(R / "src" / "a.js").write_text("export const x = 1;\n"); (R / "tests" / "a.test.js").write_text("it('REQ-F-001 AC1 a', () => {})\n")
g("add", "-A"); g("commit", "-qm", "base"); g("tag", "fase-0-accepted")
(R / "src" / "a.js").write_text("export const x = 1;\nexport const caduca = (a, b) => a > b;\nexport const ok = (s) => { if (!s) throw new Error('no'); return s > 3; };\n")
g("commit", "-qam", "FASE-1")
acc = {"scope": {"requirements": ["REQ-F-001"]}, "requirements": [{"id": "REQ-F-001", "priority": "Must", "criteria": [
    {"n": 1, "tests": [{"file": "tests/a.test.js", "name": "REQ-F-001 AC1 a", "report": ".sdd/junit/fase-1.xml"}]}]}]}
F._corre = lambda copia, cmd, minutos, env=None: (0, "")            # los tests pasan siempre: todo sobrevive
r = F.mutantes_logica(R, R, acc, "fase-0-accepted", minutos=5)
assert r["mutantes"] >= 4 and r["sin_ejecutar"] == 0 and len(r["sobreviven"]) == r["mutantes"], r
s = [x for x in r["sobreviven"] if x["tipo"] == "comparador" and x["linea"] == 2][0]
assert s["fichero"] == "src/a.js" and "a >= b" in s["despues"] and not s["grave"], s
assert not any(x["linea"] == 1 for x in r["sobreviven"]), r       # la línea 1 no la tocó la FASE
assert (R / "src" / "a.js").read_text().count(">=") == 0             # la copia queda como estaba
def lento(copia, cmd, minutos, env=None):
    time.sleep(0.4); return (0, "")
F._corre = lento
(R / ".sdd" / "hermes").mkdir(parents=True, exist_ok=True)
for f in (R / ".sdd" / "hermes").glob("*"): f.unlink()
r = F.mutantes_logica(R, R, acc, "fase-0-accepted", minutos=0.02)
assert r["sin_ejecutar"] > 0 and r["ejecutados"] + r["de_cache"] + r["sin_ejecutar"] == r["mutantes"] and "tope" in r, r
PY

# 2b. E3b-tope: por omisión, 10 min por FASE (decisión del dueño, 16-dic, hasta que E4 mida los minutos por puerta): en
# el código, en la ayuda y en la puerta. Reloj simulado: cada consulta avanza minuto y medio; con 20 min caben los 4 mutantes, con 10 no.
python3 - "$ROOT/plugin/hermes-sdd" "$T/sim" <<'PY' && ok "E3b-tope: tope por omisión de 10 min (código, ayuda y aviso de la puerta)" || bad "E3b-tope"
import sys, os, time, json, pathlib, tempfile
sys.path.insert(0, sys.argv[1]); import hsdd_fidelidad as F, hsdd_revision as V
os.environ.pop("HSDD_MUT_LOGICA_MIN", None)
R = pathlib.Path(sys.argv[2])
for f in (R / ".sdd" / "hermes").glob("*"): f.unlink()
acc = {"scope": {"requirements": ["REQ-F-001"]}, "requirements": [{"id": "REQ-F-001", "priority": "Must", "criteria": [
    {"n": 1, "tests": [{"file": "tests/a.test.js", "name": "REQ-F-001 AC1 a", "report": ".sdd/junit/fase-1.xml"}]}]}]}
F._corre = lambda copia, cmd, minutos, env=None: (0, "")
reloj = [1_000_000.0]
def ahora():
    reloj[0] += 90; return reloj[0]
time.time = ahora
r = F.mutantes_logica(R, R, acc, "fase-0-accepted")
assert r["sin_ejecutar"] > 0 and r["tope"] == 10, r
assert "HSDD_MUT_LOGICA_MIN minutos (10)" in F.mutantes_logica.__doc__, F.mutantes_logica.__doc__
assert "--minutos M" in F.__doc__ and "10 por omisión" in F.__doc__, F.__doc__
d = pathlib.Path(tempfile.mkdtemp()); (d / ".sdd" / "hermes").mkdir(parents=True)
(d / ".sdd" / "hermes" / "fidelidad-0.json").write_text(json.dumps({"graves": 0, "mutantes_logica": r}))
n = [a for a in V._fidelidad(d, "0") if a["codigo"] == "mutantes-logica-sin-ejecutar"]
assert n and "(tope de 10 min" in n[0]["texto"], n
PY

# 3. la puerta lo enseña como aviso leve
python3 - "$ROOT/plugin/hermes-sdd" <<'PY' && ok "revisión de la puerta: mutantes de lógica que sobreviven y los que no se ejecutaron, como avisos leves" || bad "revisión lógica"
import sys, json, tempfile, pathlib
sys.path.insert(0, sys.argv[1]); import hsdd_revision as R
d = pathlib.Path(tempfile.mkdtemp()); (d / ".sdd" / "hermes").mkdir(parents=True)
(d / ".sdd" / "hermes" / "fidelidad-0.json").write_text(json.dumps({"graves": 0, "mutantes_logica": {"base": "x", "mutantes": 9, "ejecutados": 7,
    "de_cache": 0, "muertos": 6, "sin_ejecutar": 2, "tope": 20, "sobreviven": [{"fichero": "src/server/servicios/sesiones.js", "linea": 8,
    "tipo": "comparador", "antes": "a > limite", "despues": "a >= limite", "resultado": "ningún test de los criterios de la FASE lo detecta", "grave": False}]}}))
av = R._fidelidad(d, "0")
s = [a for a in av if a["codigo"] == "mutante-logica"]; n = [a for a in av if a["codigo"] == "mutantes-logica-sin-ejecutar"]
assert s and not s[0]["grave"] and "sesiones.js:8" in s[0]["texto"] and ">= limite" in s[0]["texto"], av
assert n and not n[0]["grave"] and "2 de 9" in n[0]["texto"], av
PY

# 4. el banco de verdad: montana12, FASE-0, sesiones.js (necesita npm y Chromium: el test de REQ-F-001 AC6 es un e2e)
M="$T/m12"; cp -R "$B/material-montana12" "$M"
if ! ( cd "$M" && npm ci --ignore-scripts --no-audit --no-fund >/dev/null 2>&1 ); then echo "salta: el banco (sin red para npm ci)"; exit $fail; fi
if ! ( cd "$M" && node -e "const fs=require('fs');process.exit(fs.existsSync(require('playwright-core').chromium.executablePath())?0:1)" ) 2>/dev/null; then
  echo "salta: el banco (sin Chromium para el e2e de REQ-F-001 AC6)"; exit $fail; fi
cd "$M"
git init -q -b main; git config user.email t@t; git config user.name t; git config commit.gpgsign false
printf 'node_modules/\ndata/\ndist/\n.sdd/\nevidencias/\n' > .gitignore
mv src/server/servicios/sesiones.js "$T/sesiones.js"
git add -A; git commit -qm "antes de la FASE-0: sin sesiones"; git tag previo
mv "$T/sesiones.js" src/server/servicios/sesiones.js
git add -A; git commit -qm "feat: FASE-0, sesiones"
o=$(HSDD_MUT_COPIAS=3 python3 "$F" logica "$M" --fase 0 --base previo --minutos 15 --json 2>&1)
echo "$o" | jq -e '.mutantes_logica.sobreviven | any(.fichero == "src/server/servicios/sesiones.js" and .linea == 8 and .tipo == "comparador"
                   and (.despues | test(">= limite")) and .grave == false)' >/dev/null 2>&1 \
  && ok "montana12 FASE-0: el mutante del borde de 30 minutos (> → >=, el parche sembrado) sobrevive a los tests de REQ-F-001 y sale como aviso" || bad "borde: $o"
echo "$o" | jq -e '.mutantes_logica | .muertos > 0 and .sin_ejecutar == 0 and (.sobreviven | all(.fichero == "src/server/servicios/sesiones.js"))' >/dev/null 2>&1 \
  && ok "… otros mutantes de sesiones.js mueren, ninguno queda sin ejecutar y solo se muta lo que tocó la FASE" || bad "resto: $o"
[ -z "$(git status --porcelain)" ] && ok "el repo queda como estaba (se muta en copias)" || bad "repo sucio: $(git status --porcelain | head -3)"
exit $fail
