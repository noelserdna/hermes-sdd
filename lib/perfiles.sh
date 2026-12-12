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
