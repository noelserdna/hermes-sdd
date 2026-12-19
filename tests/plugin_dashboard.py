"""Canal dashboard (backend FastAPI del plugin) y su sincronización con Telegram, sin red ni panel real.
   Ejecutar con el Python de Hermes (fastapi + python-telegram-bot); tests/plugin_dashboard.sh lo lanza."""
import asyncio, getpass, importlib.util, json, os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp()); HOME = T / "home"; (HOME / "puertas").mkdir(parents=True)
os.environ.update(HERMES_SDD_HOME=str(HOME), HERMES_SDD_DESHACER_S="180", TELEGRAM_HOME_CHANNEL="111")

def cargar(nombre, ruta):
    spec = importlib.util.spec_from_file_location(nombre, ruta); mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod); return mod

tg = cargar("hsdd_tg", ROOT / "plugin/hermes-sdd/__init__.py")
api = cargar("hsdd_api", ROOT / "plugin/hermes-sdd/dashboard/plugin_api.py")
from fastapi import FastAPI
from fastapi.testclient import TestClient

fallos = 0
def ok(c, t):
    global fallos
    print(("ok   " if c else "FAIL ") + t); fallos += (not c)

YO = getpass.getuser()
(HOME / "aprobadores.json").write_text(json.dumps({"ana": {"nombre": "Ana", "rol": "Cliente", "canales": {"telegram": "111", "dashboard": YO}}}))
R = T / "repo"; (R / "evidencias/FASE-0").mkdir(parents=True)
(R / "evidencias/FASE-0/a.png").write_bytes(b"\x89PNG-a"); (R / "secreto.txt").write_text("no")
puerta = {"id": "g1", "tipo": "fase", "fase": "0", "tablero": "demo", "repo": str(R), "titulo": "Aceptar FASE-0",
          "texto": "Sin alertas\n\n👉 Si firmas sin tocar los botones Q, esto lanzará: sin más efecto: Q1.", "estado": "abierta",
          "sha": "abc1234", "creada": "2026-01-01T00:00:00Z",
          "opciones": [{"verbo": "ver", "etiqueta": "▶ Ver demo", "paso": 1}, {"verbo": "acepto", "etiqueta": "✅ Aceptar", "paso": 2},
                       {"verbo": "rechazo", "etiqueta": "❌ Rechazar", "texto": True, "paso": 2}],
          "preguntas": [{"n": 1, "id": "Q-a", "opciones": ["A", "B"], "recomendada": "A",
                         "efectos": {"A": {"efecto": "ninguno", "ficheros": []}, "B": {"efecto": "accion", "ficheros": []}}}],
          "telegram": [{"chat": 111, "msg": 7}], "tarjeta": "t_gate1"}
(HOME / "puertas/g1.json").write_text(json.dumps(puerta))

def cliente(local=True, host="127.0.0.1", sesion=None):
    app = FastAPI(); app.state.auth_required = not local
    if sesion is not None:
        @app.middleware("http")
        async def _s(request, call_next):
            request.state.session = sesion; return await call_next(request)
    app.include_router(api.router, prefix="/api/plugins/hermes-sdd")
    return TestClient(app, client=(host, 5000))

