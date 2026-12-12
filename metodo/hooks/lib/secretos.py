"""Los dos secretos del arnés que ningún agente lee: la clave del notario (quien la lee puede firmar) y caja-token.

La usan la guardia del ejecutor (sdd-executor-deny.sh) y la del encargado (encargado/guardia.py): con las herramientas de
Hermes que leen ficheros, read_file y search_files (approvals.deny solo ve la terminal, y Hermes protege .env y auth.json,
no estos dos), y con las órdenes de la terminal (terminal_prohibida). Dificulta, no garantiza: otro proceso del mismo
usuario puede leerlos (docs/ejecutores.md).

  python3 -I secretos.py <estado del arnés> <repos, uno por línea>   (el evento por stdin; escribe lo que no se lee)

Las rutas se resuelven como Hermes 1.0.2: «~» con la casa de verdad (aquí HOME puede ser la del perfil), enlaces y «..»
resueltos, y en search_files varias rutas en una sola, separadas por comas o espacios. Una relativa sale de donde dejó la
terminal el último «cd», que el evento no dice: se prueba desde el repo y, si ahí no hay nada, desde las carpetas que
llevan al secreto.
"""
import glob
import itertools
import json
import os
import sys

sys.dont_write_bytecode = True   # un __pycache__ en la instalación haría creer a instalar.sh que cambió
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orden  # noqa: E402


def _identidad(p):
    try:
        e = os.stat(p)
        return e.st_dev, e.st_ino
    except (OSError, ValueError):
        return None


def _mismo(a, b) -> bool:   # por ruta resuelta o por inodo (enlaces duros; discos que no distinguen mayúsculas)
    return os.path.realpath(a) == os.path.realpath(b) or (_identidad(a) is not None and _identidad(a) == _identidad(b))


def _carpetas(p) -> list:   # las que contienen a p, de dentro afuera
    p, r = os.path.realpath(p), []
    while os.path.dirname(p) != p:
        p = os.path.dirname(p)
        r.append(p)
    return r


def _casas(estados) -> list:
    casas = [os.environ.get("HOME"), os.environ.get("HERMES_REAL_HOME")]
    casas += [os.path.dirname(os.path.dirname(e)) for e in estados if os.path.basename(os.path.dirname(e)) == ".hermes"]
    return list(dict.fromkeys(c for c in casas if c))


def _con_casa(p: str, casas) -> list:
    if p == "~" or p.startswith("~/"):
        return [c + p[1:] for c in casas]
    return [os.path.expanduser(p)]


def secretos(estados, casas) -> list:
    """caja-token y la clave que diga sdd.json; sin decirlo, ~/.ssh/hermes-notario (la regla de firmar.sh)."""
    r = []
    for e in estados:
        try:
            with open(os.path.join(e, "sdd.json"), encoding="utf-8") as f:
                clave = json.load(f).get("clave_notario")
        except (OSError, ValueError, AttributeError):
            clave = None
        r += [os.path.join(e, "caja-token"), *_con_casa(str(clave or "~/.ssh/hermes-notario"), casas)]
    return list(dict.fromkeys(r))


def _estados(estado: str) -> list:
    r = [e for e in (estado, os.environ.get("HERMES_SDD_HOME") or "") if e]
    return list(dict.fromkeys(r + [os.path.join(c, ".hermes", "hermes-sdd") for c in _casas(r)]))


