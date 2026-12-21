#!/usr/bin/env python3
"""Un `hermes` de mentira con memoria, para las pruebas de instalar.sh y encargado.sh: guarda perfiles y ajustes en
$FALSO/conf.json ({"global": {…}, "perfiles": {<nombre>: {…}}}), el kanban en $FALSO/kanban.json y cada llamada en
$FALSO/log. Responde con la forma del Hermes 1.0.2. Si existe $FALSO/perfiles.json (copia de
tests/fixtures/banco/produccion/hermes-win-perfiles.json), un perfil nuevo nace con los plugins que Hermes 1.0.2 mete en
todos, y «tools list» responde lo que se leyó en hermes-win, menos lo que se haya desactivado después."""
import fnmatch, json, os, re, shutil, sys
T = os.environ["FALSO"]; a = sys.argv[1:]
open(f"{T}/log", "a").write(" ".join(a) + "\n")
conf = json.load(open(f"{T}/conf.json")); kb = json.load(open(f"{T}/kanban.json"))
perfil = None
if a[:1] == ["-p"]:
    perfil, a = a[1], a[2:]
if perfil == "default":
    perfil = None
REALES = json.load(open(f"{T}/perfiles.json")) if os.path.exists(f"{T}/perfiles.json") else {}
def real(p):
    return REALES.get(p) or REALES.get("sdd-ejecutor") or {}
if perfil is not None and perfil not in conf["perfiles"] and a[:1] != ["config"]:
    sys.exit(f"Error: Profile '{perfil}' does not exist. Create it with: hermes profile create {perfil}")
def nodo():
    return conf["global"] if perfil is None else conf["perfiles"].setdefault(perfil, {})
def guardar():
    json.dump(conf, open(f"{T}/conf.json", "w"))
if a == ["--version"]:   # $FALSO/version: otra versión (un «hermes update»)
    print(open(f"{T}/version").read().strip() if os.path.exists(f"{T}/version") else "Hermes Agent v1.0.2 (2026.9.24) · stable · local 750c82d8c6ea")
elif a[:2] == ["plugins", "validate"]:
    print('{"ok": true}')
elif a[:2] == ["gateway", "restart"]:   # el 1.0.2, sin terminal y con trabajo vivo: lo rechaza (gateway_lifecycle_guards.py)
    print("✗ Refusing to restart the gateway: 1 live session would be interrupted\n  Let them finish, or interrupt them deliberately:")
    sys.exit(1)
elif a[-1:] == ["--help"]:
    print("--initial-status --until --monitor-script")
elif a[:2] == ["profile", "list"]:
    print("\n".join(conf["perfiles"]))
elif a[:2] == ["profile", "create"]:
    conf["perfiles"][a[2]] = {"plugins": {"enabled": real(a[2])["plugins_enabled"], "disabled": []}} if REALES else {}; os.makedirs(f"{os.environ['HOME']}/.hermes/profiles/{a[2]}", exist_ok=True); guardar()
elif a[:2] == ["profile", "delete"]:
    conf["perfiles"].pop(a[-1], None); shutil.rmtree(f"{os.environ['HOME']}/.hermes/profiles/{a[-1]}", ignore_errors=True); guardar()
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
elif a[:2] == ["plugins", "enable"]:
    pl = nodo().setdefault("plugins", {})
    pl["enabled"] = sorted(set(pl.get("enabled", [])) | {a[2]}); pl["disabled"] = [x for x in pl.get("disabled", []) if x != a[2]]; guardar()
elif a[:2] == ["plugins", "disable"]:
    pl = nodo().setdefault("plugins", {})
    if a[2] not in pl.get("enabled", []) + pl.get("disabled", []):
        print(f"No plugin named '{a[2]}'."); sys.exit(1)
    pl["enabled"] = [x for x in pl.get("enabled", []) if x != a[2]]
    pl["disabled"] = sorted(set(pl.get("disabled", [])) | {a[2]}); guardar()
elif a[:2] in (["tools", "enable"], ["tools", "disable"]):   # como el real: cambia platform_toolsets.cli del perfil
    t = nodo().setdefault("_tools", {})
    for x in a[2:]:
        t[x] = a[1] == "enable"
    guardar()
elif a[:2] == ["tools", "list"] and REALES:
    fuera = (nodo().get("agent") or {}).get("disabled_toolsets") or []   # Hermes los resta al final
    puestos = nodo().get("_tools") or {}
    for l in real(perfil)["tools_list"]:
        w = l.split()
        if w[2:3] == ["mobile_device"] and "hermes-mobile-app-connector" not in (nodo().get("plugins") or {}).get("enabled", []):
            continue   # el toolset lo pone el plugin: sin él, no sale
        if w[2:3] and w[2] in puestos:
            l = l.replace("✗ disabled", "✓ enabled") if puestos[w[2]] else l.replace("✓ enabled", "✗ disabled")
        print(l.replace("✓ enabled", "✗ disabled") if w[2:3] and w[2] in fuera else l)
elif a[:2] == ["approvals", "test"]:   # como el 1.0.2: approvals.deny del perfil contra la orden entera y contra cada segmento
    orden = " ".join(a[a.index("--") + 1:]); deny = (nodo().get("approvals") or {}).get("deny") or []
    r = next((g for c in [orden] + re.split(r"[;&|]+", orden) for g in deny if fnmatch.fnmatchcase(c.lower().strip(), g.lower())), None)
    print(json.dumps({"command": orden, "verdict": "user-deny" if r else "allow", "exit_code": 3 if r else 0, "rule": r}))
    sys.exit(3 if r else 0)
elif a[:3] == ["kanban", "boards", "list"]:
    print(json.dumps(kb["boards"]))
elif a[:1] == ["kanban"] and "list" in a:   # como el real: «list» no trae las madres
    quien = a[a.index("--assignee") + 1] if "--assignee" in a else None   # --assignee filtra, como el real
    print(json.dumps([{k: v for k, v in t.items() if k != "parents"} for t in kb["tareas"].get(a[2], [])
                      if quien is None or t.get("assignee") == quien]))
elif a[:1] == ["kanban"] and "show" in a:   # «show» sí: {"task": …, "parents": [ids]}
    t = next((t for t in kb["tareas"].get(a[2], []) if t["id"] == a[a.index("show") + 1]), None)
    if t is None:
        sys.exit(1)
    print(json.dumps({"task": {k: v for k, v in t.items() if k != "parents"}, "parents": t.get("parents", []), "children": []}))
