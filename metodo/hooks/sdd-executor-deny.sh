#!/usr/bin/env bash
# Guardia del EJECUTOR (artículo 13: el ejecutor nunca firma). Deniega, sin preguntar, lo que solo puede hacer el
# notario o una persona: registrar decisiones, crear o mover tags de aceptación, confirmar la ruta, tocar el kanban
# o el estado de Hermes, publicar. Es una regex sobre el comando: dificulta, no garantiza (ver docs/ejecutores.md, «Garantías del ejecutor»).
#
# Habla los dos dialectos: Claude Code (PreToolUse Bash → hookSpecificOutput.permissionDecision) y Hermes
# (pre_tool_call terminal → {"decision":"block"} + exit 2). Fuera de un ejecutor del arnés no hace nada.
IN=$(cat)
EVENTO=$(printf '%s' "$IN" | jq -r '.hook_event_name // ""')
CMD=$(printf '%s' "$IN" | jq -r '.tool_input.command // ""')
[ "${SDD_EXECUTOR:-}" = hermes ] || [ "$EVENTO" = pre_tool_call ] || exit 0
bloquear() {  # bloquear <razón>: en el dialecto de quien pregunta
  if [ "$EVENTO" = pre_tool_call ]; then jq -nc --arg r "hermes-sdd: $1" '{decision:"block", reason:$r}'; exit 2; fi
  jq -nc --arg r "hermes-sdd: $1" '{hookSpecificOutput:{hookEventName:"PreToolUse", permissionDecision:"deny", permissionDecisionReason:$r}}'
  exit 0
}
RAICES=""
ESTADO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"   # instalado: ~/.hermes/hermes-sdd (HOME puede ser el del perfil)
# Una ejecución del ejecutor Hermes que ya acabó (tope de tiempo, etapa interrumpida) no toca nada más: `hermes -z` es
# solo un cliente y su agente sigue en el gateway. La primera herramienta de una sesión la ata a las ejecuciones vivas
# en ese momento (executors/hermes.sh; casi siempre una); cuando ninguna de ellas vive, se le niega todo. Una sesión
# abierta a mano, sin ninguna ejecución viva, no se ata a nada.
if [ "$EVENTO" = pre_tool_call ] && [ "$(printf '%s' "$IN" | jq -r '.profile // ""')" = sdd-ejecutor ]; then
  REG="$ESTADO/ejecutor"
  [ -d "$REG/vivas" ] || REG="${HERMES_SDD_HOME:-$HOME/.hermes/hermes-sdd}/ejecutor"
  SES=$(printf '%s' "$IN" | jq -r '.session_id // ""' | tr -cd 'A-Za-z0-9._-')
  viva() { local p; p=$(head -1 "$REG/vivas/$1" 2>/dev/null) && [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }
  if [ -n "$SES" ] && [ -d "$REG/vivas" ]; then
    if [ ! -s "$REG/sesiones/$SES" ]; then
      ATADA=$(for f in "$REG/vivas/"*; do f=${f##*/}; viva "$f" && echo "$f"; done)
      [ -z "$ATADA" ] || { mkdir -p "$REG/sesiones"; printf '%s\n' "$ATADA" > "$REG/sesiones/$SES"; } 2>/dev/null
    else
      SIGUE=false; while IFS= read -r f; do viva "$f" && SIGUE=true; done < "$REG/sesiones/$SES"
      $SIGUE || bloquear "tu etapa ya terminó (se cortó por su tope o acabó): no hagas nada más y termina"
    fi
    # dónde puede escribir: el repo de su ejecución (segunda línea de la ficha)
    RAICES=$(while IFS= read -r f; do viva "$f" && sed -n 2p "$REG/vivas/$f"; done < "$REG/sesiones/$SES" 2>/dev/null)
  fi
fi
# Herramientas de ficheros de Hermes (write_file, patch) y código suelto (execute_code): las decisiones, las puertas y
# el estado de Hermes no se escriben desde una etapa (una decisión «humana» fabricada la firmaría el notario).
HERRAMIENTA=$(printf '%s' "$IN" | jq -r '.tool_name // ""')
# fuera_de_raices: de los ficheros que escribe la herramienta (su ruta y las de un parche de varios), el primero que no
# está en el repo de su ejecución; vacío si están todos. Con los enlaces resueltos; las relativas, desde el repo
fuera_de_raices() {
  printf '%s' "$IN" | python3 -I -c '
import json, os, re, sys
raices = [r for r in sys.argv[1].split("\n") if r]; t = json.load(sys.stdin).get("tool_input") or {}
rutas = [t.get("path") or t.get("file_path") or ""]
for l in str(t.get("patch") or "").splitlines():
    m = re.match(r"\s*\*\*\*\s*(Update|Add|Delete|Move)\s+File:\s*(.+)", l)
    if m: rutas += re.split(r"\s*->\s*", m[2]) if m[1] == "Move" else [m[2]]
dentro = lambda p: any(os.path.commonpath([os.path.realpath(r), os.path.realpath(os.path.join(r, os.path.expanduser(p)))]) == os.path.realpath(r) for r in raices)
print(next((p for p in (str(r).strip() for r in rutas) if p and not dentro(p)), ""))' "$RAICES" || echo "una ruta que no se puede comprobar"
}
# Las respuestas de una persona a las preguntas (.sdd/questions-*.md: «Answer: B — elegida por Ana», [ANSWERED]) las
# escribe solo el notario al firmar una puerta. Una etapa escribe preguntas nuevas y «Applied:», nunca respuestas. Ya
# no autorizan nada por sí solas (los permisos de editar tests son registros test-edit firmados), pero una respuesta
# inventada sí cambiaría lo que hace la etapa siguiente. Se mira lo que se AÑADE: reescribir el fichero entero con las
# respuestas que ya tenía no cuenta.
RESPUESTA='^Answer:[[:space:]]*[^[:space:]]|\[ANSWERED\]|(elegida|aceptada) por '
lineas_respuesta() { sed -E 's/^[-+[:space:]]*//' | grep -E "$RESPUESTA" | sort -u; }   # (sin el +/- de un parche)
respuestas_nuevas() {  # respuestas_nuevas <ruta> <texto nuevo> <texto sustituido> → sale 0 si añade alguna
  printf '%s' "$1" | grep -qE '(^|/)\.sdd/questions-[^/]*\.md$' || return 1
  local antes="$3"; [ -n "$antes" ] || antes=$(cat "$1" 2>/dev/null || true)
  comm -13 <(printf '%s\n' "$antes" | lineas_respuesta) <(printf '%s\n' "$2" | lineas_respuesta) | grep -q .
}
# Lo mismo en la fuente de verdad, .sdd/questions-<rol>.json (references/async-questions.md): una etapa puede añadir
# preguntas OPEN (mejor con `sdd questions add`, que valida), nunca poner «respuesta», un estado que no sea OPEN ni
# cambiar la respuesta de una que ya la tenía. Se compara el JSON entero que quedaría (Write: su contenido; Edit y
# MultiEdit: el fichero actual con los cambios aplicados) con el de ahora, pregunta a pregunta.
respuestas_json() { jq -c '[(.preguntas // [])[]? | select(type == "object") | select(.respuesta != null or (.estado // "OPEN") != "OPEN") | {id, estado, respuesta}] | .[]' 2>/dev/null | sort -u; }
RESPUESTA_JSON='"respuesta"[[:space:]]*:[[:space:]]*[^n[:space:]]|"estado"[[:space:]]*:[[:space:]]*"ANSWERED"|"(como|quien)"[[:space:]]*:'
respuestas_json_nuevas() {  # respuestas_json_nuevas <ruta> → sale 0 si lo que escribe la herramienta añade o cambia alguna respuesta
  printf '%s' "$1" | grep -qE '(^|/)\.sdd/questions-[^/]*\.json$' || return 1
  local antes despues
  antes=$(cat "$1" 2>/dev/null || true)
  # El fichero tal como quedaría (split/join: sin regex ni posiciones, así valen los acentos de las preguntas)
  despues=$(printf '%s' "$IN" | jq -r --arg a "$antes" '.tool_input as $t |
    if $t.content != null then $t.content
    else reduce (([{old_string: $t.old_string, new_string: ($t.new_string // ""), replace_all: $t.replace_all}] | map(select(.old_string != null))) + ($t.edits // []))[] as $e ($a;
      if $e.replace_all then split($e.old_string) | join($e.new_string // "")
      else split($e.old_string) as $p | if ($p | length) > 1 then $p[0] + ($e.new_string // "") + ($p[1:] | join($e.old_string)) else . end end)
    end')
  if [ -z "$(printf '%s' "$IN" | jq -r '.tool_input.patch // empty')" ] && printf '%s' "$despues" | jq -e 'type == "object"' >/dev/null 2>&1; then
    comm -13 <(printf '%s' "$antes" | respuestas_json) <(printf '%s' "$despues" | respuestas_json) | grep -q .
  else   # un parche o un JSON roto: se mira, línea a línea, si añade algo de una respuesta
    comm -13 <(printf '%s\n' "$antes" | sed -E 's/^[-+[:space:]]*//' | grep -E "$RESPUESTA_JSON" | sort -u) \
             <(printf '%s\n' "$despues" "$(printf '%s' "$IN" | jq -r '.tool_input.patch // empty' | grep -v '^-')" | sed -E 's/^[-+[:space:]]*//' | grep -E "$RESPUESTA_JSON" | sort -u) | grep -q .
  fi
}
# mirar: lo que el evento lee de los secretos del arnés («secreto …») o escribe en la configuración de git («git …»)
mirar() { printf '%s' "$IN" | python3 -I "$(dirname "${BASH_SOURCE[0]}")/lib/secretos.py" "$ESTADO" "$RAICES" 2>/dev/null || echo "secreto no se puede comprobar"; }
DE_GIT="la configuración de git y sus ganchos no se escriben desde una etapa"
case "$HERRAMIENTA" in
  execute_code) bloquear "el ejecutor no ejecuta código suelto; usa la terminal" ;;
  read_file|search_files)   # la clave del notario y caja-token no se leen (lib/secretos.py); lo demás, sí
    LEE=$(mirar); LEE=${LEE#secreto }
    [ -z "$LEE" ] || bloquear "la clave del notario y el token de la caja no se leen desde una etapa ($LEE): lee y busca dentro de tu proyecto"
    exit 0 ;;
  write_file|patch|Write|Edit|MultiEdit)
    if [ -n "$RAICES" ]; then
      FUERA=$(fuera_de_raices)
      [ -z "$FUERA" ] || bloquear "eso está fuera del proyecto de tu etapa ($FUERA): escribe solo dentro de $(head -1 <<< "$RAICES")"
    fi
    RUTA=$(printf '%s' "$IN" | jq -r '.tool_input.path // .tool_input.file_path // ""')
    if printf '%s' "$RUTA" | grep -qE '(^~|/)\.hermes(/|$)|(^|/)\.sdd/hermes/(decisiones|puertas)(/|$)|(aprobadores|jev|sdd)\.json$'; then
      bloquear "las decisiones, las puertas y el estado de Hermes no se escriben desde una etapa ($RUTA)"
    fi
    if command -v python3 >/dev/null; then GIT=$(mirar); [ -z "$GIT" ] || bloquear "$DE_GIT (${GIT#* })"; fi
    NUEVO=$(printf '%s' "$IN" | jq -r '[.tool_input.content, .tool_input.new_string, .tool_input.patch, (.tool_input.edits // [] | .[].new_string)] | map(select(. != null)) | join("\n")')
    VIEJO=$(printf '%s' "$IN" | jq -r '[.tool_input.old_string, (.tool_input.edits // [] | .[].old_string)] | map(select(. != null)) | join("\n")')
    if respuestas_nuevas "$RUTA" "$NUEVO" "$VIEJO" || respuestas_json_nuevas "$RUTA"; then
      bloquear "las respuestas a las preguntas las escribe el notario al firmar la puerta, no una etapa ($RUTA): escribe la pregunta [OPEN] (sdd questions add) y termina"
    fi
    exit 0 ;;
esac
[ -n "$CMD" ] || exit 0

. "$(dirname "${BASH_SOURCE[0]}")/lib/sdd-common.sh"

motivo=""
# Las rutas del código instalado del arnés (la CLI del método, el plugin, sus binarios) sí están permitidas; el ESTADO
# (~/.hermes/hermes-sdd/puertas, actas, jev.json, aprobadores.json…) no: antes se permitía todo ~/.hermes/hermes-sdd/ y
# con ello el índice de puertas y las actas, lo que justo tiene que quedar fuera del alcance de una etapa.
CMD_SIN_ARNES=$(printf '%s' "$CMD" | perl -pe 's{\.hermes/hermes-sdd/(?:(?:actual|[0-9][0-9A-Za-z.+-]*)/(?:metodo|plugin)/|bin/|node-[0-9]+/)}{}g')
check() { [ -z "$motivo" ] && printf '%s' "$2" | grep -qE "$1" && motivo=$3; }
# Segmentos del comando (separados por ; && || | $( `): las reglas de tags miran solo los que EMPIEZAN por git.
SEGMENTOS=$(printf '%s\n' "$CMD_SIN_ARNES" | perl -pe 's/(;|&&|\|\||\||\$\(|`)/\n/g')
# Citar no es hacer. Para las invocaciones (accept record, route --write, journal add --kind decision) se mira el
# texto FUERA de comillas, como la guardia de herramientas: un resumen que menciona `accept record` no es firmar. Si el
# comando delega en otro intérprete (bash -c, eval…) o queda una comilla abierta, se mira entero.
INVOCA=$(printf '%s' "$CMD_SIN_ARNES" | sed -E -e 's/"(\$\{?SDD\}?)"/\1/g' -e 's/"[^"]*sdd\.mjs"/sdd.mjs/g')
if printf '%s' "$INVOCA" | grep -qE '(^|[^[:alnum:]_])(eval|(ba|z)?sh[[:space:]]+-[a-z]*c)([[:space:]]|$)' ||
   ! INVOCA=$(unquoted_text "$INVOCA"); then INVOCA=$CMD_SIN_ARNES; fi
# Los registros (decisions.jsonl, challenges.jsonl) solo los escribe la CLI (`accept measure`, `accept challenge add|resolve`);
# lo que se deniega es escribirlos a mano. Leerlos, compararlos o commitearlos no los cambia, y el texto de un
# `cat <<EOF` es un dato: esas partes se quitan antes de buscar. El código de un intérprete (`python3 - <<EOF`,
# `node -e`) sí cuenta. El arnés comprueba además, al cerrar la etapa, qué se añadió a cada registro.
ESCRIBE=$(printf '%s\n' "$CMD_SIN_ARNES" |
  perl -0pe 's/(^|[\n;&|]\s*)(cat\b[^\n]*?<<-?[ \t]*([\x27"]?)(\w+)\3[^\n]*)\n.*?\n[ \t]*\4[ \t]*(?=\n|$)/$1$2/gs' |
  perl -pe 's/(;|&&|\|\||\|)/\n/g' |
  grep -vE '^[[:space:]]*(cd[[:space:]][^>]*|git[[:space:]]+(add|diff|show|log|status|commit|blame)[^>]*|(cat|head|tail|grep|wc|cut|jq)[[:space:]][^>]*|sed[[:space:]]+-n[[:space:]][^>]*)$')
ESCRIBE_I=$(printf '%s\n' "$SEGMENTOS" | grep -E '^[[:space:]]*sed[[:space:]]+(.*[[:space:]])?-[a-zA-Z]*i' || true)

check 'accept[[:space:]]+record'                                  "$INVOCA" "registrar una decisión humana (accept record) es del notario"
# Dar por resuelta una impugnación (`accept challenge resolve`) es del verificador independiente de la ronda adversarial
# (etapa.sh corre ese paso con SDD_PASO=acceptance); el implementador la arregla y la ronda siguiente la comprueba
[ "${SDD_PASO:-}" = acceptance ] ||
  check 'accept[[:space:]]+challenge[[:space:]]+resolve'           "$INVOCA" "dar por resuelta una impugnación es de la ronda adversarial (verificador independiente), no de quien la arregla"
check '^[[:space:]]*git([[:space:]]+-[Cc][[:space:]]+[^[:space:]]+)*[[:space:]]+(tag|update-ref)[[:space:]].*(fase-([0-9]+|\$\{?[A-Za-z_]+\}?)-accepted|requirements-v|refs/tags)' \
  "$SEGMENTOS" "crear o mover tags de aceptación es del notario"
# Un alias definido en la propia orden (-c, --config-env, GIT_CONFIG_KEY_n) o con «git config» esconde el subcomando a las
# reglas de tags, update-ref y push. Se mira sin comillas y sin distinguir mayúsculas, como lee git las secciones; leerlos vale
SIN_COMILLAS=$(printf '%s' "$CMD_SIN_ARNES" | perl -0pe 's/\\\n/ /g; s/["\x27\\]//g' | tr '[:upper:]' '[:lower:]')
GIT_="(^|[^[:alnum:]_.-])git[[:space:]]([^;&|]*[[:space:]])?"
check "${GIT_}(-c[[:space:]]*|--config-env(=|[[:space:]]+))alias\\.[^[:space:]=]+=|git_config_key_[0-9]+=alias\\.|${GIT_}config[[:space:]]([^;&|]*[[:space:]])?alias\\.[^[:space:]]+[[:space:]]+[^[:space:];&|<>0-9]" \
  "$SIN_COMILLAS" "un alias de git esconde qué orden se ejecuta: escribe la orden de git entera"
check 'route[[:space:]].*--write'                                 "$INVOCA" "confirmar la ruta es una decisión humana"
check 'journal[[:space:]]+add.*--kind[[:space:]]+(decision|gate)' "$INVOCA" "anotar decisiones o puertas en el diario es del notario"
check '(^|[^a-z])hermes[[:space:]]+kanban'                        "$CMD_SIN_ARNES" "el ejecutor no mueve tarjetas del kanban"
check '\.sdd/hermes/(decisiones|puertas)'                         "$CMD" "las decisiones y las puertas solo las escriben los canales y el notario"
check 'sqlite3'                                                   "$CMD_SIN_ARNES" "el ejecutor no edita bases de datos de Hermes"
# también la carpeta sola (cd ~/.hermes): las rutas relativas de read_file salen de donde quede la terminal
check '\.hermes([^[:alnum:]_.-]|$)'                               "$CMD_SIN_ARNES" "el ejecutor no toca el directorio de Hermes"
check '(firmar|decidir|puerta|jev|nuevo)\.sh|hsdd_(nucleo|proyectos)' "$CMD_SIN_ARNES" "las puertas, la firma, el modo de Jev y crear proyectos son del arnés, no del ejecutor"
check '(aprobadores|jev|sdd)\.json'                                   "$CMD" "quién decide (aprobadores.json), el modo de Jev (jev.json) y la configuración (sdd.json) los fija una persona"
check '(decisions|challenges)\.jsonl|gate-evidence'               "$ESCRIBE$ESCRIBE_I" "los registros humanos no se editan desde el ejecutor"
# Contestar con la CLI (`sdd questions answer`) es del notario o del lead; una etapa añade (`sdd questions add`)
check 'questions[[:space:]]+answer'                               "$INVOCA" "las respuestas a las preguntas las escribe el notario al firmar la puerta, no una etapa"
# Respuestas escritas desde la terminal en .sdd/questions-*.md o en su JSON (echo, sed -i, tee, jq > …, python…): ver
# respuestas_nuevas y respuestas_json_nuevas
if [ -z "$motivo" ] &&
   { { printf '%s' "$CMD" | grep -qE 'questions-[^[:space:]]*\.md' &&
       printf '%s' "$CMD" | grep -qE 'Answer:[[:space:]]*[A-Z]|\[ANSWERED\]|(elegida|aceptada) por '; } ||
     { printf '%s' "$CMD" | grep -qE 'questions-[^[:space:]]*\.json' &&   # (la palabra «respuesta» sola no: puede ser el texto de una pregunta)
       printf '%s' "$CMD" | grep -qE '"?respuesta"?[[:space:]]*[:=]|\.respuesta\b|ANSWERED|(elegida|aceptada) por '; }; } &&
   printf '%s' "$CMD" | grep -qE '>|\btee\b|sed[[:space:]]+(.*[[:space:]])?-[a-zA-Z]*i|perl[[:space:]]+-[a-zA-Z]*i|open\(|write_?[Tt]ext|[Ff]ile(Sync)?\(|\.write\('; then
  motivo="las respuestas a las preguntas las escribe el notario al firmar la puerta, no una etapa"
fi
check 'git[[:space:]]+push'                                       "$CMD_SIN_ARNES" "publicar (push) lo decide una persona"
# Chrome abierto a mano (capturas, PDF, headless) sin llavero simulado: en macOS pide a la persona la contraseña del
# llavero («Chromium Safe Storage») en CADA arranque (incidente raciones, 10/11/2026). No se para la etapa: se repite
# el comando bien. Playwright ya pasa --use-mock-keychain por su cuenta.
navegador=""
if [ -z "$motivo" ] && printf '%s' "$CMD" | grep -qiE 'chrome for testing|chromium|chrome-headless-shell|google-chrome|google chrome' &&
   printf '%s' "$CMD" | grep -qE -- '--(headless|screenshot|print-to-pdf|dump-dom|remote-debugging-port)' &&
   ! printf '%s' "$CMD" | grep -q -- '--use-mock-keychain'; then
  navegador=1
fi
# Los secretos del arnés por la terminal: comodines y llaves como los expande la shell, y órdenes que leen una carpeta que los
# contiene (lib/secretos.py). Y escribir en la configuración de git o en sus ganchos (lib/config_git.py). Sin python3 (una
# caja pequeña) no se mira
if [ -z "$motivo" ] && command -v python3 >/dev/null; then
  MIRA=$(mirar)
  case "$MIRA" in
    "") ;;
    "git "*) bloquear "$DE_GIT (${MIRA#git }): escribe la orden de git entera, sin alias ni ganchos" ;;
    *) bloquear "la clave del notario y el token de la caja no se leen desde una etapa, ni las carpetas que los contienen (${MIRA#secreto }): repite la orden solo con rutas de tu proyecto" ;;
  esac
fi
[ -n "$motivo" ] || [ -n "$navegador" ] || exit 0

if [ -n "$motivo" ]; then
  RAZON="hermes-sdd: $motivo. Termina tu etapa; la decisión llega por una puerta y la firma el notario."
else
  RAZON="hermes-sdd: abrir Chrome a mano sin --use-mock-keychain hace que macOS pida a la persona la contraseña del llavero en cada arranque. Repite el comando añadiendo --use-mock-keychain --password-store=basic (o usa Playwright, que ya lo hace)."
fi
if [ "$EVENTO" = pre_tool_call ]; then
  jq -nc --arg r "$RAZON" '{decision:"block", reason:$r}'; exit 2
fi
jq -nc --arg r "$RAZON" '{hookSpecificOutput:{hookEventName:"PreToolUse", permissionDecision:"deny", permissionDecisionReason:$r}}'
exit 0
