"""Guardia del ENCARGADO (hook pre_tool_call de Hermes, fail-closed). Lee, conversa y prepara la entrada.

  python3 -I guardia.py <repo> <arnes>      (lee el evento de stdin)

- write_file / patch: dentro de <repo>/wiki/ (su memoria, un repositorio git propio). Mientras el proyecto está en
  preparación (<repo>/.sdd/hermes/preparando, lanzar.sh preparar), también intent/ y requirements/ (la entrada).
- Sus acciones, solo por encargado.sh y solo con su proyecto: lanzar (en preparación), reintentar <tarjeta>, limpiar y
  apartar; relanzar <N> se permite pidiendo antes la aprobación de la persona ({"action":"approve"}).
- read_file / search_files: todo menos la clave del notario y caja-token (metodo/hooks/lib/secretos.py, la misma regla
  que el ejecutor).
- execute_code: nunca.
- terminal: lista BLANCA de órdenes de solo lectura, segmento a segmento (; && || |), y con comodines tampoco llega a los
  secretos. Sin redirecciones a ficheros, sin sustituciones ($( ) ni ``), nada de ~/.hermes salvo el propio arnés. Git del
  proyecto solo para leer; en el wiki, también guardar (GIT_WIKI), y nunca con opciones, configuración o entorno que
  ejecuten otro programa. La CLI del método y `hsdd_proyectos.py estado`, solo en sus órdenes de lectura.

Bloquear = imprimir {"decision":"block","reason":…} y salir con 2 (dialecto de Hermes). Permitir = salir con 0.
"""
from __future__ import annotations

import itertools
import json
import os
import re
import shlex
import sys

REPO, ARNES = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2])
ARNES_RUTAS = {ARNES, os.path.abspath(os.path.expanduser(sys.argv[2]))}   # la real (…/0.3.2) y la del enlace (…/actual)
WIKI = os.path.join(REPO, "wiki")
PREPARANDO = os.path.exists(os.path.join(REPO, ".sdd", "hermes", "preparando"))
ENTRADA = [os.path.join(REPO, "intent"), os.path.join(REPO, "requirements")] if PREPARANDO else []
APROBAR: list = []   # acciones permitidas solo con la aprobación de la persona (relanzar): se piden con «approve»
HOME = os.path.expanduser("~")


def bloquear(motivo: str) -> None:
    print(json.dumps({"decision": "block", "reason": f"hermes-sdd (encargado): {motivo}. El encargado lee, conversa, "
                      "escribe en su wiki y, mientras el proyecto se prepara, la entrada; explícale a la persona qué harías."}, ensure_ascii=False))
    sys.exit(2)


def ruta(p: str, base: str = REPO) -> str:
    p = os.path.expanduser(p)
    return os.path.realpath(p if os.path.isabs(p) else os.path.join(base, p))


def dentro(p: str, d: str) -> bool:
    return p == d or p.startswith(d + os.sep)


LECTURA = {"ls", "cat", "head", "tail", "grep", "egrep", "rg", "wc", "jq", "sort", "uniq", "cut", "tr", "diff", "tree",
           "file", "stat", "date", "echo", "printf", "pwd", "basename", "dirname", "realpath", "column", "nl", "true",
           "cd", "test", "[", "shasum", "sha256sum", "md5", "md5sum"}
GIT_LECTURA = {"log", "show", "diff", "status", "blame", "describe", "rev-parse", "ls-files", "shortlog", "rev-list",
               "cat-file", "grep", "reflog"}
# Git puede ejecutar lo que le digan sus opciones, su configuración o su entorno (alias, pager, ssh, ganchos, filtros, un
# diff externo…). Es una lista de lo permitido: lo que no está aquí no se hace, tampoco en el wiki
GIT_WIKI = GIT_LECTURA | {"add", "commit", "mv", "rm", "restore", "checkout", "switch", "merge", "stash", "reset", "revert"}
GIT_CLAVES = {"user.name", "user.email", "core.quotepath", "color.ui", "log.date"}   # con -c, y con «git config» user.*
GIT_ENTORNO = re.compile(r"(GIT_(AUTHOR|COMMITTER)_(NAME|EMAIL|DATE)|LANG|LC_[A-Z]+|TZ|NO_COLOR)=")
GIT_PELIGRO = ("--output", "--ext-diff", "--textconv", "--open-files-in-pager", "--exec", "--upload-pack", "--template")
# Variables que cambian qué programa se ejecuta o de dónde lee git su configuración: ni siquiera sueltas («HOME=x; git …»)
ENTORNO_NO = re.compile(r"(GIT_\w+|HOME|XDG_\w+|PATH|\w*PAGER|\w*EDITOR|VISUAL|LD_\w+|DYLD_\w+|BASH_ENV|ENV|IFS)=")
SDD_LECTURA = {"status", "trace", "gate", "lint", "tasks", "coverage", "context", "query", "impact", "gaps", "accept",
               "route", "journal"}


