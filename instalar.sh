#!/usr/bin/env bash
# Instala el arnés hermes-sdd en esta máquina: macOS, Linux o Windows con WSL2 (ver docs/windows.md).
# Una vez; se puede repetir para actualizar.
#
#   bash instalar.sh [--sin-estacion] [--esperar] [--forzar]
#
# 1. Copia el arnés a ~/.hermes/hermes-sdd/<versión>-<commit> (un directorio NUEVO por commit; disco interno: los repos
#    pueden estar en un disco externo) y cambia el enlace «actual» de golpe (rename atómico). Deja las 3 últimas.
# 2. Crea aprobadores.json (tú, con tu id de Telegram y tu usuario local) si no existe
# 3. Instala y activa el plugin de Telegram (solo si cambió)
# 4. Perfiles sdd-estacion y sdd-ejecutor LIMPIOS: sin clonar tus tokens, solo la clave del modelo, permisos mínimos y
#    plazos largos (una etapa dura 10-30 min). Se crean si no existen y NUNCA se borran: cada ajuste se escribe solo si
#    cambia (cada «config set» hace que Hermes reescanee el perfil; borrar y recrear el perfil perdía al worker en
#    marcha: «Kanban execution unknown», 11/11/2026 y otra vez en la prueba siguiente). En cada instalación se les
#    quitan los plugins que Hermes mete en todos los perfiles (lib/perfiles.sh).
# Del kanban global solo fija kanban.max_in_progress = 1 si no tiene valor (una etapa a la vez en toda la máquina: en
# macOS Hermes no pone tope; uno puesto a mano se respeta) y comprueba que kanban.auto_decompose está desactivado.
#
# Con trabajo en marcha no instala: tarjetas del arnés en running/ready/todo, una etapa o firma con el candado del repo
# o una puerta «decidida» pendiente de firmar. --esperar espera a que no lo haya; --forzar instala igual (no lo uses
# con etapas en marcha). --sin-estacion no toca los perfiles.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
HH="$HOME/.hermes"; HOME_SDD="$HH/hermes-sdd"
P=sdd-estacion
SIN_PERFILES=false; ESPERAR=false; FORZAR=false
for a in "$@"; do
  case "$a" in
    --sin-estacion) SIN_PERFILES=true ;;
    --esperar) ESPERAR=true ;;
    --forzar|--forzar-perfiles) FORZAR=true ;;
    *) echo "uso: bash instalar.sh [--sin-estacion] [--esperar] [--forzar]" >&2; exit 2 ;;
  esac
done

