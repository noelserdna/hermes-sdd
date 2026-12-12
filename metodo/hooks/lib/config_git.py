"""Una etapa no escribe en la configuración de git ni en sus ganchos: un alias, un core.hooksPath o un gancho puestos ahora
esconden a las reglas de la guardia qué hace la orden siguiente («git t …» en vez de «git tag …»). Leerlos sí se puede.

Lo llama secretos.py con las herramientas que escriben ficheros y con la terminal de la guardia del ejecutor. Es una regla
sobre el texto de la orden: un programa que escriba ahí por su cuenta no se ve.
"""
import os
import re

import orden

LEEN = {"cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "ls", "stat", "file", "wc", "test", "[", "[[", "diff", "cmp",
        "find", "echo", "printf", "cut", "sort", "uniq", "tree", "du", "jq", "awk", "realpath", "readlink", "basename", "dirname",
        "shasum", "sha256sum", "md5", "md5sum", "nl", "xxd", "od", "strings", "cd", "pushd", "git", "for", "in", "true", "export"} | orden.INTERPRETES
COPIAN = {"cp", "mv", "ln", "rsync", "ditto", "install"}
# Lo que una etapa puede poner con «git config» o «git -c»: nada que ejecute un programa, cambie de fichero o esconda una orden
CLAVES = re.compile(r"(user|color|advice|log|gc|safe)\..+|core\.(autocrlf|eol|quotepath|filemode|ignorecase|longpaths|symlinks|precomposeunicode)"
                    r"|init\.defaultbranch|commit\.gpgsign|tag\.gpgsign|pull\.(rebase|ff)|push\.(default|autosetupremote)|merge\.(conflictstyle|ff)"
                    r"|diff\.(renames|algorithm|mnemonicprefix|noprefix|renamelimit)|rebase\.(autostash|autosquash)|fetch\.prune", re.I)


def _tramos(p: str, d: str) -> list:
    """Los tramos de la ruta (con sus comodines), desde la carpeta d y con los enlaces de la parte sin comodines resueltos."""
    if p == "~" or p.startswith("~/"):
        p = os.path.expanduser("~") + p[1:]
    entera = (p if p.startswith("/") else d + "/" + p).split("/")
    n = next((i for i, t in enumerate(entera) if orden.tiene_comodin(t)), len(entera))
    r = [orden.citar(t) for t in os.path.realpath(orden.quitar_marca("/".join(entera[:n])) or "/").split("/")]   # sus «*» son letras
    for t in entera[n:]:
        if t == "..":
            r = r[:-1]
        elif t not in ("", "."):
            r.append(t)
    return [t for t in r if t]


def _es(nombre: str, tramo: str) -> bool:
    return orden.casa(nombre, tramo)


def _de_git(tramos: list) -> str:
    """"config" si la ruta es la configuración de git o un gancho; "carpeta" si es un .git entero; si no, ""."""
    for i, t in enumerate(tramos):
        if _es(".git", t):
            resto = tramos[i + 1:]
            if not resto:
                return "carpeta"
            if resto[0] in ("modules", "worktrees"):
                resto = resto[1:]
                resto = resto[next((j for j, x in enumerate(resto) if any(_es(n, x) for n in ("config", "config.worktree", "hooks"))), 0):]
            if resto and any(_es(n, resto[0]) for n in ("config", "config.worktree", "hooks")):
                return "config"
    if tramos and (_es(".gitconfig", tramos[-1]) or (len(tramos) > 2 and tramos[-3:-1] == [".config", "git"] and _es("config", tramos[-1]))):
        return "config"
    return ""


def _git_config(args: list) -> str:
    """La clave que escribe un «git config», si no es de las permitidas, o ""."""
    sueltas, lee, escribe, i = [], False, False, 0
    while i < len(args):
        a = args[i]
        n = a.split("=")[0]
        if n in ("-f", "--file", "--blob", "--type", "--default", "--comment", "--value", "--url"):
            i += 0 if "=" in a else 1
        elif n in ("-l", "--list", "--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool"):
            lee = True
        elif n in ("-e", "--edit"):
            return "--edit"
        elif n in ("--add", "--replace-all", "--unset", "--unset-all", "--rename-section", "--remove-section"):
            escribe = True
        elif not a.startswith("-"):
            sueltas.append(a)
        i += 1
    if sueltas and sueltas[0] in ("list", "get", "set", "unset", "edit", "rename-section", "remove-section"):
        v = sueltas.pop(0)
        if v == "edit":
            return "edit"
        lee, escribe = lee or v in ("list", "get"), escribe or v not in ("list", "get")
    if lee or not sueltas or (len(sueltas) == 1 and not escribe) or CLAVES.fullmatch(sueltas[0]):
        return ""
    return sueltas[0]


def _git(args: list) -> str:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-c" and i + 1 < len(args):
            if re.match(r"(include|includeif|alias)\.", args[i + 1], re.I):
                return args[i + 1]
            i += 1
        elif args[i] in ("-C", "--git-dir", "--work-tree", "--namespace", "--config-env"):
            i += 1
        i += 1
    if args[i:i + 1] != ["config"]:
        return ""
    k = _git_config(args[i + 1:])
    if k:
        return f"git config {k}"
    fichero = next((a.split("=", 1)[1] if "=" in a else (args[i + 1:] + [""])[j + 1] for j, a in enumerate(args[i + 1:]) if a.split("=")[0] in ("-f", "--file")), "")
    return f"git config -f {fichero}" if fichero and len([a for a in args[i + 1:] if not a.startswith("-")]) > 2 else ""


def terminal(texto: str, d: str, nivel: int = 0) -> str:
    """Lo que en la orden escribe en la configuración de git o en sus ganchos, o ""."""
    pila = []
    for que, pal, red in orden.segmentos(orden.leer(texto)):
        if que == "abre":
            pila.append(d)
            continue
        if que == "cierra":
            d = pila.pop() if pila else d
            continue
        pal = [x for p in pal for x in orden.llaves(p)]
        limpias = [orden.quitar_marca(p) for p in pal]
        for op, p in red:
            for x in orden.llaves(p):
                if ">" in op and _de_git(_tramos(x, d)) == "config":
                    return orden.quitar_marca(p)
        for p in limpias:   # VAR=x delante, con env o con export
            m = re.fullmatch(r"GIT_CONFIG(?:_(GLOBAL|SYSTEM|PARAMETERS|KEY_\d+))?=(.*)", p, re.S)
            if m and m[2] not in ("", "/dev/null") and not (str(m[1]).startswith("KEY") and CLAVES.fullmatch(m[2])):
                return p
        i = orden.donde(pal)
        cmd, args = (os.path.basename(limpias[i]) if i < len(pal) else ""), limpias[i + 1:]
        if cmd == "git":
            m = _git(args)
            if m:
                return m
        dentro = orden.de_otra_shell(cmd, args)
        if dentro and nivel < 4:
            m = terminal(dentro, d, nivel + 1)
            if m:
                return m
        if cmd in ("cd", "pushd"):
            a = next((x for x in pal[i + 1:] if not x.startswith("-")), "~")
            d = "/" + "/".join(_tramos(a, d))
        lee = cmd in LEEN or (cmd == "sed" and not any(re.match(r"-[A-Za-z]*i|--in-place", a) for a in args))
        for j, p in enumerate(pal[i + 1:]):
            for x in dict.fromkeys([p, p.split("=", 1)[-1]]):
                c = _de_git(_tramos(x, d)) if x else ""
                if (c == "config" and not lee) or (c == "carpeta" and cmd in COPIAN and x == p and not (j and args[j - 1] == "--exclude")):
                    return orden.quitar_marca(p)
    return ""


def herramienta(t: dict, d: str) -> str:
    """La ruta de .git (o la configuración de git de la persona) que escriben write_file, patch, Write o Edit, o ""."""
    rutas = [str(t.get("path") or t.get("file_path") or "")]
    for l in str(t.get("patch") or "").splitlines():
        m = re.match(r"\s*\*\*\*\s*(Update|Add|Delete|Move)\s+File:\s*(.+)", l)
        if m:
            rutas += re.split(r"\s*->\s*", m[2])
    for p in (r.strip() for r in rutas):
        tramos = _tramos("/".join(t if t == "~" else orden.citar(t) for t in p.split("/")), d) if p else []
        if ".git" in (t.lower() for t in tramos) or _de_git(tramos):
            return p
    return ""