def git(args: list, cwd: str, entorno: list) -> str | None:
    """None si ese git es de los permitidos en la carpeta en la que actúa; si no, el motivo."""
    if any(not GIT_ENTORNO.match(v) for v in entorno):
        return "git con variables delante que no son de autor, idioma o fecha"
    d = cwd
    while args and args[0].startswith("-"):   # las opciones de antes del subcomando
        if args[0] == "-C" and len(args) >= 2:
            d, args = ruta(args[1], d), args[2:]
        elif args[0] == "-c" and len(args) >= 2 and args[1].split("=")[0].lower() in GIT_CLAVES:
            args = args[2:]
        elif args[0] in ("--no-pager", "-P", "--no-optional-locks"):
            args = args[1:]
        else:
            return f"git {' '.join(args[:2])[:60]} (antes del subcomando solo -C, --no-pager y -c con " + ", ".join(sorted(GIT_CLAVES)) + ")"
    sub, resto = (args[0] if args else ""), args[1:]
    opciones = list(itertools.takewhile(lambda a: a != "--", resto))
    for a in opciones:   # git admite abreviar las opciones largas
        n = a.split("=")[0]
        if n.startswith("--") and len(n) > 2 and n != "--text" and any(x.startswith(n) or n.startswith(x) for x in GIT_PELIGRO):
            return f"git {sub} {n} (ejecuta otro programa o escribe un fichero)"
    if sub == "grep" and any(re.match(r"-[A-Za-z]*O", a) for a in opciones):
        return "git grep -O (abre otro programa)"
    if (sub == "tag" and (not resto or "-l" in resto or "--list" in resto) and not any(a in ("-d", "-a", "-f", "-s", "-m", "--delete") for a in resto)) \
            or (sub == "branch" and all(a in ("-a", "--list", "-v", "-r") for a in resto)) or (sub == "remote" and resto in ([], ["-v"])):
        return None
    if sub == "config":
        dos = [a for a in resto if not a.startswith("-")]
        otras = [a for a in resto if a.startswith("-") and a != "--local"]
        if otras and all(a in ("--get", "--list", "-l", "--get-all", "--show-origin") for a in otras) or (not otras and len(dos) == 1):
            return None
        if dentro(d, WIKI) and not otras and len(dos) == 2 and dos[0].lower() in ("user.name", "user.email"):
            return None
        return "git config, salvo leer y poner user.name o user.email en el wiki"
    if dentro(d, WIKI):
        if sub == "init":
            return None if re.fullmatch(r"(-q|--quiet|-b \S+|--initial-branch=\S+|\.| )*", " ".join(resto)) else "git init con opciones"
        if sub == "push":
            return "publicar el wiki (push) lo decide una persona"
        return None if sub in GIT_WIKI else f"git {sub} en el wiki (se puede: " + ", ".join(sorted(GIT_WIKI)) + ")"
    return None if sub in GIT_LECTURA else f"git {sub} en el proyecto (solo lectura: log, show, diff, status…)"


def larga(a: str, *nombres: str) -> bool:
    """¿Es «a» una de esas opciones largas, quizá abreviada (getopt_long acepta prefijos) o con «=valor»?"""
    n = a.split("=")[0]
    return n.startswith("--") and len(n) > 2 and any(x.startswith(n) for x in nombres)


