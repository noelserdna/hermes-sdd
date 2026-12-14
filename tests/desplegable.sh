#!/usr/bin/env bash
# «Hecho» = desplegable (plugin/hermes-sdd/hsdd_desplegable.py): README, `npm start` que responde en PORT y no solo en
# localhost; sin package.json no se sabe (ok null); desactivable por proyecto.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
command -v node >/dev/null && command -v npm >/dev/null || { echo "SKIP sin node/npm"; exit 0; }
D="$ROOT/plugin/hermes-sdd/hsdd_desplegable.py"
app() {  # app <dir> <host del listen>
  mkdir -p "$1/.sdd/hermes"
  cat > "$1/server.js" <<JS
require('http').createServer((q, r) => r.end('hola')).listen(Number(process.env.PORT) || 3000, $2);
JS
  echo '{"name":"x","private":true,"scripts":{"start":"node server.js","test":"true"}}' > "$1/package.json"
  printf '# x\n\n    npm install\n    npm start\n' > "$1/README.md"
}
app "$T/bien" "process.env.HOST || '0.0.0.0'"
o=$(python3 "$D" "$T/bien"); URL=$(jq -r .url <<< "$o")
jq -e '.ok == true and (.hecho | any(test("responde")))' <<< "$o" >/dev/null && ok "app que arranca con npm start en PORT y HOST: desplegable" || bad "bien: $o"
if command -v lsof >/dev/null; then
  app "$T/local" "'127.0.0.1'"
  o=$(python3 "$D" "$T/local")
  jq -e '.ok == false and (.fallos | any(test("solo escucha en localhost")))' <<< "$o" >/dev/null && ok "escucha solo en 127.0.0.1: no desplegable" || bad "local: $o"
fi
app "$T/sinreadme" "'0.0.0.0'"; rm "$T/sinreadme/README.md"
o=$(python3 "$D" "$T/sinreadme")
jq -e '.ok == false and (.fallos | any(test("README")))' <<< "$o" >/dev/null && ok "sin README: no desplegable" || bad "readme: $o"
app "$T/dev" "'0.0.0.0'"; echo '{"scripts":{"dev":"vite","test":"vitest"}}' > "$T/dev/package.json"
o=$(python3 "$D" "$T/dev")
jq -e '.ok == false and (.fallos | any(test("no tiene script «start»")))' <<< "$o" >/dev/null && ok "solo «dev»: no desplegable y dice qué scripts hay" || bad "dev: $o"
app "$T/vite" "'0.0.0.0'"; echo '{"scripts":{"start":"vite","test":"vitest"}}' > "$T/vite/package.json"
o=$(python3 "$D" "$T/vite")
jq -e '.ok == false and (.fallos | any(test("servidor de desarrollo")))' <<< "$o" >/dev/null && ok "start = vite (desarrollo): no desplegable" || bad "vite: $o"
mkdir -p "$T/py"; o=$(python3 "$D" "$T/py")
jq -e '.ok == null' <<< "$o" >/dev/null && ok "sin package.json: no se sabe (ok null)" || bad "py: $o"
echo '{"desplegable": false}' > "$T/vite/.sdd/hermes/hermes-sdd.json"; o=$(python3 "$D" "$T/vite")
jq -e '.ok == null and (.motivo | test("desactivada"))' <<< "$o" >/dev/null && ok "desactivable por proyecto" || bad "desactivada: $o"
# nada se queda escuchando: el grupo de npm start se mata al acabar
sleep 1; ! curl -s -m 2 "$URL" >/dev/null && ok "npm start se detiene al acabar (su puerto ya no responde)" || bad "quedó vivo en $URL"
# En un repo git se comprueba en una copia limpia del commit: un build que toca ficheros versionados (taller2: «npm
# install» reescribía package-lock.json) no ensucia el repo, que el notario necesita limpio para firmar
app "$T/git" "process.env.HOST || '0.0.0.0'"
echo '{"name":"x","private":true,"scripts":{"build":"echo tocado >> marcador.txt","start":"node server.js"}}' > "$T/git/package.json"
echo inicio > "$T/git/marcador.txt"; printf '.sdd/\nnode_modules/\n' > "$T/git/.gitignore"   # como en los proyectos del arnés
( cd "$T/git" && git init -q -b main && git -c user.email=t@t -c user.name=t add -A && git -c user.email=t@t -c user.name=t commit -qm x )
o=$(python3 "$D" "$T/git")
jq -e '.ok == true and (.hecho | any(test("copia limpia")))' <<< "$o" >/dev/null && [ -z "$(git -C "$T/git" status --porcelain)" ] \
  && ok "repo git: se comprueba en una copia limpia y el repo queda sin cambios" || bad "copia limpia: $o / $(git -C "$T/git" status --short)"
