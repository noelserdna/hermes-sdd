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