def corta(args: list, letra: str, con_valor: str) -> bool:
    """¿Lleva alguna agrupación de opciones cortas («-ro f») la letra? «con_valor»: las que se comen el resto."""
    for a in itertools.takewhile(lambda a: a != "--", args):
        if a.startswith("-") and not a.startswith("--"):
            for ch in a[1:]:
                if ch == letra:
                    return True
                if ch in con_valor:
                    break
    return False


def sed_escribe(guion: str) -> bool:
    """¿Escribe o ejecuta algo el guion de sed (w, W, e, o las banderas w/e de s)? Si no se entiende, sí (fail-closed)."""
    i, n = 0, len(guion)

    def direccion(i: int) -> int:
        if i < n and guion[i] in "/\\":
            d = "/"
            if guion[i] == "\\":
                i += 1
                d = guion[i] if i < n else ""
            i += 1
            while i < n and guion[i] != d:
                i += 2 if guion[i] == "\\" else 1
            if i >= n:
                raise ValueError
            i += 1
            while i < n and guion[i] in "IM":
                i += 1
        else:
            while i < n and (guion[i].isdigit() or guion[i] in "$~+"):
                i += 1
        return i

    try:
        while i < n:
            while i < n and guion[i] in " \t\n;{}!":
                i += 1
            if i >= n:
                break
            i = direccion(i)
            if i < n and guion[i] == ",":
                i = direccion(i + 1)
            while i < n and guion[i] in " \t!":
                i += 1
            if i >= n:
                break
            cmd = guion[i]
            i += 1
            if cmd in "wWe":
                return True
            if cmd in "sy":
                d = guion[i]
                i += 1
                for _ in range(2):
                    while i < n and guion[i] != d:
                        i += 2 if guion[i] == "\\" else 1
                    if i >= n:
                        raise ValueError
                    i += 1
                while i < n and guion[i] not in ";\n}":
                    if cmd == "s" and guion[i] in "we":
                        return True
                    i += 1
            elif cmd in "aicrRbtTv:#":   # texto, fichero que se lee o etiqueta hasta el final
                while i < n and guion[i] != "\n" and not (cmd in "btT" and guion[i] in ";}"):
                    i += 1
            elif cmd in "pPdDnNgGhHxlqQz=F":
                while i < n and guion[i].isdigit():
                    i += 1
            elif cmd in "{}":
                pass
            else:
                return True
    except (ValueError, IndexError):
        return True
    return False


def sed(args: list) -> str | None:
    if "-n" not in args or any(a.startswith("-i") or larga(a, "--in-place") for a in args):
        return "sed que no es solo lectura (-n)"
    guiones, sueltos, i = [], [], 0
    while i < len(args):
        a = args[i]
        if larga(a, "--expression"):
            guiones.append(a.split("=", 1)[1] if "=" in a else (args[i + 1] if i + 1 < len(args) else ""))
            i += 1 if "=" in a else 2
            continue
        if larga(a, "--file"):
            return "sed -f (guion en un fichero)"
        if a.startswith("-") and not a.startswith("--") and len(a) > 1:
            for j, ch in enumerate(a[1:], 1):
                if ch == "f":
                    return "sed -f (guion en un fichero)"
                if ch in "el":   # se comen el resto o la palabra siguiente
                    valor = a[j + 1:] or (args[i + 1] if i + 1 < len(args) else "")
                    if ch == "e":
                        guiones.append(valor)
                    i += 0 if a[j + 1:] else 1
                    break
        elif not a.startswith("-"):
            sueltos.append(a)
        i += 1
    if not guiones and sueltos:
        guiones = sueltos[:1]
    if any(sed_escribe(g) for g in guiones):
        return "sed con w, W o e (escribe un fichero o ejecuta otro programa)"
    return None


def escribe_o_ejecuta(cmd: str, args: list) -> str | None:
    """Las órdenes de lectura que, con ciertas opciones, ejecutan otro programa o escriben un fichero."""
    if cmd == "rg" and any(a.split("=")[0] == "--pre" for a in args):   # rg no abrevia; --pre-glob solo elige ficheros
        return "rg --pre (ejecuta otro programa)"
    if cmd == "sort" and (any(larga(a, "--output", "--compress-program") for a in args) or corta(args, "o", "kotST")):
        return "sort -o, --output o --compress-program (escribe un fichero o ejecuta otro programa)"
    if cmd == "tree" and corta(args, "o", ""):
        return "tree -o (escribe un fichero)"
    if cmd == "file" and corta(args, "C", "fFmeP"):
        return "file -C (escribe un fichero)"
    if cmd == "uniq":
        sueltos, saltar = [], False
        for a in args:
            if saltar:
                saltar = False
            elif a in ("-f", "-s", "-w"):
                saltar = True
            elif not a.startswith("-") or a == "-":
                sueltos.append(a)
        if len(sueltos) > 1:
            return "uniq con fichero de salida (escribe un fichero)"
    return None


