#!/usr/bin/env bash
# El ENCARGADO de un proyecto (docs/encargado.md), fase 1: lee y conversa, y recuerda en su wiki.
#
#   encargado.sh crear <repo>        crea o pone al día el perfil sdd-p-<proyecto> y el wiki del proyecto (idempotente:
#                                    no borra el perfil si ya existe; conserva sus sesiones y su memoria)
#   encargado.sh perfil <repo>       imprime el nombre del perfil del proyecto
#   encargado.sh borrar <repo>       borra el perfil (el wiki se queda en el repo)
#   encargado.sh lanzar <repo>       lanza un proyecto preparado (lanzar.sh preparar) con la entrada que recogió
#   encargado.sh tema <repo> <chat> <hilo>   enlaza un tema de Telegram con el encargado (lo usa /encargado)
#   encargado.sh activar <repo>      el gateway ya ha cargado la ruta del tema (lo lanza el plugin cuando arranca)
#   encargado.sh reintentar <repo> <tarjeta> [--seco]   repite UNA vez una etapa que falló (sus hijas pasan a la nueva)
#   encargado.sh limpiar <repo> [--seco]     archiva tarjetas obsoletas
#   encargado.sh apartar <repo> [--seco]     restos sin commit de una etapa cortada → stash con nombre (nunca se borran)
#   encargado.sh relanzar <repo> <N> [--seco]   rehace la FASE N (el guardia pide antes la aprobación de la persona)
#   encargado.sh leccion <repo> <etapa> "<regla>" <evidencia>...   propone una lección para otros proyectos
#
# Hablar con él: en el panel de Hermes, /chat?profile=sdd-p-<proyecto>, o `hermes -p sdd-p-<proyecto> chat`.
#
# El perfil: SOUL con su carta, directorio de trabajo en el repo, modelo capaz (Sonnet por defecto; `encargado_modelo`
# en sdd.json), skill llm-wiki con el wiki en <repo>/wiki, y un guardia fail-closed (encargado/guardia.py): solo lee y
# solo escribe en su wiki. El wiki es un repositorio git propio, ignorado por el del proyecto: sus commits no mueven
# el HEAD que muestran las puertas.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
. "$ROOT/lib/comun.sh"   # slug, poner y fichero
. "$ROOT/lib/perfiles.sh"   # blindar
. "$ROOT/lib/candado.sh"   # _candado_arranque
HH="$HOME/.hermes"; HOME_SDD="${HERMES_SDD_HOME:-$HH/hermes-sdd}"
CMD=${1:-}; [ -n "${2:-}" ] || { sed -n '2,21p' "$0" >&2; exit 2; }
REPO=$(cd "$2" && pwd)
BOARD=$(slug "$(basename "$REPO")")   # lib/comun.sh: el mismo nombre que da el plugin
P="sdd-p-$BOARD"
PENDIENTE="$HOME_SDD/rutas-pendientes/$P"   # la ruta de su tema, escrita y aún sin cargar por el gateway (marcar_pendiente)
ARNES="$HOME_SDD/actual"; [ -d "$ARNES" ] || ARNES=$ROOT   # instalado o, en pruebas, el propio repo

registrar() {  # encargados.json: perfil → repo (lo lee el plugin para darle al encargado la foto de su proyecto)
  python3 - "$HOME_SDD/encargados.json" "$P" "$1" <<'PY'
import json, sys
f, p, repo = sys.argv[1:]
try:
    d = json.load(open(f))
except (OSError, ValueError):
    d = {}
if repo:
    d[p] = repo
else:
    d.pop(p, None)
json.dump(d, open(f, "w"), ensure_ascii=False, indent=1)
PY
}

