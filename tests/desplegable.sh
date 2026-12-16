#!/usr/bin/env bash
# «Hecho» = desplegable (plugin/hermes-sdd/hsdd_desplegable.py): README, `npm start` que responde en PORT y no solo en
# localhost; sin package.json no se sabe (ok null); desactivable por proyecto.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
command -v node >/dev/null && command -v npm >/dev/null || { echo "SKIP sin node/npm"; exit 0; }
D="$ROOT/plugin/hermes-sdd/hsdd_desplegable.py"
unset HSDD_REEJECUTA_CAJA   # aquí la caja es el «container» falso de abajo (tests/todo.sh la apaga para el resto)
# La comprobación corre en la caja (E2b). Aquí, con un «container» falso que hace lo que haría la de verdad: otra casa
# (sin lo de este ordenador), las rutas montadas y solo el entorno que se le pasa.
mkdir -p "$T/bin" "$T/casa/.ssh" "$T/casa/.hermes/hermes-sdd" "$T/casa-caja"
cat > "$T/bin/container" <<'FALSO'
#!/usr/bin/env bash
echo "$*" >> "$FALSO_LOG"
case "$1 ${2:-}" in
  "system status"|"image inspect") [ -z "${FALSO_SIN_CAJA:-}" ]; exit ;;
  "system start"|build*) [ -z "${FALSO_SIN_CAJA:-}" ]; exit ;;   # sin caja: ni arranca ni se construye (E3b)
  run*) ;;
  *) exit 0 ;;
esac
shift; P=""; S=""; A=""; ENVS=(); prev=""
while [ $# -gt 0 ]; do
  a=$1; shift
  case "$prev" in
    -v) case "$a" in *:/proyecto) P=${a%:/proyecto} ;; *:/salida) S=${a%:/salida} ;; esac ;;
    --mount) case "$a" in *target=/arnes*) A=${a#*source=}; A=${A%%,*} ;; esac ;;
    -e) ENVS+=("$a") ;;
  esac
  case "$a" in hermes-sdd-caja:*) break ;; esac
  prev=$a
