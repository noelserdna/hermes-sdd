#!/usr/bin/env bash
# SIMULADOR DE PROYECTO: el arnés real de punta a punta (lanzar.sh → tarjetas del kanban REAL de Hermes → etapa.sh →
# puerta → decidir.sh → notario → tramo siguiente), sin LLM y sin coste. Sustituye a una prueba de proyecto de 4-9 h
# para todo lo que no es el modelo: los caminos de puertas, rechazos, reintentos y bloqueos.
#   - kanban: el de Hermes, en un directorio temporal (HERMES_KANBAN_HOME); el tuyo no se toca
#   - estación: este script hace lo que profiles/sdd-estacion (ejecuta «Ejecuta:», completa o bloquea la tarjeta)
#   - ejecutor: tests/ejecutor-guion.sh (la grabación todo-app y, donde el escenario lo pide, fallos guionizados)
#   - puertas: se deciden por guion con decidir.sh (canal local), como lo haría una persona
#
#   - con SIM_DESPACHADOR=directo, la estación es lib/despachador.py (EJ-2, sin LLM) y sdd.json lleva
#     «despachador»: "directo" (tests/simulador-directo.sh); si no, la de bash de abajo, como el SOUL de la estación
#
#   bash tests/simulador.sh [escenario…]     (sin argumentos, todos; CONSERVAR=1 deja el directorio)
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
command -v hermes >/dev/null 2>&1 || { echo "SKIP sin hermes: el simulador usa el kanban real"; exit 0; }
export SDD_JEV=off   # sin red: el simulador no manda nada a Jev
DIRECTO=$([ "${SIM_DESPACHADOR:-llm}" = directo ] && echo 1 || true)
ASIG=sdd-estacion
if [ -n "$DIRECTO" ]; then
  ASIG=sdd-despacho
  HB=$(command -v hermes); HB=$(readlink -f "$HB" 2>/dev/null || echo "$HB")
  PY=${HERMES_PY_KANBAN:-$(head -1 "$HB" | sed -n 's/^#! *//p' | awk '{print $1}')}
  "$PY" -c 'import hermes_cli.kanban_db' 2>/dev/null || { echo "SKIP sin el Python de Hermes ($PY): el despachador lo necesita"; exit 0; }
fi
BASE=$(mktemp -d); [ -n "${CONSERVAR:-}" ] && echo "directorio: $BASE" || trap 'rm -rf "$BASE"' EXIT

