#!/usr/bin/env bash
# El tema de Telegram del encargado (CA-1): el gateway de Hermes solo lee las rutas de tema al arrancar, y `hermes gateway
# restart` (1.0.2), sin terminal y con trabajo vivo, sale con 1 sin reiniciar. Antes se lanzaba a ciegas y se decía «en un
# minuto». Ahora: reinicio cuando quede libre (SIGUSR1), una marca en rutas-pendientes/ hasta que otro gateway arranca, y
# ese gateway (register() del plugin) activa el tema. Hermético: un `hermes` falso y un gateway falso que apunta la señal.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
T=$(cd "$(mktemp -d)" && pwd -P); SRV=; GW=; ET=
fin() { pkill -f "$T/" 2>/dev/null; for p in $SRV $GW $ET; do kill -9 "$p"; wait "$p"; done 2>/dev/null; rm -rf "$T"; }; trap fin EXIT
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
H="$T/h/.hermes"; S="$H/hermes-sdd"; mkdir -p "$T/h/.local/bin" "$S" "$T/f"
cp "$ROOT/tests/hermes-falso.py" "$T/h/.local/bin/hermes"; chmod +x "$T/h/.local/bin/hermes"
echo '{"boards": [], "tareas": {}}' > "$T/f/kanban.json"; : > "$T/f/log"
echo '{"global": {"platforms": {"telegram": {"home_channel": {"chat_id": "12345"}}}}, "perfiles": {}}' > "$T/f/conf.json"
printf 'OPENROUTER_API_KEY=sk-prueba\nTELEGRAM_BOT_TOKEN=tok-prueba\n' > "$H/.env"
# Ningún otro hermes en el PATH: si algo se quedara lanzado tras la prueba (el falso ya borrado), encontraría el de verdad
# y reiniciaría el gateway de esta máquina (12-dic: pasó con el código de antes, que dejaba un «sleep 8; hermes …» suelto)
LIMPIO=$(tr ':' '\n' <<< "$PATH" | while read -r d; do [ -x "$d/hermes" ] || printf '%s:' "$d"; done)
export FALSO="$T/f" HOME="$T/h" PATH="$T/h/.local/bin:${LIMPIO%:}" HERMES_SDD_HOME="$S" \
  GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
[ "$(type -aP hermes)" = "$T/h/.local/bin/hermes" ] || { echo "FAIL no está puesto el hermes falso"; exit 1; }
repo() { git init -q -b main "$T/$1" && git -C "$T/$1" commit -q --allow-empty -m inicio; }
espera() { for _ in $(seq 40); do eval "$1" && return 0; sleep 0.1; done; return 1; }
cat > "$T/api.mjs" <<'JS'
import http from "node:http";
import fs from "node:fs";
http.createServer((q, r) => { fs.appendFileSync(process.env.FALSO + "/api", q.url.split("/").pop() + "\n"); q.resume(); q.on("end", () => r.end(JSON.stringify({ ok: true, result: { message_thread_id: 4242, message_id: 1 } }))); })
  .listen(0, "127.0.0.1", function () { console.log(this.address().port); });
JS
node "$T/api.mjs" > "$T/puerto" & SRV=$!
espera '[ -s "$T/puerto" ]'; export HERMES_SDD_TELEGRAM_API="http://127.0.0.1:$(cat "$T/puerto")"
gateway() {  # gateway <supervisado>: un proceso que apunta la señal, con su gateway.pid (como el 1.0.2) y el latido del plugin
  [ -n "$GW" ] && { kill -9 "$GW"; wait "$GW"; } 2>/dev/null
  rm -f "$T/usr1" "$T/listo"
  python3 -c 'import os, signal, sys, time
signal.signal(signal.SIGUSR1, lambda *_: open(sys.argv[1], "a").write("x")); open(sys.argv[2], "w").close()
while True: time.sleep(0.1)' "$T/usr1" "$T/listo" & GW=$!
  espera '[ -f "$T/listo" ]'
  jq -n --argjson p "$GW" '{pid: $p, kind: "hermes-gateway"}' > "$H/gateway.pid"
  jq -n --argjson p "$GW" --argjson s "$1" '{pid: $p, ts: "x", supervisado: $s}' > "$S/latido.json"
}
M="$S/rutas-pendientes"

# 1. encargado.sh crear, con el gateway ocupado: pide el reinicio con SIGUSR1 y deja la marca
repo tienda; gateway true; o=$(bash "$ROOT/encargado.sh" crear "$T/tienda" 2>&1)
jq -e '.global.gateway.profile_routes | any(.name == "encargado-tienda" and .thread_id == "4242" and .profile == "sdd-p-tienda")' "$T/f/conf.json" >/dev/null \
  && ok "crear: el tema queda enlazado en la configuración" || bad "sin ruta: $o"
espera '[ -s "$T/usr1" ]' && ok "crear: pide al gateway que se reinicie al quedar libre (SIGUSR1)" || bad "el gateway no recibe la señal: $o"
grep -q "en un minuto" <<< "$o" && bad "promete el tema «en un minuto»" || ok "no promete una hora que no puede cumplir"
[ -f "$M/sdd-p-tienda" ] && [ "$(sed -n 1p "$M/sdd-p-tienda")" = "$GW" ] && [ "$(sed -n 3p "$M/sdd-p-tienda")" = "$T/tienda" ] \
  && ok "queda la marca de ruta pendiente, con el gateway que aún no la ha cargado" || bad "marca: $(cat "$M/sdd-p-tienda" 2>&1)"