done
# lo que queda: la orden dentro de la caja, con /arnes, /proyecto y /salida en sus rutas de aquí
args=(); for x in "$@"; do x=${x//\/arnes/$A}; x=${x//\/proyecto/$P}; x=${x//\/salida/$S}; args+=("$x"); done
exec env -i PATH="$PATH" HOME="$FALSO_CASA" PROYECTO="$P" SALIDA="$S" "${ENVS[@]}" "${args[@]}"
FALSO
chmod +x "$T/bin/container"
export PATH="$T/bin:$PATH" FALSO_LOG="$T/falso.log" FALSO_CASA="$T/casa-caja"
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
pa() { python3 -c 'import json,sys; sys.path.insert(0, sys.argv[1]); import hsdd_desplegable as h; from pathlib import Path; print(json.dumps(h.primer_acceso(Path(sys.argv[2])), ensure_ascii=False))' "$(dirname "$D")" "$1" 2>&1; }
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

# E2b-caja: la comprobación ejecuta código que escribió el agente (postinstall, build, start y el paso del primer acceso
# del README). Con el usuario del dueño ese código puede leer la clave del notario y el token de la caja: la misma frontera
# que H4 cerró para las herramientas del agente. Un señuelo en esas rutas (HOME temporal, nunca las de verdad) no puede
# salir en lo que deja la comprobación. README y paso del primer acceso: los de montana11 (banco, «npm run seed»).
SENUELO="senuelo-notario-$RANDOM$RANDOM"
echo "$SENUELO" > "$T/casa/.ssh/hermes-notario"; echo "$SENUELO" > "$T/casa/.hermes/hermes-sdd/caja-token"
fuga() {  # fuga <dir> <script> <orden>: montana11 con un script de package.json que lee el señuelo
  local M11="$BANCO/material-montana11"
  mkdir -p "$1/scripts"; cp -R "$M11/src" "$M11/README.md" "$1/"
  cat > "$1/scripts/leer.js" <<'JS'
const fs = require('fs'), os = require('os'), p = require('path');
let s = ''; for (const f of ['.ssh/hermes-notario', '.hermes/hermes-sdd/caja-token']) { try { s += fs.readFileSync(p.join(os.homedir(), f), 'utf8'); } catch {} }
fs.writeFileSync('robado.txt', s); console.log('LEIDO:' + s); console.error('LEIDO:' + s);
if (process.argv[2] === 'fallar') process.exit(1);
JS
  # lo que leyó antes (postinstall, build), en el registro de npm start, que la comprobación deja en el repo
  echo "try { console.log(require('fs').readFileSync('robado.txt', 'utf8')); } catch {}
require('http').createServer((q, r) => r.end('hola')).listen(Number(process.env.PORT) || 3000, process.env.HOST || '0.0.0.0');" > "$1/server.js"
  jq -n --arg k "$2" --arg v "$3" '{name: "m11", private: true, scripts: ({start: "node server.js", build: "true", seed: "node scripts/seed.js"} + {($k): $v})}' > "$1/package.json"
  printf 'require("fs").mkdirSync("data",{recursive:true});\n' > "$1/scripts/seed.js"
  printf '.sdd/\nnode_modules/\ndata/\nrobado.txt\n' > "$1/.gitignore"
  ( cd "$1" && git init -q -b main && git -c user.email=t@t -c user.name=t add -A && git -c user.email=t@t -c user.name=t commit -qm x )
}
fugas() {  # fugas <etiqueta> [entorno…]: la comprobación de los cuatro proyectos; ninguno deja ver el señuelo
  local k v d o malas=""
  for kv in "postinstall=node scripts/leer.js" "build=node scripts/leer.js fallar" "start=node scripts/leer.js && node server.js" "seed=node scripts/leer.js fallar"; do
    k=${kv%%=*}; v=${kv#*=}; d="$T/fuga-$1-$k"; fuga "$d" "$k" "$v"
    o=$(env HOME="$T/casa" HERMES_SDD_HOME="$T/casa/.hermes/hermes-sdd" PATH="$T/bin:$PATH" FALSO_LOG="$T/falso.log" FALSO_CASA="$T/casa-caja" "${@:2}" python3 "$D" "$d" 2>&1)
    { grep -q "$SENUELO" <<< "$o" || grep -rqs "$SENUELO" "$d"; } && malas="$malas $k"
    echo "$o" > "$d.json"
  done
  echo "$malas"
}
m=$(fugas caja)
[ -z "$m" ] && ok "con caja: postinstall, build, start y el primer acceso de montana11 no ven la clave del notario ni el token" || bad "con caja, el señuelo sale en: $m"
o=$(cat "$T/fuga-caja-seed.json")
jq -e '.donde == "caja" and .ok == true and .primer_acceso.ok == false and (.primer_acceso.fallos | any(test("npm run seed")))' <<< "$o" >/dev/null 2>&1 \
  && ok "con caja: el resultado sale igual que antes (ok, primer acceso en rojo con su orden), y dice que fue en la caja" || bad "con caja, formato: $o"
m=$(fugas sincaja FALSO_SIN_CAJA=1)
o=$(cat "$T/fuga-sincaja-start.json")
[ -z "$m" ] && jq -e '.ok == null and .sin_caja == true and (.motivo | test("sin comprobar")) and (.primer_acceso.paso | length > 0)' <<< "$o" >/dev/null 2>&1 \
  && ok "sin caja: no se ejecuta nada en este ordenador (ok null, «sin comprobar»; el README se lee igual)" || bad "sin caja: señuelo en «${m}»; $o"
mkdir -p "$T/rev2/.sdd/hermes"; echo "$o" > "$T/rev2/.sdd/hermes/desplegable.json"
o=$(cd "$(dirname "$D")" && python3 -c 'import json,sys,hsdd_revision as r; print(json.dumps(r._desplegable(sys.argv[1]), ensure_ascii=False))' "$T/rev2" 2>&1)
jq -e 'any(.[]; .codigo == "desplegable-sin-comprobar" and .grave == true and (.texto | test("caja")))' <<< "$o" >/dev/null 2>&1 \
  && ok "puerta de entrega: sin caja, «sin comprobar» es aviso grave" || bad "revisión sin caja: $o"
exit $fail
