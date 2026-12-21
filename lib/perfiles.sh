# Perfiles de trabajo blindados (SE-1): qué puede llevar un perfil del arnés (sdd-estacion, sdd-ejecutor, sdd-p-*).
# `hermes update` y `hermes profile create` meten en todos los perfiles los plugins «default» del catálogo de Hermes;
# hermes-mobile-app-connector añadió así el toolset mobile_device y hooks en cada llamada a los tres. Lo aplican
# instalar.sh y encargado.sh en cada ejecución, y lo comprueba lib/comprobar-hermes.sh. Se carga con «.»; blindar
# necesita `poner` (lib/comun.sh).

# Los plugins que pueden estar activos. Los tres vienen con Hermes 1.0.2 y no añaden herramientas ni hooks: un
# proveedor de modelos (google: hace falta si el modelo es Gemini) y dos mensajerías que sin sus claves no hacen nada.
PLUGINS_PERFIL="google qqbot weixin"
PLUGIN_ENCARGADO="hermes-sdd-encargado"   # solo en los sdd-p-*: la foto del proyecto en su prompt (encargado/plugin)
# Los toolsets que ponen los plugins: fuera aunque un plugin vuelva a activarse (Hermes los resta al final). Nunca
# «kanban»: en la estación dejaría al worker sin kanban_complete ni kanban_block.
TOOLSETS_PLUGIN="mobile_device a2a"
# Los toolsets de Hermes (1.0.2) que cada perfil de trabajo no usa. Van en agent.disabled_toolsets en CADA instalación, no
# solo al crear el perfil con «tools disable»: si alguien enciende uno después (o un update cambia lo de fábrica), Hermes
# lo sigue restando (toolsets.py: platform_toolsets menos agent.disabled_toolsets). Uno nuevo de una versión futura no
# está aquí: lo avisa comprobar-hermes. «kanban» tampoco en el ejecutor (la regla de arriba): se lo apaga al crearlo
QUITAR_ESTACION="web browser file code_execution vision video image_gen video_gen x_search tts stt skills todo memory
  context_engine session_search connections clarify delegation cronjob computer_use"
QUITAR_EJECUTOR="web browser code_execution vision video image_gen video_gen x_search tts stt memory context_engine
  session_search connections clarify delegation cronjob computer_use"

plugins_de_mas() {  # plugins_de_mas <perfil>: los activos que no están en la lista, uno por línea
  local activos lista=$PLUGINS_PERFIL; case "$1" in sdd-p-*) lista="$lista $PLUGIN_ENCARGADO" ;; esac
  activos=$(hermes -p "$1" config get plugins.enabled --json 2>/dev/null | tail -1 || true)
  jq -r --arg l "$lista" 'if type == "array" then .[] | select(. as $x | $l | split(" ") | index($x) | not) else empty end' <<< "$activos" 2>/dev/null || true
}

herramientas_de() {  # herramientas_de <perfil>: los toolsets activos en la plataforma cli (la de los workers), uno por línea
  hermes -p "$1" tools list 2>/dev/null | awk '$2 == "enabled" {print $3}' || true
}

# Sin nadie delante (una tarjeta, un cron, un aviso), lo que pediría permiso se deniega (SE-8). Es el valor de fábrica de
# la 1.0.2, pero va escrito en el perfil para que un update no lo cambie. No toca a `hermes -z` (el ejecutor), que lo
# aprueba todo: ahí solo valen approvals.deny y la guardia
MODOS_DESATENDIDOS="cron_mode single_query_mode unattended_mode"
modos_deny() {  # modos_deny <perfil>
  local m y="$HOME/.hermes/profiles/$1/config.yaml"
  for m in $MODOS_DESATENDIDOS; do
    # «config get» da también lo heredado: si hay fichero y no lo dice, se escribe aunque el valor sea el mismo
    if [ -f "$y" ] && ! grep -qE "^ +$m: *['\"]?deny['\"]? *$" "$y"; then hermes -p "$1" config set "approvals.$m" deny >/dev/null; CAMBIOS=$((CAMBIOS + 1))
    else poner "$1" "approvals.$m" deny; fi
  done
}
modos_abiertos() {  # modos_abiertos <perfil>: los que no están en deny, en una línea
  hermes -p "$1" config get approvals --json 2>/dev/null | tail -1 |
    jq -r --arg m "$MODOS_DESATENDIDOS" '. as $a | [$m | split(" ")[] | select((($a // {})[.] // "deny") != "deny")] | join(" ")' 2>/dev/null || true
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
  modos_deny "$p"
}

# La guardia de un perfil: un hook pre_tool_call cerrado si falla. Hermes solo ejecuta un hook de shell aprobado (si no,
# lo salta con un aviso en el log): se aprueba aquí, para ese perfil y esa orden, una vez
guardia() {  # guardia <perfil> <orden>
  local f="$HOME/.hermes/profiles/$1/shell-hooks-allowlist.json"
  poner "$1" hooks.pre_tool_call "$(jq -nc --arg c "$2" '[{matcher: "terminal|read_file|search_files|write_file|patch|execute_code", command: $c, timeout: 10, fail_closed: true}]')"
  jq -e --arg c "$2" 'any(.approvals[]?; .command == $c)' "$f" >/dev/null 2>&1 ||
    jq -n --arg c "$2" --arg t "$(date -u +%Y-%m-%dT%H:%M:%SZ)" '{approvals: [{event: "pre_tool_call", command: $c, approved_at: $t}]}' > "$f"
}
guardia_puesta() {  # guardia_puesta <perfil>: 0 si tiene guardia, cerrada si falla y aprobada
  local c; c=$(hermes -p "$1" config get hooks.pre_tool_call --json 2>/dev/null | tail -1 | jq -r '[.[]? | select(.fail_closed == true)][0].command // empty' 2>/dev/null)
  [ -n "$c" ] && jq -e --arg c "$c" 'any(.approvals[]?; .event == "pre_tool_call" and .command == $c)' "$HOME/.hermes/profiles/$1/shell-hooks-allowlist.json" >/dev/null 2>&1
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