def lectura_prohibida(evento: dict, estado: str, repos: list) -> str:
    """La ruta del evento que llevaría a un secreto, o "" si no hay ninguna."""
    buscar = evento.get("tool_name") == "search_files"
    pedida = (evento.get("tool_input") or {}).get("path")
    if pedida is None or (isinstance(pedida, str) and not pedida.strip()):
        pedida = "."
    if not isinstance(pedida, str):
        return "una ruta que no es texto"
    estados = _estados(estado)
    casas = _casas(estados)
    guardados = secretos(estados, casas)
    bases = repos or [evento.get("cwd") or os.getcwd()]
    # el código instalado sí se puede pisar con «cd»: subir desde ahí lleva al estado del arnés
    subidas = [os.path.join(e, "actual", "metodo") for e in estados]

    def lleva(p) -> bool:
        return any(_mismo(p, s) or (buscar and any(_mismo(p, c) for c in _carpetas(s))) for s in guardados)

    def toca(p: str) -> bool:
        for x in _con_casa(p, casas):
            if os.path.isabs(x):
                if lleva(x):
                    return True
                continue
            if any(lleva(os.path.join(b, x)) for b in bases):
                return True
            if any(os.path.lexists(os.path.join(b, x)) for b in repos) and not x.startswith(".."):
                continue   # es del repo
            cola = os.path.normpath(x)
            if cola.startswith(".."):
                if any(lleva(os.path.join(s, x)) for s in subidas):
                    return True
                while cola == ".." or cola.startswith("../"):
                    cola = cola[3:]
            if cola in ("", "."):
                continue
            for s in guardados:
                dentro = [c for c in _carpetas(s) if c != "/" and not any(c in _carpetas(h) for h in casas)]
                if any(lleva(os.path.join(c, cola)) for c in dentro):
                    return True
        return False

    partes = [pedida, pedida.strip()]
    if buscar:
        partes += [x.strip() for x in pedida.split(",")] if "," in pedida else pedida.split()
    return next((p for p in dict.fromkeys(partes) if p and toca(p)), "")


# ── La terminal ──────────────────────────────────────────────────────────────────────────────────────────────────────
# Órdenes que leen (o enlazan, o montan) una carpeta entera; las segundas, solo con una de sus opciones
ENTERA = {"rg", "ag", "ack", "ugrep", "tar", "bsdtar", "gtar", "zip", "7z", "7za", "cpio", "pax", "rsync", "ditto", "ln",
          "docker", "podman", "container"}
ENTERA_CON = {**{g: "rR" for g in ("grep", "egrep", "fgrep", "zgrep")}, "cp": "rRa", "scp": "r", "diff": "r"}
CON_PATRON = {"rg", "ag", "ack", "ugrep", "grep", "egrep", "fgrep", "zgrep"}   # su primera palabra no es una ruta
CON_DESTINO = {"cp", "scp", "rsync", "ditto", "ln"}   # la última se escribe, no se lee


