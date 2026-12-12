"""Los dos secretos del arnés que ningún agente lee: la clave del notario (quien la lee puede firmar) y caja-token.

La usan la guardia del ejecutor (sdd-executor-deny.sh) y la del encargado (encargado/guardia.py) con las herramientas de
Hermes que leen ficheros, read_file y search_files: approvals.deny solo ve la terminal, y Hermes protege .env y auth.json,
no estos dos. Dificulta, no garantiza: otro proceso del mismo usuario puede leerlos (docs/ejecutores.md).

  python3 -I secretos.py <estado del arnés> <repos, uno por línea>   (el evento por stdin; escribe la ruta que no se lee)

Las rutas se resuelven como Hermes 1.0.2: «~» con la casa de verdad (aquí HOME puede ser la del perfil), enlaces y «..»
resueltos, y en search_files varias rutas en una sola, separadas por comas o espacios. Una relativa sale de donde dejó la
terminal el último «cd», que el evento no dice: se prueba desde el repo y, si ahí no hay nada, desde las carpetas que
llevan al secreto.
"""
import json
import os
import sys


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


def lectura_prohibida(evento: dict, estado: str, repos: list) -> str:
    """La ruta del evento que llevaría a un secreto, o "" si no hay ninguna."""
    buscar = evento.get("tool_name") == "search_files"
    pedida = (evento.get("tool_input") or {}).get("path")
    if pedida is None or (isinstance(pedida, str) and not pedida.strip()):
        pedida = "."
    if not isinstance(pedida, str):
        return "una ruta que no es texto"
    estados = [estado, os.environ.get("HERMES_SDD_HOME") or ""]
    estados = [e for e in estados if e]
    estados += [os.path.join(c, ".hermes", "hermes-sdd") for c in _casas(estados)]
    estados = list(dict.fromkeys(estados))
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


if __name__ == "__main__":
    print(lectura_prohibida(json.load(sys.stdin), sys.argv[1], [r for r in sys.argv[2].split("\n") if r]))
