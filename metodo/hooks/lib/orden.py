"""Lee una orden de shell como la leería la shell, sin ejecutarla: palabras sin comillas, comodines y llaves, «cd»,
redirecciones, sustituciones y «bash -c». Lo usan las reglas de secretos.py.

No sigue variables (salvo HOME), ni eval de algo calculado, ni el código de otros intérpretes (python -c, node -e): eso no
lo garantiza ninguna guardia de texto (docs/ejecutores.md).

Una palabra es un texto en el que los comodines activos son los caracteres de siempre y los que iban entre comillas llevan
otro código (quitar_marca los devuelve): así «'*'» y «*» no se confunden.
"""
import itertools
import os
import re

_MARCA = {c: chr(0xE000 + ord(c)) for c in "*?[]{},~=:@"}
_DESMARCA = {ord(v): k for k, v in _MARCA.items()}
DESCONOCIDO = ""   # lo que vale una variable o una sustitución: no se sabe
INTERPRETES = {"bash", "sh", "zsh", "dash", "ksh"}
DELANTE = {"sudo", "env", "nohup", "time", "command", "exec", "builtin", "nice", "timeout", "stdbuf", "caffeinate", "xargs",
           "then", "do", "else", "if", "while", "until", "!", "{"}


def quitar_marca(p: str) -> str:
    return p.translate(_DESMARCA)


def citar(t: str) -> str:
    return "".join(_MARCA.get(c, c) for c in t)


def _cierre(t: str, i: int) -> int:
    """La posición del paréntesis que cierra el que se abrió justo antes de i (con comillas dentro)."""
    n = 1
    while i < len(t):
        c = t[i]
        if c == "\\":
            i += 1
        elif c == "'":
            i = t.find("'", i + 1)
            if i < 0:
                return len(t)
        elif c == '"':
            i += 1
            while i < len(t) and t[i] != '"':
                i += 2 if t[i] == "\\" else 1
        elif c == "(":
            n += 1
        elif c == ")":
            n -= 1
            if not n:
                return i
        i += 1
    return len(t)