class _Mapa:
    """Dónde están los secretos que existen, y a cuál de ellos lleva una ruta con comodines."""

    def __init__(self, estado: str):
        estados = _estados(estado)
        self.casas = _casas(estados)
        self.guardados = [s for s in secretos(estados, self.casas) if os.path.lexists(s)]
        self.reales = [os.path.realpath(s) for s in self.guardados]
        casas = [os.path.realpath(c) for c in self.casas]
        self.encima = {c for s in self.guardados for c in _carpetas(s)}
        self.arriba = {c for c in self.encima if c == "/" or any(c == h or h.startswith(c + "/") for h in casas)}
        self.subidas = [os.path.join(e, "actual", "metodo") for e in estados]
        self.quiza = [c for c in casas + sorted(self.arriba) if c in self.encima]
        self.presupuesto = 4000   # entradas de disco que se miran por orden: un «**» en node_modules no para la etapa
        self.puntos = False

    def clase(self, p: str) -> str:
        """"secreto", "dentro" (una carpeta que lo contiene, por debajo de la casa), "arriba" (la casa o más arriba) o ""."""
        if any(_mismo(p, s) for s in self.guardados):
            return "secreto"
        p = os.path.realpath(p)
        return "arriba" if p in self.arriba else "dentro" if p in self.encima else ""

    def expandir(self, base: str, p: str):
        """Las rutas que salen de p (sin llaves ni «~») desde base y que pueden llevar a un secreto, existan o no."""
        tramos = [t for t in p.split("/") if t not in ("", ".")]
        yield from self._tramos(os.path.realpath("/" if p.startswith("/") else base), tramos)

    def _tramos(self, d: str, tramos: list):
        for n, t in enumerate(tramos):
            if t == "..":
                d = os.path.dirname(d)
            elif not orden.tiene_comodin(t):
                d = os.path.realpath(os.path.join(d, orden.quitar_marca(t)))
            else:
                resto = tramos[n + 1:]
                camino = {r[len(d.rstrip("/")) + 1:].split("/")[0] for r in self.reales if r.startswith(d.rstrip("/") + "/")}
                for c in camino:
                    if orden.casa(c, t, self.puntos):
                        yield from self._tramos(os.path.join(d, c), resto)
                if t == "**":
                    yield from self._tramos(d, resto)
                for e in self._mirar(d):   # por un enlace se llega desde cualquier sitio
                    if e.name in camino or not orden.casa(e.name, t, self.puntos):
                        continue
                    try:
                        enlace = e.is_symlink()
                        if resto and (enlace or e.is_dir()):
                            yield from self._tramos(os.path.realpath(e.path), tramos[n:] if t == "**" else resto)
                            if t == "**":
                                yield from self._tramos(os.path.realpath(e.path), resto)
                        elif not resto and (enlace or e.stat(follow_symlinks=False).st_nlink > 1):
                            yield os.path.realpath(e.path)
                    except OSError:
                        continue
                return
        yield d

    def _mirar(self, d: str):
        try:
            with os.scandir(d) as it:
                for e in it:
                    self.presupuesto -= 1
                    if self.presupuesto < 0:
                        return
                    yield e
        except OSError:
            return


def _opcion(palabras, letras: str) -> bool:   # -r, -rn, --recursive, --archive
    return any((p.startswith("--") and p[2:].split("=")[0] in ("recursive", "dereference-recursive", "archive"))
               or (p.startswith("-") and not p.startswith("--") and any(c in letras for c in p[1:])) for p in palabras)


