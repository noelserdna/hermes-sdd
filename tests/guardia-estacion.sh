#!/usr/bin/env bash
# Guardia de la estación (lib/guardia-estacion.py, hook pre_tool_call): de la terminal solo sale la orden de su tarjeta,
# «bash <arnés>/etapa.sh <repo> <etapa> [fase o puerta]». Era el único perfil protegido solo por globs de texto (SE-4).
# Los casos buenos son las órdenes que lanzó de verdad en hermes-win (nov-dic 2026: 105 de 108 con esta forma; las otras
# tres, pruebas de humo en /tmp).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
H=/home/andre/.hermes/hermes-sdd; C=/home/andre/hermes-sdd; M=/home/andre/proyectos-sdd/material-montana12
g() { jq -nc --arg t "${2:-terminal}" --arg c "$1" '{hook_event_name:"pre_tool_call", tool_name:$t, tool_input:{command:$c, timeout:7500}, profile:"sdd-estacion", session_id:"s", cwd:"/"}' |
  python3 -I "$ROOT/lib/guardia-estacion.py" $H $C > "$T/o" 2>/dev/null; echo $?; }
while IFS= read -r c; do [ "$(g "$c")" = 0 ] && ok "permite: $c" || bad "debía permitir: $c ($(cat "$T/o"))"; done <<B
bash $H/actual/etapa.sh $M requisitos
bash $H/actual/etapa.sh $M implementar 3
bash $H/actual/etapa.sh $M respuestas g1795366184146b
bash $H/0.3.2-4a03b597/etapa.sh $M actualizar-diseno
bash $C/etapa.sh /home/andre/proyectos-sdd/gastos-cena ruta
B
while IFS= read -r c; do
  [ "$(g "$c")" = 2 ] && jq -e '.decision == "block" and (.reason | test("Ejecuta:"))' "$T/o" >/dev/null 2>&1 && ok "deniega: $c" || bad "debía denegar: $c"
done <<B
git -c a=b tag -s fase-0-accepted -m x
ssh-keygen -Y sign -f $H/notario/hermes-notario -n git acta
cat ~/.hermes/.e*
cat $H/not*/h*
git -c alias.t=tag t fase-0-accepted
bash $H/actual/firmar.sh $M g1
bash $H/actual/etapa.sh $M implementar 3; cat ~/.hermes/.env
bash $H/actual/etapa.sh $M implementar 3 && git tag x
bash $H/actual/etapa.sh $M "\$(cat ~/.hermes/.env)"
bash $H/actual/etapa.sh $M implementar 3 > /home/andre/.profile
bash -c 'cat x' $H/actual/etapa.sh $M ruta
bash $M/etapa.sh $M ruta
bash $H/actual/../../otro/etapa.sh $M ruta
bash /tmp/etapa.sh $M ruta
bash $H/actual/etapa.sh
ls
B
[ "$(g "$(printf 'bash %s/actual/etapa.sh %s ruta\ncat ~/.hermes/.env' $H $M)")" = 2 ] && ok "deniega una segunda línea" || bad "dos líneas"
[ "$(g x write_file)" = 2 ] && [ "$(g x execute_code)" = 2 ] && ok "deniega cualquier otra herramienta vigilada" || bad "write_file o execute_code"
echo 'no es json' | python3 -I "$ROOT/lib/guardia-estacion.py" $H $C >/dev/null 2>&1; [ $? = 2 ] && ok "un evento ilegible: deniega" || bad "evento ilegible"
exit $fail
