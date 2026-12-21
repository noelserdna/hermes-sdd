#!/usr/bin/env bash
# El instalador con un HOME temporal y un `hermes` falso: no borra perfiles, solo escribe lo que cambia, no instala con
# trabajo en marcha, un directorio por commit con el enlace «actual» y como mucho 3 versiones.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
export HOME="$T/home"; mkdir -p "$HOME/.hermes"; unset HERMES_SDD_HOME
echo "OPENROUTER_API_KEY=sk-prueba" > "$HOME/.hermes/.env"
mkdir -p "$T/bin"; : > "$T/log"
echo '{"global": {"model": {"default": "anthropic/claude-sonnet"}, "kanban": {"auto_decompose": false}}, "perfiles": {}}' > "$T/conf.json"
echo '{"boards": [{"slug": "demo"}], "tareas": {"demo": []}}' > "$T/kanban.json"
cp "$ROOT/tests/hermes-falso.py" "$T/bin/hermes"; cp "$ROOT/tests/fixtures/banco/produccion/hermes-win-perfiles.json" "$T/perfiles.json"
chmod +x "$T/bin/hermes"; export PATH="$T/bin:$PATH" FALSO="$T"
H="$HOME/.hermes/hermes-sdd"

# 1. primera instalación: perfiles creados, un directorio <versión>-<commit> y el enlace «actual» a él
o=$(bash "$ROOT/instalar.sh" 2>&1); rc=$?
D=$(readlink "$H/actual")
[ $rc -eq 0 ] && [ -d "$D" ] && [ -f "$D/etapa.sh" ] && basename "$D" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+-' && [ ! -d "$D/.git" ] \
  && ok "instala en un directorio por commit ($(basename "$D")) y «actual» apunta a él" || bad "primera: $rc $o"
grep -q "profile create sdd-estacion" "$T/log" && grep -q "profile create sdd-ejecutor" "$T/log" && [ -f "$HOME/.hermes/profiles/sdd-estacion/SOUL.md" ] \
  && ok "crea los perfiles que faltan" || bad "perfiles: $(cat "$T/log")"