c = cliente(); B = "/api/plugins/hermes-sdd"
r = c.get(f"{B}/puertas").json()
ok(r["persona"] == "ana" and r["puertas"][0]["paso"] == 1, "lista la puerta y quién decide (canal dashboard)")
ok(r["puertas"][0].get("tarjeta") == "t_gate1", "PL-8: cada puerta dice cuál es su tarjeta del kanban (para el distintivo de Desktop)")
ok(cliente(host="10.0.0.5").get(f"{B}/puertas").status_code == 403, "en modo local, una petición desde otra máquina no tiene persona")
ok(cliente(local=False).get(f"{B}/puertas").status_code == 403, "con login activo y sin sesión no hay persona")
s = NS(email="ana@ejemplo.org", user_id="u1", provider="oauth")
ok(cliente(local=False, sesion=s).get(f"{B}/puertas").status_code == 403, "una cuenta del panel que no está en aprobadores no decide")
r = c.post(f"{B}/decidir/g1", json={"verbo": "acepto"})
ok(r.status_code == 409 and "demo" in r.json()["detail"], "no se puede aceptar sin ver la demo (lo comprueba el servidor)")
r = c.post(f"{B}/ver/g1").json()
ok(r["paso"] == 2 and r["evidencias"] == ["a.png"], "Ver demo habilita el paso 2 y lista las evidencias")
ok(c.get(f"{B}/evidencia/g1/a.png").content == b"\x89PNG-a", "sirve la captura de la demo")
ok(c.get(f"{B}/evidencia/g1/..%2Fsecreto.txt").status_code in (404, 409), "no sirve ficheros fuera de las evidencias")
ok(c.get(f"{B}/evidencia/..%2Fx/a.png").status_code in (404, 409), "id de puerta con ruta: rechazado")
r = c.post(f"{B}/respuesta/g1", json={"n": 1, "letra": "B"}).json()
ok(r["respuestas"] == {"1": "B"}, "el formulario marca Q1·B")
ok(r["texto"].endswith("👉 Con lo que has marcado en los botones Q, firmar lanzará: 🛠 lanza trabajo: Q1.") and "Si firmas sin tocar" not in r["texto"],
   f"«esto lanzará» se recalcula con lo marcado en el panel ({r['texto'][-90:]})")
ok(c.post(f"{B}/respuesta/g1", json={"n": 1, "letra": "Z"}).status_code == 409, "respuesta fuera de las opciones: rechazada")
ok(c.post(f"{B}/decidir/g1", json={"verbo": "rechazo", "texto": " "}).status_code == 409, "rechazar exige motivo")
ok(c.post(f"{B}/decidir/g1", json={"verbo": "ver"}).status_code == 409, "«ver» no es una decisión")
r = c.post(f"{B}/decidir/g1", json={"verbo": "acepto"}).json()
d = json.loads((R / ".sdd/hermes/decisiones/g1.json").read_text())
ok(r["estado"] == "decidida" and d["actor"] == {"persona": "ana", "canal": "dashboard", "id": YO} and d["texto"] == "Q1: B",
   "decide con identidad del canal dashboard y las respuestas del formulario")
ok(c.post(f"{B}/decidir/g1", json={"verbo": "rechazo", "texto": "x"}).status_code == 409, "una puerta decidida no se vuelve a decidir")

class Bot:
    def __init__(s): s.editados = []
    async def edit_message_text(s, chat_id, message_id, text, reply_markup=None): s.editados.append((text, reply_markup))

async def sincronizar():
    bot = Bot()
    await tg._sincronizar(bot, json.loads((HOME / "puertas/g1.json").read_text()))
    texto, kb = bot.editados[-1]
    ok("desde el panel" in texto and "Deshacer" in texto and kb.inline_keyboard[0][0].callback_data == "g:deshacer:g1",
       "Telegram se pone al día: decidida desde el panel, con Deshacer")
    await tg._sincronizar(bot, json.loads((HOME / "puertas/g1.json").read_text()))
    ok(len(bot.editados) == 1, "sin cambios no se vuelve a editar el mensaje")
    r = c.post(f"{B}/deshacer/g1").json()
    await tg._sincronizar(bot, json.loads((HOME / "puertas/g1.json").read_text()))
    datos = [b.callback_data for f in bot.editados[-1][1].inline_keyboard for b in f]
    ok(r["estado"] == "abierta" and "g:acepto:g1" in datos, "deshacer en el panel reabre también el mensaje de Telegram")
asyncio.run(sincronizar())

