#!/usr/bin/env bash
# E4 — de aviso a bloqueo: los controles nuevos de la Tanda 3 (E1-E3) que dieron 0 falsos rojos sobre montana10-12 sin
# parche dejan de ser un aviso y bloquean (mediciones/tanda-3 en la wiki). Un bloque por control. Sin LLM ni caja, sobre
# copias del banco: el resultado de cada comprobación es el que dio de verdad sobre ese proyecto (medido en E4).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BANCO="$ROOT/tests/fixtures/banco"; TEXTOS="$ROOT/plugin/hermes-sdd/hsdd_textos.py"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
copia() { rm -rf "$T/$1"; cp -R "$BANCO/$1" "$T/$1"; rm -rf "$T/$1/.sdd/hermes/desplegable.json"; mkdir -p "$T/$1/.sdd/hermes"; }
blk() { python3 "$TEXTOS" blockers "$@" 2>/dev/null || echo '[]'; }

# ── E4-despliegue: la app que no arranca como en producción, o que instalada desde cero no deja entrar a nadie, es un
# BLOCKER de la entrega (antes, aviso grave; montana12 tiene además 18 BLOCKER reales de su revisión de código). montana12: el README no dice cómo crear la primera cuenta (M3a: nadie
# puede entrar); montana10 y montana11 arrancan y su README crea la primera cuenta (medido en la caja, 7 s cada uno).
copia material-montana12
cat > "$T/material-montana12/.sdd/hermes/desplegable.json" <<'EOF'
{"ok": true, "fallos": [], "hecho": ["en una copia limpia del commit", "README con cómo arrancarla", "instala sus dependencias (npm ci)", "se construye (npm run build)", "arranca con npm start y responde (HTTP 200)", "escucha fuera de localhost"], "donde": "caja", "segundos": 6,
 "primer_acceso": {"ok": false, "fallos": ["la app tiene cuentas (contraseñas en src/server/app.js) y el README no dice cómo crear la primera cuenta ni con qué se entra la primera vez: instalada desde cero, nadie puede usarla"], "hecho": [], "paso": []}}
EOF
M12="$T/material-montana12"
o=$(blk "$M12" | jq -c '[.[] | select(.origen == "desplegable")]')
jq -e 'length == 1 and (.[0] | .abierto == true and (.id | startswith("IF-DESP-")) and .fichero == "README.md" and (.frase | test("primera cuenta")))' <<< "$o" >/dev/null 2>&1 \
  && ok "E4-despliegue: montana12 sin primer acceso sale como BLOCKER abierto de la entrega (README.md)" || bad "E4-despliegue montana12: $o"
o=$(blk "$M12" 0 | jq -c '[.[] | select(.origen == "desplegable")]')
[ "$o" = "[]" ] && ok "E4-despliegue: en la puerta de una FASE no sale (es del cierre)" || bad "E4-despliegue FASE-0: $o"
t=$(cd "$ROOT/plugin/hermes-sdd" && python3 -c "import sys, json, hsdd_textos as t; b = [x for x in t.blockers(__import__('pathlib').Path(sys.argv[1])) if x.get('origen') == 'desplegable']; print(t._cabeza_blk(b)); print(chr(10).join(t._bloque_blockers(b)))" "$M12" 2>&1)
grep -q "instalada desde cero la app no sirve tal cual" <<< "$t" && grep -q "El arnés ha instalado la app desde cero" <<< "$t" && grep -q "IF-DESP-.*README.md" <<< "$t" && ! grep -q "revisión de código" <<< "$t" \
  && ok "E4-despliegue: la puerta de entrega lo dice con sus palabras (no como un BLOCKER de la revisión de código)" || bad "E4-despliegue texto: $t"
id=$(blk "$M12" | jq -r '[.[] | select(.origen == "desplegable")][0].id')
echo "{\"id\":\"$id\",\"fichero\":\"README.md\",\"decision\":\"asumido\",\"motivo\":\"la cuenta la crea el club a mano\",\"por\":\"Ana\",\"puerta\":\"g1\"}" >> "$M12/acceptance/blockers.jsonl"
o=$(blk "$M12" | jq -c '[.[] | select(.origen == "desplegable")]')
[ "$id" != null ] && [ "$o" = "[]" ] && ok "E4-despliegue: asumido con su motivo en acceptance/blockers.jsonl, deja de salir abierto" || bad "E4-despliegue asumido: $o"
# no arranca como en producción (el taller: solo 127.0.0.1, sin start): BLOCKER sobre package.json
copia material-montana12
echo '{"ok": false, "fallos": ["no hay script start en package.json"], "hecho": [], "donde": "caja", "primer_acceso": {"ok": true, "fallos": [], "paso": ["npm run seed"]}}' > "$T/material-montana12/.sdd/hermes/desplegable.json"
o=$(blk "$T/material-montana12" | jq -c '[.[] | select(.origen == "desplegable")]')
jq -e 'length == 1 and (.[0] | .fichero == "package.json" and (.frase | test("start")))' <<< "$o" >/dev/null 2>&1 \
  && ok "E4-despliegue: la app que no arranca como en producción es BLOCKER (package.json)" || bad "E4-despliegue no desplegable: $o"