[ "$(jq -r '.global.kanban.max_in_progress' "$T/conf.json")" = 1 ] && ok "fija kanban.max_in_progress = 1 (una etapa a la vez)" || bad "max_in_progress"
[ "$(jq -r '.perfiles["sdd-estacion"].timeouts.tools.sequential_call' "$T/conf.json")" = 7500 ] && ok "ajustes del perfil escritos" || bad "ajustes: $(cat "$T/conf.json")"
# CA-7: todas las órdenes del plugin (ORDENES, comandos.py) van delante en el menú de Telegram; /entregar se quedaba fuera
ORD=$(python3 -I -c 'import ast,sys
for n in ast.walk(ast.parse(open(sys.argv[1]).read())):
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ORDENES": print(" ".join(e.elts[0].value for e in n.value.elts))' "$ROOT/plugin/hermes-sdd/comandos.py")
MENU=$(jq -r '.global.platforms.telegram.extra.command_menu.priority // [] | join(" ")' "$T/conf.json")
FALTAN=$(for o in $ORD; do grep -qw "$o" <<< "$MENU" || printf '%s ' "$o"; done)
[ -n "$ORD" ] && [ -z "$FALTAN" ] && ok "el menú de Telegram lleva delante todas las órdenes del plugin ($(wc -w <<< "$ORD" | tr -d ' '))" || bad "órdenes del plugin fuera de la prioridad del menú: ${FALTAN:-no se leyó ORDENES}"

# 2. repetir: no borra ni recrea perfiles, ningún «config set» (cada uno reescanea el perfil) y no toca «actual»
: > "$T/log"; o=$(bash "$ROOT/instalar.sh" 2>&1); rc=$?
[ $rc -eq 0 ] && ! grep -q "profile delete\|profile create" "$T/log" && ! grep -q "config set" "$T/log" && ! grep -q "tools disable" "$T/log" \
  && echo "$o" | grep -q "Ajustes cambiados: 0" && [ "$(readlink "$H/actual")" = "$D" ] \
  && ok "reinstalar lo mismo: ni borra perfiles ni escribe ajustes iguales; «actual» sigue igual" || bad "repetir: $o $(grep -E 'set|profile' "$T/log")"
# H8-pycache: Python deja __pycache__ en la versión en uso (el gateway importa el plugin desde ahí); reinstalar el mismo
# commit creaba otro directorio y pedía reiniciar sin motivo (hermes-win, H3 del 12-dic)
mkdir -p "$D/plugin/hermes-sdd/__pycache__" "$D/metodo/hooks/lib/__pycache__"
echo x > "$D/plugin/hermes-sdd/__pycache__/hsdd_nucleo.cpython-311.pyc"; echo x > "$D/metodo/hooks/lib/__pycache__/secretos.cpython-311.pyc"
o=$(bash "$ROOT/instalar.sh" 2>&1)
[ "$(readlink "$H/actual")" = "$D" ] && [ "$(find "$H" -mindepth 1 -maxdepth 1 -type d -name "$(basename "$D")*" | wc -l | tr -d ' ')" = 1 ] \
  && echo "$o" | grep -q "Nada nuevo que cargar" && ok "reinstalar el mismo commit con __pycache__ en la versión en uso: ni otro directorio ni reinicio" \
  || bad "__pycache__: actual → $(readlink "$H/actual"); $(ls "$H" | tr '\n' ' '); $(echo "$o" | grep -i reinicia)"
# un ajuste distinto: se escribe solo ese
jq '.perfiles["sdd-estacion"].curator.enabled = true' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"
: > "$T/log"; bash "$ROOT/instalar.sh" >/dev/null 2>&1
[ "$(grep -c "config set" "$T/log")" = 1 ] && grep -q "\-p sdd-estacion config set curator.enabled false" "$T/log" \
  && ok "un ajuste cambiado a mano: se corrige solo ese" || bad "un ajuste: $(grep 'config set' "$T/log")"
# kanban.max_in_progress es global (frena tableros que no son del arnés): uno puesto a mano no se pisa
jq '.global.kanban.max_in_progress = 3' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"
: > "$T/log"; o=$(bash "$ROOT/instalar.sh" 2>&1)
[ "$(jq -r '.global.kanban.max_in_progress' "$T/conf.json")" = 3 ] && ! grep -q "config set kanban.max_in_progress" "$T/log" \
  && echo "$o" | grep -q "kanban.max_in_progress = 3 (puesto a mano)" \
  && ok "kanban.max_in_progress puesto a mano: se respeta y se avisa" || bad "max_in_progress a mano: $(grep 'config set' "$T/log") $o"
jq '.global.kanban.max_in_progress = 1' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"

# 2b. SE-1: los perfiles de trabajo no llevan los plugins que Hermes mete en todos (profile create y hermes update). En
#     hermes-win (12-dic) la estación y el ejecutor tenían activo hermes-mobile-app-connector: un toolset más
#     (mobile_device) y hooks en cada llamada. Se aplica en CADA instalación, no solo al crear el perfil
blindado() {  # blindado <perfil>: vacío si lo está; si no, lo que falla
  local c; c=$(jq -c --arg p "$1" '.perfiles[$p]' "$T/conf.json")
  # (hermes-sdd-encargado, la foto del proyecto, solo se admite en los encargados: CA-5)
  jq -r --arg p "$1" '(.plugins.enabled - ["google", "qqbot", "weixin"] - (if $p | startswith("sdd-p-") then ["hermes-sdd-encargado"] else [] end) | select(length > 0) | "plugins fuera de la lista: \(join(" "))"),
    (select(.security.allow_lazy_installs != false) | "allow_lazy_installs no es false"),
    (select((.agent.disabled_toolsets // []) | index("mobile_device") | not) | "mobile_device no está en disabled_toolsets"),
    (select((.agent.disabled_toolsets // []) | index("kanban")) | "¡kanban desactivado!")' <<< "$c"
}
for p in sdd-estacion sdd-ejecutor; do v=$(blindado $p); [ -z "$v" ] && ok "$p nace blindado: sin plugins de más ni instalaciones por su cuenta" || bad "$p recién creado: $(tr '\n' ';' <<< "$v")"; done
v=$(hermes -p sdd-estacion tools list | awk '$2 == "enabled" {print $3}' | tr '\n' ' ')
[ "$v" = "terminal " ] && ok "la estación solo tiene la terminal (el kanban lo pone Hermes en cada tarjeta)" || bad "herramientas de la estación: $v"
# H8-toolsets: alguien enciende después un toolset de Hermes (web, navegador…) en un perfil ya creado: instalar.sh solo los
# apagaba al crearlo, y comprobar-hermes avisaba sin corregir
hermes -p sdd-estacion tools enable web browser >/dev/null; hermes -p sdd-ejecutor tools enable web code_execution >/dev/null
bash "$ROOT/instalar.sh" >/dev/null 2>&1
v=$(hermes -p sdd-estacion tools list | awk '$2 == "enabled" {print $3}' | tr '\n' ' ')
[ "$v" = "terminal " ] && ok "un toolset encendido a mano en la estación: reinstalar lo vuelve a quitar" || bad "estación con toolsets de más tras reinstalar: $v"
v=$(hermes -p sdd-ejecutor tools list | awk '$2 == "enabled" {print $3}' | tr '\n' ' ')
[ "$v" = "terminal file skills todo " ] && ok "y en el ejecutor (se queda con terminal, ficheros, skills y todo)" || bad "ejecutor con toolsets de más tras reinstalar: $v"
: > "$T/log"; o=$(bash "$ROOT/instalar.sh" 2>&1)
echo "$o" | grep -q "Ajustes cambiados: 0" && ok "y repetir no escribe nada" || bad "repetir tras quitar toolsets: $(grep 'config set' "$T/log")"
# un «hermes update» lo vuelve a meter en un perfil que ya existe
for p in sdd-estacion sdd-ejecutor; do
  jq --arg p "$p" '.perfiles[$p].plugins = {enabled: ["google", "hermes-mobile-app-connector", "qqbot", "weixin"], disabled: []} | .perfiles[$p].agent.disabled_toolsets = []
    | .perfiles[$p].security.allow_lazy_installs = true' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"
done
: > "$T/log"; bash "$ROOT/instalar.sh" >/dev/null 2>&1
for p in sdd-estacion sdd-ejecutor; do v=$(blindado $p); [ -z "$v" ] && ok "$p, con los plugins de un «hermes update»: reinstalar lo vuelve a blindar" || bad "$p tras un update: $(tr '\n' ';' <<< "$v")"; done
: > "$T/log"; bash "$ROOT/instalar.sh" >/dev/null 2>&1
grep -q "plugins disable\|config set" "$T/log" && bad "ya blindado, vuelve a escribir: $(grep "plugins disable\|config set" "$T/log")" || ok "ya blindado, no se escribe nada"

# 2b2. SE-4: las órdenes que un perfil no puede lanzar salen de un solo sitio (lib/deny.json) para la estación, el ejecutor y
#      los encargados, con la clave del notario que diga sdd.json, y se reponen en cada instalación
jq -c '{clave_notario}' "$ROOT/tests/fixtures/banco/produccion/hermes-win-aprobaciones.json" > "$H/sdd.json"
for p in sdd-estacion sdd-ejecutor; do
  jq --arg p "$p" --slurpfile a "$ROOT/tests/fixtures/banco/produccion/hermes-win-aprobaciones.json" '.perfiles[$p].approvals.deny = $a[0].deny' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"; done
o=$(bash "$ROOT/instalar.sh" 2>&1); o2=$(bash "$ROOT/instalar.sh" 2>&1)
for p in sdd-estacion sdd-ejecutor; do
  ! echo "$o" | grep -q "$p deja pasar" && jq -e --arg p "$p" '.perfiles[$p].approvals.deny | index("*hermes-sdd/notario*")' "$T/conf.json" >/dev/null \
    && ok "$p con la lista de hermes-win del 12-dic: instalar.sh cierra los huecos" || bad "$p sigue abierto: $(echo "$o" | grep -c "$p deja pasar") órdenes"; done
echo "$o2" | grep -q "Ajustes cambiados: 0" && ok "y repetir no escribe nada" || bad "repetir: $(echo "$o2" | grep Ajustes)"
grep -hE "^[^#]*(DENY=|approvals\.deny)" "$ROOT/instalar.sh" "$ROOT/encargado.sh" | grep -q '\*git push\*' && bad "instalar.sh o encargado.sh llevan su propia lista" || ok "ni instalar.sh ni encargado.sh llevan su propia lista"

# 2b3. SE-4: la guardia de la estación, puesta y aprobada (Hermes salta, sin decir nada, un hook que no está aprobado)
E="$HOME/.hermes/profiles/sdd-estacion"
c=$(jq -r '.perfiles["sdd-estacion"].hooks.pre_tool_call[0] // {} | select(.fail_closed == true and (.matcher | test("terminal"))) | .command' "$T/conf.json")
[ -n "$c" ] && grep -q guardia-estacion.py <<< "$c" && jq -e --arg c "$c" 'any(.approvals[]; .event == "pre_tool_call" and .command == $c)' "$E/shell-hooks-allowlist.json" >/dev/null 2>&1 \
  && ok "la estación lleva su guardia, cerrada si falla y aprobada" || bad "guardia de la estación: «${c}» $(cat "$E/shell-hooks-allowlist.json" 2>/dev/null)"
pasa() { jq -nc --arg c "$1" '{tool_name:"terminal", tool_input:{command:$c}}' | bash -c "$c" >/dev/null 2>&1; echo $?; }
[ -n "$c" ] && [ "$(pasa "bash $H/actual/etapa.sh /r ruta")" = 0 ] && [ "$(pasa "bash $ROOT/etapa.sh /r ruta")" = 0 ] && [ "$(pasa "cat $H/sdd.json")" = 2 ] \
  && ok "tal como queda puesta: deja pasar su etapa (instalada o del repo) y nada más" || bad "la guardia puesta no hace lo suyo"
rm -f "$E/shell-hooks-allowlist.json"; o=$(bash "$ROOT/lib/comprobar-hermes.sh")
echo "$o" | grep -q "^AVISO.*sdd-estacion.*guardia" && ok "comprobar-hermes avisa si la guardia no está aprobada" || bad "guardia sin aprobar, sin aviso"
bash "$ROOT/instalar.sh" >/dev/null 2>&1; o=$(bash "$ROOT/lib/comprobar-hermes.sh"); echo "$o" | grep -q "^AVISO.*guardia" && bad "reinstalar no repone la guardia" || ok "y reinstalar la repone"

# 2b4. SE-8: sin nadie delante, lo que pediría permiso se deniega. Hoy es el valor de fábrica de Hermes, pero «approvals test»
#      no mira estos modos (medido con la 1.0.2: con approve, la estación puede lanzar rm -rf y el test sigue diciendo 2)
for p in sdd-estacion sdd-ejecutor; do
  jq --arg p "$p" '.perfiles[$p].approvals += {cron_mode: "approve", single_query_mode: "approve", unattended_mode: "approve"}' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"; done
o=$(bash "$ROOT/lib/comprobar-hermes.sh"); echo "$o" | grep -q "^AVISO.*sdd-estacion.*single_query_mode" && ok "un modo desatendido en approve: comprobar-hermes lo avisa" || bad "single_query_mode en approve, sin aviso"
bash "$ROOT/instalar.sh" >/dev/null 2>&1
for p in sdd-estacion sdd-ejecutor; do
  [ "$(jq -c --arg p "$p" '.perfiles[$p].approvals | [.cron_mode, .single_query_mode, .unattended_mode]' "$T/conf.json")" = '["deny","deny","deny"]' ] \
    && ok "$p: los tres modos desatendidos, en deny" || bad "$p: modos $(jq -c --arg p "$p" '.perfiles[$p].approvals | del(.deny)' "$T/conf.json")"; done
# escritos en el perfil, no heredados: si un «hermes update» cambia el valor de fábrica, no cambia el del perfil
Y="$HOME/.hermes/profiles/sdd-estacion/config.yaml"; printf 'approvals:\n  deny: []\n' > "$Y"; : > "$T/log"; bash "$ROOT/instalar.sh" >/dev/null 2>&1
[ "$(grep -c -- "-p sdd-estacion config set approvals\..*_mode deny" "$T/log")" = 3 ] && ok "si el deny es solo el de fábrica, lo escribe" || bad "no lo fija: $(grep 'config set' "$T/log")"
printf 'approvals:\n  cron_mode: deny\n  single_query_mode: deny\n  unattended_mode: deny\n' > "$Y"; : > "$T/log"; bash "$ROOT/instalar.sh" >/dev/null 2>&1
grep -q "config set" "$T/log" && bad "ya fijado, vuelve a escribir: $(grep 'config set' "$T/log")" || ok "ya escrito, no se toca"; rm -f "$Y"

# 2c. SE-6: tras un «hermes update» el arnés no cambia, pero lo que usa de Hermes puede haber cambiado: se comprueba en
#     cada instalación, y se dice si la versión no es la probada
o=$(bash "$ROOT/instalar.sh" 2>&1)
echo "$o" | grep -q "Nada nuevo que cargar" && ! echo "$o" | grep -q "este Hermes\|no es la probada\|no está activo\|el perfil sdd" && ok "el Hermes probado: reinstalar no avisa de nada" || bad "avisa con el Hermes probado: $o"
echo "Hermes Agent v1.1.0 (2026.12.1) · stable · local 0123456789ab" > "$T/version"
o=$(bash "$ROOT/instalar.sh" 2>&1)
echo "$o" | grep -q "Nada nuevo que cargar" && echo "$o" | grep -q "v1\.1\.0.*no es la probada.*v1\.0\.2" \
  && ok "un Hermes actualizado, con el mismo arnés: lo avisa" || bad "Hermes actualizado sin aviso: $o"
rm -f "$T/version"

# 3. con trabajo en marcha no instala: una tarjeta de la estación en marcha, o una puerta decidida
jq '.tareas.demo = [{"id":"t_1","title":"Implementar FASE-0","status":"running","assignee":"sdd-estacion"}]' "$T/kanban.json" > "$T/k" && mv "$T/k" "$T/kanban.json"
: > "$T/log"; o=$(bash "$ROOT/instalar.sh" 2>&1) && bad "instala con una etapa en marcha" || {
  echo "$o" | grep -q "No instalo" && echo "$o" | grep -q "demo/t_1" && ! grep -q "config set\|profile" "$T/log" \
    && ok "con una tarjeta en marcha no instala ni toca nada (y dice cuál)" || bad "en marcha: $o"; }
o=$(HERMES_SDD_ESPERA_MAX_S=1 HERMES_SDD_ESPERA_INTERVALO_S=1 bash "$ROOT/instalar.sh" --esperar 2>&1) && bad "--esperar instala" \
  || { echo "$o" | grep -q "tras esperar" && ok "--esperar espera y, si sigue ocupado, no instala" || bad "esperar: $o"; }
# 3b. una tarjeta en «todo» cuya madre está «blocked» no es trabajo en marcha: no puede despacharse. Tablero real de
#     material-montana12 (hermes-win, 25-nov): la de cierre espera a «Mantenimiento», bloqueada desde el 23-nov, y
#     paró dos despliegues. Las «todo» con la madre viva, y las «running»/«ready», siguen parando.
M12='[{"id":"t_d26917c7","title":"PUERTA Etapa parada: implementar FASE-0","status":"blocked","assignee":null},
 {"id":"t_eb131875","title":"Mantenimiento","status":"blocked","assignee":"sdd-estacion"},
 {"id":"t_639c0c16","title":"Cierre: puerta global y entrega (mantenimiento)","status":"todo","assignee":"sdd-estacion","parents":["t_eb131875"]},
 {"id":"t_0a931b8c","title":"PUERTA Preguntas del mantenimiento","status":"blocked","assignee":null},
 {"id":"t_ed1a12ca","title":"PUERTA Mantenimiento","status":"blocked","assignee":null}]'
jq -n --argjson t "$M12" '{boards: [{slug: "material-montana12"}], tareas: {"material-montana12": $t}}' > "$T/kanban.json"
o=$(bash "$ROOT/instalar.sh" 2>&1) && echo "$o" | grep -q "ignoro 1 tarjeta en espera de una bloqueada" \
  && ok "montana12: la «todo» hija de una «blocked» no para la instalación, y lo dice" || bad "todo con madre bloqueada: $o"
# en cadena: la nieta de una bloqueada tampoco puede despacharse
jq --argjson t '{"id":"t_nieta","title":"Después del cierre","status":"todo","assignee":"sdd-estacion","parents":["t_639c0c16"]}' \
  '.tareas["material-montana12"] += [$t]' "$T/kanban.json" > "$T/k" && mv "$T/k" "$T/kanban.json"
o=$(bash "$ROOT/instalar.sh" 2>&1) && echo "$o" | grep -q "ignoro 2 tarjetas en espera de una bloqueada" \
  && ok "la nieta de una bloqueada tampoco para" || bad "nieta: $o"
# con la madre viva (en marcha) la «todo» sí para
jq '(.tareas["material-montana12"][] | select(.id == "t_eb131875") | .status) = "running"' "$T/kanban.json" > "$T/k" && mv "$T/k" "$T/kanban.json"
o=$(bash "$ROOT/instalar.sh" 2>&1) && bad "instala con la madre en marcha: $o" || {
  echo "$o" | grep -q "t_639c0c16" && echo "$o" | grep -q "t_eb131875" && ok "con la madre en marcha, la madre y la hija paran" || bad "madre viva: $o"; }
jq '(.tareas["material-montana12"][] | select(.id == "t_eb131875") | .status) = "ready"' "$T/kanban.json" > "$T/k" && mv "$T/k" "$T/kanban.json"
o=$(bash "$ROOT/instalar.sh" 2>&1) && bad "instala con la madre lista: $o" || {
  echo "$o" | grep -q "t_eb131875.*(ready)" && ok "una «ready» sigue parando" || bad "ready: $o"; }
# sin madres y en «todo» (esperando hueco, no a una bloqueada): para, como siempre
jq '.tareas = {"material-montana12": [{"id":"t_suelta","title":"Implementar FASE-1","status":"todo","assignee":"sdd-estacion"}]}' "$T/kanban.json" > "$T/k" && mv "$T/k" "$T/kanban.json"
o=$(bash "$ROOT/instalar.sh" 2>&1) && bad "instala con una «todo» sin madre: $o" || { echo "$o" | grep -q "t_suelta" && ok "una «todo» sin madre sigue parando" || bad "todo suelta: $o"; }
echo '{"boards": [], "tareas": {}}' > "$T/kanban.json"
mkdir -p "$H/puertas"; echo '{"id":"g1","tipo":"plan","titulo":"Plan","estado":"decidida","repo":"/no/existe"}' > "$H/puertas/g1.json"
o=$(bash "$ROOT/instalar.sh" 2>&1) && bad "instala con una puerta decidida: $o" || { echo "$o" | grep -q "puerta g1" && ok "con una puerta decidida sin firmar no instala" || bad "decidida: $o"; }
o=$(bash "$ROOT/instalar.sh" --forzar 2>&1) && ok "--forzar instala igual" || bad "forzar: $o"
rm -f "$H/puertas/g1.json"

# 4. versiones viejas: se quedan 3 (y nunca se borra la que está en uso)
for i in 1 2 3 4; do mkdir -p "$H/0.0.$i"; touch -t "20200101010$i" "$H/0.0.$i"; done
bash "$ROOT/instalar.sh" >/dev/null 2>&1
n=$(find "$H" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*.[0-9]*' | wc -l | tr -d ' ')
[ "$n" = 3 ] && [ -d "$(readlink "$H/actual")" ] && [ ! -d "$H/0.0.1" ] && ok "purga: quedan 3 versiones y la actual" || bad "purga: $n $(ls "$H")"

# 5. SE-1: los encargados que ya hay: instalar.sh los pone al día, los blinda y lo cuenta (la línea de siempre y lo que quitó)
git init -q -b main "$T/tienda" && git -C "$T/tienda" -c user.name=t -c user.email=t@t commit -q --allow-empty -m inicio
jq -n --arg r "$T/tienda" '{"sdd-p-tienda": $r}' > "$H/encargados.json"
o=$(HERMES_SDD_SIN_TEMA=1 bash "$ROOT/instalar.sh" 2>&1); v=$(blindado sdd-p-tienda)
[ -z "$v" ] && echo "$o" | grep -q "^· Encargado de tienda listo" && echo "$o" | grep -q "sdd-p-tienda: plugin hermes-mobile-app-connector desactivado" \
  && ! echo "$o" | grep -q "sdd-p-tienda deja pasar" && ok "instalar.sh blinda también a los encargados, y lo dice" || bad "encargado en instalar.sh: $v $(echo "$o" | grep -i "encargado\|sdd-p")"

# 6. CA-4: rutas de tema a perfiles que ya no existen (hermes-win, 12-dic: las cuatro de biblioteca, sala, club y
#    material-montana9): el tema queda mudo, Hermes descarta lo que se escribe en él. instalar.sh las quita; no toca la de un
#    encargado que existe ni las que no son del arnés
jq '.global.gateway.profile_routes = ([["biblioteca", "49495"], ["sala", "49524"], ["club", "49680"], ["material-montana9", "50288"], ["tienda", "50300"]]
    | map({name: "encargado-\(.[0])", platform: "telegram", chat_id: "111", thread_id: .[1], profile: "sdd-p-\(.[0])"}))
    + [{name: "ventas", platform: "telegram", chat_id: "222", profile: "ventas"}]' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"
rutas() { jq -r '[.global.gateway.profile_routes[].name] | join(" ")' "$T/conf.json"; }
: > "$T/log"; o=$(HERMES_SDD_SIN_TEMA=1 bash "$ROOT/instalar.sh" 2>&1)
[ "$(rutas)" = "encargado-tienda ventas" ] && ok "instalar.sh quita las rutas de tema a encargados que ya no existen, y solo esas" || bad "rutas tras instalar: $(rutas)"
echo "$o" | grep -q "biblioteca.*material-montana9" && echo "$o" | grep -q "Reinicia el gateway" && ok "dice cuáles y que hay que reiniciar el gateway" || bad "no lo dice: $(tail -3 <<< "$o")"
[ "$(grep -c "config set gateway.profile_routes" "$T/log")" = 1 ] && ok "en una sola escritura" || bad "escrituras: $(grep "config set" "$T/log")"
: > "$T/log"; HERMES_SDD_SIN_TEMA=1 bash "$ROOT/instalar.sh" >/dev/null 2>&1; grep -q "config set" "$T/log" && bad "vuelve a escribir: $(grep "config set" "$T/log")" || ok "sin huérfanas no escribe nada"
# sin ver los perfiles (disco sin montar) no se sabe cuáles sobran: no se toca ninguna
mv "$HOME/.hermes/profiles" "$T/fuera"; jq '.global.gateway.profile_routes[0].profile = "sdd-p-biblioteca"' "$T/conf.json" > "$T/c" && mv "$T/c" "$T/conf.json"
echo '{}' > "$H/encargados.json"; bash "$ROOT/instalar.sh" --sin-estacion >/dev/null 2>&1
[ "$(rutas)" = "encargado-tienda ventas" ] && ok "sin la carpeta de perfiles no quita ninguna ruta" || bad "sin perfiles: $(rutas)"
exit $fail