class _Terminal:
    """Recorre una orden de la terminal con las carpetas en las que puede estar en cada momento."""

    def __init__(self, mapa: _Mapa, dirs: list, quiza: list, subidas: list):
        """dirs: donde está; quiza: donde podría haberla dejado una orden anterior; subidas: lo mismo, solo para «../…»"""
        self.mapa, self.dirs, self.quiza, self.subidas, self.pila = mapa, dirs, quiza, subidas, []
        self.seguro = not quiza   # si de verdad está en dirs: lo dice el evento, o un «cd» con la ruta entera

    def mirar(self, texto: str, nivel: int = 0) -> str:
        """La palabra que lee un secreto, o ""."""
        if "dotglob" in texto or "GLOBIGNORE" in texto:
            self.mapa.puntos = True
        piezas = orden.leer(texto)
        todas = list(orden.segmentos(piezas))
        nombres = {os.path.basename(orden.quitar_marca(p)) for _, pal, _ in todas for p in pal}
        tubo = bool(nombres & {"xargs", "parallel", "read"})   # lo que lista un find lo lee otra orden
        sust = []   # si cada nivel abierto es una sustitución
        for que, pal, red in todas:
            if que == "abre":
                self.pila.append((self.dirs, self.quiza, self.subidas, self.seguro))
                sust.append(pal == ["$"])
                continue
            if que == "cierra":
                if self.pila:
                    self.dirs, self.quiza, self.subidas, self.seguro = self.pila.pop()
                    sust.pop()
                continue
            m = self._segmento([x for p in pal for x in orden.llaves(p)], [d for _, d in red], tubo or any(sust), nivel)
            if m:
                return m
        return ""

    def rutas(self, p: str):
        """(ruta, seguro) de una palabra: desde donde está la terminal y, si ahí no hay nada, desde las carpetas que llevan al secreto."""
        if orden.DESCONOCIDO in p.split("/")[0]:
            return
        for x in ([c + p[1:] for c in self.mapa.casas] if p == "~" or p.startswith("~/") else
                  [os.path.expanduser(p)] if p.startswith("~") else [p]):
            if x.startswith("/"):
                yield from self.mapa.expandir("/", x)
                continue
            for d in self.dirs:
                yield from self.mapa.expandir(d, x)
            sobra = [r for d in self.quiza + (self.subidas if x.startswith("..") else []) for r in self.mapa.expandir(d, x)]
            if any(self.mapa.clase(r) for r in sobra) and not self._hay(x):
                yield from sobra

    def _hay(self, x: str) -> bool:   # la palabra ya casa con algo donde está la terminal: es de ahí
        g = "".join(f"[{c}]" if c in "*?[" and x[i] != c else c for i, c in enumerate(orden.quitar_marca(x)))
        return any(next(itertools.islice(glob.iglob(os.path.join(glob.escape(d), g)), 1), None) is not None if orden.tiene_comodin(x)
                   else os.path.lexists(os.path.normpath(os.path.join(d, orden.quitar_marca(x)))) for d in self.dirs)

    def clases(self, p: str) -> set:
        return {self.mapa.clase(r) for r in self.rutas(p)} - {""}

    def _segmento(self, pal: list, destinos: list, encadenado: bool, nivel: int) -> str:
        i = orden.donde(pal)
        cmd = os.path.basename(orden.quitar_marca(pal[i])) if i < len(pal) else ""
        args = pal[i + 1:]
        limpios = [orden.quitar_marca(a) for a in args]
        # 1. ninguna palabra lleva a un secreto ni a una carpeta suya: entera, tras «=», «@» o «:», o pegada a su opción
        for p in pal + destinos:
            trozos = [p] + [p[j + 1:] for j, c in enumerate(p) if c in "=@:"] + ([p[2:]] if p[:1] == "-" and p[1:2] != "-" else [])
            for x in dict.fromkeys(t for t in trozos if t):
                if self.clases(x) & {"secreto", "dentro"}:
                    return orden.quitar_marca(p)
        # 2. el texto que ejecuta otra shell, desde la misma carpeta
        if nivel < 4:
            dentro = orden.de_otra_shell(cmd, limpios)
            if dentro:
                m = _Terminal(self.mapa, self.dirs, self.quiza, self.subidas).mirar(dentro, nivel + 1)
                if m:
                    return m
        # 3. «cd»: las rutas de después salen de ahí
        if cmd in ("cd", "pushd"):
            a = next((x for x, l in zip(args, limpios) if not l.startswith("-") or l == "-"), "~")
            if orden.DESCONOCIDO in a or a == "-":
                self.dirs, self.quiza, self.subidas, self.seguro = [], self.mapa.quiza, self.mapa.subidas, False
            elif a.startswith(("/", "~")):
                self.dirs, self.quiza, self.subidas, self.seguro = list(dict.fromkeys(self.rutas(a))), [], [], True
            else:
                def sigue(ds):
                    return list(dict.fromkeys(r for d in ds for r in self.mapa.expandir(d, a)))
                hay = self._hay(a)   # si no, solo las que existen: puede ser una carpeta que crea esta misma orden
                self.quiza, self.subidas = ([] if hay else [d for d in sigue(ds) if os.path.isdir(d)] for ds in (self.quiza, self.subidas))
                self.dirs = sigue(self.dirs)
            return ""
        # 4. una orden que lee carpetas enteras, sobre una que contiene un secreto
        if cmd == "find" or cmd in ("fd", "fdfind"):
            if not (encadenado or any(a in ("-exec", "-execdir", "-ok", "-okdir", "-x", "-X", "--exec", "--exec-batch") for a in limpios)):
                return ""
            filtros = [args[j + 1] for j, a in enumerate(limpios[:-1]) if a in ("-name", "-iname")]
            nombres = [os.path.basename(s) for s in self.mapa.guardados + self.mapa.reales]
            if filtros and not any(orden.casa(n, _activar(f), True) for f in filtros for n in nombres):
                return ""   # busca por nombre otra cosa
        elif not (cmd in ENTERA or (cmd in ENTERA_CON and _opcion(limpios, ENTERA_CON[cmd])) or (cmd == "git" and "--no-index" in limpios)):
            return ""
        rutas = [a for a, l in zip(args, limpios) if not l.startswith("-") or "=" in l]
        if cmd in CON_PATRON and rutas and not any(l in ("-e", "-f", "--files") or l.startswith(("--regexp", "--file=")) for l in limpios):
            rutas = rutas[1:]
        elif cmd in CON_DESTINO and len(rutas) > 1 and "-t" not in limpios:
            rutas = rutas[:-1]
        for a in rutas:
            if any("arriba" in self.clases(x) for x in [a, *([a.split("=", 1)[1]] if "=" in a else []), *([a.split(":")[0]] if ":" in a else [])] if x):
                return orden.quitar_marca(a)
        if (cmd in CON_PATRON or cmd in ("find", "fd", "fdfind")) and not rutas and any(self.mapa.clase(d) for d in self.dirs):
            return cmd
        return ""