# ── Hermes Desktop: misma API, identidad por la credencial nativa de la app (mismo usuario de esta máquina) ────────
def cliente_desktop(host="127.0.0.1", local=True):
    app = FastAPI(); app.state.auth_required = not local
    @app.middleware("http")
    async def _n(request, call_next):
        request.state.native_http_principal = {"profile": "default"}; return await call_next(request)
    app.include_router(api.router, prefix="/api/plugins/hermes-sdd")
    return TestClient(app, client=(host, 5000))
d = cliente_desktop()
r = d.get(f"{B}/puertas").json()
ok(r["persona"] == "ana" and r["identidad"] == YO, "Desktop: la credencial nativa identifica al usuario local")
ok(cliente_desktop(local=False).get(f"{B}/puertas").status_code == 403, "Desktop contra un backend con login: sin sesión no hay persona")
e = d.get(f"{B}/evidencia64/g1/a.png").json()
ok(e["mime"] == "image/png" and e["datos"].startswith("data:image/png;base64,"), "Desktop: la captura llega como data URL")
ok(d.get(f"{B}/evidencia64/g1/..%2Fsecreto.txt").status_code in (404, 409), "Desktop: tampoco sirve ficheros fuera de las evidencias")
# PL-6: Desktop en el Mac contra el backend de hermes-win. Un vídeo de más de 25 MB llegaba solo como ruta (de WSL) y la
# app la buscaba con revealPath en el Mac, donde no existe: la demo no se podía ver. Se sirve por trozos.
grande = R / "evidencias/FASE-0/demo.mp4"
with open(grande, "wb") as f:
    f.write(os.urandom(1024)); f.seek(26 * 1024 * 1024); f.write(os.urandom(1024))
e = d.get(f"{B}/evidencia64/g1/demo.mp4").json()
ok(e["datos"] is None and e.get("tamano") == grande.stat().st_size, f"PL-6: un vídeo grande no va entero, pero dice su tamaño ({e.get('tamano')})")
trozos, desde = [], 0
import base64
while desde < grande.stat().st_size and len(trozos) < 20:
    t = d.get(f"{B}/evidencia64/g1/demo.mp4", params={"desde": desde}).json()
    if not t.get("trozo"):
        break
    trozos.append(base64.b64decode(t["trozo"])); desde += len(trozos[-1])
ok(b"".join(trozos) == grande.read_bytes() and max(map(len, trozos or [b""])) <= 8 * 1024 * 1024,
   f"PL-6: Desktop lo puede pedir por trozos de 8 MB como mucho y reconstruirlo ({len(trozos)} trozos)")
ok(d.get(f"{B}/evidencia64/g1/..%2Fsecreto.txt", params={"desde": 0}).status_code in (404, 409), "PL-6: los trozos tampoco sirven ficheros fuera de las evidencias")
grande.unlink()
r = d.post(f"{B}/decidir/g1", json={"verbo": "acepto"}).json()
ok(json.loads((R / ".sdd/hermes/decisiones/g1.json").read_text())["prueba"]["modo"] == "desktop", "Desktop: la decisión queda marcada como desde Desktop")
d.post(f"{B}/deshacer/g1")

# ── PL-2 (R11): con login activo, Hermes 1.0 deja pasar a Desktop con `native_http_principal` (y a un servicio con
# `token_authenticated`) sin `request.state.session` (dashboard_auth/middleware.py:322-325 de la v1.0.2). El grant es
# el de gateway/runtime_bootstrap.py: `subject` es «uid:<uid>» (la app del mismo usuario por el socket de control) o
# «auth:v1:[proveedor, emisor, usuario]» (una sesión de login reenviada). La identidad se saca de ahí, se anota su fuerza
# y se busca igual en aprobadores.json; sin subject reconocible, sigue sin haber persona.
apr = json.loads((HOME / "aprobadores.json").read_text())
(HOME / "aprobadores.json").write_text(json.dumps({**apr, "luis": {"nombre": "Luis", "rol": "Cliente", "canales": {"dashboard": "luis@ejemplo.org"}}}))
def cliente_estado(**estado):
    app = FastAPI(); app.state.auth_required = True
    @app.middleware("http")
    async def _n(request, call_next):
        for k, v in estado.items(): setattr(request.state, k, v)
        return await call_next(request)
    app.include_router(api.router, prefix=B)
    return TestClient(app, client=("127.0.0.1", 5000))
