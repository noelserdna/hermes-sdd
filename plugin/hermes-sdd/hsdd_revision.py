"""Revisión mecánica de la documentación antes de cada puerta (encargado, fase 4). Sin LLM, sin bloquear la puerta.

Cada comprobación sale de un fallo real:
- requisitos: «demo»/«inspection» con un criterio que un test puede leer (vasos REQ-NF-001, REQ-C-003); un Must sin
  necesidad del cliente detrás («Stack del proyecto» en vasos y propinas); un requisito sin criterios.
- ruta: el motivo para saltarse etapas contradice el stack («sin pantallas» en una web, vasos).
- plan: criterios que citan una pantalla de una FASE posterior (biblioteca); FASEs o tareas desproporcionadas para el
  número de requisitos funcionales (coches: 3 FASEs y 24 tareas para 199 líneas).
- fase / entrega: muchos más tests que código (coches, 5×); la captura de un criterio es la de otro requisito (vasos:
  REQ-F-001 AC1 mostraba la de REQ-F-003).

Un aviso **grave** es uno que hace imposible o engañosa la puerta: Jev no puede aprobarla solo (hsdd_nucleo.puede_jev).

  python3 hsdd_revision.py revisar <repo> <tipo> [--fase N] [--ia]   → {"avisos":[{grave, codigo, texto}], "graves": n}
  --ia: además, el revisor independiente con IA (lo pide puerta.sh si «revision_ia» de sdd.json incluye ese tipo)
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hsdd_plan  # noqa: E402
import hsdd_fidelidad  # noqa: E402
import hsdd_reejecucion  # noqa: E402
import hsdd_textos  # noqa: E402

SDD = Path(__file__).resolve().parents[2] / "metodo" / "scripts" / "sdd.mjs"
WEB = re.compile(r"\b(web|vite|astro|react|vue|svelte|next|html|frontend|pwa)\b", re.I)
SIN_UI = re.compile(r"sin pantallas|no tiene (?:interfaz|pantallas)|sin interfaz|no ui\b|without (?:a )?ui|no screens|headless", re.I)


def _aviso(codigo: str, texto: str, grave: bool = False) -> dict:
    return {"grave": grave, "codigo": codigo, "texto": texto}


def _leer(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


def _requisitos(repo: Path, texto: str | None = None) -> list:
    """[{id, tipo, titulo, verificacion, prioridad, necesidades, criterios}] de REQUIREMENTS.md (o del texto dado)."""
    texto = _leer(repo / "requirements" / "REQUIREMENTS.md") if texto is None else texto
    out = []
    for m in re.finditer(r"^### (REQ-([A-Z]+)-\d+):?\s*(.*?)\n(.*?)(?=^### |^## |\Z)", texto, re.M | re.S):
        cuerpo = m.group(4)
        campo = lambda k: (re.search(rf"^\s*-\s*\*\*{k}:\*\*\s*(.*)$", cuerpo, re.M | re.I) or [None, ""])[1].strip()
        if hsdd_textos.retirado(m.group(3), cuerpo):
            continue
        out.append({"id": m.group(1), "tipo": m.group(2), "titulo": m.group(3).strip(),
                    "verificacion": (re.findall(r"[a-z]+", campo("Verification").lower()) or [""])[0],
                    "verificacion_texto": campo("Verification"), "prioridad": campo("Priority"),
                    "necesidades": re.findall(r"N-\d+", campo("Needs")),
                    "criterios": [l.strip()[2:] for l in cuerpo.splitlines() if re.match(r"\s+- (GIVEN|WHEN|IF|WHILE)\b", l)]})
    return out


def _sdd_json(repo: Path, *args) -> dict:
    try:
        r = subprocess.run(["node", str(SDD), *args, "--json"], cwd=repo, capture_output=True, text=True, timeout=180)
        return json.loads(r.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


# ── por tipo de puerta ──────────────────────────────────────────────────────────────────────────────────────────
def requisitos(repo: Path) -> list:
    av = []
    for r in _requisitos(repo):
        if not r["criterios"] and r["tipo"] != "C":   # las restricciones llevan su comprobación en Verification
            av.append(_aviso("sin-criterios", f"{r['id']} «{r['titulo']}» no tiene criterios de aceptación: no se podrá comprobar", True))
            continue
        if r["verificacion"] in ("inspection", "demo"):
            medible = r["tipo"] == "C" or any(re.search(r"\d|\"[^\"]+\"|«[^»]+»", c) for c in r["criterios"] + [r["verificacion_texto"]])
            if medible:
                av.append(_aviso("verificable-con-test", f"{r['id']} «{r['titulo']}» se verifica por {r['verificacion']}, pero algún "
                                 "criterio lo podría leer un test; así te tocará comprobarlo a mano en la puerta"))
        if r["prioridad"].lower().startswith("must") and r["tipo"] != "C" and not r["necesidades"]:
            av.append(_aviso("sin-necesidad", f"{r['id']} «{r['titulo']}» es Must y no sale de ninguna necesidad tuya (Needs vacío)"))
    # Ejemplos que se contradicen a sí mismos (sala: «haya-27» (8 caracteres) llegó aprobado hasta la implementación)
    for h in hsdd_fidelidad.coherencia(repo):
        if h["tipo"] == "ejemplo":
            av.append(_aviso("ejemplo-incoherente", f"Un ejemplo no cuadra: {h['detalle']}", True))
    return av


def ruta(repo: Path) -> list:
    agentes = _leer(repo / "AGENTS.md")
    stack = " ".join(re.findall(r"^\s*-\s*(?:stack|server|test):.*$", agentes, re.M | re.I))
    motivos = _leer(repo / ".sdd" / "hermes" / "ruta.json")
    if WEB.search(stack) and SIN_UI.search(motivos):
        return [_aviso("ruta-contradice-stack", "La ruta se salta etapas porque el proyecto «no tendría pantallas», pero el stack es web")]
    return []


def _git(repo: Path, *a: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _ultima_entrega(repo: Path) -> str:
    return _git(repo, "describe", "--tags", "--abbrev=0", "--match", "entrega-*").strip()


def _tareas(textos: list[str]) -> set:
    return {m for x in textos for m in re.findall(r"^- \[[ x!]\] (TASK-[\w-]+)", x, re.M)}


def _medida_plan(repo: Path) -> dict:
    """Lo que hay que comparar en el plan: todo el proyecto o, tras una entrega (tag entrega-*), solo lo que añade este
    cambio (club: «111 tareas para 3 requisitos» contaba las 108 de las entregas anteriores)."""
    reqs = [r for r in _requisitos(repo) if r["tipo"] == "F"]
    fases = sorted(p.name for p in (repo / "plan" / "fases").glob("FASE-*.md"))
    tareas = _tareas([_leer(t) for t in (repo / "task").glob("TASK-FASE-*.md")])
    tag = _ultima_entrega(repo)
    if not tag:
        return {"n_f": len(reqs), "fases": len(fases), "tareas": len(tareas), "desde": ""}
    antes = {r["id"] for r in _requisitos(repo, _git(repo, "show", f"{tag}:requirements/REQUIREMENTS.md")) if r["tipo"] == "F"}
    fases_antes = {Path(f).name for f in _git(repo, "ls-tree", "--name-only", f"{tag}:plan/fases").split()}
    tareas_antes = _tareas([_git(repo, "show", f"{tag}:task/{f}") for f in _git(repo, "ls-tree", "--name-only", f"{tag}:task").split()
                            if re.match(r"TASK-FASE-.*\.md$", f)])
    return {"n_f": max(1, len([r for r in reqs if r["id"] not in antes])), "fases": len([f for f in fases if f not in fases_antes]),
            "tareas": len(tareas - tareas_antes), "desde": tag}


def plan(repo: Path) -> list:
    av = [_aviso("criterio-de-otra-fase", f"{h['requisito']} {h['criterio']} (FASE-{h['fase']}) cita «{h['cita']}», que llega en la "
                 f"FASE-{h['fase_vista']}: esa FASE no podrá aceptarse tal cual (pide un cambio con ✏️ para moverlo o adelantar esa pantalla)", True) for h in hsdd_plan.dependencias(repo)]
    m = _medida_plan(repo)
    n_f, donde = m["n_f"], (f" en este cambio (desde {m['desde']})" if m["desde"] else "")
    nuevos = ("requisito funcional" if n_f == 1 else "requisitos funcionales") + (" nuevo" if n_f == 1 else " nuevos") * bool(m["desde"])
    # mínimos absolutos: 2 FASEs y 8 tareas no son nunca «de más»
    if n_f and m["fases"] > max(2, math.ceil(n_f / 2)):
        av.append(_aviso("fases-de-mas", f"{m['fases']} FASEs{donde} para {n_f} {nuevos}: más fases son más puertas y más espera"))
    if n_f and m["tareas"] > max(8, 4 * n_f):
        av.append(_aviso("tareas-de-mas", f"{m['tareas']} tareas{donde} para {n_f} {nuevos}: parece más trabajo del necesario"))
    # Referencias a escenarios o requisitos que ya no existen (sala: un cambio quitó AC-004-03 y el plan lo seguía citando)
    for h in hsdd_fidelidad.coherencia(repo):
        if h["tipo"] == "referencia" and h["donde"].startswith(("plan/", "task/")):
            av.append(_aviso("referencia-caducada", f"{h['donde']} {h['detalle']}"))
    return av


def _capturas_ajenas(repo: Path, fase: str | None) -> list:
    """Criterios cuya única captura con nombre de criterio es la de otro (vasos)."""
    ledger = _sdd_json(repo, "accept", *(["--fase", fase] if fase else []))
    alcance = set((ledger.get("scope") or {}).get("requirements") or [])
    av = []
    for r in ledger.get("requirements") or []:
        if alcance and r.get("id") not in alcance:
            continue
        for c in r.get("criteria") or []:
            n = c.get("n") or c.get("index")
            nombres = [Path(a.get("path", "")).name for e in c.get("evidence") or [] for a in e.get("attachments") or []
                       if a.get("kind") == "image"]
            con_criterio = [x for x in nombres if re.search(r"REQ-[A-Z]+-\d+-AC\d+", x)]
            propio = f"{r['id']}-AC{n}"
            if con_criterio and not any(propio in x for x in con_criterio):
                otro = re.search(r"REQ-[A-Z]+-\d+-AC\d+", con_criterio[0]).group(0)
                av.append(_aviso("captura-de-otro", f"{r['id']} AC{n}: su captura es la de {otro}; la demo no enseña este criterio"))
    return av


def fase(repo: Path, n: str | None) -> list:
    av = []
    impl = [x for x in hsdd_plan_etapas(repo) if x.get("etapa") == "implementar" and str(x.get("fase")) == str(n) and x.get("tests_codigo")]
    if impl:
        tc = impl[-1]["tests_codigo"]
        if tc.get("codigo", 0) > 0 and tc.get("tests", 0) > 3 * tc["codigo"]:
            av.append(_aviso("tests-de-mas", f"La FASE-{n} añadió {tc['tests']} líneas de tests para {tc['codigo']} de código "
                             f"({round(tc['tests'] / tc['codigo'], 1)}×): revisa si los tests prueban lo que piden los criterios"))
    return av + _capturas_ajenas(repo, n) + _fidelidad(repo, n)


def _captura_txt(x: dict) -> str:
    """Un hallazgo de `sdd lint --captures` en castellano, con la ruta una sola vez (material-montana: «ruta: ruta is
    not counted…»)."""
    f = x.get("fichero") or ""
    corto = (f.rsplit("/", 1)[-1] if f else "") + (f":{x['linea']}" if x.get("linea") else "")
    if x.get("codigo") == "C-03" and x.get("req") and "not in the test reports" in (x.get("mensaje") or ""):
        return (f"la captura {corto} no cuenta para {x['req']} AC{x.get('ac')}: el test que la tomó no está en los "
                "resultados de la última pasada de tests (no se ejecutó): hay que volver a pasarlos todos")
    if x.get("codigo") == "C-03" and x.get("req"):
        return (f"la captura {corto} no cuenta para {x['req']} AC{x.get('ac')}: la tomó un test que no cita ese criterio"
                + ("" if x.get("grave") else " (el criterio ya se ve en su propia captura)"))
    m = x.get("mensaje") or ""
    if f and m.startswith(f):
        m = m[len(f):].lstrip(": ")
    return f"{f}{':' + str(x['linea']) if x.get('linea') else ''}: {m}"


def _fidelidad(repo: Path, n: str | None) -> list:
    """Lo que dejó la etapa de aceptación en .sdd/hermes/fidelidad-<N>.json (hsdd_fidelidad): tests congelados cambiados
    sin autorizar o debilitados, capturas que no enseñan su criterio y textos que ningún test comprueba."""
    f = repo / ".sdd" / "hermes" / f"fidelidad-{n or 'global'}.json"
    try:
        r = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    av = []
    if r.get("error"):   # la comprobación no se pudo hacer: no vale como «sin hallazgos» (etapa.sh lo deja así)
        av.append(_aviso("fidelidad-sin-comprobar", f"No se pudo comprobar si los tests y las capturas prueban lo pedido ({r['error']})", True))
    for x in r.get("congelados", []):
        if not x.get("grave") and x.get("debilitamiento"):
            av.append(_aviso("test-congelado-autorizado", f"Test ya aceptado cambiado con autorización ({x['fichero']}): {', '.join(x['debilitamiento'])} — {x['autorizacion']}"))
        if x.get("grave"):
            que = "sin que una persona lo autorizara" if not x.get("autorizado") else "debilitándolo"
            av.append(_aviso("test-congelado", f"Se cambió un test ya aceptado ({x['fichero']}, {x['commit']}) {que}"
                             + (f": {', '.join(x['debilitamiento'])}" if x.get("debilitamiento") else ""), True))
    for x in r.get("capturas", []):
        if x.get("grave"):
            av.append(_aviso("captura-no-ensena", f"La captura de {x['req']} AC{x['ac']} no enseña {', '.join('«' + s + '»' for s in x['no_se_ve'])}", True))
    sin = [f"{x['req']} AC{x['ac']}" for x in r.get("capturas", []) if x.get("sin_comprobar")]
    if sin:
        av.append(_aviso("captura-sin-comprobar", f"{len(sin)} criterio(s) con captura y sin nada que comprobar en ella, porque el criterio no dice "
                         f"qué se ve ({', '.join(sin[:8])}{'…' if len(sin) > 8 else ''}): falta su línea «Se ve:» (o «No visible:») en los requisitos"))
    lint = r.get("lint_capturas", [])
    for x in [x for x in lint if x.get("grave")][:10]:
        av.append(_aviso("captura-mal-tomada", _captura_txt(x), True))
    leves = [x for x in lint if not x.get("grave")]
    if leves:
        av.append(_aviso("capturas-avisos", f"{len(leves)} aviso(s) de las capturas, p. ej. {_captura_txt(leves[0])}"))
    ro = r.get("rojo") or {}
    if ro.get("error"):
        av.append(_aviso("rojo-sin-comprobar", f"No se pudo comprobar si los tests de los criterios fallan sin el código de la FASE: {ro['error']}"))
    if ro.get("vacios"):
        cs = [f"{x['req']} AC{x['ac']}" for x in ro["vacios"]]
        av.append(_aviso("sin-rojo", f"{len(cs)} de {ro.get('criterios', '?')} criterio(s) con tests que pasan sin el código de la FASE "
                         f"(copiados sobre {ro.get('base')}): {', '.join(cs[:8])}{'…' if len(cs) > 8 else ''}. "
                         "O el test no prueba el criterio o el criterio ya se cumplía antes: míralo"))
    if ro.get("sin_ejecutar"):
        av.append(_aviso("rojo-sin-ejecutar", f"{len(ro['sin_ejecutar'])} criterio(s) sin la prueba del rojo (sus tests no corrieron o se "
                         f"saltaron en el árbol previo), p. ej. {ro['sin_ejecutar'][0]['req']} AC{ro['sin_ejecutar'][0]['ac']}"))
    ml = r.get("mutantes_logica") or {}
    if ml.get("error"):
        av.append(_aviso("mutantes-logica-sin-hacer", f"No se pudieron probar los mutantes de lógica (si cambia un borde o una guarda, ¿algún test lo nota?): {ml['error']}"))
    for x in (ml.get("sobreviven") or [])[:8]:
        av.append(_aviso("mutante-logica", f"{x['fichero']}:{x['linea']}: con «{x['despues']}» en vez de «{x['antes']}» ({x['tipo']}) "
                         "ningún test de los criterios de la FASE falla"))
    if len(ml.get("sobreviven") or []) > 8:
        av.append(_aviso("mutante-logica", f"… y {len(ml['sobreviven']) - 8} mutante(s) de lógica más que sobreviven (en .sdd/hermes/fidelidad-{n or 'global'}.json)"))
    if ml.get("sin_ejecutar"):
        av.append(_aviso("mutantes-logica-sin-ejecutar", f"{ml['sin_ejecutar']} de {ml.get('mutantes')} mutantes de lógica sin ejecutar"
                         + (f" (tope de {ml['tope']:g} min por FASE, HSDD_MUT_LOGICA_MIN)" if isinstance(ml.get("tope"), float)
                            else f" (tope de {ml['tope']} mutantes, HSDD_MUT_LOGICA_MAX)" if ml.get("tope") else "")))
    if r.get("mutantes_error"):
        av.append(_aviso("mutantes-sin-hacer", f"No se pudieron probar los mutantes (si cambia un texto, ¿algún test lo nota?): {r['mutantes_error']}"))
    # Un control que no corrió se dice: «sin hallazgos» no es «sin comprobar» (material-montana11: 47 de 49 mutantes
    # quedaron sin ejecutar y un grave de vínculos no llegó a ninguna puerta)
    vg = {}
    for x in r.get("vinculos", []):
        if x.get("grave"):
            vg.setdefault(f"{x['req']} AC{x['ac']}", []).extend(t for t in x.get("faltan_then", []) if t not in vg.get(f"{x['req']} AC{x['ac']}", []))
    for crit, textos in list(vg.items())[:10]:
        av.append(_aviso("test-sin-el-texto", f"{crit}: ningún test de este criterio comprueba {', '.join('«' + t + '»' for t in textos)}", True))
    muts = r.get("mutantes", [])
    sin_ej = [x for x in muts if "sin comprobar" in (x.get("resultado") or "")]
    if sin_ej:
        av.append(_aviso("mutantes-sin-ejecutar", f"{len(sin_ej)} de {len(muts)} textos sin la prueba del mutante (si cambia el texto en la app, "
                         f"¿algún test lo nota?): los tests pasaron en la etapa pero no se pudieron repetir en la copia de este ordenador"
                         + (". Fallan dos veces y el arnés no los ha visto pasar sobre este código: mira si es el ordenador o son ellos"
                            if any(x.get("grave") for x in sin_ej) else ""),
                         len(sin_ej) * 2 > len(muts) or any(x.get("grave") for x in sin_ej)))
    fuera = [x for x in r.get("mutantes", []) if x.get("resultado") == "no está en el código"]
    if fuera:
        textos = list(dict.fromkeys(f"«{x['texto']}»" for x in fuera))
        av.append(_aviso("texto-fuera-del-codigo", f"{len(fuera)} texto(s) que los criterios dicen que se ven no están tal cual en el código de la app "
                         f"({', '.join(textos[:6])}{'…' if len(textos) > 6 else ''}): o la app los compone (y nadie comprueba la plantilla) o no los enseña"))
    for x in r.get("mutantes", []):
        if x.get("grave") and x.get("fallan"):
            av.append(_aviso("tests-rotos", f"{x['req']} AC{x['ac']}: sus tests ya fallan ({', '.join(Path(e).name for e in x['fallan'])})", True))
        elif x.get("grave") and not x.get("fallan_aqui"):   # (esos ya van juntos en mutantes-sin-ejecutar)
            av.append(_aviso("sin-comprobar", f"{x['req']} AC{x['ac']}: si «{x['texto']}» cambia en el código, ningún test lo nota", True))
        elif x.get("e2e_sueltos"):
            av.append(_aviso("e2e-sin-enlazar", f"{x['req']} AC{x['ac']}: lo comprueba un e2e que no lo cita ({', '.join(Path(e).name for e in x['e2e_sueltos'])})"))
    return av


def hsdd_plan_etapas(repo: Path) -> list:
    out = []
    for l in _leer(repo / ".sdd" / "hermes" / "etapas.jsonl").splitlines():
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


QUE_MIRAR = {
    "requisitos": "requirements/REQUIREMENTS.md (y CUSTOMER-NEEDS.md, intent/)",
    "ruta": ".sdd/hermes/ruta.json frente a AGENTS.md y requirements/",
    "plan": "plan/ (PLAN.md y plan/fases/) frente a requirements/",
    "fase": "lo que entrega la FASE-{f}: plan/fases/FASE-{f}-*.md, su código y sus tests, y acceptance/",
    "entrega": "el proyecto entero frente a requirements/ y acceptance/",
}


def revisor_ia(repo: Path, tipo: str, fase_n: str | None = None) -> list:
    """Revisor independiente (opt-in: «revision_ia» en sdd.json): una sesión de Claude aparte, en el sandbox de solo
    lectura, SIN el wiki del encargado (no es juez y parte de la entrada que preparó). Hasta 5 avisos."""
    raiz = Path(__file__).resolve().parents[2]
    que = QUE_MIRAR.get(tipo, "").format(f=fase_n)
    prompt = (f"Eres un revisor independiente. Revisa SOLO LEYENDO {que} antes de que una persona apruebe la puerta "
              f"«{tipo}». No leas wiki/ ni .sdd/hermes/ y no modifiques nada. Busca lo que haría fallar o engañar a esa "
              "puerta: contradicciones, promesas sin criterio que las compruebe, ambigüedades que dos personas leerían "
              "distinto, algo pedido que falta, desproporción. Nada de estilo ni reescrituras. Responde SOLO con hasta 5 "
              "líneas, cada una «GRAVE: …» (hace imposible o engañosa la puerta) o «AVISO: …», en castellano llano y "
              "citando el id (REQ-…, FASE-…); si no hay nada, responde «NADA».")
    try:
        r = subprocess.run(["bash", str(raiz / "executors" / "claude.sh"), str(repo), f"revision-{tipo}", prompt, "sonnet"],
                           capture_output=True, text=True, timeout=900, env={**__import__("os").environ, "SDD_SANDBOX": "1"})
        fin = json.loads((r.stdout.strip().splitlines() or ["{}"])[-1])
        res = json.loads(_leer(Path(repo) / ".sdd" / "hermes" / "runs" / f"{fin.get('run')}.json") or "{}").get("result") or ""
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    av = []
    for l in res.splitlines():
        m = re.match(r"\s*[-*]?\s*(GRAVE|AVISO)\s*:\s*(.+)", l)
        if m:
            av.append(_aviso("revisor", "Revisor: " + m.group(2).strip()[:300], m.group(1) == "GRAVE"))
    return av[:5]


def huella(a: dict) -> str:
    import hashlib
    return hashlib.sha1(f"{a.get('codigo')}|{a.get('texto')}".encode()).hexdigest()[:12]


def vistos_en_firmadas(repo: Path) -> set:
    """Huellas de los avisos que una persona ya vio en una puerta que firmó (.sdd/hermes/puertas.jsonl lo escribe el
    notario; el aviso, la puerta de entonces)."""
    out = set()
    for l in _leer(repo / ".sdd" / "hermes" / "puertas.jsonl").splitlines():
        try:
            pid = json.loads(l).get("puerta")
            p = json.loads(_leer(repo / ".sdd" / "hermes" / "puertas" / f"{pid}.json") or "{}")
        except (ValueError, AttributeError):
            continue
        out |= {huella(a) for a in (p.get("encargado") or {}).get("avisos") or []}
    return out


def _desplegable(repo) -> list:
    """«Hecho» = desplegable: lo que comprobó el cierre (hsdd_desplegable.py → .sdd/hermes/desplegable.json). Que no
    arranque como en producción es grave (Jev no entrega sola una app que nadie más puede usar); no saberlo, leve."""
    from pathlib import Path
    f = Path(repo) / ".sdd/hermes/desplegable.json"
    try:
        d = json.loads(f.read_text())
    except Exception:
        return [_aviso("desplegable-sin-comprobar", "No se comprobó que la app arranque como en producción (el cierre no dejó .sdd/hermes/desplegable.json)")]
    # Instalación limpia: con cuentas, el README dice cómo crear la primera y ese paso funciona (montana12 no lo tenía)
    pa = d.get("primer_acceso") or {}
    acceso = [_aviso("sin-primer-acceso", "Instalada desde cero, nadie puede entrar: " + "; ".join(pa.get("fallos") or []), True)] \
        if pa.get("ok") is False else []
    if d.get("ok") is True:
        return acceso
    if d.get("ok") is None:   # sin caja no se ejecuta el código del proyecto en el anfitrión (E2b): no saberlo es grave
        return [_aviso("desplegable-sin-comprobar", f"No se comprobó que la app arranque como en producción: {d.get('motivo', '')}",
                       bool(d.get("sin_caja")))] + acceso
    return [_aviso("no-desplegable", "La app no está lista para desplegar: " + "; ".join(d.get("fallos") or []), True)] + acceso


def _reejecucion(repo: Path) -> list:
    """Lo que dio la re-ejecución de las pruebas por el arnés (.sdd/hermes/reejecucion.json, hsdd_reejecucion)."""
    if not (repo / hsdd_reejecucion.REGISTRO).is_file():
        return []   # puerta de una etapa anterior a la re-ejecución
    r = hsdd_reejecucion.leer(repo)
    if not r:
        return [_aviso("reejecucion-antigua", "El código cambió después de que el arnés volviera a pasar las pruebas: su resultado no vale para esta puerta", True)]
    if r["estado"] in ("no_aplica", "apagada"):
        return [_aviso("reejecucion-no-hecha", f"El arnés no ha vuelto a pasar las pruebas ({r.get('motivo', '')}): su resultado es el que informó el agente")]
    av = []
    def lista(xs):
        return ", ".join(f"«{x['test'][:90]}»" for x in xs[:3]) + (f" y {len(xs) - 3} más" if len(xs) > 3 else "")
    if r["estado"] == "no_se_pudo":
        av.append(_aviso("reejecucion-sin-hacer", "El arnés no ha podido volver a pasar todas las pruebas, tras intentarlo dos veces "
                         f"({r.get('error', '')[:300]}): lo que falta solo lo dice el informe del agente", True))
    dis = r.get("discrepancias") or []
    if (x := [d for d in dis if d["tipo"] == "falla"]):
        av.append(_aviso("junit-no-coincide", f"{len(x)} prueba(s) que el agente dio por buenas fallan al volver a pasarlas ({lista(x)}): vale lo del arnés", True))
    if (x := [d for d in dis if d["tipo"] == "no_existe"]):
        av.append(_aviso("junit-sin-prueba", f"{len(x)} prueba(s) del informe del agente no existen en el código de este commit ({lista(x)}): no cuentan", True))
    if (x := [d for d in dis if d["tipo"] == "saltada"]):
        av.append(_aviso("junit-saltada", f"{len(x)} prueba(s) que el agente dio por buenas se saltan al volver a pasarlas ({lista(x)}): no cuentan", True))
    if (x := r.get("solo_build") or []):
        av.append(_aviso("falla-en-produccion", f"{len(x)} prueba(s) de recorrido fallan con la app construida (npm start) y pasan con el servidor de desarrollo ({lista(x)}): comprueba eso en la app antes de entregar", True))
    if r.get("inestables"):
        av.append(_aviso("prueba-inestable", f"{len(r['inestables'])} prueba(s) fallaron y pasaron a la segunda ({lista(r['inestables'])}): no son de fiar"))
    if r.get("servidor") == "desarrollo":
        av.append(_aviso("reejecucion-en-desarrollo", "Las pruebas de recorrido se volvieron a pasar con el servidor de desarrollo: el proyecto no tiene `npm start` o la app construida no arranca"))
    return av


def revisar(repo, tipo: str, fase_n: str | None = None, ia: bool = False) -> dict:
    repo = Path(repo)
    av = {"requisitos": lambda: requisitos(repo), "ruta": lambda: ruta(repo), "plan": lambda: plan(repo),
          "fase": lambda: fase(repo, fase_n) + _reejecucion(repo),
          "entrega": lambda: requisitos(repo) + _capturas_ajenas(repo, None) + _fidelidad(repo, None) + _desplegable(repo) + _reejecucion(repo)
          }.get(tipo, lambda: [])()
    if ia:
        av += revisor_ia(repo, tipo, fase_n)
    # Un aviso que no es grave y que la persona ya vio igual en una puerta que firmó no se repite (club: los mismos
    # «tests de más» en cada puerta). Los graves se repiten siempre: Jev no puede aprobar una puerta con uno.
    vistos = vistos_en_firmadas(repo)
    callados = [a for a in av if not a["grave"] and huella(a) in vistos]
    av = [a for a in av if a not in callados]
    return {"avisos": av, "graves": sum(1 for a in av if a["grave"]), "ya_vistos": len(callados)}


def linea(rev: dict, max_lineas: int = 6) -> str:
    """Bloque para el texto de la puerta: «🧭 Encargado: N avisos» y los primeros."""
    av = rev.get("avisos") or []
    if not av:
        return ""
    ya = rev.get("ya_vistos") or 0
    cab = f"🧭 Encargado: {len(av)} aviso{'s' if len(av) != 1 else ''}" + (f" ({rev['graves']} grave{'s' if rev['graves'] != 1 else ''}: Jev no puede aprobar esta puerta solo)" if rev.get("graves") else "")
    filas = [f"{'‼️' if a['grave'] else '•'} {a['texto']}" for a in sorted(av, key=lambda a: not a["grave"])[:max_lineas]]
    if len(av) > max_lineas:
        filas.append(f"… y {len(av) - max_lineas} más")
    if ya:
        filas.append(f"({_plural_av(ya)} que ya viste en una puerta firmada, sin cambios, no se repite{'n' if ya != 1 else ''})")
    return cab + "\n" + "\n".join(filas)


def _plural_av(n: int) -> str:
    return f"{n} aviso" if n == 1 else f"{n} avisos"


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] != "revisar":
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    f = sys.argv[sys.argv.index("--fase") + 1] if "--fase" in sys.argv else None
    rev = revisar(sys.argv[2], sys.argv[3], f, ia="--ia" in sys.argv)
    print(json.dumps({**rev, "linea": linea(rev)}, ensure_ascii=False))