def segmento(seg: list, cwd: str) -> str | None:
    """None si el segmento es de lectura; si no, el motivo."""
    entorno = []
    while seg and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", seg[0]):   # VAR=valor delante
        entorno.append(seg[0])
        seg = seg[1:]
    if any(ENTORNO_NO.match(v) and not GIT_ENTORNO.match(v) for v in entorno):
        return "una variable que cambia qué se ejecuta (" + ", ".join(v.split("=")[0] for v in entorno) + ")"
    if not seg:
        return None
    cmd, args = os.path.basename(seg[0]), seg[1:]
    if cmd in LECTURA:
        return escribe_o_ejecuta(cmd, args)
    if cmd == "find":
        return None if not any(a in ("-exec", "-execdir", "-delete", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls")
                               for a in args) else "find con acciones o que escribe un fichero"
    if cmd == "sed":
        return sed(args)
    if cmd == "git":
        return git(args, cwd, entorno)
    if cmd in ("bash", "sh") and args and os.path.basename(args[0]) == "encargado.sh":
        if not dentro(ruta(args[0], cwd), ARNES) or len(args) < 3 or ruta(args[2], cwd) != REPO:
            return "encargado.sh solo con su propio proyecto"
        orden, resto = args[1], [a for a in args[3:] if a != "--seco"]
        if orden == "lanzar" and not resto:
            return None if PREPARANDO else "el proyecto ya se lanzó"
        if orden in ("reintentar",) and len(resto) == 1 and re.fullmatch(r"t_[0-9a-f]+", resto[0]):
            return None
        if orden in ("limpiar", "apartar") and not resto:
            return None
        if orden == "leccion" and len(resto) >= 3:   # la comprueba y la guarda hsdd_lecciones.py; la confirma una persona
            return None
        if orden == "relanzar" and len(resto) == 1 and resto[0].isdigit():
            if "--seco" in args:
                return None
            APROBAR.append(f"El encargado quiere relanzar la FASE-{resto[0]} de {os.path.basename(REPO)} (rehace una fase ya hecha)")
            return None
        return f"encargado.sh {orden} no está entre sus acciones (lanzar en preparación, reintentar, limpiar, apartar, relanzar, leccion)"
    if cmd in ("python3", "python"):
        script = next((a for a in args if a.endswith(".py")), "")
        nombre = os.path.basename(script)
        if dentro(ruta(script, cwd), ARNES) and ((nombre == "hsdd_proyectos.py" and ("estado" in args or "puerta" in args))
                                                 or (nombre == "hsdd_transcripcion.py" and ("resumen" in args or "proyecto" in args))
                                                 or (nombre == "hsdd_wiki.py" and ("ver" in args or "buscar" in args))
                                                 or (nombre == "hsdd_plan.py" and "dependencias" in args)
                                                 or (nombre == "hsdd_revision.py" and "revisar" in args and "--ia" not in args)):
            return None
        return "solo puede ejecutar hsdd_proyectos.py estado|puerta, hsdd_transcripcion.py, hsdd_wiki.py ver|buscar, hsdd_plan.py dependencias y hsdd_revision.py revisar (sin --ia)"
    if cmd == "node":
        script = next((a for a in args if a.endswith("sdd.mjs")), "")
        if not script or not dentro(ruta(script, cwd), ARNES):
            return "solo puede ejecutar la CLI del método (sdd.mjs) del arnés"
        resto = args[args.index(script) + 1:]
        sub = resto[0] if resto else ""
        if sub not in SDD_LECTURA:
            return f"sdd {sub} no es una orden de lectura"
        texto = " ".join(resto)
        # «challenge list» lee; «challenge add/resolve» escriben (y record, measure, pack…)
        if re.search(r"\b(record|measure|pack|add|resolve)\b|--(report|write|fix|confirm|set)\b", texto) or \
                ("challenge" in texto and not re.search(r"\bchallenge\s+list\b", texto)):
            return f"sdd {texto[:40]} escribe; el encargado solo lee"
        return None
    return f"la orden «{cmd}» no está en la lista de lectura"


def terminal(c: str, cwd: str) -> None:
    if re.search(r"\$\(|`|<\(|>\(", c):
        bloquear("sin sustituciones de órdenes ($( ), ``)")
    sin_null = re.sub(r"\d?>&\d|\d?>\s*/dev/null", "", c)
    if re.search(r">", sin_null):
        bloquear("sin redirecciones a ficheros: para escribir, usa write_file en wiki/")
    sin_arnes = c.replace("~/", HOME + "/")
    for a in sorted(ARNES_RUTAS, key=len, reverse=True):   # las rutas del propio arnés (plugin, CLI) sí se usan
        sin_arnes = sin_arnes.replace(a, "")
    if re.search(r"\.hermes(/|\s|$)", sin_arnes):
        bloquear("el estado de Hermes no se lee ni se toca desde el encargado")
    if re.search(r"(aprobadores|jev|sdd)\.json|\.sdd/hermes/(decisiones|puertas)", c):
        bloquear("decisiones, puertas, aprobadores y configuración no son cosa del encargado")
    try:   # se analiza sin las redirecciones inocuas (2>&1, >/dev/null): el & de 2>&1 no separa órdenes
        lex = shlex.shlex(sin_null, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        bloquear("orden que no se puede analizar (comillas sin cerrar)")
    seg, d = [], cwd
    for t in toks + [";"]:
        if t and set(t) <= set(";&|"):
            if seg:
                if os.path.basename(seg[0]) == "cd" and len(seg) > 1:
                    d = ruta(seg[1], d)
                m = segmento(seg, d)
                if m:
                    bloquear(m)
            seg = []
        else:
            seg.append(t)


def secreto(ev: dict) -> str:
    """Lo que en el evento lleva a la clave del notario o a caja-token, o ""."""
    aqui = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # sin resolver «actual»: su carpeta es la del estado
    sys.dont_write_bytecode = True   # un __pycache__ en la instalación haría creer a instalar.sh que cambió
    sys.path.insert(0, os.path.join(aqui, "metodo", "hooks", "lib"))
    try:
        from secretos import lectura_prohibida, terminal_prohibida
        return (terminal_prohibida if ev.get("tool_name") == "terminal" else lectura_prohibida)(ev, os.path.dirname(aqui), [REPO])
    except Exception:
        return "no se puede comprobar"


def main() -> None:
    try:
        ev = json.load(sys.stdin)
    except ValueError:
        bloquear("evento ilegible")
    herramienta = ev.get("tool_name") or ""
    entrada = ev.get("tool_input") or {}
    if herramienta == "execute_code":
        bloquear("sin código suelto")
    if herramienta in ("read_file", "search_files"):
        p = secreto(ev)
        if p:
            bloquear(f"la clave del notario y el token de la caja no se leen ({p})")
        sys.exit(0)
    if herramienta in ("write_file", "patch"):
        p = ruta(str(entrada.get("path") or entrada.get("file_path") or ""))
        if dentro(p, os.path.join(WIKI, ".git")) or not (dentro(p, WIKI) or any(dentro(p, d) for d in ENTRADA)):
            donde = "su wiki, intent/ y requirements/ (en preparación)" if PREPARANDO else f"su wiki ({WIKI})"
            bloquear(f"solo escribe en {donde}, no en {p}")
        sys.exit(0)
    if herramienta == "terminal":
        terminal(str(entrada.get("command") or ""), ruta(str(entrada.get("workdir") or entrada.get("cwd") or REPO)))
        p = secreto(ev)
        if p:
            bloquear(f"la clave del notario y el token de la caja no se leen, ni las carpetas que los contienen ({p})")
        if APROBAR:   # Hermes la pasa a su aprobación humana; sin respuesta (o en el cron) se deniega
            print(json.dumps({"action": "approve", "message": "; ".join(APROBAR), "rule_key": "hermes-sdd:relanzar"},
                             ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