GRANT = {"instance_id": "i1", "profile_id": "/home/x/.hermes", "purpose": "interactive", "scope": "profile",
         "capabilities": ["chat"], "refuse_restart_wait": False}
dl = cliente_estado(native_http_principal={**GRANT, "subject": f"uid:{os.getuid()}"})
r = dl.get(f"{B}/puertas")
ok(r.status_code == 200 and r.json()["persona"] == "ana", f"PL-2: Desktop con login (grant uid del mismo usuario) decide ({r.status_code})")
if r.status_code == 200:
    dl.post(f"{B}/ver/g1"); dl.post(f"{B}/decidir/g1", json={"verbo": "acepto"})
    pr = json.loads((R / ".sdd/hermes/decisiones/g1.json").read_text())["prueba"]
    ok(pr.get("modo") == "desktop" and pr.get("fuerza") == "usuario-de-la-maquina", f"PL-2: y la decisión anota la fuerza de la identidad ({pr})")
    dl.post(f"{B}/deshacer/g1")
sub = 'auth:v1:' + json.dumps(["oauth", "https://idp.ejemplo.org", "luis@ejemplo.org"], separators=(",", ":"))
r = cliente_estado(native_http_principal={**GRANT, "subject": sub}).get(f"{B}/puertas")
ok(r.status_code == 200 and r.json()["persona"] == "luis" and r.json()["identidad"] == "luis@ejemplo.org",
   f"PL-2: Desktop con una sesión de login reenviada: la persona es la de la cuenta ({r.status_code})")
ok(cliente_estado(native_http_principal={**GRANT, "subject": "uid:99999"}).get(f"{B}/puertas").status_code == 403,
   "PL-2: un grant de otro uid no es persona")
ok(cliente_estado(native_http_principal={**GRANT, "subject": "admin"}).get(f"{B}/puertas").status_code == 403,
   "PL-2: un subject suelto (sin el formato de login) no es persona")
tp = NS(principal="luis@ejemplo.org", provider="portal", scopes=())
r = cliente_estado(token_authenticated=True, token_principal=tp).get(f"{B}/puertas")
ok(r.status_code == 200 and r.json()["persona"] == "luis", f"PL-2: un token de servicio verificado cuenta si su principal está en aprobadores ({r.status_code})")
ok(cliente_estado(token_authenticated=True, token_principal=NS(principal="robot", provider="portal", scopes=())).get(f"{B}/puertas").status_code == 403,
   "PL-2: un token de servicio que no está en aprobadores no decide")
(HOME / "aprobadores.json").write_text(json.dumps(apr))

# ── Jev desde el panel: cambiar el modo y deshacer una decisión suya ────────────────────────────────────────────────
r = d.post(f"{B}/jev", json={"tablero": "demo", "modo": "auto"})
ok(r.status_code == 200 and r.json()["proyectos"]["demo"] == "auto" and r.json()["cambiado_por"] == "ana", "el panel cambia el modo de Jev de un proyecto")
ok(d.post(f"{B}/jev", json={"tablero": "demo", "modo": "loco"}).status_code == 409, "un modo desconocido se rechaza")
ok(cliente(host="10.0.0.5").post(f"{B}/jev", json={"modo": "auto"}).status_code == 403, "nadie de fuera cambia el modo de Jev")
p2 = {**puerta, "id": "g2", "tipo": "plan", "fase": "", "preguntas": [], "telegram": [],
      "opciones": [{"verbo": "conforme", "etiqueta": "✅ Conforme"}, {"verbo": "cambios", "etiqueta": "✏️", "texto": True}]}
