"""El tema del encargado, en el plugin (lo lanza tests/encargado-tema.sh, con su HOME y su `hermes` falso): /encargado pide el
reinicio con SIGUSR1 en vez de dar el tema por enlazado, y el gateway que arranca después activa las rutas pendientes."""
import asyncio, importlib.util, json, os, shutil, signal, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp()); HOME = T / "home"; (HOME / "puertas").mkdir(parents=True)
os.environ.update(HERMES_SDD_HOME=str(HOME), HERMES_SDD_GATEWAY="1")
spec = importlib.util.spec_from_file_location("hsdd_e", ROOT / "plugin/hermes-sdd/__init__.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
falso = str(Path.home() / ".local/bin/hermes")
if [f"{d}/hermes" for d in m.PATH_CMDS.split(":") if os.access(f"{d}/hermes", os.X_OK)] != [falso] or not os.environ.get("FALSO"):
    sys.exit("FAIL el plugin usaría un hermes de verdad")   # nunca reiniciar el gateway de quien lanza la prueba

fallos = 0
def ok(c, t):
    global fallos
    print(("ok   " if c else "FAIL ") + t); fallos += (not c)

(T / "arnes").mkdir()
(T / "arnes/encargado.sh").write_text(f'echo "$*" >> "{T}/ordenes"; [ ! -f "{T}/falla" ]\n')
(HOME / "instalacion.json").write_text(json.dumps({"root": str(T / "arnes")}))
ordenes = lambda: (T / "ordenes").read_text().splitlines() if (T / "ordenes").exists() else []
senales = []
signal.signal(signal.SIGUSR1, lambda *_: senales.append(time.time()))

class Bot:
    def __init__(s): s.textos = []
    async def create_forum_topic(s, chat_id, name): return NS(message_thread_id=4242)
    async def send_message(s, chat_id, text, **k): s.textos.append(text)

async def enlazar(supervisado):
    bot = Bot(); m._RT["app"] = NS(bot=bot); senales.clear()
    m._supervisado = lambda: supervisado
    m.operacion.REINICIO_S = 0.1
    r = await m._tema_encargado("tienda", "/repos/tienda", "111")
    await asyncio.sleep(0.6)
    return r + "\n" + "\n".join(bot.textos)

t = asyncio.run(enlazar(True))
ok(any(o.startswith("tema /repos/tienda 111 4242") for o in ordenes()), "/encargado enlaza el tema")
ok(len(senales) == 1, f"/encargado pide al propio gateway que se reinicie al quedar libre ({len(senales)} señales)")
ok("en un minuto" not in t and "quede libre" in t, f"y no da el tema por listo ({t[-160:]!r})")
t = asyncio.run(enlazar(False))
ok(not senales and "hermes gateway restart" in t, "sin supervisor no se apaga a sí mismo: pide reiniciarlo a mano")

# pedirlo otra vez con la ruta escrita pero sin cargar: ni «escríbele allí» ni otro tema; se vuelve a pedir el reinicio
async def repetir(pendiente):
    async def proyectos(): return {"tienda": "/repos/tienda"}
    async def cli(*a, timeout=60): return json.dumps([{"name": "encargado-tienda"}])
    m._proyectos, real, m._cli = proyectos, m._cli, cli
    m._autorizado_en_sesion = lambda: ("ana", "111"); m._supervisado = lambda: True; senales.clear()
    (HOME / "encargados.json").write_text(json.dumps({"sdd-p-tienda": "/repos/tienda"}))
    f = HOME / "rutas-pendientes/sdd-p-tienda"; f.parent.mkdir(exist_ok=True)
    f.write_text("1\n\n/repos/tienda\n") if pendiente else f.unlink(missing_ok=True)
    r = await m._cmd_encargado("tienda"); await asyncio.sleep(0.4)
    m._cli = real; f.unlink(missing_ok=True)
    return r
t = asyncio.run(repetir(True))
ok("quede libre" in t and len(senales) == 1, f"/encargado con el tema aún sin activar: lo dice y vuelve a pedir el reinicio ({t!r})")
t = asyncio.run(repetir(False))
ok("escríbele allí" in t and not senales, "/encargado con el tema ya activo: escríbele allí, sin reiniciar nada")

# H8-espera: crear el encargado tarda (en hermes-win, ~39 llamadas a la CLI de Hermes de 3,5-8,6 s cada una: 2 min 20 s
# medidos el 12-dic) y /encargado no decía nada entretanto. Ahora avisa antes de empezar
async def nuevo():
    pasos = []
    class B(Bot):
        async def send_message(s, chat_id, text, **k): pasos.append(("mensaje", text))
    async def proyectos(): return {"tienda": "/repos/tienda"}
    async def cli(*a, timeout=60):
        pasos.append(("cli", " ".join(a[-3:])))
        return "[]"
    async def tema(*a, **k): return "tema"
    m._RT["app"] = NS(bot=B()); m._proyectos, real, m._cli, m._tema_encargado = proyectos, m._cli, cli, tema
    m._autorizado_en_sesion = lambda: ("ana", "111")
    (HOME / "encargados.json").write_text("{}")
    try:
        await m._cmd_encargado("tienda")
    finally:
        m._cli = real
    return pasos
p = asyncio.run(nuevo())
i = next((n for n, x in enumerate(p) if x[0] == "cli" and "crear" in x[1]), -1)
ok(i > 0 and any(x[0] == "mensaje" and "tienda" in x[1] for x in p[:i]), f"/encargado de un proyecto sin encargado avisa antes de prepararlo, que tarda ({p})")

# el arranque: register() activa las rutas que esperaban a otro proceso
class Ctx:
    def __getattr__(s, n): return lambda *a, **k: None
pend = HOME / "rutas-pendientes"; pend.mkdir(exist_ok=True)
yo = f"{os.getpid()}\n{m.N._arranque(os.getpid())}\n"
def arranca():
    (T / "ordenes").unlink(missing_ok=True); m._arrancar_bucle = lambda: "prueba"
    m.register(Ctx()); fin = time.time() + 4
    while time.time() < fin and not ordenes(): time.sleep(0.1)
    time.sleep(0.2); return ordenes()
(pend / "sdd-p-tienda").write_text("1\nThu Jan 1 00:00:00 1970\n/repos/tienda\n")
(pend / "sdd-p-nueva").write_text(yo + "/repos/nueva\n")
o = arranca()
ok(o == ["activar /repos/tienda"], f"el gateway que arranca activa lo pendiente, no lo que se enlazó con él ya en marcha ({o})")
(pend / "sdd-p-tienda").write_text(f"{os.getpid()}\nThu Jan 1 00:00:00 1970\n/repos/tienda\n")
ok(arranca() == ["activar /repos/tienda"], "el mismo pid con otra hora de arranque es otro gateway (tras reiniciar la máquina)")
(pend / "sdd-p-tienda").write_text("\n\n/repos/tienda\n")
ok(arranca() == ["activar /repos/tienda"], "enlazado con el gateway parado: lo activa el primero que arranca")
os.environ["HERMES_SDD_GATEWAY"] = "0"
ok(arranca() == [], "fuera del gateway (panel, línea de órdenes) no se activa nada")
shutil.rmtree(T, ignore_errors=True)
sys.exit(1 if fallos else 0)