# ── Comprobaciones previas: dependencias y, en WSL, que nada viva en el disco de Windows ──────────────────────────
falta=()
for c in jq rsync git node python3 perl openssl hermes; do command -v "$c" >/dev/null || falta+=("$c"); done
if [ ${#falta[@]} -gt 0 ]; then
  echo "ERROR: faltan: ${falta[*]}" >&2
  if command -v apt-get >/dev/null; then echo "  Linux/WSL: sudo apt install jq rsync git python3 perl openssl; Node ≥ 18 y Hermes según docs/windows.md" >&2
  else echo "  macOS: brew install jq rsync node; Hermes según su README" >&2; fi
  exit 1
fi
command -v claude >/dev/null || echo "  AVISO: no encuentro Claude Code (claude); el ejecutor de las etapas pesadas lo necesita"
if [ -n "${WSL_DISTRO_NAME:-}" ] || [ -e /proc/sys/fs/binfmt_misc/WSLInterop ]; then
  case "$SRC/:$HOME/" in */mnt/[a-z]/*)
    echo "  AVISO (WSL): el arnés o tu HOME están en el disco de Windows (/mnt/…): mucho más lento y chmod 600 no protege" \
         "las claves. Clónalo dentro de ~ (ext4). Ver docs/windows.md" >&2;; esac
fi

# ── ¿Hay trabajo en marcha? Entonces no se toca nada (o se espera) ─────────────────────────────────────────────────────
. "$SRC/lib/candado.sh"
en_marcha() {  # imprime qué hay en marcha (una línea por cosa); nada si se puede instalar. Las tarjetas «todo» que
  # esperan a una «blocked» (madre, abuela…) no pueden despacharse: salen como «espera …» y no paran la instalación
  # (25-nov: la de cierre de material-montana12, hija de «Mantenimiento» bloqueada desde el 23-nov, paró dos despliegues)
  local b l id p madres
  for b in $(hermes kanban boards list --json 2>/dev/null | jq -r '.[]?.slug' 2>/dev/null); do
    l=$(hermes kanban --board "$b" list --json 2>/dev/null) || continue
    l=$(printf '%s' "$l" | jq -c 'if type == "array" then . else .tasks // [] end' 2>/dev/null) || continue
    madres='{}'   # «list» no trae las madres; «show» sí (solo se pregunta por las «todo»)
    for id in $(printf '%s' "$l" | jq -r '.[] | select(.status == "todo") | .id' 2>/dev/null); do
      p=$(hermes kanban --board "$b" show "$id" --json 2>/dev/null | jq -c '.parents // [] | map(if type == "object" then .id else . end)' 2>/dev/null)
      [ -n "$p" ] || p='[]'
      madres=$(printf '%s' "$madres" | jq -c --arg i "$id" --argjson p "$p" '. + {($i): $p}')
    done
    printf '%s' "$l" | jq -r --arg b "$b" --argjson m "$madres" '
      (map({(.id): .status}) | add // {}) as $st
      | ($m | keys) as $todos
      | (reduce $todos[] as $_ ([]; . as $e
          | [$todos[] | select(. as $t | any($m[$t][]; . as $p | $st[$p] == "blocked" or any($e[]; . == $p)))])) as $espera
      | .[] | select((.assignee == "sdd-estacion" or .assignee == "sdd-despacho") and (.status | IN("running", "ready", "todo")))
      | if (.id as $i | any($espera[]; . == $i)) then "espera tarjeta \($b)/\(.id) «\(.title)»"
        else "tarjeta \($b)/\(.id) «\(.title)» (\(.status))" end' 2>/dev/null || true
  done
  for f in "$HOME_SDD"/puertas/*.json; do
    [ -f "$f" ] || continue
    jq -r 'select(.estado == "decidida") | "puerta \(.id) «\(.titulo // .tipo)» decidida, pendiente de firmar"' "$f" 2>/dev/null || true
    r=$(jq -r '.repo // empty' "$f" 2>/dev/null)
    if [ -n "$r" ] && [ -d "$r" ] && candado_vivo "$r"; then echo "candado vivo en $r (${CANDADO_QUIEN:-etapa})"; fi
  done | sort -u
  return 0   # (con pipefail, la última comprobación falsa del bucle no es un error)
}
if ! $FORZAR; then
  hasta=$(( $(date +%s) + ${HERMES_SDD_ESPERA_MAX_S:-14400} ))
  while todo_en_marcha=$(en_marcha) && ocupado=$(printf '%s\n' "$todo_en_marcha" | grep -v '^espera ' | grep .) ; do
    if ! $ESPERAR; then
      echo "No instalo: hay trabajo en marcha (instalar reescanea los perfiles y el worker se perdería):" >&2
      printf '  %s\n' "$ocupado" | head -10 >&2
      echo "  Vuelve a probar cuando acabe, o usa --esperar (espera a que no haya nada) o --forzar." >&2
      exit 1
    fi
    [ "$(date +%s)" -lt "$hasta" ] || { echo "ERROR: sigue habiendo trabajo en marcha tras esperar; no instalo" >&2; exit 1; }
    echo "  … esperando: $(printf '%s' "$ocupado" | head -1)$( [ "$(printf '%s\n' "$ocupado" | wc -l)" -gt 1 ] && echo " (y más)")"
    sleep "${HERMES_SDD_ESPERA_INTERVALO_S:-30}"
  done
  n=$(printf '%s\n' "$todo_en_marcha" | grep -c '^espera ' || true)
  if [ "$n" -gt 0 ]; then
    [ "$n" = 1 ] && echo "  ignoro 1 tarjeta en espera de una bloqueada (no puede despacharse):" \
                 || echo "  ignoro $n tarjetas en espera de una bloqueada (no pueden despacharse):"
    printf '%s\n' "$todo_en_marcha" | sed -n 's/^espera /    /p' | head -10
  fi
fi

# ── Copia: un directorio nuevo por commit; el enlace «actual» se cambia de golpe ─────────────────────────────────────
VERSION=$(jq -r .version "$SRC/metodo/.claude-plugin/plugin.json")
if REV=$(git -C "$SRC" rev-parse --short=8 HEAD 2>/dev/null); then
  # con cambios sin commit: la huella de esos cambios (el mismo contenido, el mismo directorio)
  [ -z "$(git -C "$SRC" status --porcelain --untracked-files=no 2>/dev/null)" ] ||
    REV="$REV-cambios-$(git -C "$SRC" diff HEAD 2>/dev/null | { shasum 2>/dev/null || sha1sum; } | cut -c1-8)"
else REV=$(date +%Y%m%d%H%M%S); fi
DEST="$HOME_SDD/$VERSION-$REV"
mkdir -p "$HOME_SDD/puertas" "$HOME_SDD/actas"
NUEVO="$HOME_SDD/.instalando-$$"; trap 'rm -rf "$NUEVO"' EXIT
rsync -a --delete --exclude .git --exclude __pycache__ --exclude '*.pyc' "$SRC/" "$NUEVO/"
# Skill llm-wiki de Hermes (oficial, opcional) para la memoria del encargado: solo esa, por skills.external_dirs
LW="$HH/hermes-agent/optional-skills/research/llm-wiki"
if [ -d "$LW" ]; then mkdir -p "$NUEVO/encargado/skills" && rsync -a --delete "$LW/" "$NUEVO/encargado/skills/llm-wiki/"
else echo "  AVISO: no encuentro la skill llm-wiki de Hermes ($LW): el encargado no tendrá su guía del wiki"; fi
if [ -d "$DEST" ] && diff -rq -x __pycache__ -x "*.pyc" "$NUEVO" "$DEST" >/dev/null 2>&1; then   # (Python deja __pycache__ en la versión en uso)
  rm -rf "$NUEVO"                     # el mismo commit, ya instalado: no se toca el directorio en uso
else
  [ -d "$DEST" ] && DEST="$DEST-$(date +%Y%m%d%H%M%S)"   # el mismo commit con otro contenido: otro directorio
  mv "$NUEVO" "$DEST"; touch "$DEST"   # (la fecha decide qué versiones viejas se borran)
fi
trap - EXIT
ANTES_ACTUAL=$(readlink "$HOME_SDD/actual" 2>/dev/null || true)
if [ "$ANTES_ACTUAL" != "$DEST" ]; then
  ln -sfn "$DEST" "$HOME_SDD/.actual-$$"
  python3 -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "$HOME_SDD/.actual-$$" "$HOME_SDD/actual"   # atómico
fi
echo "· Arnés $VERSION → $DEST"
# commit: el completo, para que una caja remota (executors/github.sh) descargue exactamente este arnés
COMMIT=$(git -C "$SRC" rev-parse HEAD 2>/dev/null || true); case "$REV" in *-cambios-*) COMMIT="" ;; esac   # con cambios sin commit no hay commit que descargar
jq -n --arg r "$HOME_SDD/actual" --arg v "$VERSION" --arg d "$DEST" --arg c "$COMMIT" '{root:$r, version:$v, directorio:$d} + (if $c == "" then {} else {commit:$c} end)' > "$HOME_SDD/instalacion.json.tmp" &&
  mv "$HOME_SDD/instalacion.json.tmp" "$HOME_SDD/instalacion.json"
# Versiones viejas: se quedan las 3 más recientes (y siempre la que está en uso)
VIEJAS=$(find "$HOME_SDD" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*.[0-9]*' -print0 2>/dev/null | xargs -0 ls -dt 2>/dev/null | tail -n +4 || true)
for v in $VIEJAS; do
  [ "$v" = "$DEST" ] && continue
  rm -rf "$v" && echo "· Versión vieja borrada: $(basename "$v")"
done

if [ ! -f "$HOME_SDD/aprobadores.json" ]; then
  TG=$(grep '^TELEGRAM_ALLOWED_USERS=' "$HH/.env" 2>/dev/null | cut -d= -f2- | cut -d, -f1 | tr -d ' "' || true)
  jq -n --arg n "$(git config user.name || echo "$USER")" --arg tg "$TG" --arg u "$USER" \
    '{yo: {tipo:"persona", nombre:$n, rol:"Cliente", canales: ({local:$u, dashboard:$u} + (if $tg != "" then {telegram:$tg} else {} end))}}' \
    > "$HOME_SDD/aprobadores.json"
  echo "· aprobadores.json creado (tú; Telegram: $([ -n "$TG" ] && echo sí || echo 'no encontrado'))"
fi
# Canal dashboard (panel web local): quien decide en esta máquina como usuario local, decide también en el panel
if jq -e --arg u "$USER" 'any(.[]; .canales.local == $u and (.canales.dashboard // "") == "")' "$HOME_SDD/aprobadores.json" >/dev/null; then
  t=$(mktemp); jq --arg u "$USER" 'map_values(if .canales.local == $u and (.canales.dashboard // "") == "" then .canales.dashboard = $u else . end)' \
    "$HOME_SDD/aprobadores.json" > "$t" && mv "$t" "$HOME_SDD/aprobadores.json"
  echo "· aprobadores.json: canal dashboard añadido para el usuario local $USER"
fi

PLUGIN_CAMBIA=false
if ! diff -rq -x __pycache__ "$DEST/plugin/hermes-sdd" "$HH/plugins/hermes-sdd" >/dev/null 2>&1; then
  echo "· Plugin (Telegram, pestaña SDD del panel y de Hermes Desktop)"
  mkdir -p "$HH/plugins"; rm -rf "$HH/plugins/.hermes-sdd-nuevo"
  cp -R "$DEST/plugin/hermes-sdd" "$HH/plugins/.hermes-sdd-nuevo"
  rm -rf "$HH/plugins/hermes-sdd"; mv "$HH/plugins/.hermes-sdd-nuevo" "$HH/plugins/hermes-sdd"
  PLUGIN_CAMBIA=true
fi
hermes plugins enable hermes-sdd >/dev/null 2>&1 || echo "  AVISO: activa el plugin con: hermes plugins enable hermes-sdd"

# ── Ajustes: solo se escriben si cambian (poner y fichero, de lib/comun.sh, que suman en CAMBIOS) ─────────────────────
ROOT="$DEST"; . "$DEST/lib/comun.sh"; . "$DEST/lib/perfiles.sh"
CAMBIOS=0
crear_perfil() {  # crear_perfil <nombre> <descripción>: lo crea si no existe (nunca se borra); 0 si es nuevo
  if hermes profile list 2>/dev/null | grep -qw "$1"; then return 1; fi
  hermes profile create "$1" --no-alias --no-skills --description "$2" >/dev/null
  return 0
}
. "$DEST/lib/plazos.sh"   # PLAZO_HERRAMIENTA_S: más que la tarjeta más larga
ENV_PERFIL=$({ grep '^OPENROUTER_API_KEY=' "$HH/.env" || true; echo "TERMINAL_MAX_FOREGROUND_TIMEOUT=$PLAZO_HERRAMIENTA_S"; })

if [ "$SIN_PERFILES" != true ]; then   # --sin-estacion: no tocar los perfiles
echo "· Perfil $P"
NUEVO_P=false; crear_perfil "$P" "Estación hermes-sdd: ejecuta etapa.sh y mueve la tarjeta según su resultado. No decide nada." && NUEVO_P=true
PD="$HH/profiles/$P"; mkdir -p "$PD"
fichero "$PD/SOUL.md" < <(sed "s|{{PLAZO_HERRAMIENTA_S}}|$PLAZO_HERRAMIENTA_S|g" "$DEST/profiles/sdd-estacion/SOUL.md")
for k in default provider base_url api_mode; do
  v=$(hermes config get "model.$k" 2>/dev/null | tail -1 || true); [ -n "$v" ] && poner "$P" "model.$k" "$v"
done
printf '%s\n' "$ENV_PERFIL" | fichero "$PD/.env" 600
if $NUEVO_P; then   # herramientas: al crearlo (desactivarlas otra vez reescribe el perfil)
  hermes -p "$P" tools disable web browser vision image_gen tts computer_use cronjob delegation memory \
    code_execution connections clarify session_search file skills >/dev/null 2>&1 || true
fi
blindar "$P" $QUITAR_ESTACION   # la estación: la terminal y el kanban de su tarjeta, nada más
poner "$P" timeouts.tools.sequential_call "$PLAZO_HERRAMIENTA_S"; poner "$P" timeouts.tools.concurrent_batch "$PLAZO_HERRAMIENTA_S"
poner "$P" auxiliary.background_review.enabled false; poner "$P" curator.enabled false; poner "$P" memory.memory_enabled false
DENY=$(deny_de "$P"); poner "$P" approvals.deny "$DENY"   # aparte: si fallara, se corta aquí y no se queda sin reglas
guardia "$P" "python3 -I $HOME_SDD/actual/lib/guardia-estacion.py $HOME_SDD $SRC"   # solo la orden de su tarjeta

echo "· Perfil sdd-ejecutor (ejecutor Hermes nativo para etapas ligeras)"
E=sdd-ejecutor
NUEVO_E=false; crear_perfil "$E" "Ejecutor hermes-sdd: hace etapas ligeras del método con sus skills. Nunca firma ni toca el kanban." && NUEVO_E=true
ED="$HH/profiles/$E"; mkdir -p "$ED"
for k in default provider base_url api_mode; do
  v=$(hermes config get "model.$k" 2>/dev/null | tail -1 || true); [ -n "$v" ] && poner "$E" "model.$k" "$v"
done
printf '%s\n' "$ENV_PERFIL" | fichero "$ED/.env" 600
if $NUEVO_E; then
  hermes -p "$E" tools disable web browser vision image_gen tts computer_use cronjob delegation memory \
    code_execution connections clarify session_search kanban >/dev/null 2>&1 || true
fi
blindar "$E" $QUITAR_EJECUTOR   # el ejecutor: terminal, ficheros, skills y todo
poner "$E" timeouts.tools.sequential_call "$PLAZO_HERRAMIENTA_S"; poner "$E" timeouts.tools.concurrent_batch "$PLAZO_HERRAMIENTA_S"
poner "$E" auxiliary.background_review.enabled false; poner "$E" curator.enabled false; poner "$E" memory.memory_enabled false
# Presupuesto de tiempo del agente (EJ-4): Hermes le avisa al 80 % de que cierre y no deja que una llamada colgada se
# coma el resto. Va en el perfil porque `hermes -z` rechaza --run-budget (v1.0.2). El corte lo da executors/hermes.sh.
poner "$E" agent.run_budget_seconds "$(jq -r '(.topes.ejecucion_min // 60) * 60 | floor' "$HOME_SDD/sdd.json" 2>/dev/null | grep -E '^[0-9]+$' || echo 3600)"
poner "$E" skills.write_approval true
poner "$E" skills.external_dirs "[\"$HOME_SDD/actual/metodo/skills\"]"
poner "$E" terminal.env_passthrough '["SDD_PLUGIN_ROOT","CLAUDE_PLUGIN_ROOT","SDD_EXECUTOR"]'
DENY=$(deny_de "$E"); poner "$E" approvals.deny "$DENY"   # aparte: si fallara, se corta aquí y no se queda sin reglas
guardia "$E" "bash $HOME_SDD/actual/metodo/hooks/sdd-executor-deny.sh"
fi

# Una etapa a la vez en toda la máquina: en macOS (y Windows) Hermes no pone tope a los workers del kanban. Es un tope
# GLOBAL (frena también los tableros que no son del arnés): Hermes no tiene uno por tablero ni por perfil asignado a
# toda la máquina (max_in_progress_per_profile cuenta solo dentro de cada tablero y vale para todos los perfiles). Solo
# se pone si no hay ninguno: un valor que alguien puso a mano se respeta (README, «Tope de etapas a la vez»).
MIP=$(hermes config get kanban.max_in_progress --json 2>/dev/null | tail -1 || true)
case "$MIP" in
  ""|null|'""') poner - kanban.max_in_progress 1 ;;
  1) ;;
  *) echo "  AVISO: kanban.max_in_progress = $MIP (puesto a mano): se respeta; con más de 1 pueden correr varias etapas a la vez" ;;
esac

# Menú de Telegram: Bot API admite como mucho 100 órdenes y Hermes muestra 60 por defecto; sin prioridad, las del
# arnés (plugin) quedan ocultas tras las de Hermes y las skills. Se ponen delante, conservando la prioridad que ya hubiera.
# Las del plugin salen de ORDENES (comandos.py), en su orden: una orden nueva entra sola en el menú (CA-7)
NUESTRAS=$(python3 -I -c 'import ast, json, sys
for n in ast.walk(ast.parse(open(sys.argv[1], encoding="utf-8").read())):
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ORDENES":
        print(json.dumps([e.elts[0].value for e in n.value.elts]))' "$ROOT/plugin/hermes-sdd/comandos.py")
jq -e 'type == "array" and length > 0' <<< "$NUESTRAS" >/dev/null 2>&1 || { echo "  ERROR: no se pudo leer ORDENES de comandos.py" >&2; exit 1; }
ANTES=$(hermes config get platforms.telegram.extra.command_menu.priority --json 2>/dev/null || echo '[]')
jq -e 'type == "array"' <<< "$ANTES" >/dev/null 2>&1 || ANTES='[]'
poner - platforms.telegram.extra.command_menu.priority "$(jq -c --argjson n "$NUESTRAS" '$n + [.[] | select(. as $x | $n | index($x) | not)]' <<< "$ANTES")" &&
  echo "· Menú de Telegram: las órdenes del arnés (/nuevo, /preparar, /estado, /puertas…) primero"

# Encargados ya creados: se ponen al día (SOUL, guardia, skills); sus sesiones, su memoria y su wiki se conservan
if [ -s "$HOME_SDD/encargados.json" ]; then
  for r in $(jq -r '.[]' "$HOME_SDD/encargados.json"); do
    # sin «| head -1»: cerrar la tubería pronto mataba crear (SIGPIPE) y, con pipefail + set -e, el instalador entero
    [ -d "$r" ] || continue
    if salida=$(bash "$DEST/encargado.sh" crear "$r" 2>&1); then sed -nE -e 's/^Encargado de /· &/p' -e '/: plugin .* desactivado|^  AVISO/p' <<< "$salida"
    else echo "  AVISO: no se pudo poner al día el encargado de $r: ${salida##*$'\n'}"; fi
  done
fi

# Rutas de tema de encargados que ya no existen: Hermes descarta lo que se escribe en esos temas. Después de poner al día
# a los encargados, que recrea el perfil del que lo haya perdido. Sin la carpeta de perfiles no se sabe: no se toca nada
RUTAS_FUERA=""
if [ -d "$HH/profiles" ]; then
  RUTAS=$(hermes config get gateway.profile_routes --json 2>/dev/null | tail -1 || true)
  for r in $(jq -r '.[]? | select((.name // "") | startswith("encargado-")) | .profile // empty' <<< "$RUTAS" 2>/dev/null || true); do
    [ -d "$HH/profiles/$r" ] || RUTAS_FUERA="$RUTAS_FUERA $r"
  done
  if [ -n "$RUTAS_FUERA" ]; then
    poner - gateway.profile_routes "$(jq -c --arg f "$RUTAS_FUERA" '($f | split(" ")) as $f
      | [.[] | select(((.name // "") | startswith("encargado-")) and (.profile as $p | $f | index($p)) | not)]' <<< "$RUTAS")"
    echo "· Rutas de tema a encargados que ya no existen, quitadas:${RUTAS_FUERA//sdd-p-/}"
  fi
fi

DI=$(hermes config get kanban.dispatch_interval_seconds 2>/dev/null | tail -1 || true)
[ -n "$DI" ] && [ "$DI" -gt 15 ] 2>/dev/null &&
  echo "  AVISO: el kanban mira las tarjetas cada ${DI} s; cada etapa espera hasta eso en arrancar. Para 10 s: hermes config set kanban.dispatch_interval_seconds 10"
[ "$(hermes config get kanban.auto_decompose 2>/dev/null | tail -1 || true)" = false ] ||
  echo "  AVISO: kanban.auto_decompose está activo; desactívalo con: hermes config set kanban.auto_decompose false"
echo "· Ajustes cambiados: $CAMBIOS"
# Lo que el arnés usa de Hermes, en CADA instalación: tras un «hermes update» el arnés es el mismo y lo de Hermes puede
# haber cambiado (SE-6). FALTA: algo sin lo que el plugin no va; AVISO: la versión, el plugin o los perfiles
COMP=$(bash "$DEST/lib/comprobar-hermes.sh" --plugin "$DEST/plugin/hermes-sdd" 2>&1 || true)
if grep -q '^FALTA' <<< "$COMP"; then
  echo "AVISO: este Hermes no ofrece todo lo que usa el plugin (¿se actualizó Hermes?):" >&2
  grep '^FALTA' <<< "$COMP" | sed 's/^/  /' >&2
fi
sed -n 's/^AVISO /  AVISO: /p' <<< "$COMP"
if $PLUGIN_CAMBIA || [ "$ANTES_ACTUAL" != "$DEST" ] || [ -n "$RUTAS_FUERA" ]; then
  echo "Listo. Reinicia el gateway para cargar el plugin: hermes gateway restart"
  echo "  (con trabajo en marcha Hermes 1.0 no reinicia; kill -USR1 \$(jq .pid ~/.hermes/gateway.pid) lo reinicia en cuanto quede libre)"
  echo "  Hermes Desktop o la Webapp (hermes webapp): Hermes Market → Plugins (o Capabilities → Plugins) → Rescan y activa «SDD» (la primera vez está apagada)."
  echo "  El panel clásico (hermes dashboard) está obsoleto en Hermes 1.0; si aún lo usas, reinícialo también."
else
  echo "Listo. Nada nuevo que cargar: no hace falta reiniciar el gateway."
fi
echo "  Jev en las puertas: bash jev.sh (modos humano, consejo, piloto, auto; ver docs/jev.md)"
