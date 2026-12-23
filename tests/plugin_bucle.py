"""Arranque del bucle del gateway sin Telegram (hermético: sin red, sin kanban, sin Hermes). tests/plugin_bucle.sh lo lanza.
   · fuera del gateway no arranca; en el gateway arranca aunque Telegram no enganche (en su hilo si no hay loop)
   · un solo bucle por $HERMES_SDD_HOME (flock en bucle.lock): otra carga del plugin u otro proceso no lanzan otro
   · cuando Telegram engancha, el bucle pasa al loop del gateway (no hay dos) y un segundo enganche lo reutiliza
   · sin Telegram firma lo decidido en el panel y lo decidido con decidir.sh --en, no lo local inmediato
   · vigía: etapa «running» sin latido en su repo más de 30 min → alertas.json (panel) y un aviso por Telegram"""
import asyncio, importlib.util, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp()); HOME = T / "home"; (HOME / "puertas").mkdir(parents=True)
os.environ.update(HERMES_SDD_HOME=str(HOME), TELEGRAM_HOME_CHANNEL="111")
os.environ.pop("HERMES_SDD_GATEWAY", None)


def cargar(nombre):
    spec = importlib.util.spec_from_file_location(nombre, ROOT / "plugin/hermes-sdd/__init__.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    async def ninguno(): return {}
    async def sin_tarjetas(b): return []
    m._proyectos, m._tarjetas = ninguno, sin_tarjetas   # sin kanban: nada de limpiar ni reintentar proyectos reales
    return m


fallos = 0
def ok(c, t):
    global fallos
    print(("ok   " if c else "FAIL ") + t); fallos += (not c)

def esperar(cond, s=20):
    fin = time.time() + s
    while time.time() < fin:
        if cond():
            return True
        time.sleep(0.2)
    return False

# arnés falso: firmar.sh firma si existe la decisión del repo
(T / "arnes").mkdir(); (T / "arnes/firmar.sh").write_text('echo "firmado $2"; [ -f "$1/.sdd/hermes/decisiones/$2.json" ]')
(HOME / "instalacion.json").write_text(json.dumps({"root": str(T / "arnes")}))
R = T / "repo"; (R / ".sdd/hermes/decisiones").mkdir(parents=True)
def decidida(gid, canal, **extra):
    (R / f".sdd/hermes/decisiones/{gid}.json").write_text("{}")
    (HOME / f"puertas/{gid}.json").write_text(json.dumps({"id": gid, "tipo": "plan", "estado": "decidida", "repo": str(R),
        "tablero": "", "titulo": "Plan", "firmar_en": 0, "decision": {"actor": {"canal": canal}}, **extra}))
estado = lambda gid: json.loads((HOME / f"puertas/{gid}.json").read_text())["estado"]

# 1. fuera del gateway (CLI, panel, workers) el registro no arranca nada
os.environ["HERMES_SDD_GATEWAY"] = "0"
m = cargar("hsdd_a")
ok(m._arrancar_bucle() == "no es el gateway" and m._RT.get("candado") is None and m._RT.get("hilo") is None,
   "fuera del gateway no arranca el bucle ni toma el candado")
os.environ.pop("HERMES_SDD_GATEWAY")
argv = sys.argv[:]; sys.argv[1:] = ["gateway", "run", "--external-supervisor"]
ok(m._es_gateway(), "reconoce el proceso del gateway por «gateway run»")
sys.argv[:] = argv
ok(not m._es_gateway(), "y no lo confunde con otro proceso")
# PL-9: Hermes 1.0 marca el proceso con begin_process("gateway") y lo dice por la función pública current_process_kind();
# _STATE es interno y puede cambiar de forma en cualquier versión. Un módulo falso sin _STATE, como el de una versión que
# lo renombre, tiene que seguir reconociendo el gateway.
import types
falsos = {n: types.ModuleType(n) for n in ("hermes_cli", "hermes_cli.observability", "hermes_cli.observability.shared_metrics_process")}
falsos["hermes_cli.observability.shared_metrics_process"].current_process_kind = lambda: "gateway"
falsos["hermes_cli"].observability = falsos["hermes_cli.observability"]
falsos["hermes_cli.observability"].shared_metrics_process = falsos["hermes_cli.observability.shared_metrics_process"]
antes = {n: sys.modules.get(n) for n in falsos}
sys.modules.update(falsos)
try:
    ok(m._es_gateway(), "PL-9: reconoce el gateway por current_process_kind() de Hermes, sin tocar su _STATE interno")
    falsos["hermes_cli.observability.shared_metrics_process"].current_process_kind = lambda: "cli"
    ok(not m._es_gateway(), "PL-9: y un proceso que Hermes marca como otra cosa no es el gateway")
finally:
    for n, v in antes.items():
        if v is None: sys.modules.pop(n, None)
        else: sys.modules[n] = v

# 2. en el gateway, sin loop en marcha al registrar y sin Telegram: bucle en su hilo, con el candado
os.environ["HERMES_SDD_GATEWAY"] = "1"
decidida("p_panel", "dashboard"); decidida("p_local", "local"); decidida("p_en", "local", firma_gateway=True)
r = m._arrancar_bucle()
ok(r == "hilo" and m._RT["hilo"].is_alive(), f"en el gateway arranca sin Telegram, en su hilo ({r})")
ok((HOME / "bucle.lock").read_text().strip() == str(os.getpid()), "bucle.lock con el pid del gateway")
ok(esperar(lambda: estado("p_panel") == "firmada" and estado("p_en") == "firmada"),
   "sin Telegram firma lo decidido en el panel y lo de decidir.sh --en")
ok(estado("p_local") == "decidida", "lo local sin --en no lo firma el gateway (lo firma decidir.sh)")
ok(esperar(lambda: (HOME / "latido.json").exists()), "deja latido")
lat = json.loads((HOME / "latido.json").read_text())
ok(lat.get("pid") == os.getpid() and lat.get("telegram") is False, "latido sin Telegram")

# 3. un solo bucle: otra carga del plugin en el mismo proceso, y otro proceso, no lanzan otro
m2 = cargar("hsdd_b")
ok(m2._arrancar_bucle() == "ya hay un bucle" and m2._RT.get("hilo") is None, "otra carga del plugin no lanza un segundo bucle")
otro = subprocess.run([sys.executable, "-c", "import fcntl,os,sys\nfd=os.open(sys.argv[1],os.O_RDWR)\n"
                       "try:\n fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB); print('tomado')\nexcept OSError: print('ocupado')",
                       str(HOME / "bucle.lock")], capture_output=True, text=True).stdout.strip()
ok(otro == "ocupado", "otro proceso encuentra el candado ocupado")


# 4. Telegram engancha (en el loop del gateway): el bucle pasa a ese loop; el hilo termina; un segundo enganche lo reutiliza
async def engancha():
    m._RT["app"] = NS(bot=None)
    m._asegurar_bucle(); t1 = m._RT["bucle"]
    m._asegurar_bucle(); t2 = m._RT["bucle"]
    ok(t1 is t2 and not t1.done(), "un segundo enganche de Telegram reutiliza el bucle")
    fin = time.time() + 20
    while m._RT["hilo"].is_alive() and time.time() < fin:
        await asyncio.sleep(0.3)
    ok(not m._RT["hilo"].is_alive() and not t1.done(), "el bucle sin Telegram cede el sitio al del gateway: queda uno solo")
    m2._RT["app"] = NS(bot=None); m2._asegurar_bucle()
    ok(m2._RT.get("bucle") is None, "Telegram enganchado en otra carga sin el candado no lanza otro bucle")
    m._parar_bucle()
    await asyncio.sleep(0.1)
    ok(m._RT.get("candado") is None and t1.done(), "al descargar el plugin el bucle se para y suelta el candado")
asyncio.run(engancha())
ok(m2._arrancar_bucle() == "hilo", "soltado el candado, otra carga puede tomarlo")
m2._parar_bucle()


# 5. vigía: etapa en marcha sin latido en su repo
async def vigia():
    v = cargar("hsdd_c"); R2 = T / "lento"; (R2 / ".sdd/hermes/runs").mkdir(parents=True); (R2 / ".git").mkdir()
    viejo = time.time() - 3 * 3600
    for f in (R2 / ".sdd/hermes/runs/r1.json", R2 / ".git/index"):
        f.write_text("x"); os.utime(f, (viejo, viejo))
    tarjeta = {"id": "t_9", "title": "Implementar FASE-1", "status": "running", "assignee": "sdd-estacion",
               "started_at": int(viejo)}
    ok(len(v.PR.sin_latido(str(R2), [tarjeta])) == 1, "hsdd_proyectos: etapa running sin latido > 30 min")
    (R2 / ".git/index").write_text("y")
    ok(v.PR.sin_latido(str(R2), [tarjeta]) == [], "un commit reciente (índice de git) cuenta como latido")
    os.utime(R2 / ".git/index", (viejo, viejo))
    ok(v.PR.sin_latido(str(R2), [{**tarjeta, "status": "ready"}]) == [], "sin tarjeta running no hay aviso")
    async def proys(): return {"lento": str(R2)}
    async def tarjs(b): return [tarjeta]
    v._proyectos, v._tarjetas = proys, tarjs
    enviados = []
    class Bot:
        async def send_message(s, chat_id, text, **k): enviados.append(text)
    await v._vigia_etapas(None)
    ok(json.loads((HOME / "alertas.json").read_text())["proyectos"].get("lento") and not enviados,
       "sin Telegram queda en alertas.json para el panel")
    await v._vigia_etapas(Bot()); await v._vigia_etapas(Bot())
    ok(len(enviados) == 1 and "Implementar FASE-1" in enviados[0], f"con Telegram avisa una sola vez ({len(enviados)})")
    tarjeta["status"] = "done"; await v._vigia_etapas(Bot())
    ok(json.loads((HOME / "alertas.json").read_text())["proyectos"] == {}, "recuperada, desaparece del panel")
asyncio.run(vigia())

# 5a. H8-avisos: Telegram frena (RetryAfter: «espera N s») un aviso del vigía. Se daba por enviado y se perdía (H1 solo
#     lo arregló para las puertas). Ahora no se marca: sale cuando acaba la espera, y una sola vez
async def vigia_frenado():
    v = cargar("hsdd_frenado"); R3 = T / "callada"; (R3 / ".sdd/hermes/runs").mkdir(parents=True); (R3 / ".git").mkdir()
    viejo = time.time() - 3 * 3600
    for f in (R3 / ".sdd/hermes/runs/r1.json", R3 / ".git/index"):
        f.write_text("x"); os.utime(f, (viejo, viejo))
    tarjeta = {"id": "t_8", "title": "Implementar FASE-2", "status": "running", "assignee": "sdd-estacion", "started_at": int(viejo)}
    async def proys(): return {"callada": str(R3)}
    async def tarjs(b): return [tarjeta]
    v._proyectos, v._tarjetas = proys, tarjs
    (HOME / "alertas_avisadas.json").unlink(missing_ok=True)
    class RetryAfter(Exception):
        retry_after = 1
    enviados, frenos = [], [1]
    class Bot:
        async def send_message(s, chat_id, text, **k):
            if frenos[0]:
                frenos[0] -= 1; raise RetryAfter("Flood control exceeded. Retry in 1 seconds")
            enviados.append(text)
    v.log.disabled = True
    try:
        await v._vigia_etapas(Bot())
        await v._vigia_etapas(Bot())   # aún dentro de la espera
        ok(not enviados, f"aviso de etapa sin latido frenado: no sale durante la espera ({len(enviados)})")
        await asyncio.sleep(1.2); await v._vigia_etapas(Bot()); await v._vigia_etapas(Bot())
        ok(len(enviados) == 1 and "Implementar FASE-2" in enviados[0], f"y al acabarla sale, una vez ({len(enviados)})")
        # el de «Claude no tiene sesión»: tampoco se da por avisado si Telegram lo frena
        (HOME / "sdd.json").write_text(json.dumps({"resumenes": [], "mensaje_vivo": False, "mantenimiento": None}))
        (HOME / "cuota.json").write_text(json.dumps({"motivo": "sesion", "reset_at": time.time() + 3600}))
        async def nada(): return {}
        v._proyectos = nada
        enviados.clear(); frenos[0] = 1; v._RT.tg_hasta = 0
        await v._vigia(Bot())
        await asyncio.sleep(1.2); await v._vigia(Bot()); await v._vigia(Bot())
        ok(sum("no tiene sesión" in t for t in enviados) == 1, f"aviso de sesión frenado: sale al acabar la espera, una vez ({enviados})")
    finally:
        v.log.disabled = False
        for f in ("sdd.json", "cuota.json", "alertas_avisadas.json"):
            (HOME / f).unlink(missing_ok=True)
asyncio.run(vigia_frenado())

# 5b. PL-4: hermes-sdd apagado en el perfil por defecto con el gateway en marcha (un clic en Hermes Desktop): el bucle que
#     aún corre lo dice por Telegram, una vez; si se vuelve a apagar, otra
async def plugin_apagado():
    v = cargar("hsdd_pl4"); enviados = []; activo = [True]; pedidas = []
    class Bot:
        async def send_message(s, chat_id, text, **k):
            if "plugin" in text: enviados.append(text)   # (el resumen programado también sale por aquí)
    async def cli(*a, **k):
        pedidas.append(a)
        if a[:5] != ("hermes", "-p", "default", "config", "get"):
            return "[]"
        if activo[0] is None:
            raise RuntimeError("hermes no responde")
        return json.dumps({"enabled": ["google"] + (["hermes-sdd"] if activo[0] else []), "disabled": []})
    v._cli = cli
    async def vuelta(a):
        activo[0] = a; v._RT["plugin_visto"] = 0.0
        await v._vigia(Bot())
        return len(enviados)
    ok(await vuelta(True) == 0, "plugin activo: el vigía no dice nada")
    n = await vuelta(False)
    ok(n == 1 and "hermes plugins enable hermes-sdd" in enviados[0], f"plugin apagado: avisa por Telegram y dice cómo encenderlo ({n})")
    ok(await vuelta(False) == n == 1, "sigue apagado: no lo repite")
    ok(await vuelta(None) == n == 1, "si Hermes no responde, no se inventa nada")
    await vuelta(True)
    ok(await vuelta(False) == 2, "encendido y apagado otra vez: avisa de nuevo")
    antes = len(pedidas); await v._vigia(Bot())
    ok(antes > 0 and not [a for a in pedidas[antes:] if "plugins" in a], "no lo pregunta en cada vuelta (cada 5 min)")
asyncio.run(plugin_apagado())

# 6. Jev con un estado demasiado grande (material-montana: «HTTP 400 max_tokens_exceeded» y la puerta sin juicio): se
#    vuelve a preguntar con menos contexto
async def jev_grande():
    m = cargar("hsdd_d"); tamanos = []
    async def una(puerta, n):
        tamanos.append(n)
        return {"error": 'HTTP 400: {"detail":{"error_type":"max_tokens_exceeded"}}'} if n > 40000 else {"choice": "conforme", "p": 0.9}
    m.bucle._consultar_jev_una = una
    j = await m.bucle._consultar_jev({"id": "g1"})
    ok(j.get("choice") == "conforme" and tamanos == [90000, 40000], f"Jev: si no le cabe, pregunta otra vez con menos contexto ({tamanos})")
    tamanos.clear()
    async def otra(puerta, n):
        tamanos.append(n); return {"error": "HTTP 500"}
    m.bucle._consultar_jev_una = otra
    j = await m.bucle._consultar_jev({"id": "g1"})
    ok(j.get("error") == "HTTP 500" and tamanos == [90000], "Jev: otro error no se reintenta aquí")
asyncio.run(jev_grande())

# 7. Reglas antes del modelo (hsdd_nucleo.regla_jev): una puerta limpia de plan la firma una regla en nombre de Jev sin
#    llamarlo; una vetada va a una persona sin llamarlo; una de requisitos iniciales sí se le pregunta
async def reglas():
    m = cargar("hsdd_r"); llamadas = []
    async def modelo(puerta):
        llamadas.append(puerta["id"]); return {"choice": "acepto", "p": 0.95, "modelo": "jev"}
    m.bucle._consultar_jev = modelo; m._consultar_jev = modelo   # el bucle lo llama a través del paquete (P)
    (HOME / "jev.json").write_text(json.dumps({"defecto": "auto"}))
    def puerta(gid, tipo, opciones, **extra):
        d = {"id": gid, "tipo": tipo, "estado": "abierta", "repo": str(R), "tablero": "repo", "opciones": opciones, **extra}
        (HOME / f"puertas/{gid}.json").write_text(json.dumps(d)); return d
    pl = await m.bucle._jev_en_puerta(HOME / "puertas/gr1.json", puerta("gr1", "plan", [{"verbo": "conforme", "etiqueta": "✅"}]))
    fa = await m.bucle._jev_en_puerta(HOME / "puertas/gr2.json", puerta("gr2", "fase", [{"verbo": "acepto", "etiqueta": "✅"}], bloqueo=True))
    rq = await m.bucle._jev_en_puerta(HOME / "puertas/gr3.json", puerta("gr3", "requisitos", [{"verbo": "acepto", "etiqueta": "✅"}]))
    ok(pl.get("estado") == "decidida" and pl["jev"].get("regla") and pl["jev"]["decide"], f"regla: el plan limpio lo firma una regla ({pl.get('jev')})")
    ok(not fa["jev"]["decide"] and "calidad" in fa["jev"]["motivo"], "regla: la FASE bloqueada va a una persona")
    ok(llamadas == ["gr3"], f"regla: al modelo solo se le pregunta por los requisitos iniciales ({llamadas})")
    (HOME / "jev.json").unlink()
asyncio.run(reglas())


# 7. EJ-3/PL-10: los hooks del kanban de Hermes 1.0 (on_kanban_worker_exited, on_kanban_worker_stale_claim,
#    on_kanban_dispatch_tick; disparan en el despachador, que va dentro del gateway) son la señal temprana: un worker que
#    sale sin outcome se ve en la siguiente vuelta (5 s), sin esperar al sondeo de reintentos y avisos (cada 12 vueltas,
#    1 min), que se queda como red. El hook solo apunta la señal: no hace trabajo en el hilo del despachador.
async def hooks_kanban():
    for f in (HOME / "puertas").glob("*.json"):   # las de las pruebas anteriores: la vuelta no tiene que tocar el kanban
        f.unlink()
    m = cargar("hsdd_h"); hooks = {}
    class Ctx:
        def register_telegram_handler(s, f): pass
        def register_command(s, *a, **k): pass
        def register_hook(s, nombre, f, **k): hooks[nombre] = f
    os.environ["HERMES_SDD_GATEWAY"] = "0"   # sin bucle propio: las vueltas las da la prueba
    try:
        m.register(Ctx())
    finally:
        os.environ.pop("HERMES_SDD_GATEWAY", None)
    ok({"on_kanban_worker_exited", "on_kanban_worker_stale_claim", "on_kanban_dispatch_tick"} <= set(hooks),
       f"EJ-3: register() se suscribe a los hooks del kanban ({sorted(hooks)})")
    hechos = []
    async def reintentar(bot): hechos.append("reintentos")
    async def vigia(bot): hechos.append("vigía")
    m._reintentar_perdidos, m._vigia = reintentar, vigia
    await m.bucle._vuelta(1, con_bot=False)
    ok(hechos == [], f"sin señal, una vuelta que no toca no sondea ({hechos})")
    f = hooks.get("on_kanban_worker_exited")
    if f:   # payload de Hermes 1.0.2 (kanban_db_dispatch.py: worker salido sin outcome y reclamado por pid muerto)
        f(task_id="t_1", profile_name="default", board="tienda", assignee="sdd-estacion", run_id=3, worker_pid=4242,
          exit_kind="clean_exit", exit_code=0, outcome="crashed", retry_status="blocked")
    await m.bucle._vuelta(1, con_bot=False)
    ok("reintentos" in hechos and "vigía" in hechos, f"EJ-3: un worker salido sin outcome se mira en la vuelta siguiente ({hechos})")
    hechos.clear(); await m.bucle._vuelta(1, con_bot=False)
    ok(hechos == [], f"la señal se consume: la vuelta siguiente no repite ({hechos})")
    f = hooks.get("on_kanban_worker_exited")
    if f:   # una tarjeta que no es de la estación (otro tablero, otro perfil) no es asunto del arnés
        f(task_id="t_2", profile_name="default", board="otro", assignee="alguien", run_id=1, worker_pid=1,
          exit_kind="nonzero_exit", exit_code=1, outcome="crashed", retry_status="ready")
    await m.bucle._vuelta(1, con_bot=False)
    ok(hechos == [], f"un worker que no es de la estación no dispara nada ({hechos})")
    f = hooks.get("on_kanban_worker_stale_claim")
    if f:
        f(task_id="t_3", profile_name="default", board="tienda", assignee="sdd-estacion", run_id=4, worker_pid=1,
          heartbeat_stale=True, retry_status="ready")
    await m.bucle._vuelta(1, con_bot=False)
    ok("reintentos" in hechos, f"EJ-3: un claim caducado también ({hechos})")
    hechos.clear()
    f = hooks.get("on_kanban_dispatch_tick")
    vacio = NS(spawned=[], reclaimed=0, crashed=[], stale=0, timed_out=[], auto_blocked=[], rate_limited=[])
    if f:
        f(board="tienda", profile_name="default", dry_run=False, outcome="idle", result=vacio)
    await m.bucle._vuelta(1, con_bot=False)
    ok(hechos == [], f"un tick sin nada caído no dispara nada ({hechos})")
    if f:
        f(board="tienda", profile_name="default", dry_run=False, outcome="ok", result=NS(**{**vars(vacio), "timed_out": ["t_4"]}))
    await m.bucle._vuelta(1, con_bot=False)
    ok("reintentos" in hechos, f"EJ-3: un tick con una tarjeta caída (timed_out) dispara la mirada ({hechos})")
    sk = HOME / "senales-kanban.json"
    ok(sk.exists() and json.loads(sk.read_text()).get("ultima", {}).get("hook") == "on_kanban_dispatch_tick",
       "la última señal queda en senales-kanban.json (para /doctor y para medir cuánto se adelanta al sondeo)")
    # EJ-2: las tarjetas de sdd-despacho no son de ningún perfil y Hermes las salta (skipped_nonspawnable); con
    # «despachador»: "directo" en sdd.json, la vuelta siguiente lanza lib/despachador.py para ese tablero, con el Python
    # del gateway (el de Hermes). Con «llm» (por defecto) no lanza nada.
    (T / "arnes/lib").mkdir(exist_ok=True)
    marca = T / "despachado.txt"
    # El despachador importa hermes_cli. En hermes-win el gateway es `python3 -I -c '…sys.path.insert(0, hermes-agent)…'`
    # con sus dependencias en un venv que también añade a sys.path en tiempo de ejecución: un hijo con sys.executable y
    # el entorno no ve nada de eso (ModuleNotFoundError: hermes_cli, 23-dic). Aquí, un módulo que este proceso solo
    # alcanza por su sys.path, como el gateway.
    raiz = T / "raiz-hermes"; raiz.mkdir(exist_ok=True)
    (raiz / "hsdd_falso_hermes_cli.py").write_text("")
    sys.path.insert(0, str(raiz))
    os.environ.pop("PYTHONPATH", None)
    (T / "arnes/lib/despachador.py").write_text(
        "import sys\nimport hsdd_falso_hermes_cli\nopen(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n" % str(marca))
    hechos.clear()
    saltada = NS(**{**vars(vacio), "skipped_nonspawnable": ["t_5"]})
    if f:
        f(board="tienda", profile_name="default", dry_run=False, outcome="ok", result=saltada)
    await m.bucle._vuelta(1, con_bot=False)
    time.sleep(1)
    ok(not marca.exists() and hechos == [], f"con despachador «llm» (por defecto) una tarjeta saltada no lanza nada ({hechos})")
    (HOME / "sdd.json").write_text(json.dumps({"despachador": "directo"}))
    if f:
        f(board="tienda", profile_name="default", dry_run=False, outcome="ok", result=saltada)
    await m.bucle._vuelta(1, con_bot=False)
    ok(esperar(lambda: marca.exists(), 10) and marca.read_text().split() == ["--board", "tienda"] and hechos == [],
       f"EJ-2: con «directo», una tarjeta saltada por Hermes lanza el despachador de su tablero, sin sondeo "
       f"({marca.read_text() if marca.exists() else 'nada'} {hechos})")
    marca.unlink(missing_ok=True)
    await m.bucle._vuelta(1, con_bot=False); time.sleep(1)
    ok(not marca.exists(), "la señal se consume: sin tick nuevo no se lanza otro")
    (HOME / "sdd.json").unlink()
asyncio.run(hooks_kanban())
shutil.rmtree(T, ignore_errors=True)
sys.exit(1 if fallos else 0)