def leer(t: str) -> list:
    """Las piezas de la orden: ("pal", palabra), ("red", operador) antes de su destino, ("sep", "\\n"), ("(", ""), (")", "")."""
    r, sueltas, docs = [], [], []
    pal = None
    i, linea = 0, 0

    def fin():
        nonlocal pal
        if pal is not None:
            r.append(("pal", "".join(pal)))
            pal = None
        while sueltas:   # las sustituciones de la palabra, como órdenes aparte
            r.extend([("(", "$")] + leer(sueltas.pop(0)) + [("sep", "\n"), (")", "")])

    def dolar(j):   # en t[j] hay un «$» o una «`» que la shell interpreta: (lo que vale, siguiente posición)
        if t[j] == "`":
            k = j + 1
            while k < len(t) and t[k] != "`":
                k += 2 if t[k] == "\\" else 1
            sueltas.append(re.sub(r"\\([`$\\])", r"\1", t[j + 1:k]))
            return DESCONOCIDO, k + 1
        if t.startswith("$((", j):
            k = _cierre(t, j + 2)
            return DESCONOCIDO, k + 1
        if t.startswith("$(", j):
            k = _cierre(t, j + 2)
            sueltas.append(t[j + 2:k])
            return DESCONOCIDO, k + 1
        m = re.compile(r"\$(?:\{HOME\}|HOME(?![A-Za-z0-9_]))").match(t, j)
        if m:
            return "~", m.end()
        m = re.compile(r"\$(?:\{[^}]*\}|[A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-])").match(t, j)
        return (DESCONOCIDO, m.end()) if m else ("$", j + 1)

    while i < len(t):
        c = t[i]
        if c == "\\":
            if t[i + 1:i + 2] != "\n":
                pal = (pal or []) + [citar(t[i + 1:i + 2])]
            i += 2
        elif c == "'" or t.startswith("$'", i):
            j = i + 1 if c == "'" else i + 2
            k = j
            while k < len(t) and t[k] != "'":
                k += 2 if c == "$" and t[k] == "\\" else 1
            dentro = t[j:k]
            if c == "$":
                dentro = re.sub(r"\\x([0-9A-Fa-f]{1,2})", lambda m: chr(int(m[1], 16)), dentro)
                dentro = re.sub(r"\\([0-7]{1,3})", lambda m: chr(int(m[1], 8)), dentro)
                dentro = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), dentro)
            pal = (pal or []) + [citar(dentro)]
            i = k + 1
        elif c == '"':
            pal = pal or []
            i += 1
            while i < len(t) and t[i] != '"':
                if t[i] == "\\" and t[i + 1:i + 2] in ("$", "`", '"', "\\", "\n"):
                    pal.append(citar(t[i + 1].replace("\n", "")))
                    i += 2
                elif t[i] in "$`":
                    v, i = dolar(i)
                    pal.append(v)
                else:
                    pal.append(citar(t[i]))
                    i += 1
            i += 1
        elif c in "$`":
            v, i = dolar(i)
            pal = (pal or []) + [v]
        elif c in " \t":
            fin()
            i += 1
        elif c == "#" and pal is None:
            while i < len(t) and t[i] != "\n":
                i += 1
        elif c in "<>" or (c == "&" and t[i + 1:i + 2] == ">"):
            if pal is not None and "".join(pal).isdigit():
                pal = None   # el número de un descriptor (2>)
            fin()
            if c in "<>" and t[i + 1:i + 2] == "(":
                k = _cierre(t, i + 2)
                r.extend([("(", "$")] + leer(t[i + 2:k]) + [("sep", "\n"), (")", "")])
                i = k + 1
                continue
            op = re.compile(r"<<<|<<-|<<|<>|<&|<|&>>|&>|>>|>\||>&|>").match(t, i)[0]
            i += len(op)
            if op in ("<<", "<<-"):
                m = re.compile(r"[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|([^\s;&|<>()]+))").match(t, i)
                if m:
                    docs.append((next(g for g in m.groups() if g is not None).replace("\\", ""), m[3] is None or "\\" in m[3], op == "<<-"))
                    i = m.end()
            elif op != "<<<":
                r.append(("red", op))
        elif c in "\n;&|":
            fin()
            if c == "\n" and docs:
                codigo = re.search(r"(^|[\s;&|/])(ba|z|da|k)?sh(\s|$)", t[linea:i])   # la shell ejecuta ese texto
                for marca, literal, tabs in docs:
                    cuerpo = []
                    i += 1
                    while i < len(t):
                        k = t.find("\n", i)
                        k = len(t) if k < 0 else k
                        l = t[i:k]
                        i = k + 1
                        if (l.lstrip("\t") if tabs else l) == marca:
                            break
                        cuerpo.append(l)
                    i -= 1
                    cuerpo = "\n".join(cuerpo)
                    if codigo:
                        r.extend([("sep", "\n"), ("(", "$")] + leer(cuerpo) + [("sep", "\n"), (")", "")])
                    elif not literal:   # un texto, pero la shell hace sus sustituciones
                        for p in leer('"' + cuerpo.replace('"', '\\"') + '"'):
                            if p[0] != "pal" or r and r[-1][0] != "sep":
                                r.append(p)
                docs = []
            r.append(("sep", c))
            i += 1
            if c == "\n":
                linea = i
        elif c in "()":
            fin()
            r.append((c, ""))
            i += 1
        else:
            pal = (pal or []) + [c]
            i += 1
    fin()
    return r


def llaves(p: str, tope: int = 64) -> list:
    """Las palabras que salen de las llaves ({a,b}, {1..3}). Si son demasiadas, un «*» en su lugar."""
    for m in re.finditer(r"\{", p):
        n, comas, k = 1, [m.end()], m.end()
        while k < len(p) and n:
            n += (p[k] == "{") - (p[k] == "}")
            if p[k] == "," and n == 1:
                comas.append(k + 1)
            k += 1
        if n:
            continue
        dentro = p[m.end():k - 1]
        if len(comas) > 1:
            partes = [p[a:b - 1] for a, b in zip(comas, comas[1:] + [k])]
        else:
            s = re.fullmatch(r"(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(\.\.-?\d+)?", dentro)
            if not s:
                continue
            if s[1].lstrip("-").isdigit() and s[2].lstrip("-").isdigit():
                a, b = sorted((int(s[1]), int(s[2])))
                partes = [str(x) for x in range(a, b + 1)] if b - a < tope else ["*"]
            else:
                a, b = sorted((ord(s[1]), ord(s[2])))
                partes = [chr(x) for x in range(a, b + 1)]
        r = list(itertools.islice((y for x in partes for y in llaves(p[:m.start()] + x + p[k:], tope)), tope + 1))
        return r if len(r) <= tope else [p[:m.start()] + "*" + p[k:]]
    return [p]