# el cierre comprueba (y arregla) el arranque ANTES de medir: medir y después cambiar código dejaba caducadas las
# pruebas de la entrega (material-montana3, N24)
CI=$(sed -n '/^  cierre)$/,/;;$/p' "$ROOT/etapa.sh")
d=$(grep -n '^    desplegable' <<< "$CI" | head -1 | cut -d: -f1); g=$(grep -n 'gate_entrega' <<< "$CI" | head -1 | cut -d: -f1)
[ -n "$d" ] && [ -n "$g" ] && [ "$d" -lt "$g" ] && [ "$(grep -c '^ *desplegable' <<< "$CI")" = 1 ] \
  && ok "el cierre comprueba el arranque antes de medir, y una sola vez" || bad "orden del cierre: desplegable $d, gate $g"

# Instalación limpia y primer acceso desde cero (E2): una app con cuentas tiene que decir en el README cómo se crea la
# primera (o cómo se entra la primera vez), y ese paso tiene que funcionar en la copia limpia. montana12 (banco) no lo
# dice: no hay forma de crear al encargado ni a la junta salvo el sembrador de la demo (análisis 11, M3a). Va aparte de
# «ok» (no dispara la pasada de arreglo del cierre) y la puerta de entrega lo enseña como aviso grave.
BANCO="$ROOT/tests/fixtures/banco"
pa() { python3 -c 'import json,sys; sys.path.insert(0, sys.argv[1]); import hsdd_desplegable as h; from pathlib import Path; print(json.dumps(h.primer_acceso(Path(sys.argv[2]), ejecutar=False), ensure_ascii=False))' "$(dirname "$D")" "$1" 2>&1; }
o=$(pa "$BANCO/material-montana12")
jq -e '.ok == false and (.fallos | any(test("primera cuenta")))' <<< "$o" >/dev/null 2>&1 \
  && ok "montana12 (banco): tiene cuentas y el README no dice cómo crear la primera → primer acceso en rojo" || bad "montana12 primer acceso: $o"
for p in material-montana10 material-montana11; do
  o=$(pa "$BANCO/$p")
  jq -e '.ok == true and (.paso | length > 0)' <<< "$o" >/dev/null 2>&1 && ok "$p (banco): el README dice cómo crear la primera cuenta" || bad "$p primer acceso: $o"
done
# en la copia limpia se ejecuta el paso del README; si falla, rojo
cuentas() {  # cuentas <dir> <orden del paso>
  app "$1" "process.env.HOST || '0.0.0.0'"; mkdir -p "$1/src" "$1/scripts"
  echo "export const hash = (contrasena) => 'scrypt:' + contrasena.length;" > "$1/src/cuentas.js"
  printf 'require("fs").mkdirSync("data",{recursive:true});\nif(!process.env.ADMIN_CORREO) process.exit(3);\nrequire("fs").writeFileSync("data/cuentas.json","[1]");\n' > "$1/scripts/alta.js"
  echo '{"name":"x","private":true,"scripts":{"start":"node server.js","alta":"node scripts/alta.js"}}' > "$1/package.json"
  printf '# x\n\n## Arrancar\n\n    npm install\n    npm start\n\n## Primera cuenta del administrador\n\n```bash\n%s\n```\n' "$2" > "$1/README.md"
  printf '.sdd/\nnode_modules/\ndata/\n' > "$1/.gitignore"
  ( cd "$1" && git init -q -b main && git -c user.email=t@t -c user.name=t add -A && git -c user.email=t@t -c user.name=t commit -qm x )
}
cuentas "$T/alta" 'ADMIN_CORREO=ana@club.test npm run alta'
o=$(python3 "$D" "$T/alta")
jq -e '.ok == true and .primer_acceso.ok == true and (.primer_acceso.hecho | any(test("npm run alta")))' <<< "$o" >/dev/null 2>&1 && [ ! -e "$T/alta/data" ] \
  && ok "copia limpia: el paso del README que crea la primera cuenta se ejecuta allí (no en el repo) y funciona" || bad "alta: $o"
cuentas "$T/altamal" 'npm run alta'
o=$(python3 "$D" "$T/altamal")
jq -e '.ok == true and .primer_acceso.ok == false and (.primer_acceso.fallos | any(test("npm run alta")))' <<< "$o" >/dev/null 2>&1 \
  && ok "el paso del README para la primera cuenta falla en la copia limpia → primer acceso en rojo, sin tocar «ok»" || bad "altamal: $o"
# la puerta de entrega lo enseña como aviso grave
RV="$(dirname "$D")/hsdd_revision.py"; mkdir -p "$T/rev/.sdd/hermes"
echo '{"ok": true, "fallos": [], "hecho": [], "primer_acceso": {"ok": false, "fallos": ["la app tiene cuentas y el README no dice cómo crear la primera cuenta"]}}' > "$T/rev/.sdd/hermes/desplegable.json"
o=$(cd "$(dirname "$D")" && python3 -c 'import json,sys,hsdd_revision as r; print(json.dumps(r._desplegable(sys.argv[1]), ensure_ascii=False))' "$T/rev" 2>&1)
jq -e 'any(.[]; .codigo == "sin-primer-acceso" and .grave == true)' <<< "$o" >/dev/null 2>&1 \
  && ok "puerta de entrega: sin primer acceso desde cero es aviso grave" || bad "revisión: $o"
exit $fail