# sin caja (ok null) no se sabe: sigue como aviso grave, no bloquea (no es un fallo del proyecto)
echo '{"ok": null, "sin_caja": true, "motivo": "no hay caja", "fallos": [], "hecho": []}' > "$T/material-montana12/.sdd/hermes/desplegable.json"
o=$(blk "$T/material-montana12" | jq -c '[.[] | select(.origen == "desplegable")]')
[ "$o" = "[]" ] && ok "E4-despliegue: sin caja (sin comprobar) no es BLOCKER" || bad "E4-despliegue sin caja: $o"
for p in material-montana10 material-montana11; do
  copia $p
  echo '{"ok": true, "fallos": [], "hecho": ["arranca con npm start y responde (HTTP 200)"], "donde": "caja", "primer_acceso": {"ok": true, "fallos": [], "paso": ["npm run seed"]}}' > "$T/$p/.sdd/hermes/desplegable.json"
  o=$(blk "$T/$p" | jq -c '[.[] | select(.origen == "desplegable")]')
  [ "$o" = "[]" ] && ok "E4-despliegue: $p (arranca y deja entrar) no tiene BLOCKER" || bad "E4-despliegue $p: $o"
done

# ── E4-Q07: la cláusula de un criterio afirmada fuera del test que lo cita (Q-07 de `sdd lint --quotes`, E2) es un error
# del lint, no un aviso: con literal_gate enforce el criterio sale debilitado (weakened) y la puerta no pasa. 0 Q-07 en
# montana6-12, club y taller3 sin parche (E4). Datos: montana12, «nothing changes» de REQ-NF-001 AC2 llevada al test de AC3.
SDD="$ROOT/metodo/scripts/sdd.mjs"
lintq() { (cd "$1" && node "$SDD" lint --quotes --json 2>/dev/null); }
veredicto() { (cd "$1" && node "$SDD" accept --out - 2>/dev/null) | jq -c --arg r "$2" --argjson n "$3" '.requirements[] | select(.id == $r) | [.verdict, (.criteria[] | select(.n == $n) | .state)]'; }
gitea() { (cd "$1" && git init -q && git add -A && git -c user.name=t -c user.email=t@t commit -qm banco && find .sdd/junit evidencias -type f -exec touch {} +) >/dev/null 2>&1; }
for p in material-montana10 material-montana11 material-montana12; do
  o=$(lintq "$BANCO/$p" | jq -c '[.findings[] | select(.code == "Q-07")]')
  [ "$o" = "[]" ] && ok "E4-Q07: $p sin parche no da ningún Q-07" || bad "E4-Q07 $p: $o"
done
copia material-montana12; C7="$T/material-montana12"
python3 - "$C7/tests/integration/aislamiento.test.js" <<'PY2'
import sys
p = sys.argv[1]; s = open(p).read()
bloque = "    // REQ-NF-001 AC2 cláusula: \"nothing changes\"\n    expect(await estadoGuardado()).toBe(antes);\n"
assert s.count(bloque) == 1
s = s.replace(bloque, "")
k = s.index("it('REQ-NF-001 AC3 una socia"); k = s.index("\n", k) + 1
s = s[:k] + "    const antes = await estadoGuardado();\n" + bloque + s[k:]
open(p, "w").write(s)
PY2
gitea "$C7"
o=$(lintq "$C7" | jq -c '[.findings[] | select(.code == "Q-07" and .req == "REQ-NF-001" and .ac == 2) | .severity]')
jq -e 'length >= 1 and all(.[]; . == "error")' <<< "$o" >/dev/null 2>&1 \
  && ok "E4-Q07: la cláusula afirmada en el test de otro criterio es error Q-07" || bad "E4-Q07 severidad: $o"
o=$(veredicto "$C7" REQ-NF-001 2)
jq -e '.[0] != "VERIFIED" and .[1] == "weakened"' <<< "$o" >/dev/null 2>&1 \
  && ok "E4-Q07: sdd accept da REQ-NF-001 AC2 debilitado y el requisito deja de estar VERIFIED (banco: VERIFIED)" || bad "E4-Q07 accept: $o"

# ── E4-Q08: un test de navegador de un criterio que afirma una fecha del calendario mientras la web lee el reloj de
# verdad y nada fija el del navegador (Q-08, E2b) caduca: es error, no aviso, y el criterio sale debilitado. 0 Q-08 en
# montana10-12 sin parche (E4; club, entregado antes, da 33). Datos: montana12 con el patrón de club en su web.
copia material-montana12; C8="$T/material-montana12"
echo "export const hoyDelNavegador = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Madrid' }).format(new Date());" >> "$C8/src/ui/main.js"
gitea "$C8"
o=$(lintq "$C8" | jq -c '[.findings[] | select(.code == "Q-08" and .req == "REQ-F-003" and .ac == 1) | .severity]')
jq -e 'length >= 1 and all(.[]; . == "error")' <<< "$o" >/dev/null 2>&1 \
  && ok "E4-Q08: el recorrido que afirma «2026-12-05» con la web leyendo new Date() es error Q-08" || bad "E4-Q08 severidad: $o"
# en el banco REQ-F-003 sale «unshown» (no trae capturas): el hueco cuenta igual, en literal_gaps del criterio
o=$( (cd "$C8" && node "$SDD" accept --out - 2>/dev/null) | jq -c '[.requirements[] | select(.id == "REQ-F-003") | .criteria[] | select(.n == 1) | .literal_gaps[].code]')
jq -e 'index("Q-08") != null' <<< "$o" >/dev/null 2>&1 \
  && ok "E4-Q08: sdd accept cuenta el Q-08 como hueco de REQ-F-003 AC1 (un Must que pasa sale weakened)" || bad "E4-Q08 accept: $o"

exit $fail