# CA-3: escrita en la configuración no es lo mismo que cargada: hasta que arranque otro gateway nadie atiende ese tema
[ "$(bash "$ROOT/encargado.sh" destino "$T/tienda")" = local ] && ! grep -q -- "--deliver telegram" "$T/f/log" \
  && ok "ruta escrita y sin cargar: el vigía avisa en local" || bad "ruta sin cargar: destino $(bash "$ROOT/encargado.sh" destino "$T/tienda") $(grep -o -- '--deliver .*' "$T/f/log" | tr '\n' ' ')"
n=$(grep -v "^-p " "$T/f/log" | grep "config set" | cut -d' ' -f3 | tr '\n' ' ')
[ "$n" = "gateway.profile_routes " ] && ok "enlazar es una sola escritura de configuración" || bad "enlazar escribe: $n(la de dm_topics reinicia el adaptador de Telegram a mitad de /encargado)"
bash "$ROOT/encargado.sh" crear "$T/tienda" >/dev/null 2>&1
[ "$(grep -c createForumTopic "$T/f/api")" = 1 ] && ok "crear otra vez con el tema pendiente no crea otro tema" || bad "temas creados: $(grep -c createForumTopic "$T/f/api")"

# 2. sin quien lo vuelva a levantar (`hermes gateway run` a mano), la señal lo apagaría: no se manda, y se dice
repo suelto; gateway false; o=$(bash "$ROOT/encargado.sh" crear "$T/suelto" 2>&1); sleep 0.5
[ ! -s "$T/usr1" ] && grep -q "hermes gateway restart" <<< "$o" && [ -f "$M/sdd-p-suelto" ] \
  && ok "gateway sin supervisor: no se le manda la señal y pide reiniciarlo a mano" || bad "sin supervisor: $(ls "$T/usr1" 2>&1) $o"
# 3. con una etapa en marcha también: Hermes 1.0.2 espera a que acabe antes de reiniciarse (probado el 12-dic en hermes-win:
#    SIGUSR1 con una etapa de 150 s viva; acabó, la tarjeta se cerró con su resultado y luego «Restart wait complete»)
repo ocupado; gateway true; mkdir -p "$T/otro"; printf '#!/usr/bin/env bash\nsleep 60; :\n' > "$T/otro/etapa.sh"
bash "$T/otro/etapa.sh" /repo plan & ET=$!
espera 'pgrep -f "$T/otro/etapa\.sh " >/dev/null'; o=$(bash "$ROOT/encargado.sh" crear "$T/ocupado" 2>&1); sleep 0.5
espera '[ -s "$T/usr1" ]' && ! grep -q "hay etapas en marcha" <<< "$o" && [ -f "$M/sdd-p-ocupado" ] \
  && ok "con una etapa en marcha también manda la señal (Hermes espera a la etapa) y queda la marca" || bad "con etapa, no pide el reinicio: $o"
{ pkill -P "$ET"; kill "$ET"; wait "$ET"; } 2>/dev/null; ET=

# 4. activar (lo lanza el gateway nuevo): el vigía pasa al tema, olvida lo que vio y se quita la marca
PJ="$H/profiles/sdd-p-tienda/cron"; mkdir -p "$PJ"
echo '{"jobs":[{"id":"a","name":"vigia","deliver":"local","monitor_state":{"last_output_hash":"x"}}]}' > "$PJ/jobs.json"; : > "$T/f/log"
o=$(bash "$ROOT/encargado.sh" activar "$T/tienda" 2>&1); rc=$?
[ $rc = 0 ] && grep -q -- "cron edit a .*--deliver telegram:12345:4242" "$T/f/log" && jq -e '.jobs[0] | has("monitor_state") | not' "$PJ/jobs.json" >/dev/null \
  && [ ! -f "$M/sdd-p-tienda" ] && [ "$(bash "$ROOT/encargado.sh" destino "$T/tienda")" = telegram:12345:4242 ] && ok "activar: el vigía avisa en el tema, vuelve a mirar todo y la marca desaparece" || bad "activar: $rc $o $(cat "$T/f/log")"
# repetir el enlace con la ruta ya cargada no pide otro reinicio
o=$(bash "$ROOT/encargado.sh" tema "$T/tienda" 12345 4242 2>&1); [ ! -f "$M/sdd-p-tienda" ] && ok "volver a enlazar el mismo tema no lo deja pendiente otra vez" || bad "mismo tema: $o"
{ grep -q "gateway restart" "$T/f/log" || pgrep -f "gateway restart.*$T/" >/dev/null; } && bad "sigue lanzando «hermes gateway restart»" || ok "nadie lanza «hermes gateway restart»"

# CA-4: borrar quita la ruta ANTES que el perfil: una ruta a un perfil que no existe deja el tema mudo (Hermes 1.0.2
# descarta sus mensajes; en hermes-win había cuatro el 12-dic)
rm -f "$T/usr1"; : > "$T/f/log"; o=$(bash "$ROOT/encargado.sh" borrar "$T/ocupado" 2>&1)
v=$(grep -E "profile delete|config set" "$T/f/log" | awk '{print $1, $2}' | tr '\n' ',')
[ "$v" = "config set,profile delete," ] && ! jq -e '.global.gateway.profile_routes | any(.name == "encargado-ocupado")' "$T/f/conf.json" >/dev/null && [ ! -f "$M/sdd-p-ocupado" ] \
  && ok "borrar: primero la ruta, luego el perfil, y la marca también" || bad "borrar: $v $o"
# H8-borrar: quitada la ruta, el gateway se reinicia solo para olvidarla (SIGUSR1, como crear); antes lo pedía a mano
espera '[ -s "$T/usr1" ]' && ! grep -q "reinicia el gateway" <<< "$o" && ok "borrar: pide el reinicio al gateway (SIGUSR1), no a la persona" || bad "borrar no manda la señal: $o"

# 5. el lado del plugin
python3 "$ROOT/tests/plugin_encargado.py" || fail=1
exit $fail