etapa_o_puerta() {  # ¿hay una etapa viva en el repo o una puerta del proyecto abierta o decidida?
  local pid; pid=$(cat "$REPO/.sdd/hermes/lock/pid" 2>/dev/null || true)
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && return 0
  for f in "$HOME_SDD"/puertas/*.json; do
    [ -f "$f" ] || continue
    jq -e --arg b "$BOARD" '.tablero == $b and (.estado == "abierta" or .estado == "decidida")' "$f" >/dev/null 2>&1 && return 0
  done
  return 1
}

wiki() {  # esqueleto del wiki (si no existe) como repositorio git propio, ignorado por el del proyecto
  local W="$REPO/wiki" hoy; hoy=$(date +%Y-%m-%d)
  mkdir -p "$W/raw/documentos" "$W/raw/capturas" "$W/entities" "$W/concepts" "$W/comparisons" "$W/queries"
  [ -f "$W/SCHEMA.md" ] || sed "s|{{PROYECTO}}|$BOARD|g" "$ROOT/encargado/wiki/SCHEMA.md" > "$W/SCHEMA.md"
  [ -f "$W/index.md" ] || printf '# Wiki Index — %s\n\n> Memoria del encargado. Ver SCHEMA.md.\n\n## Entities\n\n## Concepts\n\n## Comparisons\n\n## Queries\n' "$BOARD" > "$W/index.md"
  [ -f "$W/log.md" ] || printf '# Wiki Log — %s\n\n> Actions: ingest, update, query, lint, create, archive, delete\n\n## [%s] create | Wiki initialized\n' "$BOARD" "$hoy" > "$W/log.md"
  for d in raw/documentos raw/capturas entities concepts comparisons queries; do [ -n "$(ls -A "$W/$d")" ] || touch "$W/$d/.gitkeep"; done
  if ! grep -qxF "wiki/" "$REPO/.gitignore" 2>/dev/null; then
    echo "wiki/" >> "$REPO/.gitignore"
    # El commit mueve el HEAD: con una etapa en marcha o una puerta pendiente, se deja sin commit (lo recoge el
    # siguiente commit de una etapa); si no, se commitea solo
    if ! etapa_o_puerta && [ -z "$(git -C "$REPO" status --porcelain -- . ':!.gitignore' 2>/dev/null)" ]; then
      git -C "$REPO" add .gitignore && git -C "$REPO" commit -qm "chore: wiki/ del encargado fuera del repo del proyecto" --no-verify || true
    fi
  fi
  if [ ! -d "$W/.git" ]; then
    git -C "$W" init -q && git -C "$W" add -A && git -C "$W" -c user.name="Encargado $BOARD" -c user.email="encargado@hermes-sdd" commit -qm "Wiki del proyecto $BOARD"
  fi
}

# A dónde avisa el vigía: el tema de Telegram del proyecto, enlazado como ruta del gateway (encargado.sh tema). Sin
# ruta, el perfil del encargado no tiene bot con el que enviar, ni a un tema ni al chat principal («platform 'telegram'
# not configured»; montana8 M8-4 y montana9 M9-1): entonces local (queda en su sesión). También mientras el gateway no
# ha cargado la ruta: lo que se le contestara en ese tema lo leería el perfil por defecto.
ruta_tema() {  # «telegram:<chat>:<hilo>» si la ruta está escrita en la configuración (cargada o no)
  hermes config get gateway.profile_routes --json 2>/dev/null | jq -r --arg n "encargado-$BOARD" \
    '[.[]? | select(.name == $n)][0] | if . then "telegram:\(.chat_id):\(.thread_id)" else empty end' 2>/dev/null || true
}
# CA-6: con «vigia_inbox»: true en sdd.json, lo que no tiene tema va a la bandeja de Hermes 1.0 (Inbox de Desktop y de la
# web; cron/inbox.py), donde la persona lo ve y puede contestar, en vez de a local. Apagado por defecto hasta la prueba de
# humo de día (que se vea en el panel del dueño). La bandeja necesita una ronda con agente: el vigía la tiene (no es no_agent).
inbox_activo() { jq -e '.vigia_inbox == true' "$HOME_SDD/sdd.json" >/dev/null 2>&1; }
destino_aviso() {
  local d=""
  [ -f "$PENDIENTE" ] && [ -z "${RUTA_CARGADA:-}" ] || d=$(ruta_tema)
  [ -n "$d" ] || ! inbox_activo || d=inbox
  echo "${d:-local}"
}

# tema_nuevo: crea el tema «🧭 <proyecto>» en el chat principal del dueño con el bot (lo mismo que /encargado) y
# escribe «<chat> <hilo>». El token no sale de aquí. HERMES_SDD_TELEGRAM_API: otra API (la batería).
tema_nuevo() {
  local chat
  chat=$(hermes config get platforms.telegram.home_channel.chat_id 2>/dev/null | tr -d '"[:space:]' || true)
  [[ "$chat" =~ ^-?[0-9]+$ ]] || return 1
  TOKEN_ENV="$HH/.env" API="${HERMES_SDD_TELEGRAM_API:-https://api.telegram.org}" CHAT="$chat" NOMBRE="🧭 $BOARD" python3 - <<'PY2'
import json, os, sys, urllib.request
tok = next((l.split("=", 1)[1].strip().strip("'\"") for l in open(os.environ["TOKEN_ENV"], encoding="utf-8")
            if l.startswith("TELEGRAM_BOT_TOKEN=")), "")
if not tok:
    sys.exit(1)
def api(m, **d):
    r = urllib.request.Request(f"{os.environ['API']}/bot{tok}/{m}", data=json.dumps(d).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=20))
try:
    t = api("createForumTopic", chat_id=int(os.environ["CHAT"]), name=os.environ["NOMBRE"])["result"]["message_thread_id"]
    api("sendMessage", chat_id=int(os.environ["CHAT"]), message_thread_id=t, text=(
        f"{os.environ['NOMBRE']}: aquí te escribe el encargado del proyecto. Vigila las etapas y, cuando una puerta te "
        "espera, te deja aquí su recomendación. No decide puertas: esas siguen llegando al chat principal."))
except Exception as e:
    print(f"no pude crear el tema: {type(e).__name__}", file=sys.stderr); sys.exit(1)
print(os.environ["CHAT"], t)
PY2
}

# rearmar: olvida lo último que vio el vigía, para que la siguiente ronda despierte al encargado con lo que haya. Hermes
# guarda lo visto ANTES de entregar: una ronda que no pudo entregar (sin ruta aún) se lo comía (montana9, M9-2). Con el
# cerrojo de Hermes y de golpe: se hace con el gateway recién arrancado, que escribe en el mismo fichero.
rearmar() {
  local f="$HH/profiles/$P/cron/jobs.json"
  [ -f "$f" ] || return 0
  python3 - "$f" <<'PY2'
import fcntl, json, os, sys
p = sys.argv[1]
with open(os.path.join(os.path.dirname(p), ".jobs.lock"), "a+") as cerrojo:
    fcntl.flock(cerrojo, fcntl.LOCK_EX)
    d = json.load(open(p)); js = d["jobs"] if isinstance(d, dict) else d
    for j in js:
        if j.get("name") == "vigia":
            j.pop("monitor_state", None)
    t = f"{p}.{os.getpid()}"
    with open(os.open(t, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
        json.dump(d, f, indent=2)
    os.replace(t, p)
PY2
}

# El gateway solo lee las rutas de tema al arrancar (Hermes 1.0.2, gateway/run.py: las carga al construirse). Desde que se
# escribe una hasta que arranca otro gateway hay una marca: el pid del que no la tiene, su hora de arranque y el repo. La
# quita «activar», que lanza el plugin en el gateway nuevo (operacion.py, _activar_rutas).
pid_gateway() {
  local pid; pid=$(jq -r '.pid // empty' "$HH/gateway.pid" 2>/dev/null || true)
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then echo "$pid"; fi
}
marcar_pendiente() {
  local pid; pid=$(pid_gateway); mkdir -p "${PENDIENTE%/*}"
  printf '%s\n%s\n%s\n' "$pid" "$(_candado_arranque "$pid")" "$REPO" > "$PENDIENTE"
}

# Pide al gateway que se reinicie para cargar la ruta. Con SIGUSR1 lo hace él cuando no tiene nada en marcha; «hermes
# gateway restart», sin terminal y con trabajo vivo, sale con 1 y no reinicia. Solo si algo lo vuelve a levantar (systemd,
# launchd: lo dice el latido del plugin): lanzado a mano, la señal lo apagaría. Con etapas en marcha también: Hermes
# 1.0.2 espera a que acaben (hermes-win, 12-dic: SIGUSR1 con una etapa de 150 s viva; la etapa terminó, su tarjeta se
# cerró con su resultado y después «Restart wait complete after 141.6s»).
reiniciar_si_se_puede() {  # [para qué]: lo que hace el reinicio, para el mensaje (por defecto, activar el tema)
  local pid para=${1:-"el encargado atiende el tema"}
  pid=$(pid_gateway)
  if [ -n "$pid" ] && jq -e --argjson p "$pid" '.pid == $p and .supervisado == true' "$HOME_SDD/latido.json" >/dev/null 2>&1 &&
     kill -USR1 "$pid" 2>/dev/null; then
    echo "  El gateway se reinicia solo en cuanto quede libre, y entonces $para"
  else
    echo "  Hace falta reiniciar el gateway para que $para: hermes gateway restart"
  fi
}

enlazar_tema() {  # enlazar_tema <chat> <hilo>: ruta por chat Y tema (si fuera solo por chat, todo el privado iría al
  # encargado y se perderían los avisos). El gateway la carga al reiniciar. Una sola escritura: el tema no se apunta en
  # platforms.telegram.extra.dm_topics, porque Hermes reinicia el adaptador de Telegram en cuanto cambia, a mitad de
  # /encargado, y un tema con ruta propia no lo necesita.
  local CHAT=$1 HILO=$2 RUTAS
  RUTAS=$(hermes config get gateway.profile_routes --json 2>/dev/null || echo '[]')
  jq -e 'type == "array"' <<< "$RUTAS" >/dev/null 2>&1 || RUTAS='[]'
  if [ ! -f "$PENDIENTE" ] && [ "$(ruta_tema)" = "telegram:$CHAT:$HILO" ]; then echo "El tema ${CHAT}/${HILO} ya es de ${P}"; return 0; fi
  RUTAS=$(jq -c --arg n "encargado-$BOARD" --arg c "$CHAT" --argjson t "$HILO" --arg p "$P" \
    '[.[] | select(.name != $n)] + [{name: $n, platform: "telegram", chat_id: $c, thread_id: ($t | tostring), profile: $p}]' <<< "$RUTAS")
  hermes config set gateway.profile_routes "$RUTAS" >/dev/null
  marcar_pendiente
  echo "Tema «🧭 ${BOARD}» (${CHAT}/${HILO}) → ${P} (se activa al reiniciar el gateway)"
  vigilante
}

vigilante() {  # el cron del vigía en el perfil del encargado: cada 5 min un script sin LLM (hsdd_proyectos.py vigia);
  # solo si su salida cambia se despierta el modelo, que diagnostica, actúa según su carta y avisa en su tema
  local PD="$HH/profiles/$P" id destino
  mkdir -p "$PD/scripts"
  cat > "$PD/scripts/vigia.sh" <<V
#!/usr/bin/env bash
# Vigía de $BOARD (lo crea encargado.sh): una línea por asunto que mirar; vacío si todo va bien. Sin horas: el cron en
# modo monitor solo despierta al encargado cuando esta salida cambia.
export PATH="$(dirname "$(command -v hermes)"):/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
export HERMES_SDD_HOME="$HOME_SDD"
exec python3 "$ARNES/plugin/hermes-sdd/hsdd_proyectos.py" vigia "$REPO"
V
  chmod +x "$PD/scripts/vigia.sh"
  destino=$(destino_aviso)
  local PROMPT="Eres el encargado de $BOARD y te despierta el vigía: cambió la lista de asuntos que mirar (va arriba, MONITOR CHANGE). Para cada asunto NUEVO, diagnostica (hsdd_proyectos.py estado, .sdd/hermes/etapas.jsonl, el motivo, git log) y actúa según tu carta, sección «Supervisar». En esta ronda no hay nadie para aprobar: no relances; si hace falta, recomiéndalo. Después escribe a la persona un mensaje breve en castellano: qué pasó, qué hiciste o qué recomiendas, y qué necesitas que decida. Si lo único que cambió es que algo se resolvió, una línea. Si no hay nada que contar, responde exactamente [SILENT]."
  # (la primera vez el perfil aún no tiene cron/jobs.json: sin «|| true», pipefail + set -e cortarían aquí el script)
  id=$(jq -r '(if type == "array" then . else (.jobs // []) end)[] | select(.name == "vigia") | .id' "$PD/cron/jobs.json" 2>/dev/null | head -1 || true)
  if [ -n "$id" ]; then
    hermes -p "$P" cron edit "$id" --schedule "every 5m" --prompt "$PROMPT" --monitor-script vigia.sh --workdir "$REPO" --deliver "$destino" >/dev/null
  else
    hermes -p "$P" cron create "every 5m" "$PROMPT" --name vigia --monitor-script vigia.sh --workdir "$REPO" \
      --deliver "$destino" --catch-up off >/dev/null
  fi
  echo "  Vigía: cada 5 min (sin LLM salvo si algo cambia), avisa en $destino$([[ "$destino" == telegram:* ]] || [ ! -f "$PENDIENTE" ] || echo " (su tema espera a que se reinicie el gateway)")"
}

modelo() {
  HERMES_SDD_HOME="$HOME_SDD" python3 "$ARNES/plugin/hermes-sdd/hsdd_proyectos.py" modelo-encargado 2>/dev/null || echo "anthropic/claude-sonnet-5.5"
}

case "$CMD" in
  perfil) echo "$P" ;;
  destino) destino_aviso ;;   # a dónde avisa el vigía (lo usa la batería)
  tema-nuevo) tema_nuevo ;;   # crea el tema con el bot y escribe «<chat> <hilo>» (lo usa la batería)

  crear)
    [ -d "$REPO/.git" ] || { echo "ERROR: $REPO no es un repositorio git" >&2; exit 1; }
    [ -z "$(git -C "$REPO" ls-files wiki | head -1)" ] ||
      { echo "ERROR: $REPO ya tiene una carpeta wiki/ propia en git; el wiki del encargado no puede usarla" >&2; exit 1; }
    wiki
    if ! hermes profile list 2>/dev/null | grep -qw "$P"; then
      hermes profile create "$P" --no-alias --no-skills \
        --description "Encargado del proyecto $BOARD (hermes-sdd): lee, conversa y recuerda en su wiki. No decide ni firma." >/dev/null
    fi
    PD="$HH/profiles/$P"
    fichero "$PD/SOUL.md" < <(sed -e "s|{{PROYECTO}}|$BOARD|g" -e "s|{{REPO}}|$REPO|g" -e "s|{{ARNES}}|$ARNES|g" "$ROOT/encargado/SOUL.md")
    for k in provider base_url api_mode; do
      v=$(hermes config get "model.$k" 2>/dev/null | tail -1 || true); [ -n "$v" ] && poner "$P" "model.$k" "$v"
    done
    poner "$P" model.default "$(modelo)"
    { grep '^OPENROUTER_API_KEY=' "$HH/.env" || true; echo "WIKI_PATH=$REPO/wiki"; } | fichero "$PD/.env" 600
    # Herramientas: lee (terminal y ficheros, vigilados por el guardia), pregunta (clarify), recuerda (skills, memoria,
    # sesiones) y mira capturas (vision). Nada de web, navegador, código suelto, delegación, cron ni kanban (fase 1).
    hermes -p "$P" tools disable web browser image_gen tts computer_use cronjob delegation code_execution \
      connections kanban >/dev/null 2>&1 || true
    hermes -p "$P" tools enable terminal file clarify skills memory session_search vision >/dev/null 2>&1 || true
    blindar "$P"
    # La foto del proyecto en su prompt: un plugin en SU perfil (Hermes no le carga los del perfil por defecto)
    mkdir -p "$PD/plugins/$PLUGIN_ENCARGADO"
    for f in plugin.yaml __init__.py; do sed "s|{{ARNES}}|$ARNES|g" "$ROOT/encargado/plugin/$f" | fichero "$PD/plugins/$PLUGIN_ENCARGADO/$f"; done
    if ! hermes -p "$P" config get plugins.enabled --json 2>/dev/null | tail -1 | jq -e --arg n "$PLUGIN_ENCARGADO" 'index($n)' >/dev/null 2>&1; then
      hermes -p "$P" plugins enable "$PLUGIN_ENCARGADO" < /dev/null >/dev/null 2>&1 ||
        echo "  AVISO: el encargado no verá la foto de su proyecto al abrir sesión: hermes -p $P plugins enable $PLUGIN_ENCARGADO"
    fi
    poner "$P" terminal.cwd "$REPO"; poner "$P" agent.clarify_timeout 0
    poner "$P" curator.enabled false; poner "$P" skills.write_approval true
    poner "$P" skills.external_dirs "[\"$ARNES/encargado/skills\"]"
    poner "$P" skills.index_desc_limit 300   # las descripciones enteras en el índice (Hermes las corta a 60)
    # Sin la bienvenida de Hermes en su primer mensaje: ofrecer «construir un perfil» de la persona (agent/onboarding.py)
    poner "$P" onboarding.profile_build off
    DENY=$(deny_de "$P"); poner "$P" approvals.deny "$DENY"   # aparte: si fallara, se corta aquí y no se queda sin reglas
    guardia "$P" "python3 -I $ARNES/encargado/guardia.py $REPO $ARNES"
    registrar "$REPO"
    echo "Encargado de $BOARD listo: perfil $P, modelo $(modelo), wiki en $REPO/wiki"
    vigilante
    # Sin tema propio no puede avisar a nadie: se le crea ahora (como /encargado) y se enlaza
    if [ -z "$(ruta_tema)" ] && [ -z "${HERMES_SDD_SIN_TEMA:-}" ]; then
      if T=$(tema_nuevo); then enlazar_tema $T | sed 's/^/  /'; reiniciar_si_se_puede
      else echo "  Sin tema de Telegram (¿temas del bot activados en @BotFather?): avisa en local; pídelo con /encargado $BOARD"; fi
    fi
    echo "  Hablar con él: panel de Hermes → /chat?profile=$P   ·   hermes -p $P chat" ;;

  lanzar)   # el proyecto preparado (lanzar.sh preparar) arranca con la entrada que recogió el encargado. Es la única
            # acción que el guardia le permite, y solo mientras exista .sdd/hermes/preparando.
    cd "$REPO"
    [ -f .sdd/hermes/preparando ] || { echo "ERROR: $BOARD no está en preparación (ya se lanzó)" >&2; exit 1; }
    [ -s intent/INT-001.md ] || { echo "ERROR: falta intent/INT-001.md (la petición)" >&2; exit 1; }
    # Requisitos de partida (casi listos, de la persona): la etapa de requisitos los depura en vez de escribirlos, y
    # la puerta enseña qué cambió respecto a esta copia
    if [ -s requirements/REQUIREMENTS.md ]; then cp requirements/REQUIREMENTS.md .sdd/hermes/requisitos-de-partida.md; fi
    git add -- intent $( [ -d requirements ] && echo requirements ) 2>/dev/null || true
    git diff --cached --quiet || git commit -qm "docs(intent): entrada preparada con el encargado" --no-verify
    [ -z "$(git status --porcelain)" ] || { echo "ERROR: quedan cambios sin commit fuera de intent/ y requirements/:" >&2; git status --short >&2; exit 1; }
    rm -f .sdd/hermes/preparando
    bash "$ROOT/lanzar.sh" iniciar "$REPO" ;;

  # ── Acciones de supervisión (fase 3). Las únicas que el guardia le deja al encargado; cada una comprueba sus
  #    condiciones, admite --seco (dice qué haría sin hacerlo) y queda en .sdd/hermes/encargado-acciones.jsonl ────────
  reintentar|limpiar|apartar|relanzar)
    SECO=false; ARGS=()
    for a in "${@:3}"; do [ "$a" = --seco ] && SECO=true || ARGS+=("$a"); done
    cd "$REPO"
    K=(hermes kanban --board "$BOARD")
    anotar() { mkdir -p .sdd/hermes; jq -nc --arg a "$CMD" --arg d "$1" --arg t "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
      '{ts:$t, accion:$a, detalle:$d, por:"encargado"}' >> .sdd/hermes/encargado-acciones.jsonl; echo "$1"; }
    viva() { local pid; pid=$(cat .sdd/hermes/lock/pid 2>/dev/null || true); [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; }
    # (con set -e: las comprobaciones van en if, no en «a && b», para que un falso no corte el script)
    hecho() { if $SECO; then echo "(en seco) $1"; exit 0; fi; }
    case "$CMD" in
      reintentar)   # reintentar <tarjeta>: una etapa que falló se repite UNA vez (por tarjeta); sus hijas pasan a la nueva
        T=${ARGS[0]:?falta la tarjeta}
        J=$("${K[@]}" show "$T" --json 2>/dev/null) || { echo "ERROR: no encuentro la tarjeta $T" >&2; exit 1; }
        [ "$(jq -r '.task.status' <<< "$J")" = blocked ] || { echo "ERROR: $T no está parada ($(jq -r '.task.status' <<< "$J"))" >&2; exit 1; }
        CUERPO=$(jq -r '.task.body // ""' <<< "$J")
        read -r ETAPA FASE < <(sed -nE 's/.*etapa\.sh [^ ]+ ([^ ]+)( ([^ ]+))?.*/\1 \3/p' <<< "$CUERPO" | head -1)
        [ -n "${ETAPA:-}" ] || { echo "ERROR: $T no es una tarjeta de etapa" >&2; exit 1; }
        grep -q "\"accion\":\"reintentar\".*\"detalle\":\"[^\"]*$T" .sdd/hermes/encargado-acciones.jsonl 2>/dev/null &&
          { echo "ERROR: ya reintenté $T una vez; ahora decide la persona (relanzar o cambiar algo)" >&2; exit 1; }
        if viva; then echo "ERROR: hay una etapa en marcha en $BOARD; espera a que acabe" >&2; exit 1; fi
        if etapa_o_puerta; then echo "ERROR: hay una puerta pendiente en $BOARD: un commit ahora le impediría firmarse" >&2; exit 1; fi
        hecho "reintentaría $ETAPA${FASE:+ FASE-$FASE} ($T) con una tarjeta nueva, pasándole sus hijas"
        NUEVA=$(bash "$ROOT/lanzar.sh" reintentar "$REPO" "$ETAPA" ${FASE:-} | tail -1)
        for h in $(jq -r '.children[]?' <<< "$J"); do
          "${K[@]}" link "$NUEVA" "$h" >/dev/null 2>&1 && "${K[@]}" unlink "$T" "$h" >/dev/null 2>&1 || true
        done
        "${K[@]}" comment "$T" "El encargado la reintenta en $NUEVA (una vez)." >/dev/null 2>&1 || true
        anotar "reintenta $ETAPA${FASE:+ FASE-$FASE}: $T → $NUEVA" ;;
      limpiar)      # archiva tarjetas obsoletas (una etapa que se repitió y ya se resolvió)
        hecho "archivaría las tarjetas obsoletas de $BOARD"
        R=$(bash "$ROOT/lanzar.sh" limpiar "$REPO"); anotar "limpia: ${R:-nada que archivar}" ;;
      apartar)      # restos sin commit de una etapa cortada: a un stash con nombre, nunca se borran
        if [ -f .sdd/hermes/preparando ]; then echo "ERROR: $BOARD está en preparación: lo que hay sin commit es la entrada; se commitea al lanzar" >&2; exit 1; fi
        if viva; then echo "ERROR: hay una etapa en marcha: esos cambios son suyos" >&2; exit 1; fi
        [ -n "$(git status --porcelain)" ] || { echo "No hay restos sin commit"; exit 0; }
        hecho "apartaría a un stash: $(git status --porcelain | wc -l | tr -d ' ') fichero(s)"
        git stash push -u -q -m "encargado: restos sin commit ($(date +%Y-%m-%d\ %H:%M))"
        anotar "aparta restos sin commit a $(git stash list | head -1 | cut -d: -f1) (recuperables con git stash pop)" ;;
      relanzar)     # relanzar <N>: rehacer una FASE ya hecha. El guardia pide antes la aprobación de la persona.
        N=${ARGS[0]:?falta la FASE}
        if viva; then echo "ERROR: hay una etapa en marcha en $BOARD" >&2; exit 1; fi
        hecho "relanzaría la FASE-$N (huecos si quedan → implementar → aceptar)"
        R=$(bash "$ROOT/lanzar.sh" rehacer "$REPO" "$N"); anotar "relanza FASE-$N: $R" ;;
    esac ;;

  leccion)   # encargado.sh leccion <repo> <etapa> "<regla general>" <evidencia>...: propone una lección entre proyectos
             # (fase 5). La comprueba hsdd_lecciones.py (evidencia que exista, sin datos del proyecto); la confirma una
             # persona por Telegram y solo entonces llega a las etapas de otros proyectos.
    [ $# -ge 5 ] || { echo "Uso: encargado.sh leccion <repo> <etapa> \"<regla general>\" <puerta g…|tarjeta t_…|commit>..." >&2; exit 2; }
    HERMES_SDD_HOME="$HOME_SDD" python3 "$ARNES/plugin/hermes-sdd/hsdd_lecciones.py" proponer "$REPO" "$3" "$4" "${@:5}" --por "encargado de $BOARD" ;;

  tema)   # encargado.sh tema <repo> <chat_id> <thread_id>: ese tema de Telegram habla con el encargado (lo usa /encargado)
    enlazar_tema "${3:?falta el chat_id}" "${4:?falta el thread_id}" ;;

  activar)   # la ruta del tema ya está cargada: el vigía avisa en él y vuelve a contar lo que haya. La marca, lo último: si
             # algo falla, lo reintenta el siguiente arranque del gateway
    RUTA_CARGADA=1; vigilante; rearmar; rm -f "$PENDIENTE"; echo "El encargado de $BOARD ya atiende su tema" ;;

  rearmar) rearmar; echo "Vigía de $BOARD rearmado: la próxima ronda despierta al encargado" ;;

  borrar)   # primero la ruta: una que apunta a un perfil borrado deja el tema mudo (Hermes descarta sus mensajes)
    RUTAS=$(hermes config get gateway.profile_routes --json 2>/dev/null || echo '[]')
    if jq -e --arg n "encargado-$BOARD" 'any(.[]; .name == $n)' <<< "$RUTAS" >/dev/null 2>&1; then
      hermes config set gateway.profile_routes "$(jq -c --arg n "encargado-$BOARD" '[.[] | select(.name != $n)]' <<< "$RUTAS")" >/dev/null
      echo "(quitada la ruta de su tema de Telegram)"
      reiniciar_si_se_puede "olvida la ruta de su tema"
    fi
    hermes profile delete -y "$P" >/dev/null 2>&1 || true
    rm -f "$PENDIENTE"; registrar ""
    echo "Perfil $P borrado (el wiki sigue en $REPO/wiki)" ;;

  *) sed -n '2,21p' "$0" >&2; exit 2 ;;
esac