(HOME / "puertas/g2.json").write_text(json.dumps(p2))
tg.N.aplicar_jev("g2", {"choice": "conforme", "p": 0.97, "confidence": "high", "modelo": "jev-test"})
v = next(x for x in d.get(f"{B}/puertas").json()["puertas"] if x["id"] == "g2")
ok(v["estado"] == "decidida" and v["decision"]["canal"] == "jev" and v["decision"]["prueba"]["p"] == "0.970" and v["puedo_deshacer"],
   "el panel ve la decisión de Jev y puede deshacerla")
ok(d.post(f"{B}/deshacer/g2").json()["estado"] == "abierta", "deshacer a Jev desde el panel")

# ── Configuración y proyecto nuevo (secciones de la pestaña SDD) ───────────────────────────────────────────────────
r = d.get(f"{B}/config").json()
ok(r["carpeta"] == "~/proyectos-sdd" and r["stack_defecto"] == "web-vite" and len(r["stacks"]) >= 4 and r["jev"]["defecto"] == "humano",
   "config: carpeta y stacks por defecto, y los ajustes de Jev")
r = d.post(f"{B}/config", json={"carpeta": str(T / "proys"), "stack_defecto": "python"}).json()
ok(r["carpeta"] == str(T / "proys") and r["stack_defecto"] == "python", "config: cambia la carpeta y el stack por defecto")
ok(d.post(f"{B}/config", json={"carpeta": "relativa"}).status_code == 409, "config: una carpeta relativa se rechaza")
ok(d.post(f"{B}/config", json={"stacks": []}).status_code == 409, "config: no se puede quedar sin stacks")
ok(cliente(host="10.0.0.5").post(f"{B}/config", json={"carpeta": "/tmp"}).status_code == 403, "config: nadie de fuera la cambia")
os.environ.pop("HERMES_SDD_DESHACER_S")
r = d.post(f"{B}/config", json={"deshacer_s": 300}).json()
ok(r["deshacer_s"] == 300, "config: la ventana para deshacer se guarda en segundos")
ok(d.post(f"{B}/config", json={"deshacer_s": 3}).status_code == 409, "config: una ventana de menos de 10 s se rechaza")
os.environ["HERMES_SDD_DESHACER_S"] = "180"
r = d.post(f"{B}/jev/ajustes", json={"defecto": "consejo", "umbral": 0.95, "piloto": ["plan", "ruta"]}).json()
ok(r["defecto"] == "consejo" and r["umbral"] == 0.95 and r["piloto"] == ["ruta", "plan"], "Jev: modo por defecto, umbral y puertas del piloto")
ok(d.post(f"{B}/jev/ajustes", json={"umbral": 0.2}).status_code == 409, "Jev: un umbral por debajo de 0.5 se rechaza")
r = d.post(f"{B}/nuevo", json={"nombre": "x", "que": "corto"})
ok(r.status_code == 409 and not (T / "proys" / "x").exists(), "nuevo: lo que no procede se rechaza sin crear nada")
ok(cliente(host="10.0.0.5").post(f"{B}/nuevo", json={"nombre": "otra", "que": "una app que nadie de aquí pidió, desde fuera"}).status_code == 403,
   "nuevo: nadie de fuera crea proyectos")

# ── PL-9: la caché de modelos de Hermes está en HERMES_HOME (agent/models_dev.py: get_hermes_home()), no siempre en ~/.hermes
casa, hh = T / "casa", T / "hermes-home"; casa.mkdir(); hh.mkdir()
(hh / "models_dev_cache.json").write_text(json.dumps({"openrouter": {"models": {"anthropic/claude-opus-9.9": {}}}}))
viejo = {k: os.environ.get(k) for k in ("HOME", "HERMES_HOME")}
os.environ.update(HOME=str(casa), HERMES_HOME=str(hh))
try:
    ok(api.PR.modelos_openrouter().get("opus") == ["anthropic/claude-opus-9.9"], "PL-9: la caché de modelos se lee de HERMES_HOME")