# ── piezas ──────────────────────────────────────────────────────────────────────────────────────────────────────────
nuevo() {  # nuevo <nombre> <guion-json>: proyecto practicado con su kanban, su HOME y su guion
  local d="$BASE/$1"; mkdir -p "$d/home" "$d/kanban"
  export HERMES_SDD_HOME="$d/home" HERMES_KANBAN_HOME="$d/kanban"
  jq -n --arg u "$USER" '{yo:{nombre:"Alumna", rol:"Cliente", canales:{local:$u}}}' > "$HERMES_SDD_HOME/aprobadores.json"
  [ -n "$DIRECTO" ] && echo '{"despachador": "directo"}' > "$HERMES_SDD_HOME/sdd.json"
  hermes kanban init >/dev/null 2>&1
  R="$d/practica"; BOARD=practica; LOG="$d/sim.log"; : > "$LOG"
  bash "$ROOT/practicar.sh" "$ROOT/grabaciones/todo-app" "$R" >>"$LOG" 2>&1 || { bad "$1: practicar"; return 1; }
  git -C "$R" config user.email a@a; git -C "$R" config user.name Alumna
  local t; t=$(mktemp)
  jq '.ejecutor = "../tests/ejecutor-guion" | .canales = []' "$R/.sdd/hermes/hermes-sdd.json" > "$t" && mv "$t" "$R/.sdd/hermes/hermes-sdd.json"
  printf '%s\n' "$2" > "$R/.sdd/hermes/guion.json"
}
k() { hermes kanban --board "$BOARD" "$@"; }
tarjetas() { k list --json 2>/dev/null | jq -c '[.[]? | select(.status != "archived")]'; }
estacion() {  # ejecuta las tarjetas listas de la estación hasta que no quede ninguna; como profiles/sdd-estacion
  local id cmd out o
  if [ -n "$DIRECTO" ]; then   # el despachador sin LLM; su registro (título → última línea) va al del simulador
    local n=0; [ -f "$HERMES_SDD_HOME/despacho/$BOARD.log" ] && n=$(wc -l < "$HERMES_SDD_HOME/despacho/$BOARD.log")
    "$PY" "$ROOT/lib/despachador.py" --board "$BOARD" 2>>"$LOG"
    tail -n +$((n + 1)) "$HERMES_SDD_HOME/despacho/$BOARD.log" >> "$LOG" 2>/dev/null
    tarjetas | jq -e '[.[] | select(.assignee == "sdd-estacion")] | length == 0' >/dev/null || echo "FAIL directo: hay tarjetas para la estación LLM"
    return 0
  fi
  while id=$(tarjetas | jq -r '[.[] | select(.assignee == "sdd-estacion" and .status == "ready")] | sort_by(.created_at) | .[0].id // empty') && [ -n "$id" ]; do
    cmd=$(k show "$id" --json | jq -r '.task.body // .body // ""' | sed -n 's/^Ejecuta: //p' | head -1)
    k claim "$id" >/dev/null 2>&1
    out=$(bash -c "$cmd" 2>>"$LOG" | tail -1); echo "$(k show "$id" --json | jq -r '.task.title // .title') → $out" >> "$LOG"
    o=$(echo "$out" | jq -r '.outcome // empty' 2>/dev/null)
    if [ "$o" = done ]; then k complete "$id" --summary "$(echo "$out" | jq -r '.resumen // "hecho"')" >/dev/null 2>&1
    elif [ "$o" = scheduled ]; then   # kanban_schedule con el reason y el until del JSON, tal cual
      local u; u=$(echo "$out" | jq -r '.until // empty')
      k schedule "$id" "$(echo "$out" | jq -r '.reason // ""')" ${u:+--until "$u"} >> "$LOG" 2>&1
    elif [ "$o" = waiting ]; then k block "$id" --kind needs_input "$(echo "$out" | jq -r '.reason')" >/dev/null 2>&1   # EJ-6
    else k block "$id" --kind capability "$(echo "$out" | jq -r '.reason // "sin JSON"' 2>/dev/null || echo 'sin JSON')" >/dev/null 2>&1; fi
  done
}
abierta() { for f in "$HERMES_SDD_HOME"/puertas/*.json; do [ -f "$f" ] && [ "$(jq -r .estado "$f")" = abierta ] && jq -r .id "$f"; done 2>/dev/null | head -1; }
decide() {  # decide <puerta> <verbo> [texto]
  local v=$2 x=${3:-}
  # C1: la grabación trae BLOCKER de la revisión de código abiertos; con ellos la puerta no ofrece ✅ sino ⚠️ asumo, con motivo
  if [ "$v" = acepto ] && jq -e '[.opciones[].verbo] | (index("asumo") != null) and (index("acepto") == null)' "$HERMES_SDD_HOME/puertas/$1.json" >/dev/null 2>&1; then
    v=asumo; x="Los BLOCKER de la grabación se asumen en la prueba"; fi
  echo "PUERTA $1 $(jq -r '.tipo + " " + (.fase // "")' "$HERMES_SDD_HOME/puertas/$1.json") → $v" >> "$LOG"
  bash "$ROOT/decidir.sh" "$1" "$v" ${x:+"$x"} >>"$LOG" 2>&1
}
camino_feliz() {  # decide toda puerta con lo que haría una persona conforme
  local p tipo v
  p=$1; tipo=$(jq -r .tipo "$HERMES_SDD_HOME/puertas/$p.json")
  case "$tipo" in
    ruta) v=$(jq -r '[.opciones[] | select(.auto == true) | .verbo][0] // [.opciones[] | select(.verbo | startswith("ruta-")) | .verbo][0] // "acepto"' "$HERMES_SDD_HOME/puertas/$p.json") ;;
    plan) v=conforme ;; preguntas) v=respondo ;; fallo) v=reintento ;; *) v=acepto ;;
  esac
  decide "$p" "$v"
}
correr() {  # correr <funcion-que-decide> [max]: estación y puertas hasta que no haya nada que hacer
  local i p
  for i in $(seq 1 "${2:-40}"); do
    estacion; p=$(abierta); [ -n "$p" ] || return 0
    "$1" "$p" || return 1
  done
}
ultima() { grep -E "→ \{" "$LOG" | grep -E "^$1" | tail -1 | sed 's/.*→ //'; }

# ── escenarios ──────────────────────────────────────────────────────────────────────────────────────────────────────
# 1. montana5 (18-nov): FASE-0 rechazada; el primer intento hace el trabajo y cae por otra cosa; se reintenta sin --de;
#    el segundo intento no tiene nada nuevo que hacer. Debe seguir solo hasta volver a la puerta de la FASE-0.
#    Antes: la guarda «no ha cambiado nada» medía desde el inicio del intento (M5-14) y Aceptar se quedaba colgada de
#    la tarjeta bloqueada (R4): 35 min parados y dos desbloqueos a mano.
esc_rechazo() {
  nuevo rechazo '{"implementar-0": ["replay", "commit+falla", "nada"]}' || return
  rechazar_fase0() {
    local p=$1 t; t=$(jq -r '.tipo + ":" + (.fase // "")' "$HERMES_SDD_HOME/puertas/$p.json")
    if [ "$t" = "fase:0" ] && [ ! -f "$BASE/rechazo/rechazada" ]; then touch "$BASE/rechazo/rechazada"; decide "$p" rechazo "Falta el botón de borrar. Q1: C, Q2: C"
    elif [ "$t" = "fase:0" ]; then return 1   # vuelve la puerta de la FASE-0: fin del escenario
    elif [ "${t%%:*}" = fallo ] && [ ! -f "$BASE/rechazo/a-mano" ]; then touch "$BASE/rechazo/a-mano"; return 1   # se reintenta con la CLI
    else camino_feliz "$p"; fi
  }
  correr rechazar_fase0
  local b; b=$(tarjetas | jq -r '[.[] | select(.status == "blocked")] | .[0].id // empty')
  [ -n "$b" ] && ok "rechazo: el intento que cae deja su tarjeta bloqueada ($(ultima 'Implementar FASE-0' | jq -r .reason))" || bad "rechazo: no hubo bloqueo $(tail -5 "$LOG")"
  bash "$ROOT/lanzar.sh" reintentar "$R" implementar 0 >>"$LOG" 2>&1
  local hija padre nueva
  nueva=$(tarjetas | jq -r '[.[] | select(.title | startswith("Reintento: implementar"))] | .[0].id // empty')
  hija=$(tarjetas | jq -r '[.[] | select(.title == "Aceptar FASE-0" and .status != "done")] | .[0].id // empty')
  padre=$(k show "$hija" --json 2>/dev/null | jq -r '(.parents // .task.parents // [])[0] // empty')
  [ -n "$nueva" ] && [ "$padre" = "$nueva" ] && ok "rechazo: reintentar sin --de pasa Aceptar FASE-0 a la tarjeta nueva" \
    || bad "rechazo: Aceptar FASE-0 cuelga de «${padre}», no del reintento «${nueva}»"
  [ -z "$(abierta)" ] && ok "rechazo: reintentar a mano da por superada la puerta «fallo» que seguía abierta" \
    || bad "rechazo: tras reintentar a mano sigue abierta $(abierta)"
  correr rechazar_fase0
  local r; r=$(ultima 'Reintento: implementar')
  [ "$(echo "$r" | jq -r .outcome)" = done ] && ok "rechazo: el reintento sin trabajo nuevo termina (lo hecho desde el rechazo cuenta)" \
    || bad "rechazo: el reintento falla: $(echo "$r" | jq -r .reason)"
  [ "$(abierta | xargs -I{} jq -r '.tipo + ":" + .fase' "$HERMES_SDD_HOME/puertas/{}.json" 2>/dev/null)" = "fase:0" ] \
    && ok "rechazo: la FASE-0 vuelve a su puerta sin ningún desbloqueo a mano más que el reintento" \
    || bad "rechazo: no volvió la puerta de la FASE-0 ($(tarjetas | jq -c '[.[] | {title, status}]'))"
}

# 2. Una etapa cae (montana2 M4/M5/M8, montana3 N8, montana5 M5-12/13/14): antes quedaba una tarjeta bloqueada sin
#    puerta y solo salía con un desbloqueo a mano. Ahora abre una puerta «fallo» con el motivo y dos salidas.
esc_fallo() {
  nuevo fallo '{"implementar-0": ["falla"]}' || return
  local vista=""
  hasta_fallo() {
    local p=$1 t; t=$(jq -r .tipo "$HERMES_SDD_HOME/puertas/$p.json")
    case "$t" in
      fallo) if [ -z "$vista" ]; then vista=$p; decide "$p" reintento; else return 1; fi ;;
      fase)  return 1 ;;   # la FASE-0 llegó a su puerta: fin del escenario
      *)     camino_feliz "$p" ;;
    esac
  }
  correr hasta_fallo
  if [ -n "$vista" ]; then
    local f="$HERMES_SDD_HOME/puertas/$vista.json"
    jq -e '(.opciones | map(.verbo)) == ["reintento", "paro"] and (.texto | test("Implementar FASE-0|implementar")) and (.texto | test("el guion: falla"))' "$f" >/dev/null \
      && ok "fallo: la etapa que cae abre una puerta con el motivo y dos salidas (reintentar o dejarla parada)" \
      || bad "fallo: la puerta no es la esperada: $(jq -c '{opciones: [.opciones[].verbo], texto: .texto[0:200]}' "$f")"
  else
    bad "fallo: la etapa cayó y no abrió ninguna puerta ($(tarjetas | jq -c '[.[] | select(.status == "blocked") | .title]'))"
  fi
  [ "$(abierta | xargs -I{} jq -r '.tipo + ":" + .fase' "$HERMES_SDD_HOME/puertas/{}.json" 2>/dev/null)" = "fase:0" ] \
    && ok "fallo: tras «Reintentar», la FASE-0 sigue sola hasta su puerta (sin tocar el kanban a mano)" \
    || bad "fallo: no llegó a la puerta de la FASE-0 ($(tarjetas | jq -c '[.[] | {title, status}]'))"
  [ -z "$(tarjetas | jq -r '.[] | select(.status == "blocked") | .id')" ] \
    && ok "fallo: no queda ninguna tarjeta bloqueada" || bad "fallo: quedan bloqueadas: $(tarjetas | jq -c '[.[] | select(.status == "blocked") | .title]')"
}

# 3. Rechazar una FASE cuya pregunta recomienda cambiar los requisitos (material-montana5: dos vueltas así). La
#    respuesta lanza el cambio; al aprobarlo, la FASE se rehace y su implementación recibe TAMBIÉN lo que la persona
#    escribió al rechazar (no se pierde por el camino del cambio).
esc_rechazo_cambio() {
  nuevo rechazo_cambio '{"cambio": ["cambio"], "implementar-0": ["replay", "commit"]}' || return
  local d="$BASE/rechazo_cambio"
  decide_rc() {
    local p=$1 t; t=$(jq -r '.tipo + ":" + (.fase // "")' "$HERMES_SDD_HOME/puertas/$p.json")
    if [ "$t" = "fase:0" ] && [ ! -f "$d/rechazada" ]; then touch "$d/rechazada"; decide "$p" rechazo "Falta el botón de borrar"
    elif [ "$t" = "fase:0" ]; then return 1
    else camino_feliz "$p"; fi
  }
  correr decide_rc
  git -C "$R" tag -l 'requirements-v*' | grep -qx 'requirements-v1.1' \
    && ok "rechazo con cambio: la recomendada lanza el cambio y su puerta de requisitos se aprueba (v1.1)" \
    || bad "rechazo con cambio: no hay requirements-v1.1 ($(git -C "$R" tag -l | tr '\n' ' '); $(grep -E 'PUERTA|NOTARIO' "$LOG" | tail -3 | tr '\n' ' '))"
  local pr; pr=$(ls "$R"/.sdd/hermes/guion-prompts/implementar-0-*.txt 2>/dev/null | sort -V | tail -1)
  [ -n "$pr" ] && grep -q "Falta el botón de borrar" "$pr" \
    && ok "rechazo con cambio: la FASE-0 se rehace y su implementación recibe lo que se escribió al rechazar" \
    || bad "rechazo con cambio: la implementación no recibió el rechazo ($(basename "${pr:-ninguno}"))"
  [ "$(abierta | xargs -I{} jq -r '.tipo + ":" + .fase' "$HERMES_SDD_HOME/puertas/{}.json" 2>/dev/null)" = "fase:0" ] \
    && ok "rechazo con cambio: la FASE-0 vuelve a su puerta sin desbloqueos a mano" \
    || bad "rechazo con cambio: no volvió la puerta de la FASE-0 ($(tarjetas | jq -c '[.[] | {title, status}]'))"
}

# 4. Descartar una impugnación (usado 3 veces en pruebas reales, sin ningún test): la puerta de la FASE sale bloqueada
#    con la impugnación; la persona la descarta («no es un fallo»); la puerta vuelve sin ella, se acepta y sigue la FASE-1.
esc_descarto() {
  nuevo descarto '{"aceptar-0": ["replay", "impugna"]}' || return
  local d="$BASE/descarto" bloqueada=""
  decide_d() {
    local p=$1 f="$HERMES_SDD_HOME/puertas/$1.json" t; t=$(jq -r '.tipo + ":" + (.fase // "")' "$f")
    if [ "$t" = "fase:0" ] && [ -z "$bloqueada" ]; then
      bloqueada=$(jq -c '{bloqueo, opciones: [.opciones[].verbo], ch: (.texto | test("CH-001"))}' "$f")
      decide "$p" descarto "CH-001: no es un fallo, el test sí lo comprueba"
    elif [ "$t" = "fase:0" ]; then
      jq -c '{bloqueo, ch: (.texto | test("CH-001")), blk: (((.blockers // []) | length) > 0)}' "$f" > "$d/segunda"; decide "$p" acepto
    elif [ "$t" = "fase:1" ]; then return 1
    else camino_feliz "$p"; fi
  }
  correr decide_d
  [ "$(echo "$bloqueada" | jq -c '[.bloqueo, (.opciones | index("descarto") != null), .ch]' 2>/dev/null)" = "[true,true,true]" ] \
    && ok "descarto: la impugnación abierta bloquea la puerta de la FASE y ofrece descartarla" || bad "descarto: primera puerta ${bloqueada}"
  # (sin bloqueo salvo el de los BLOCKER abiertos de la grabación, que la puerta lleva desde C1)
  [ "$(jq -c '[(.bloqueo == .blk), .ch]' "$d/segunda" 2>/dev/null)" = "[true,false]" ] \
    && ok "descarto: la puerta vuelve sin la impugnación descartada y sin bloqueo (salvo el de los BLOCKER)" || bad "descarto: segunda puerta $(cat "$d/segunda" 2>/dev/null)"
  git -C "$R" tag -l | grep -qx fase-0-accepted && tarjetas | jq -e 'any(.[]; .title | startswith("Implementar FASE-1"))' >/dev/null \
    && ok "descarto: aceptada la FASE-0, sigue la FASE-1" || bad "descarto: no siguió ($(git -C "$R" tag -l | tr '\n' ' '))"
}

# 5. Entrega parcial (/entregar) tras aceptar la FASE-1: la FASE-2 que ya estaba en cola no entra; el cierre abre la
#    puerta de entrega de las FASEs 0 y 1 y, aceptada, queda la etiqueta entrega-1 (material-montana2..5 lo hicieron así)
esc_entrega() {
  nuevo entrega '{}' || return
  # el corte se programa al empezar (lanzar.sh entregar --tras 1): nadie tiene que estar mirando para cortar
  # (material-montana6: las reglas firmaron las FASEs solas y, cortando a mano, se hizo una de más)
  bash "$ROOT/lanzar.sh" entregar "$R" --tras 1 >>"$LOG" 2>&1
  decide_e() {
    local p=$1 t; t=$(jq -r '.tipo + ":" + (.fase // "")' "$HERMES_SDD_HOME/puertas/$p.json")
    case "$t" in
      # la grabación tiene un requisito de cobertura sin medir: la entrega sale bloqueada y solo vale eximirlo (N25 en
      # material-montana3: «eximo» dejó la puerta en error)
      # E4: la app grabada no arranca como en producción (sin «start» ni README): BLOCKER IF-DESP; si no hay nada que
      # eximir, la puerta ofrece ⚠️ asumo en vez de ✅ (decide lo cambia solo)
      entrega:) if jq -e '.bloqueo and ([.opciones[].verbo] | index("eximo") != null)' "$HERMES_SDD_HOME/puertas/$p.json" >/dev/null; then decide "$p" eximo "La cobertura se mide al terminar todas las FASEs"
                else decide "$p" acepto; fi; return 1 ;;
      *) camino_feliz "$p" ;;
    esac
  }
  correr decide_e 60
  git -C "$R" tag -l | grep -qx entrega-1 && ok "entrega: el corte programado (entregar --tras 1) se lanza solo y acaba en la etiqueta entrega-1" \
    || bad "entrega: sin entrega-1 ($(git -C "$R" tag -l | tr '\n' ' '); $(grep -E 'PUERTA|NOTARIO|Cierre' "$LOG" | tail -3 | tr '\n' ' '))"
  tarjetas | jq -e '[.[] | select((.title | startswith("Implementar FASE-2")) and (.status == "done" or .status == "running"))] | length == 0' >/dev/null \
    && ok "entrega: la FASE-2 que estaba en cola no se ejecuta" || bad "entrega: la FASE-2 se ejecutó"
  # Las dos preguntas de la grabación recomiendan cambiar los requisitos al aceptar la FASE-0: con los requisitos ya
  # aprobados no se reabren (antes: una vuelta de requisitos a mitad); quedan en changes/aplazados.md y la entrega lo dice
  ! git -C "$R" tag -l | grep -qx 'requirements-v1.1' && grep -c '^- ' "$R/changes/aplazados.md" 2>/dev/null | grep -qx 2 \
    && ok "entrega: las respuestas que pedían cambiar requisitos al aceptar la FASE-0 quedan aplazadas, sin vuelta de requisitos" \
    || bad "entrega: aplazados ($(git -C "$R" tag -l | tr '\n' ' '); $(grep -c '^- ' "$R/changes/aplazados.md" 2>/dev/null))"
  local pe; pe=$(grep -l '"tipo": "entrega"' "$HERMES_SDD_HOME"/puertas/*.json 2>/dev/null | head -1)
  [ -n "$pe" ] && jq -r .texto "$pe" | grep -q "quedaron para la siguiente entrega" \
    && ok "entrega: la puerta de entrega enseña lo aplazado" || bad "entrega: la puerta no enseña lo aplazado"
  [ -n "$pe" ] && jq -e '[.blockers[]?.id] | any(startswith("IF-DESP-"))' "$pe" >/dev/null && jq -r .texto "$pe" | grep -q "instalado la app desde cero" \
    && ok "entrega: la app grabada no arranca como en producción y la puerta lo lleva como BLOCKER IF-DESP (E4)" || bad "entrega: sin BLOCKER IF-DESP ($(jq -c '.blockers' "$pe" 2>/dev/null))"
  local pf; pf=$(grep -l '"tipo": "fase"' "$HERMES_SDD_HOME"/puertas/*.json 2>/dev/null | head -1)
  [ -n "$pf" ] && jq -r .texto "$pf" | grep -q "queda anotado para la siguiente entrega" && ! jq -r .texto "$pf" | grep -q "abre un cambio de requisitos" \
    && ok "entrega: la puerta de la FASE anuncia lo que hará (anotarlo), no un cambio de requisitos" || bad "entrega: texto de la puerta de FASE"
  grep -q "Entrega parcial 1 (FASEs 0 1) aceptada" "$LOG" \
    && ok "entrega: la entrega es de las FASEs 0 y 1, con la exención apuntada" || bad "entrega: $(grep -i 'entrega' "$LOG" | tail -2 | tr '\n' ' ')"
}

# 6. Un cambio pedido a mitad (/cambio) justo cuando la FASE-1 está en cola: el cambio pasa por su puerta de requisitos
#    y la FASE-1 se hace con los requisitos nuevos, sin dos implementaciones a la vez ni tarjetas bloqueadas
esc_cambio_medio() {
  nuevo cambio_medio '{}' || return
  decide_m() {
    local p=$1 t; t=$(jq -r '.tipo + ":" + (.fase // "")' "$HERMES_SDD_HOME/puertas/$p.json")
    case "$t" in
      fase:0) decide "$p" acepto && bash "$ROOT/lanzar.sh" cambio "$R" "Que cada tarea pueda llevar una fecha límite" >>"$LOG" 2>&1 ;;
      fase:1) return 1 ;;
      *) camino_feliz "$p" ;;
    esac
  }
  correr decide_m 60
  git -C "$R" tag -l 'requirements-v*' | grep -q 'requirements-v1\.[1-9]' \
    && ok "cambio a mitad: pasa por su puerta de requisitos y se aprueba" || bad "cambio a mitad: sin versión nueva ($(git -C "$R" tag -l | tr '\n' ' '))"
  [ "$(abierta | xargs -I{} jq -r '.tipo + ":" + .fase' "$HERMES_SDD_HOME/puertas/{}.json" 2>/dev/null)" = "fase:1" ] \
    && ok "cambio a mitad: la FASE-1 llega a su puerta" || bad "cambio a mitad: no llegó a la FASE-1 ($(tarjetas | jq -c '[.[] | {title, status}]'))"
  local a i; a=$(grep -n "Requisitos v1.1 aprobados" "$LOG" | head -1 | cut -d: -f1); i=$(grep -n "^Implementar FASE-1" "$LOG" | head -1 | cut -d: -f1)
  [ -n "$a" ] && [ -n "$i" ] && [ "$i" -gt "$a" ] \
    && ok "cambio a mitad: la FASE-1 se implementa DESPUÉS de aprobar el cambio, con los requisitos nuevos" \
    || bad "cambio a mitad: la FASE-1 se implementó antes de aprobar el cambio (línea ${i:-?} frente a ${a:-?})"
  [ -z "$(tarjetas | jq -r '.[] | select(.status == "blocked") | .id')" ] && ! grep -q '"busy"\|ocupado' "$LOG" \
    && ok "cambio a mitad: ninguna tarjeta bloqueada ni etapas pisándose" || bad "cambio a mitad: $(tarjetas | jq -c '[.[] | select(.status == "blocked") | .title]') $(grep -c 'ocupado' "$LOG")"
}

# 7. /cambio con una etapa EN MARCHA (análisis 11: sin candado, su commit movía HEAD a mitad de la etapa y la caja tiraba
#    todo su trabajo, y se llevaba en ese commit lo que la etapa tuviera en el índice). La petición espera a que acabe
#    la etapa y se lanza sola; la etapa conserva lo suyo
esc_cambio_en_marcha() {
  nuevo cambio_en_marcha '{"implementar-0": ["pide-cambio"]}' || return
  decide_c() {
    local p=$1 t; t=$(jq -r '.tipo + ":" + (.fase // "")' "$HERMES_SDD_HOME/puertas/$p.json")
    case "$t" in fase:0|fallo:*) return 1 ;; *) camino_feliz "$p" ;; esac
  }
  correr decide_c 60
  local r; r=$(ultima 'Implementar FASE-0')
  grep "^Implementar FASE-0" "$LOG" | head -1 | grep -q '"outcome":"done"' \
    && ok "cambio con etapa en marcha: la implementación conserva su trabajo" || bad "cambio con etapa en marcha: la etapa cae: $(echo "$r" | jq -r .reason)"
  local c f; c=$(git -C "$R" log --format=%H --grep='^docs(intent): INT-001' -1); f=$(git -C "$R" show --format= --name-only "${c:-HEAD}" | tr '\n' ' ')
  [ -n "$c" ] && [ "$f" = "intent/INT-001.md " ] \
    && ok "cambio con etapa en marcha: el commit del cambio lleva solo su fichero" || bad "cambio con etapa en marcha: el commit del cambio lleva: $f"
  # (INT-002, si sale, es otro: lo abren las respuestas de la puerta de requisitos del cambio)
  grep -q "etiqueta de color" "$R/intent/INT-001.md" 2>/dev/null && [ "$(grep -l "etiqueta de color" "$R"/intent/*.md | wc -l | tr -d ' ')" = 1 ] \
    && git -C "$R" tag -l | grep -qx requirements-v1.1 \
    && ok "cambio con etapa en marcha: la petición se lanza sola al acabar la etapa y llega a requirements-v1.1" \
    || bad "cambio con etapa en marcha: $(ls "$R/intent" 2>/dev/null | tr '\n' ' ') $(git -C "$R" tag -l | tr '\n' ' ')"
  [ "$(abierta | xargs -I{} jq -r '.tipo + ":" + .fase' "$HERMES_SDD_HOME/puertas/{}.json" 2>/dev/null)" = "fase:0" ] \
    && [ -z "$(tarjetas | jq -r '.[] | select(.status == "blocked") | .id')" ] \
    && ok "cambio con etapa en marcha: la FASE-0 llega a su puerta sin tarjetas bloqueadas" \
    || bad "cambio con etapa en marcha: $(tarjetas | jq -c '[.[] | {title, status}]')"
}

# 8. Etapa aparcada con hora (EJ-1): la despierta el kanban, sin el plugin delante. Antes solo la levantaba el bucle del
#    gateway al caducar cuota.json, y con la caja (que no dice la hora ni escribe cuota.json) nadie: parada para siempre.
#    Y si el candado del repo lo tiene otra etapa («busy»), vuelve sola a los 10 min en vez de quedar bloqueada
esc_aparcada() {
  nuevo aparcada '{"implementar-0": ["cuota:1800", "cuota", "replay"]}' || return
  decide_a() {
    local p=$1 t; t=$(jq -r '.tipo + ":" + (.fase // "")' "$HERMES_SDD_HOME/puertas/$p.json")
    case "$t" in fase:0|fallo:*) return 1 ;; *) camino_feliz "$p" ;; esac
  }
  impl() { tarjetas | jq -c '[.[] | select(.title | startswith("Implementar FASE-0"))][0] | {status, scheduled_until}'; }
  # Que pase la hora sin esperarla: la misma tarjeta, con una hora a 2 s. Con horas cortas de verdad, una máquina lenta
  # (CI) la despertaba antes de mirarla y se comía el paso siguiente del guion
  pasa_la_hora() {
    k unblock "$1" >/dev/null 2>&1
    k schedule "$1" "se adelanta la hora" --until "$(python3 -c 'import datetime as d; print((d.datetime.now(d.timezone.utc) + d.timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))')" >> "$LOG" 2>&1
    local i; for i in $(seq 1 15); do sleep 1; [ "$(impl | jq -r .status)" = ready ] && return 0; done; return 1
  }
  correr decide_a 60
  local e id; e=$(impl); id=$(tarjetas | jq -r '[.[] | select(.title | startswith("Implementar FASE-0"))][0].id')
  jq -e --argjson n "$(date +%s)" '.status == "scheduled" and ((.scheduled_until // 0) - $n | . > 1200 and . <= 1800)' <<< "$e" >/dev/null \
    && ok "aparcada: sin cuota, la tarjeta queda en «scheduled» con su hora" || bad "aparcada: $e"
  pasa_la_hora "$id" && ok "aparcada: pasada la hora, «kanban list» la devuelve a ready" || { bad "aparcada: pasada su hora sigue $(impl)"; k unblock "$id" >/dev/null 2>&1; }
  estacion; e=$(impl)
  jq -e --argjson n "$(date +%s)" '.status == "scheduled" and ((.scheduled_until // 0) - $n | . > 3000 and . < 4200)' <<< "$e" >/dev/null \
    && ok "aparcada: si no se sabe cuándo se renueva la cuota, vuelve dentro de 1 h" || bad "aparcada sin hora: $e"
  # otra etapa tiene el candado del repo
  local l="$R/.sdd/hermes/lock"
  sleep 600 & local o=$!
  mkdir -p "$l"; echo "$o" > "$l/pid"; echo etapa > "$l/quien"; echo otra > "$l/run"
  k unblock "$id" >/dev/null 2>&1
  estacion; e=$(impl)
  jq -e --argjson n "$(date +%s)" '.status == "scheduled" and ((.scheduled_until // 0) - $n | . > 300 and . <= 600)' <<< "$e" >/dev/null \
    && ok "repo ocupado: la tarjeta espera su turno con hora, no queda bloqueada" || { bad "repo ocupado: $e"; k unblock "$id" >/dev/null 2>&1; }
  { kill "$o"; wait "$o"; } 2>/dev/null; rm -rf "$l"; pasa_la_hora "$id"
  correr decide_a 60
  [ "$(abierta | xargs -I{} jq -r '.tipo + ":" + .fase' "$HERMES_SDD_HOME/puertas/{}.json" 2>/dev/null)" = "fase:0" ] \
    && [ -z "$(tarjetas | jq -r '.[] | select(.status == "blocked" and .assignee == "'"$ASIG"'") | .id')" ] \
    && ok "repo ocupado: al soltarse el candado sigue sola hasta la puerta de la FASE-0" || bad "repo ocupado: $(tarjetas | jq -c '[.[] | {title, status}]')"
}

# Cada escenario es independiente (su kanban, su HOME, su repo): corren a la vez y se cuentan al final
ESC=${*:-rechazo fallo rechazo_cambio descarto entrega cambio_medio cambio_en_marcha aparcada}
for e in $ESC; do ( fail=0; "esc_$e"; exit $fail ) > "$BASE/$e.out" 2>&1 & done
wait
for e in $ESC; do cat "$BASE/$e.out"; grep -q '^FAIL' "$BASE/$e.out" && fail=1; grep -q '^ok' "$BASE/$e.out" || { echo "FAIL $e: no comprobó nada"; fail=1; }; done
[ $fail = 0 ] && echo "tests/simulador.sh: all passed"
exit $fail