def tiene_comodin(p: str) -> bool:
    return any(c in p for c in "*?[")


_CLASES = {"alpha": "a-zA-Z", "lower": "a-z", "upper": "A-Z", "digit": "0-9", "alnum": "a-zA-Z0-9", "xdigit": "0-9a-fA-F",
           "punct": re.escape("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"), "space": r"\s", "word": r"\w"}


def casa(nombre: str, p: str, puntos: bool = False) -> bool:
    """Si el comodín p (un tramo de ruta) casa con ese nombre. Como la shell: «*» no casa con lo que empieza por punto."""
    if nombre.startswith(".") and not puntos and not quitar_marca(p[:1]) == ".":
        return False
    r, i = "", 0
    while i < len(p):
        c = p[i]
        if c == "*":
            r += ".*"
        elif c == "?":
            r += "."
        elif c == "[":
            m = re.compile(r"\[([!^]?)(\]?(?:\[:\w+:\]|[^\]])*)\]").match(p, i)
            if m:
                dentro = "".join(_CLASES.get(x[2:-2], "") if x.startswith("[:") else re.sub(r"([\\\[\]^&~|])", r"\\\1", quitar_marca(x))
                                 for x in re.findall(r"\[:\w+:\]|.", m[2], re.S))
                r += f"[{'^' if m[1] else ''}{dentro}]" if dentro else "(?!)"
                i = m.end()
                continue
            r += r"\["
        else:
            r += re.escape(quitar_marca(c))
        i += 1
    try:
        return re.fullmatch(r, nombre, re.S | re.I) is not None   # sin mayúsculas: hay discos y shells que no las miran
    except re.error:
        return True


def segmentos(piezas: list):
    """Las órdenes simples, en orden: ("orden", palabras, [(redirección, destino)]); y ("abre",…) y ("cierra",…) donde
    empieza y acaba una subshell o una sustitución, que no mueven la carpeta de fuera. La de dentro sale antes que la suya."""
    pal, red, pend, pila = [], [], None, []
    for k, v in piezas + [("sep", "\n")]:
        if k == "pal" and pend:
            red.append((pend, v))
            pend = None
        elif k == "pal":
            pal.append(v)
        elif k == "red":
            pend = v
        else:
            if not (k == "(" and v == "$"):   # una sustitución no corta la orden en la que está
                if pal or red:
                    yield "orden", pal, red
                pal, red, pend = [], [], None
            if k == "(":
                pila.append((pal, red, pend) if v == "$" else None)
                pal, red, pend = [], [], None
                yield "abre", [v], []
            elif k == ")":
                yield "cierra", [], []
                if pila:
                    pal, red, pend = pila.pop() or ([], [], None)


def donde(palabras: list) -> int:
    """Dónde está el nombre de la orden: detrás de VAR=x, de sudo, env, time, xargs… y de sus opciones."""
    i, visto = 0, False
    while i < len(palabras):
        p = quitar_marca(palabras[i])
        if os.path.basename(p) in DELANTE:
            visto = True
        elif not ("=" in p and p.split("=")[0].isidentifier()) and not (visto and (p.startswith("-") or p[:1].isdigit())):
            break
        i += 1
    return i


def de_otra_shell(cmd: str, args: list) -> str:
    """El texto que ejecutan «eval …» y «bash -c …» (args, sin marcas), o ""."""
    if cmd == "eval":
        return " ".join(args)
    if cmd not in INTERPRETES:
        return ""
    return next((b for a, b in zip(args, args[1:]) if a[:1] == "-" and a[1:2] != "-" and "c" in a), "")
