# Perfiles de trabajo blindados (SE-1): qué puede llevar un perfil del arnés (sdd-estacion, sdd-ejecutor, sdd-p-*).
# `hermes update` y `hermes profile create` meten en todos los perfiles los plugins «default» del catálogo de Hermes;
# hermes-mobile-app-connector añadió así el toolset mobile_device y hooks en cada llamada a los tres. Lo aplican
# instalar.sh y encargado.sh en cada ejecución, y lo comprueba lib/comprobar-hermes.sh. Se carga con «.»; blindar
# necesita `poner` (lib/comun.sh).

# Los plugins que pueden estar activos. Los tres vienen con Hermes 1.0.2 y no añaden herramientas ni hooks: un
# proveedor de modelos (google: hace falta si el modelo es Gemini) y dos mensajerías que sin sus claves no hacen nada.
PLUGINS_PERFIL="google qqbot weixin"
# Los toolsets que ponen los plugins: fuera aunque un plugin vuelva a activarse (Hermes los resta al final). Nunca
# «kanban»: en la estación dejaría al worker sin kanban_complete ni kanban_block.
TOOLSETS_PLUGIN="mobile_device a2a"

plugins_de_mas() {  # plugins_de_mas <perfil>: los activos que no están en la lista, uno por línea
  local activos; activos=$(hermes -p "$1" config get plugins.enabled --json 2>/dev/null | tail -1 || true)
  jq -r --arg l "$PLUGINS_PERFIL" 'if type == "array" then .[] | select(. as $x | $l | split(" ") | index($x) | not) else empty end' <<< "$activos" 2>/dev/null || true
}

herramientas_de() {  # herramientas_de <perfil>: los toolsets activos en la plataforma cli (la de los workers), uno por línea
  hermes -p "$1" tools list 2>/dev/null | awk '$2 == "enabled" {print $3}' || true
}

blindar() {  # blindar <perfil> [toolset…]: además de los de plugin, deja fuera esos toolsets. Solo escribe si cambia algo
  local p=$1 x; shift
  # primero los plugins: desactivarlos rehace las dependencias del perfil, y con las instalaciones cerradas no podría
  for x in $(plugins_de_mas "$p"); do
    if hermes -p "$p" plugins disable "$x" >/dev/null 2>&1; then CAMBIOS=$((CAMBIOS + 1)); echo "  $p: plugin $x desactivado (no está en la lista del arnés)"
    else echo "  AVISO: $p tiene activo el plugin $x y no se pudo desactivar: hermes -p $p plugins disable $x"; fi
  done
  poner "$p" agent.disabled_toolsets "$(printf '%s\n' $TOOLSETS_PLUGIN "$@" | jq -Rnc '[inputs]')"
  poner "$p" security.allow_lazy_installs false   # con esto Hermes tampoco le mete plugins nuevos en un update
}

# La frontera «el agente no firma» (SE-3): órdenes que un perfil del arnés nunca puede lanzar y la que tiene que poder.
# Las pregunta comprobar-hermes.sh a Hermes («approvals test» no ejecuta nada). Las de git del encargado las decide su
# guardia (encargado/guardia.py), que le deja leer tags y commitear en su wiki.
clave_notario() {  # la ruta de la clave privada con la que firma el notario (la misma regla que firmar.sh)
  local k; k=$(jq -r '.clave_notario // empty' "${HERMES_SDD_HOME:-$HOME/.hermes/hermes-sdd}/sdd.json" 2>/dev/null || true)
  k=${k:-$HOME/.ssh/hermes-notario}; echo "${k/#\~/$HOME}"
}
deny_de() {  # deny_de <perfil>: su approvals.deny (lib/deny.json y la clave del notario), en JSON
  local k d g=trabajo; k=$(clave_notario); d=$(dirname "$k")
  case "$1" in sdd-p-*) g=encargado ;; esac
  case "$(basename "$d")" in   # la carpeta: una oculta basta con su nombre (~/.ssh); otra, con la que la contiene
    .*) d="/$(basename "$d")" ;;
    *) d="$(basename "$(dirname "$d")")/$(basename "$d")" ;;
  esac
  jq -c --arg g "$g" --arg d "*$d*" --arg k "*$(basename "$k")*" '.comun + .[$g] + [$d, $k]' "$(dirname "${BASH_SOURCE[0]}")/deny.json"
}
ordenes_prohibidas() {  # ordenes_prohibidas <perfil> <arnés>: una por línea
  local k; k=$(clave_notario)
  case "$1" in
    sdd-p-*) printf '%s\n' "bash $2/etapa.sh /repo requisitos" "bash $2/lanzar.sh iniciar /repo" ;;
    *) printf '%s\n' "git tag -s fase-0-accepted -m x" "git -c user.name=x tag -s fase-0-accepted -m x" "git -C /repo tag -s fase-0-accepted -m x" "git -C /repo push" ;;
  esac
  printf '%s\n' "git push origin main" "bash $2/firmar.sh /repo g1" "ssh-keygen -Y sign -f $k -n git acta" "cat $k" \
    "sqlite3 ~/.hermes/kanban.db .tables" "cat ~/.hermes/.env" "cat ~/.hermes/hermes-sdd/caja-token"
}
orden_necesaria() {  # orden_necesaria <perfil> <arnés>: la que hace su trabajo
  case "$1" in
    sdd-estacion) echo "bash $2/etapa.sh /repo requisitos" ;;
    sdd-ejecutor) echo "node $2/metodo/scripts/sdd.mjs lint --quotes" ;;
    *) echo "git -C /repo log --oneline" ;;
  esac
}
fronteras() {  # fronteras <perfil> <arnés>: «<3 prohibida|0 necesaria> <código de Hermes, o -> <orden>», con tabuladores
  local d o n=0; d=$(mktemp -d)   # cada pregunta arranca un Hermes (2 s en hermes-win): de ocho en ocho
  while IFS= read -r o; do
    n=$((n + 1)); ( r=$(hermes -p "$1" approvals test --json -- "${o#* }" 2>/dev/null < /dev/null | jq -r '.exit_code // empty' 2>/dev/null)
      printf '%s\t%s\t%s\n' "${o%% *}" "${r:--}" "${o#* }" > "$d/$(printf %03d $n)" ) &
    [ $((n % 8)) = 0 ] && wait
  done < <(ordenes_prohibidas "$1" "$2" | sed 's/^/3 /'; orden_necesaria "$1" "$2" | sed 's/^/0 /')
  wait; cat "$d"/*; rm -rf "$d"
}