finally:
    for k, v in viejo.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v

# ── PL-1: el panel corre en el loop del gateway; una ruta lenta no puede parar lo demás (puertas, firma, Jev, avisos) ──
LENTO = 2
(T / "bin").mkdir(); (T / "arnes").mkdir()
(T / "bin/hermes").write_text(f"#!/bin/sh\nsleep {LENTO}\necho '" + json.dumps([{"slug": "demo", "default_workdir": str(R)}]) + "'\n")
(T / "bin/hermes").chmod(0o755); os.environ["PATH"] = f"{T / 'bin'}{os.pathsep}{os.environ['PATH']}"
# deja constancia de cuándo entra y cuándo sale: dos altas a la vez reescriben encargados.json y se pisarían
(T / "arnes/encargado.sh").write_text(f'echo entra >> "{T}/altas"; sleep {LENTO}; echo sale >> "{T}/altas"; echo "encargado de $2"\n')
(HOME / "instalacion.json").write_text(json.dumps({"root": str(T / "arnes")})); (R / ".sdd/hermes").mkdir(parents=True, exist_ok=True)

async def sin_bloquear():
    import httpx, time
    app = FastAPI(); app.state.auth_required = False; app.include_router(api.router, prefix=B)
    async def parones(*peticiones):
        """Las respuestas y el mayor parón (s) de una corrutina que debería avanzar cada 50 ms mientras tanto."""
        peor, fin = 0.0, False
        async def late():
            nonlocal peor
            t = time.monotonic()
            while not fin:
                await asyncio.sleep(0.05); ahora = time.monotonic(); peor = max(peor, ahora - t); t = ahora
        l = asyncio.create_task(late()); await asyncio.sleep(0.1)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://panel", timeout=60) as cl:
            rs = await asyncio.gather(*(cl.request(*p[:2], **(p[2] if len(p) > 2 else {})) for p in peticiones))
        await asyncio.sleep(0.1); fin = True; await l
        return rs, peor
    alta = ("POST", f"{B}/encargado", {"json": {"tablero": "demo"}})
    (r, r2), peor = await parones(alta, alta)
    ok(r.status_code == r2.status_code == 200 and "encargado de" in r.json()["salida"] and peor < LENTO / 2,
       f"/encargado no para el loop del gateway (parón de {peor:.1f} s)")
    ok((T / "altas").read_text().split() == ["entra", "sale"] * 2, "y dos altas a la vez van una detrás de otra")
    (r,), peor = await parones(("POST", f"{B}/encargado", {"json": {"tablero": "otro"}}))
    ok(r.status_code == 404 and peor < LENTO / 2, f"/encargado de un proyecto que no existe: 404, sin parar el loop ({peor:.1f} s)")
    (r,), peor = await parones(("GET", f"{B}/proyectos"))
    ok([p["tablero"] for p in r.json()["proyectos"]] == ["demo"] and peor < LENTO / 2, f"/proyectos no para el loop del gateway (parón de {peor:.1f} s)")
    real = api.N.fichero_evidencia
    api.N.fichero_evidencia = lambda *a: (time.sleep(LENTO), real(*a))[1]   # un disco lento (o 25 MB que codificar)
    try:
        (r,), peor = await parones(("GET", f"{B}/evidencia64/g1/a.png"))
        ok(r.json()["datos"].startswith("data:image/png;base64,") and peor < LENTO / 2, f"evidencia64 no para el loop del gateway (parón de {peor:.1f} s)")
        (r,), _ = await parones(("GET", f"{B}/evidencia64/g1/nohay.png"))
        ok(r.status_code in (404, 409), "y una evidencia que no existe se sigue rechazando")
    finally:
        api.N.fichero_evidencia = real
asyncio.run(sin_bloquear())
sys.exit(1 if fallos else 0)