def _activar(p: str) -> str:   # el patrón de find -name va entre comillas: es find quien lo interpreta
    return "".join({orden.citar(c): c for c in "*?[]"}.get(x, x) for x in p)


def terminal_prohibida(evento: dict, estado: str, repos: list) -> str:
    """La palabra de la orden de terminal que lee un secreto (o deja la terminal en una carpeta que lo contiene), o ""."""
    t = evento.get("tool_input") or {}
    texto = t.get("command")
    if not isinstance(texto, str) or not texto.strip():
        return ""
    mapa = _Mapa(estado)
    if not mapa.guardados:
        return ""   # aquí no hay nada que guardar (la caja)
    hermes = evento.get("tool_name") == "terminal"
    pedida = str(t.get("workdir") or t.get("cwd") or "") if hermes else ""
    dirs = repos or [evento.get("cwd") or os.getcwd()]
    if pedida:
        dirs = [os.path.join(dirs[0], x) for x in _con_casa(pedida, mapa.casas)]
        if any(mapa.clase(d) in ("secreto", "dentro") for d in dirs):
            return pedida
    # Claude Code dice dónde está su terminal; Hermes no: sigue donde la dejó el último «cd»
    suelta = hermes and not pedida
    t = _Terminal(mapa, dirs, mapa.quiza if suelta else [], mapa.subidas if suelta else [])
    m = t.mirar(texto)
    if not m and hermes and t.seguro and any(mapa.clase(d) for d in t.dirs):   # (un «cd ../..» puede salir de una subcarpeta del repo)
        m = "la terminal se queda en " + t.dirs[0]
    return m


if __name__ == "__main__":   # la guardia del ejecutor: «secreto <qué>», «git <qué>» o nada
    import config_git
    ev, raices = json.load(sys.stdin), [r for r in sys.argv[2].split("\n") if r]
    herramienta, entrada = ev.get("tool_name"), ev.get("tool_input") or {}
    aqui = (raices or [ev.get("cwd") or os.getcwd()])[0]
    secreto = git = ""
    if herramienta in ("read_file", "search_files"):
        secreto = lectura_prohibida(ev, sys.argv[1], raices)
    elif herramienta in ("write_file", "patch", "Write", "Edit", "MultiEdit"):
        git = config_git.herramienta(entrada, aqui)
    else:
        secreto = terminal_prohibida(ev, sys.argv[1], raices)
        git = "" if secreto else config_git.terminal(str(entrada.get("command") or ""), os.path.join(aqui, str(entrada.get("workdir") or "")))
    print(f"secreto {secreto}" if secreto else f"git {git}" if git else "")
