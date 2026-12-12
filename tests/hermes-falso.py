#!/usr/bin/env python3
"""Un `hermes` de mentira con memoria, para las pruebas de instalar.sh y encargado.sh: guarda perfiles y ajustes en
$FALSO/conf.json ({"global": {…}, "perfiles": {<nombre>: {…}}}), el kanban en $FALSO/kanban.json y cada llamada en
$FALSO/log. Responde con la forma del Hermes 1.0.2."""
import json, os, sys
T = os.environ["FALSO"]; a = sys.argv[1:]
open(f"{T}/log", "a").write(" ".join(a) + "\n")
conf = json.load(open(f"{T}/conf.json")); kb = json.load(open(f"{T}/kanban.json"))
perfil = None
if a[:1] == ["-p"]:
    perfil, a = a[1], a[2:]
def nodo():
    return conf["global"] if perfil is None else conf["perfiles"].setdefault(perfil, {})
def guardar():
    json.dump(conf, open(f"{T}/conf.json", "w"))
if a[:2] == ["profile", "list"]:
    print("\n".join(conf["perfiles"]))
elif a[:2] == ["profile", "create"]:
    conf["perfiles"][a[2]] = {}; os.makedirs(f"{os.environ['HOME']}/.hermes/profiles/{a[2]}", exist_ok=True); guardar()
elif a[:2] == ["config", "get"]:
    v = nodo()
    for k in a[2].split("."):
        v = v.get(k) if isinstance(v, dict) else None
    if "--json" in a:
        print(json.dumps(v))
    elif v is not None:
        print(v if isinstance(v, str) else json.dumps(v))
elif a[:2] == ["config", "set"]:
    try:
        v = json.loads(a[3])
    except ValueError:
        v = a[3]
    n = nodo(); ks = a[2].split(".")
    for k in ks[:-1]:
        n = n.setdefault(k, {})
    n[ks[-1]] = v; guardar()
elif a[:3] == ["kanban", "boards", "list"]:
    print(json.dumps(kb["boards"]))
elif a[:1] == ["kanban"] and "list" in a:   # como el real: «list» no trae las madres
    print(json.dumps([{k: v for k, v in t.items() if k != "parents"} for t in kb["tareas"].get(a[2], [])]))
elif a[:1] == ["kanban"] and "show" in a:   # «show» sí: {"task": …, "parents": [ids]}
    t = next((t for t in kb["tareas"].get(a[2], []) if t["id"] == a[a.index("show") + 1]), None)
    if t is None:
        sys.exit(1)
    print(json.dumps({"task": {k: v for k, v in t.items() if k != "parents"}, "parents": t.get("parents", []), "children": []}))
