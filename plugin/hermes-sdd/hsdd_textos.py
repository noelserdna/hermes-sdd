"""Textos de las puertas para personas: claros, en castellano llano y sin jerga del método.

puerta.sh los pide aquí (`hsdd_textos.py puerta <tipo> <repo> …` → JSON {titulo, texto}); Telegram, el panel y Hermes
Desktop enseñan ese mismo texto. La regla: primero lo que la persona tiene que saber para decidir, con sus palabras;
lo técnico (ids, tags, comandos) solo cuando ayuda a encontrar algo, y nunca como lo principal.
"""
from __future__ import annotations

import json
import os
import datetime as dt
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# ── vocabulario: del método al castellano ────────────────────────────────────────────────────────────────────────
ETAPAS = {
    "requirements-engineer": "requisitos", "specifications-engineer": "especificación detallada",
    "spec-auditor": "revisión de la especificación", "test-planner": "plan de pruebas aparte",
    "security-auditor": "revisión de seguridad", "ux-designer": "diseño visual y de uso",
    "tech-designer": "diseño técnico", "plan-architect": "plan por fases", "task-generator": "tareas",
    "task-implementer": "programación", "acceptance": "comprobación final con demo", "gap-detector": "repaso de que el código hace todo lo especificado",
}
DUDAS = {
    "external_customer": "si la web es para un cliente que tiene que revisarla y darla por buena",
    "sensitive_data": "si va a manejar datos personales o delicados",
    "multi_actor": "si la usarán distintos tipos de persona (clientes, empleados, administradores…)",
    "integrations": "si tiene que conectarse con otros servicios (pagos, correo, otras webs…)",
    "ui_flows": "si tiene pantallas con varios pasos o formularios largos",
    "long_lived": "si se va a mantener y ampliar durante mucho tiempo",
    "complex_state": "si guarda cosas que cambian de estado (pedidos, reservas, cuentas…)",
}
VEREDICTOS = {
    "VERIFIED": ("✅", "funciona y está comprobado"), "FAILING": ("❌", "no funciona"),
    "MISSING": ("⚠️", "sin comprobar todavía"), "WAIVED": ("🟡", "aceptado sin comprobar (exención)"),
    "STALE": ("⚠️", "comprobado con una versión anterior"), "PARTIAL": ("⚠️", "comprobado solo en parte"),
}
# Los motivos con los que el método deja un requisito sin comprobar, dichos para el cliente
MOTIVOS = {
    "no visual evidence": "falta la captura que lo enseña",
    "bound test skipped": "sin comprobar: su prueba se saltó",
    "test does not show the literal": "sin comprobar: la prueba no enseña el texto exacto",
}


def _leer(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


def _corta(t: str, n: int = 280) -> str:
    t = " ".join(t.split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _plural(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


# ── lectura de los documentos del método ─────────────────────────────────────────────────────────────────────────
CAMPO = re.compile(r"^\s*[-*]?\s*\*\*([^*]+?)\s*:?\s*\*\*\s*:?\s*(.*)$")


_RETIRADO_TITULO = re.compile(r"\[deprecated\]|\(deprecated\)|\[obsoleto\]|^~~", re.I)


def retirado(titulo: str, cuerpo: str = "") -> bool:
    """¿Requisito retirado? La misma regla que el método (sdd-jev.mjs): «(deprecated)», «[deprecated]», «[obsoleto]» o
    tachado en el título, o «Status: deprecated|obsoleto» en el cuerpo. La usan la puerta y la revisión del encargado
    (taller2: «REQ-C-003: (deprecated) Sin red» salía como condición y el encargado avisaba de él)."""
    return bool(_RETIRADO_TITULO.search(titulo.strip())) or bool(
        re.search(r"^\s*[-*]?\s*\*\*(?:status|estado):?\*\*:?\s*.*(?:deprecat|obsolet)", cuerpo, re.M | re.I))


def requisitos(repo: Path) -> list[dict]:
    """[{id, titulo, cliente, prioridad, necesidades, tipo}] de requirements/REQUIREMENTS.md (bloques ### REQ-…)."""
    res, actual = [], None
    for linea in _leer(repo / "requirements" / "REQUIREMENTS.md").splitlines():
        m = re.match(r"^###\s+(REQ-([A-Z]+)-[0-9A-Za-z]+)\s*:?\s*(.*)$", linea)
        if m:
            # Retirado, con la misma regla que el método (sdd-jev.mjs): «(deprecated)», «[deprecated]», «[obsoleto]» o
            # tachado en el título, o la línea Status (taller2: «REQ-C-003: (deprecated) Sin red» salía en la puerta)
            actual = {"id": m.group(1), "tipo": m.group(2), "titulo": m.group(3).strip(), "cliente": "", "prioridad": "",
                      "necesidades": None, "verificacion": "", "origen": "",
                      "obsoleto": retirado(m.group(3))}
            res.append(actual)
            continue
        if linea.startswith("#"):
            actual = None
        if not actual:
            continue
        c = CAMPO.match(linea)
        if not c:
            continue
        k, v = c.group(1).strip().lower(), c.group(2).strip()
        if k in ("para el cliente", "for the customer"):
            actual["cliente"] = v
        elif k in ("priority", "prioridad"):
            actual["prioridad"] = v
        elif k in ("needs", "necesidades"):
            actual["necesidades"] = re.findall(r"\bN-\d+\b", v)
        elif k in ("origin", "origen"):
            actual["origen"] = "metodo" if re.search(r"method|m[eé]todo", v, re.I) else "cliente"
        elif k in ("verification", "verificación", "verificacion"):
            actual["verificacion"] = v.split("—")[0].split(" - ")[0].strip().lower()
        elif k in ("status", "estado") and re.search(r"deprecat|obsolet", v, re.I):
            actual["obsoleto"] = True
    return [r for r in res if not r["obsoleto"]]


def peticion(repo: Path) -> str:
    """Lo que pidió la persona, con sus palabras: la primera petición literal de intent/ o, si no hay, sus citas."""
    for f in sorted((repo / "intent").glob("INT-*.md")):
        citado = [l[1:].strip() for l in _leer(f).splitlines() if l.startswith(">")]
        if any(citado):
            return " ".join(l for l in citado if l)
    citas = re.findall(r'\*\*Quote:\*\*\s*"?(.*?)"?\s*$', _leer(repo / "requirements" / "CUSTOMER-NEEDS.md"), re.M)
    return " · ".join(citas)


def _texto_req(r: dict) -> str:
    return r["cliente"] or r["titulo"] or r["id"]


def _es_extra(r: dict) -> bool:
    """¿Lo añadió el método? Lo que no sale de ninguna necesidad de la persona, o lo que el requisito marca como suyo
    (`- **Origin:** method`). La prioridad no dice de dónde viene (compra-piso: «borrar los comprados» lo pidió el
    cliente y, por ser Should, salía como «lo añade el método»)."""
    return (not r["necesidades"]) or r.get("origen") == "metodo"


def _criterios(texto: str) -> dict:
    """{REQ-id: [criterios]} de un REQUIREMENTS.md: las líneas «- GIVEN …» bajo cada ### REQ-…"""
    res, actual = {}, None
    for l in texto.splitlines():
        m = re.match(r"^###\s+(REQ-[A-Z]+-[0-9A-Za-z]+)", l)
        if m:
            actual = res.setdefault(m.group(1), [])
        elif l.startswith("#"):
            actual = None
        elif actual is not None and re.match(r"^\s+[-*]\s+GIVEN\b", l):
            actual.append(re.sub(r"^\s+[-*]\s+", "", l).strip())
    return res


def _vistas_criterios(texto: str) -> dict:
    """{criterio GIVEN: lo que se ve} de un REQUIREMENTS.md: la sublínea «Se ve: …» o «No visible: …» que sigue a cada
    criterio (lo único del criterio que está en el idioma del cliente)."""
    res, crit = {}, None
    for l in texto.splitlines():
        if re.match(r"^\s+[-*]\s+GIVEN\b", l):
            crit = re.sub(r"^\s+[-*]\s+", "", l).strip()
        elif crit and (m := re.match(r"^\s+[-*]\s+(Se ve|No visible)\s*:\s*(.*)$", l)):
            res.setdefault(crit, (m.group(1), m.group(2).strip()))
        elif not l.strip() or re.match(r"^\s*[-*]\s+\*\*|^#", l):
            crit = None
    return res


_INGLES = re.compile(r"\b(the|and|is|are|his|her|has|was|with|tries|opens|returns|after|before|which|their|its|of)\b", re.I)


def _criterio_cliente(c: str, vistas: dict) -> str:
    """Un criterio para el cliente: si está escrito en inglés (material-montana: «"pablo@club.es" is deactivated… cuando
    the storekeeper exports his data»), lo que se ve, con su línea «Se ve:» («se ve «Datos de Pablo» en Datos
    personales»); si está en castellano o no tiene esa línea, el criterio con las palabras clave traducidas."""
    llano = _criterio_llano(c)
    v = vistas.get(c)
    if not v or len(_INGLES.findall(re.sub(r'"[^"]*"', "", llano))) < 2:
        return llano
    clase, linea = v
    if clase == "No visible":
        return f"no se ve en pantalla: {linea}"
    partes = []
    for trozo in _sin_parentesis(linea).split(";"):
        citas = _COMILLAS.findall(trozo)
        if citas:
            donde = re.match(r"\s*,?\s*(?:en|in|on)\s+(.*\S)", trozo[trozo.rfind('"') + 1:])
            partes.append(", ".join(f"«{t}»" for t in citas) + (f" en {donde.group(1).rstrip('.')}" if donde else ""))
    return ("se ve " + "; ".join(partes)) if partes else llano


_NOMBRE_CAMPO = {"verification": "cómo se comprueba", "priority": "la prioridad", "para el cliente": "la frase para el cliente",
                 "needs": "las necesidades de las que sale", "status": "el estado", "rationale": "el porqué"}


def _campos(texto: str) -> dict:
    """{REQ-id: {campo: valor}} de un REQUIREMENTS.md: las líneas «- **Campo:** valor» bajo cada ### REQ-…"""
    res, actual = {}, None
    for l in texto.splitlines():
        m = re.match(r"^###\s+(REQ-[A-Z]+-[0-9A-Za-z]+)", l)
        if m:
            actual = res.setdefault(m.group(1), {})
        elif l.startswith("#"):
            actual = None
        elif actual is not None and (c := re.match(r"^\s*[-*]\s+\*\*([^*:]+):\*\*\s*(.*)$", l)):
            actual[c.group(1).strip()] = c.group(2).strip()
    return res


def _aprobado(repo: Path) -> str | None:
    """REQUIREMENTS.md de la última versión aprobada (tag requirements-v*), o None si no hay ninguna."""
    import subprocess
    try:
        tags = subprocess.run(["git", "-C", str(repo), "tag", "-l", "requirements-v*", "--sort=-v:refname"],
                              capture_output=True, text=True, timeout=10).stdout.split()
        if not tags:
            return None
        return subprocess.run(["git", "-C", str(repo), "show", f"{tags[0]}:requirements/REQUIREMENTS.md"],
                              capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def _criterio_llano(c: str) -> str:
    """Un criterio GIVEN/WHEN/THEN dicho en castellano: «situación; cuando …→ se ve …» (taller, INT-002: la puerta
    enseñaba «THEN the user sees» a la clienta)."""
    c = re.sub(r"^\s*GIVEN\s+", "", c)
    c = re.sub(r"\s+WHEN\s+", "; cuando ", c)
    c = re.sub(r"\s+THEN\s+the user sees\s+", " → se ve ", c)
    c = re.sub(r"\s+THEN\s+", " → ", c)
    return re.sub(r"\s+AND\s+", " y ", c)


# ── «Esto dirá la web»: los textos exactos de las líneas «Se ve:» de los criterios REQ-F ────────────────────────────
_SE_VE = re.compile(r"^\s+[-*]\s+Se ve\s*:\s*(.*)$")
_COMILLAS = re.compile(r'"([^"]+)"')


def _ejemplo(plantilla: str, criterio: str) -> str:
    """Un texto citado en el propio criterio que encaja con la plantilla («Tienes plaza en el taller, {nombre}» →
    «Tienes plaza en el taller, Lucía»), o ""."""
    if "{" not in plantilla:
        return ""
    trozos = re.split(r"\{[^{}]*\}", plantilla)
    # Una plantilla que es solo el hueco («{desde}», «{correo}») encaja con cualquier cita: no hay ejemplo fiable
    # (material-montana2: {desde}, {hasta}, {estado} y {correo} salían todos como «Casco»)
    if len("".join(trozos).strip(" .,:;")) < 2:
        return ""
    patron = "(.+?)".join(re.escape(t) for t in trozos)
    # un ejemplo nunca lleva huecos: la plantilla citada tal cual no es su ejemplo (material-montana12 G-2: «… multa de
    # {importe} €» (p. ej. lo mismo))
    return next((q for q in _COMILLAS.findall(criterio) if "{" not in q and re.fullmatch(patron, q)), "")


def _sin_parentesis(linea: str) -> str:
    """La línea «Se ve:» sin sus aclaraciones entre paréntesis fuera de comillas: lo que va dentro explica, no se ve
    (taller: «… en la vista de la organizadora (la pantalla no muestra…; "Marta" se apunta…)» daba una pantalla rota y
    «Marta» como texto de la web). Los paréntesis dentro de un texto citado («… ({plazas})») se conservan."""
    out, dentro, nivel = [], False, 0
    for c in linea:
        if c == '"' and nivel == 0:
            dentro = not dentro
        elif not dentro and c == "(":
            nivel += 1
            continue
        elif not dentro and c == ")" and nivel:
            nivel -= 1
            continue
        if nivel == 0:
            out.append(c)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _criterios_planos(texto: str) -> list[str]:
    """Las líneas «- GIVEN …» de todos los requisitos REQ-F (para saber qué datos cita cada ejemplo)."""
    return [l.strip() for l in texto.replace("“", '"').replace("”", '"').splitlines() if re.match(r"^\s+[-*]\s+GIVEN\b", l)]


def textos_web(texto: str) -> list[dict]:
    """[{pantalla, texto, ejemplo}] de las líneas «Se ve:» de los criterios REQ-F, en orden y sin repetir
    (`- Se ve: "a", "b" en <pantalla>; "c" en <otra>`)."""
    out, vistos, tipo, criterio, datos = [], set(), None, "", {}
    for l in texto.replace("“", '"').replace("”", '"').splitlines():
        m = re.match(r"^###\s+REQ-([A-Z]+)-", l)
        if m:
            tipo, criterio = m.group(1), ""
            continue
        if l.startswith("#"):
            tipo = None
        if tipo != "F":
            continue
        if re.match(r"^\s+[-*]\s+GIVEN\b", l):
            criterio = l
            continue
        s = _SE_VE.match(l)
        if not s:
            continue
        for trozo in _sin_parentesis(s.group(1)).split(";"):
            citas = _COMILLAS.findall(trozo)
            if not citas:
                continue
            donde = re.match(r"\s*,?\s*(?:en|in|on)\s+(.*\S)", trozo[trozo.rfind('"') + 1:])
            pantalla = donde.group(1).rstrip(".") if donde else ""
            dato = set(_COMILLAS.findall(re.split(r"\b(?:THEN|ENTONCES)\b", criterio)[0])) if criterio else set()
            for t in citas:
                datos.setdefault(t, []).append(t in dato)
                if (pantalla.lower(), t) not in vistos:
                    vistos.add((pantalla.lower(), t))
                    # el ejemplo, del criterio o de la propia línea «Se ve» («(ejemplo con datos: "Hola, Lucía")»)
                    out.append({"pantalla": pantalla, "texto": t, "ejemplo": _ejemplo(t, f"{criterio} {s.group(1)}")})
                elif "{" in t:   # el mismo texto ya visto sin ejemplo: este caso lo da
                    x = next(x for x in out if (x["pantalla"].lower(), x["texto"]) == (pantalla.lower(), t))
                    x["ejemplo"] = x["ejemplo"] or _ejemplo(t, f"{criterio} {s.group(1)}")
    # una pantalla dicha como ruta («/organizadora») que solo repite textos ya vistos en una pantalla con nombre sobra
    con_nombre = {x["texto"] for x in out if not x["pantalla"].startswith("/")}
    out = [x for x in out if not (x["pantalla"].startswith("/") and x["texto"] in con_nombre)]
    # Datos del ejemplo, no textos de la web (compra-piso: «Leche», «Pasta», «Añadido por Lucía» salían como lo que
    # dirá la web): lo que el GIVEN/WHEN de su criterio ya cita (un producto, un nombre) en todos los criterios donde
    # sale, y lo que es un caso de una plantilla que también se enseña («Añadido por Lucía» de «Añadido por {nombre}»)
    plantillas = [re.compile("^" + ".+".join(re.escape(p) for p in re.split(r"\{[^{}]+\}", x["texto"])) + "$")
                  for x in out if re.search(r"\{[^{}]+\}", x["texto"])]
    out = [x for x in out if "{" in x["texto"]
           or not (all(datos.get(x["texto"], [False])) or any(p.match(x["texto"]) for p in plantillas))]
    # Un dato del ejemplo con un número de lista delante («1. Marta», «2. Sergio»): sin el número es un dato (taller2)
    dato_del_ejemplo = set().union(*[set(_COMILLAS.findall(re.split(r"\b(?:THEN|ENTONCES)\b", c)[0])) for c in _criterios_planos(texto)]) \
        if texto else set()
    out = [x for x in out if not (re.fullmatch(r"\s*\d+[.)º°]?\s*(.+)", x["texto"])
                                  and re.fullmatch(r"\s*\d+[.)º°]?\s*(.+)", x["texto"]).group(1).strip() in dato_del_ejemplo)]
    # Casos del mismo texto que solo cambian en los números («Apuntados (0 de 2 plazas)», «(2 de 2 plazas)»…): uno solo,
    # como plantilla con su primer caso de ejemplo (taller2: seis variantes ocupaban «Esto dirá la web»)
    grupos: dict = {}
    for x in out:
        if "{" in x["texto"] or not re.search(r"\d", x["texto"]):
            continue
        grupos.setdefault((x["pantalla"].lower(), re.sub(r"\d+", "{n}", x["texto"])), []).append(x)
    juntar = {id(x): k for k, xs in grupos.items() if len(xs) > 1 for x in xs}
    res, hechos = [], set()
    for x in out:
        k = juntar.get(id(x))
        if k is None:
            res.append(x)
        elif k not in hechos:
            hechos.add(k)
            res.append({**x, "texto": k[1], "ejemplo": x["texto"]})
    return res


def _bloque_web(repo: Path, cambio: bool, maximo: int = 12) -> str:
    """«💬 Esto dirá la web», agrupado por pantalla; en un cambio, solo los textos nuevos o cambiados."""
    textos = textos_web(_leer(repo / "requirements" / "REQUIREMENTS.md"))
    if cambio:
        antes = _aprobado(repo)
        if antes is None:
            return ""
        viejos = {(x["pantalla"].lower(), x["texto"]) for x in textos_web(antes)}
        textos = [x for x in textos if (x["pantalla"].lower(), x["texto"]) not in viejos]
    # el mismo texto en otra pantalla no se repite: se dice «también en …» junto a la primera
    unicos: dict = {}
    for x in textos:
        if x["texto"] in unicos:
            if x["pantalla"] and x["pantalla"] not in unicos[x["texto"]]["tambien"]:
                unicos[x["texto"]]["tambien"].append(x["pantalla"])
        else:
            unicos[x["texto"]] = {**x, "tambien": []}
    textos = list(unicos.values())
    if not textos:
        return ""
    grupos: dict = {}
    for x in textos[:maximo]:
        grupos.setdefault(x["pantalla"], []).append(x)
    llaves = "; lo que va entre llaves cambia en cada caso" if any("{" in x["texto"] for x in textos[:maximo]) else ""
    lineas = ["💬 " + ("Textos nuevos o cambiados en la web" if cambio else "Esto dirá la web")
              + f" (lo que leerá la gente, tal cual{llaves}):"]
    for pantalla, xs in grupos.items():
        lineas.append(f"En {pantalla}:" if pantalla else "En pantalla:")
        lineas += [f"• «{x['texto']}»" + (f" (p. ej. «{x['ejemplo']}»)" if x["ejemplo"] else "")
                   + (f"; también en {' y en '.join(x['tambien'])}" if x["tambien"] else "") for x in xs]
    if len(textos) > maximo:
        lineas.append(f"… y {len(textos) - maximo} más (en requirements/REQUIREMENTS.md, líneas «Se ve:»)")
    return "\n".join(lineas)


def _ajustes(repo: Path) -> list[str]:
    """Qué criterios cambian respecto a la última versión aprobada (tag requirements-v*), para la puerta de un cambio."""
    antes = _aprobado(repo)
    if antes is None:
        return []
    ahora = _leer(repo / "requirements" / "REQUIREMENTS.md")
    viejo, nuevo = _criterios(antes), _criterios(ahora)
    vistas = {**_vistas_criterios(antes), **_vistas_criterios(ahora)}
    cli = lambda c: _criterio_cliente(c, vistas)
    # «Stack del proyecto» (título habitual de la condición de herramientas) dicho sin jerga
    nombres = {r["id"]: re.sub(r"^Stack\b", "Herramientas", r["titulo"]) or _texto_req(r) for r in requisitos(repo)}
    out = []
    # Otras líneas del requisito que cambian (cómo se verifica, prioridad, la frase para el cliente…): sala, INT-005,
    # solo cambiaba la verificación de REQ-C-001 y la puerta decía «el detalle está en changes/»
    cv, cn = _campos(antes), _campos(ahora)
    for rid, campos in cn.items():
        # El enunciado es interno, pero si cambia y la frase para el cliente no, la persona no vería el cambio de lo que
        # se exige (club, INT-004: REQ-F-012 pasó a «4 plazas fijas» y la puerta solo enseñaba los ejemplos)
        a, b = (cv.get(rid) or {}), campos
        if a.get("Statement") and b.get("Statement") and a["Statement"] != b["Statement"] \
                and a.get("Para el cliente") == b.get("Para el cliente"):
            out.append(f"✏️ {nombres.get(rid, rid)}: cambia lo que exige el requisito; ahora dice «{_corta(b['Statement'], 240)}»")
        cliente_cambia = a.get("Para el cliente") != b.get("Para el cliente")
        for k, v in campos.items():
            # solo lo que la persona lee: el resto (Statement en inglés, Source, Dependencies…) es interno del método
            if k.lower() not in ("para el cliente", "verification", "priority"):
                continue
            if rid in cv and k in cv[rid] and cv[rid][k] != v:
                if k.lower() == "para el cliente":   # la frase nueva, entera (taller, INT-002: «…no se d…»)
                    out.append(f"✏️ {nombres.get(rid, rid)}: ahora dice «{_corta(v, 320)}»")
                    continue
                # cómo se comprueba es técnico («package.json declara vite…»): solo si es lo único que cambia
                if k.lower() == "verification" and cliente_cambia:
                    continue
                k = _NOMBRE_CAMPO.get(k.lower(), k)
                v = _corta(re.sub(r"^(test|demo|inspection|analysis)\s+—\s+", "", v), 180)
                out.append(f"✏️ {nombres.get(rid, rid)}: {k} pasa a «{v}»")
    for rid, crits in nuevo.items():
        previos = viejo.get(rid)
        if previos is None or previos == crits:
            continue
        quitados = [c for c in previos if c not in crits]
        puestos = [c for c in crits if c not in previos]
        # un criterio que cambia unas palabras no es «se quita» + «nuevo» casi iguales (club, INT-004): se empareja con
        # el más parecido y se dice qué palabras cambian
        for c in list(quitados):
            par = max(puestos, key=lambda x: _parecido(c, x), default=None)
            if par is not None and _parecido(c, par) >= 0.6:
                # Un solo retoque se dice por palabras («x» pasa a «y»); varios, con la frase entera antes y después
                # (taller, INT-003: «se añade «de 2 plazas,»; «1» pasa a «una persona nueva…»; se quita «libre»» no se entendía)
                if cli(c) == cli(par) and cli(c) != _criterio_llano(c):
                    # en inglés y con lo mismo que se ve: solo cambian los datos del ejemplo (fechas, cantidades)
                    out.append(f"✏️ {nombres.get(rid, rid)}: cambia el ejemplo del criterio en el que {_corta(cli(c), 140)}"
                               f"{_cambio_datos(c, par)}")
                elif _n_cambios(c, par) == 1:
                    out.append(f"✏️ {nombres.get(rid, rid)}: en el criterio «{_corta(cli(c), 120)}» {_cambio_palabras(c, par)}")
                else:
                    out.append(f"✏️ {nombres.get(rid, rid)}: un criterio cambia. Antes: «{_corta(cli(c), 200)}» "
                               f"→ ahora: «{_corta(cli(par), 200)}»")
                quitados.remove(c); puestos.remove(par)
        out += [f"➖ {nombres.get(rid, rid)}: se quita el criterio «{_corta(cli(c), 180)}»" for c in quitados]
        out += [f"➕ {nombres.get(rid, rid)}: nuevo criterio «{_corta(cli(c), 180)}»" for c in puestos]
    return out[:8] + ([f"… y {len(out) - 8} cambios más (el detalle está en requirements/REQUIREMENTS.md)"] if len(out) > 8 else [])


def _parecido(a: str, b: str) -> float:
    import difflib
    return difflib.SequenceMatcher(None, a.split(), b.split()).ratio()


def _n_cambios(a: str, b: str) -> int:
    import difflib
    return sum(1 for op, *_ in difflib.SequenceMatcher(None, a.split(), b.split()).get_opcodes() if op != "equal")


_DATO = re.compile(r'"[^"]+"|\b\d{4}-\d{2}-\d{2}\b|\b\d+(?:[.,]\d+)?\b')


def _cambio_datos(a: str, b: str) -> str:
    """De un criterio en inglés, solo los datos que cambian (textos citados, fechas, cantidades): «: ahora con «2026-01-10»,
    «2026-12-20»» (material-montana: «"is" pasa a "was"» no le dice nada al cliente)."""
    da, db = _DATO.findall(a), _DATO.findall(b)
    nuevos = [d.strip('"') for d in db if d not in da]
    fuera = [d.strip('"') for d in da if d not in db]
    partes = ([("ahora con " + ", ".join(f"«{d}»" for d in dict.fromkeys(nuevos)))] if nuevos else []) \
        + ([("ya no con " + ", ".join(f"«{d}»" for d in dict.fromkeys(fuera)))] if fuera else [])
    return (": " + "; ".join(partes)) if partes else " (cambia la redacción, no los datos)"


def _cambio_palabras(a: str, b: str) -> str:
    """««x» pasa a «y»; se añade «z»» con las palabras que cambian de a a b (hasta 3 cambios)."""
    import difflib
    wa, wb = a.split(), b.split()
    cambios = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb).get_opcodes():
        x, y = " ".join(wa[i1:i2]), " ".join(wb[j1:j2])
        if op == "replace":
            cambios.append(f"«{_corta(x, 80)}» pasa a «{_corta(y, 80)}»")
        elif op == "delete":
            cambios.append(f"se quita «{_corta(x, 80)}»")
        elif op == "insert":
            cambios.append(f"se añade «{_corta(y, 80)}»")
    return "; ".join(cambios[:3]) + (f" (y {len(cambios) - 3} cambios más)" if len(cambios) > 3 else "")


# ── puertas ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _partida(texto: str) -> int:
    """Cuántos requisitos traía el documento de partida (cabeceras REQ-…, si no, puntos de lista o apartados)."""
    n = len(re.findall(r"^#+\s*REQ-[A-Z]+-\d+", texto, re.M))
    return n or len(re.findall(r"^\s*(?:[-*]|\d+[.)])\s+\S", texto, re.M)) or len(re.findall(r"^#{2,4}\s+\S", texto, re.M))


def _jev_env() -> dict:
    """El entorno para sdd-jev.mjs. Lo llama puerta.sh dentro de la estación, cuyo perfil no lleva la clave (que no la
    vean las sesiones de las etapas): sin ella en el entorno, la del .env de Hermes, solo para estas llamadas
    (montana8, M8-1: la puerta salió sin ayuda)."""
    import os
    env = dict(os.environ)
    if not env.get("TYPESAFE_API_KEY"):
        sdd = Path(env.get("HERMES_SDD_HOME") or Path.home() / ".hermes" / "hermes-sdd")
        for l in _leer(sdd.parent / ".env").splitlines():
            if l.startswith("TYPESAFE_API_KEY="):
                env["TYPESAFE_API_KEY"] = l.split("=", 1)[1].strip().strip("'\"")
    return env


def _escenarios_bdd(repo: Path) -> dict:
    """{AC-NNN-NN: (REQ-id, n.º de criterio)} de las etiquetas de spec/tests/BDD-*.md («Scenario: AC-006-01 — … [REQ-F-006
    AC1]»), como scenarioIndex de metodo/scripts/lib/acceptance.mjs; un escenario sin criterio en su etiqueta no sale."""
    res = {}
    for f in sorted((Path(repo) / "spec" / "tests").glob("BDD-*.md")):
        for l in _leer(f).splitlines():
            if not re.match(r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:Scenario(?: Outline)?|Escenario|Esquema del escenario)\b", l, re.I):
                continue
            ids = [f"AC-{a}-{b}" for a, b in re.findall(r"\bAC-(\d{3,})-(\d{2,})(?!\d)", l, re.I)]
            tags = []
            for b in re.findall(r"\[([^\]]*)\]", l):
                cur = None
                for tok in [t for t in re.split(r"[\s,;]+", b) if t]:
                    if re.fullmatch(r"REQ-[A-Z]+(?:-[A-Z0-9]+)*-\d+", tok):
                        cur = tok
                    elif cur and re.fullmatch(r"AC\d+", tok, re.I):
                        tags.append((cur, int(tok[2:])))
            for i in ids:
                if tags:
                    res.setdefault(i.upper(), tags[0])
    return res


def narraciones_fase(repo: Path, fase: str) -> list[dict]:
    """Un ítem por criterio con vídeo narrado en evidencias/FASE-<N>/*.narracion.json: {criterio (REQ-…-ACn), req, ac,
    texto (el GIVEN/WHEN/THEN literal), se_ve, narracion (todas las frases de su vídeo, en orden)}."""
    repo = Path(repo)
    md = _leer(repo / "requirements" / "REQUIREMENTS.md")
    crits, vistas, escenarios = _criterios(md), _vistas_criterios(md), _escenarios_bdd(repo)
    out, vistos = [], set()
    for f in sorted((repo / "evidencias" / f"FASE-{fase}").glob("*.narracion.json")):
        try:
            n = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        # sin la presentación que abre el vídeo: enuncia el criterio entero y Jev daría por dicha cualquier demostración
        frases = [str(x.get("texto") or "").strip() for x in sorted(n.get("narraciones") or [], key=lambda x: float(x.get("t") or 0))
                  if not x.get("presentacion")]
        for c in dict.fromkeys(x.get("criterio") for x in n.get("narraciones") or [] if x.get("criterio")):
            m = re.match(r"^(REQ-[A-Z]+-[0-9A-Za-z]+)-AC(\d+)$", str(c))
            if m:
                req, ac = m.group(1), int(m.group(2))
            elif str(c).upper() in escenarios:   # el guion nombra el criterio por su escenario BDD (material-montana10)
                req, ac = escenarios[str(c).upper()]
            else:
                continue
            c = f"{req}-AC{ac}"
            if c in vistos:
                continue
            lista = crits.get(req) or []
            if not 1 <= ac <= len(lista):
                continue
            vistos.add(c)
            v = vistas.get(lista[ac - 1])
            out.append({"criterio": c, "req": req, "ac": ac, "texto": lista[ac - 1],
                        "se_ve": f"{v[0]}: {v[1]}" if v else "", "narracion": [x for x in frases if x]})
    return out


def jev_narracion(repo: Path, fase: str) -> dict:
    """Jev lee el texto en off de cada vídeo de la FASE y juzga si cuenta lo que pide su criterio (scripts/jev/
    narracion.json): {revisados, contradicen: [{criterio, puntos}], incompletos: […]} o {error}. Lo deja en
    .sdd/hermes/jev-narracion-<N>.json para la puerta (texto) y para hsdd_nucleo.puede_jev: con vídeo, Jev solo firma la
    FASE si la revisión se hizo y ningún texto contradice su criterio; los incompletos (no dicen todo el THEN) se avisan."""
    import subprocess, tempfile
    repo = Path(repo)
    items = narraciones_fase(repo, fase)
    if not items:
        out = {"revisados": 0, "contradicen": [], "incompletos": []}
    else:
        cli, preguntas = SDD_CLI.parent / "sdd-jev.mjs", SDD_CLI.parent / "jev" / "narracion.json"
        umbrales = json.loads(_leer(preguntas) or "{}").get("thresholds") or {}
        contradice, incompleto = umbrales.get("contradice_below", 0.5), umbrales.get("flag_below", 1.5)
        env = _jev_env()
        try:
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "i.jsonl").write_text("\n".join(json.dumps({"id": x["criterio"], "state": {
                    "criterio": x["texto"], "se_ve": x["se_ve"], "narracion": x["narracion"]}}, ensure_ascii=False) for x in items))
                r = subprocess.run(["node", str(cli), "judge", "--questions", str(preguntas), "--items", str(Path(d) / "i.jsonl")],
                                   capture_output=True, text=True, timeout=300, env=env)
            j = json.loads(r.stdout) if r.stdout.strip() else {}
            if r.returncode == 3:
                out = {"error": "Jev está apagado o sin clave"}
            elif r.returncode != 0 or j.get("errors") or len(j.get("items") or []) != len(items):
                out = {"error": (((j.get("errors") or [{}])[0].get("error")) or r.stderr.strip() or f"salida {r.returncode}")[:300]}
            else:
                puntos = {it["id"]: float(it["answers"]["cumple"]["score"]) for it in j["items"]}
                out = {"revisados": len(items), "modelo": j.get("model") or "",
                       "contradicen": [{"criterio": c, "puntos": round(p, 2)} for c, p in puntos.items() if p < contradice],
                       "incompletos": [{"criterio": c, "puntos": round(p, 2)} for c, p in puntos.items() if contradice <= p < incompleto]}
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
            out = {"error": f"no se pudo preguntar a Jev ({e.__class__.__name__})"}
    (repo / ".sdd" / "hermes").mkdir(parents=True, exist_ok=True)
    (repo / ".sdd" / "hermes" / f"jev-narracion-{fase}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


# ── Lo que la persona aclara de una impugnación al rechazar (F-4) ────────────────────────────────────────────────
# material-montana11: el rechazo de la FASE-5 decía «CH-007: el Casco 2 sigue prestado y debe verse en Prestado ahora…»,
# pero solo llegaba al implementador como texto; la ronda adversarial siguiente reabrió la duda como CH-008 («no hay
# respuesta registrada») y su pregunta recomendaba lo contrario. Ahora cada trozo «CH-NNN: …» queda como respuesta de
# la persona ligada a su criterio (.sdd/hermes/aclaraciones.jsonl), la ronda la recibe y la puerta la recuerda.
ACLARACIONES = "aclaraciones.jsonl"


def _impugnaciones(repo: Path) -> dict:
    out = {}
    f = Path(repo) / "acceptance" / "challenges.jsonl"
    for l in _leer(f).splitlines():
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if d.get("id"):
            out[d["id"]] = d
    return out


def registrar_aclaraciones(repo: Path, fase: str, texto: str, por: str) -> list[dict]:
    """Los trozos «CH-NNN: …» de un rechazo (hasta el siguiente CH-NNN o Qn:), guardados como respuesta de la persona."""
    imp = _impugnaciones(repo)
    out = []
    marcas = list(re.finditer(r"\b(CH-\d{3,})\b\s*(?:es\b|:|—|-)?\s*", texto or ""))
    for i, m in enumerate(marcas):
        fin = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        sig = re.search(r"\bQ\d+\s*:", texto[m.end():fin])
        trozo = texto[m.end():m.end() + sig.start() if sig else fin].strip(" .;")
        c = imp.get(m.group(1))
        if not trozo or not c:
            continue
        out.append({"fase": str(fase), "challenge": m.group(1), "req": c.get("req"), "ac": c.get("ac"), "quote": c.get("quote"),
                    "texto": trozo, "por": por, "ts": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if out:
        f = Path(repo) / ".sdd" / "hermes" / ACLARACIONES
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as h:
            for x in out:
                h.write(json.dumps(x, ensure_ascii=False) + "\n")
    return out


def aclaraciones(repo: Path) -> list[dict]:
    out = []
    for l in _leer(Path(repo) / ".sdd" / "hermes" / ACLARACIONES).splitlines():
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def bloque_aclaraciones(repo: Path, fase: str) -> str:
    """Para la ronda adversarial: lo que la persona ya respondió de los criterios (de esta FASE o de cualquiera)."""
    xs = aclaraciones(repo)
    if not xs:
        return ""
    return (" CUSTOMER'S ANSWERS, already decided by the person who accepts (do not reopen them: no SPEC-QUESTION nor any"
            " other challenge on the same criterion that asks the same thing again; judge the evidence against these"
            " answers): " + " ".join(f"[{x['req']} AC{x['ac']}, about {x['challenge']} «{x.get('quote') or ''}»] «{x['texto']}»." for x in xs))


def ya_respondido(repo: Path, req: str, ac) -> str:
    xs = [x for x in aclaraciones(repo) if x.get("req") == req and str(x.get("ac")) == str(ac)]
    return f"↩️ Ya respondiste sobre {req} AC{ac}: «{xs[-1]['texto']}»" if xs else ""


def linea_expediente(repo: Path, fase: str, maximo: int = 8) -> str:
    """La línea de la puerta con el expediente de la FASE (hsdd_expediente: prueba, captura, vídeo, voz, revisión y
    visible por criterio): cuántos llegan demostrados y qué les falta a los demás; "" si no se calculó."""
    f = Path(repo) / ".sdd" / "hermes" / f"expediente-{fase}.json"
    try:
        e = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    r = e.get("resumen") or {}
    if not r.get("criterios"):
        return ""
    l = f"🧾 Demostrados: {r.get('demostrados', 0)} de {r['criterios']} criterios (prueba, captura, vídeo con voz y revisión)."
    malos = [x for x in e.get("criterios", []) if x.get("faltan")]
    if malos:
        l += "\nLes falta:" + "".join(f"\n• {x['req']} AC{x['ac']}: {'; '.join(x['faltan'])}" for x in malos[:maximo])
        if len(malos) > maximo:
            l += f"\n… y {len(malos) - maximo} más"
    return l


def linea_narracion(repo: Path, fase: str) -> str:
    """La línea de la puerta con la revisión del texto en off (jev_narracion); "" si no se hizo."""
    f = Path(repo) / ".sdd" / "hermes" / f"jev-narracion-{fase}.json"
    if not f.exists():
        return ""
    try:
        r = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if r.get("error"):
        return f"🤖 Jev no pudo revisar el texto en off de los vídeos ({r['error']}): míralos tú."
    if not r.get("revisados"):
        return ""
    nombres = lambda xs: [re.sub(r"-AC(\d+)$", r" AC\1", x["criterio"]) for x in xs or []]
    lista = lambda xs: ", ".join(xs[:8]) + ("…" if len(xs) > 8 else "")
    mal, corto = nombres(r.get("contradicen")), nombres(r.get("incompletos"))
    linea = f"🤖 Jev ha leído el texto en off de {_plural(r['revisados'], 'vídeo', 'vídeos')}"
    if not mal and not corto:
        return linea + ": cada uno cuenta lo que pide su criterio."
    partes = []
    if mal:
        partes.append(f"‼️ en {len(mal)} lo narrado contradice su criterio ({lista(mal)}): míralos en el vídeo")
    if corto:
        partes.append(f"en {len(corto)} no dice todo lo que pide el criterio ({lista(corto)})")
    return linea + ": " + "; ".join(partes) + "."


def jev_requisitos(repo: Path) -> dict:
    """La ayuda de Jev para la puerta de requisitos (no decide nada): qué requisito cubre cada necesidad del cliente
    (`sdd-jev.mjs needs`) y los supuestos ordenados por lo probable que es que el cliente los quiera distintos
    (scripts/jev/supuestos.json). Lo deja en .sdd/hermes/jev-requisitos.json para el texto de la puerta. Sin Jev
    (sin clave, apagado) o si falla, {} y la puerta sale como siempre. Evaluado sobre 28 puertas reales: no detecta por sí
    solo lo que una persona rechazaría, así que solo ordena lo que la persona revisa."""
    import subprocess, tempfile
    repo = Path(repo)
    cli = SDD_CLI.parent / "sdd-jev.mjs"
    out = {}
    env = _jev_env()
    run = lambda *a, **k: subprocess.run(*a, env=env, **k)
    try:
        if run(["node", str(cli), "status"], capture_output=True, timeout=20).returncode != 0:
            return {}
        r = run(["node", str(cli), "needs", str(repo / "requirements/CUSTOMER-NEEDS.md"),
                            str(repo / "requirements/REQUIREMENTS.md"), "--json"], capture_output=True, text=True, timeout=120)
        if r.returncode in (0, 1) and r.stdout.strip():
            n = json.loads(r.stdout)
            out["necesidades"] = len(n.get("items") or [])
            out["dudosas"] = [{"id": it["id"], "p_ninguno": round(((it.get("answers") or {}).get("covered_by") or {}).get("p", {}).get("none", 0), 2)}
                              for it in n.get("items") or [] if ((it.get("answers") or {}).get("covered_by") or {}).get("choice") == "none"]
        sup = supuestos(repo)
        if sup:
            enc = " ".join(l[2:] for l in _leer(repo / "intent" / "INT-001.md").splitlines() if l.startswith("> "))
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "i.jsonl").write_text("\n".join(json.dumps({"id": str(k), "state": {"encargo": enc, "supuesto": x}}, ensure_ascii=False)
                                                          for k, x in enumerate(sup)))
                r = run(["node", str(cli), "judge", "--questions", str(SDD_CLI.parent / "jev" / "supuestos.json"),
                                    "--items", str(Path(d) / "i.jsonl")], capture_output=True, text=True, timeout=120)
            if r.returncode == 0 and r.stdout.strip():
                puntos = {int(it["id"]): it["answers"]["objetable"]["score"] for it in json.loads(r.stdout).get("items") or []}
                out["supuestos"] = [{"texto": sup[k], "puntos": round(v, 2)} for k, v in sorted(puntos.items(), key=lambda kv: -kv[1])]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return out
    if out:
        (repo / ".sdd" / "hermes").mkdir(parents=True, exist_ok=True)
        (repo / ".sdd" / "hermes" / "jev-requisitos.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def supuestos(repo: Path) -> list[str]:
    """Las líneas de la sección «## Supuestos» de requirements/REQUIREMENTS.md: lo que el encargo dejaba abierto y se
    escribió con un valor por defecto en vez de preguntarlo (clase S de references/modo-arnes.md)."""
    t = _leer(repo / "requirements" / "REQUIREMENTS.md")
    m = re.search(r"^##\s+Supuestos\s*$(.*?)(?=^##\s|\Z)", t, re.M | re.S)
    if not m:
        return []
    return [_corta(re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", l).strip(), 300) for l in m.group(1).splitlines()
            if re.match(r"^\s*(?:[-*]|\d+\.)\s+\S", l)]


def puerta_requisitos(repo: Path, proyecto: str, version: str = "", cambio: dict | None = None, adopcion: bool = False,
                      partida: str = "") -> dict:
    reqs = requisitos(repo)
    condiciones = [r for r in reqs if r["tipo"] == "C"]
    resto = [r for r in reqs if r["tipo"] != "C"]
    pedidos = [r for r in resto if not _es_extra(r)]
    extras = [r for r in resto if _es_extra(r)]
    v = f" (versión {version})" if version else ""
    partes = []
    if adopcion:
        titulo = "Requisitos deducidos del código"
        partes.append(f"🔍 He leído el código de «{proyecto}» y esto es lo que hace hoy{v}. "
                      "Corrige lo que no sea como lo quieres: lo que apruebes será el punto de partida.")
    elif cambio:
        titulo = f"Requisitos (cambio {cambio['id']})"
        pet = cambio["peticion"]
        # De dónde viene: el mantenimiento, unas respuestas elegidas en otra puerta o la persona (/cambio)
        por_respuestas = _peticion_por_respuestas(repo, proyecto, pet)
        if por_respuestas:
            partes.append(por_respuestas)
        else:
            origen = "Cambio que pide el mantenimiento de" if pet.startswith("Mantenimiento detectado") else "Cambio que pediste para"
            partes.append(f"✏️ {origen} «{proyecto}»:\n«{_corta(pet, 400)}»")
        nuevos = [r for r in reqs if r["id"] in cambio.get("anadidos", [])]
        quitados = cambio.get("quitados", [])
        if nuevos or quitados:
            # también lo que cambia en los que ya estaban (club, INT-002: la regla de los choques clase/torneo era una
            # modificación de dos requisitos y la puerta solo enseñaba los nuevos)
            aj = _ajustes(repo)
            partes.append("Qué cambia" + v + ":\n" + "\n".join(
                [f"➕ {_texto_req(r)}" for r in nuevos] + [f"➖ Se quita: {q}" for q in quitados] + aj))
        else:
            aj = _ajustes(repo)
            partes.append(f"Qué cambia{v}: los mismos requisitos, con ajustes" +
                          (":\n" + "\n".join(aj) if aj else " (el detalle está en changes/)."))
        web = _bloque_web(repo, cambio=True)
        if web:
            partes.append(web)
        if (repo / ".sdd" / "hermes" / "mantenimiento" / "en-curso.txt").exists():
            partes.append("Si lo apruebas, el mantenimiento sigue con esta versión (no se replanifica nada).")
        elif not list((repo / "plan" / "fases").glob("FASE-*.md")):
            # sin plan todavía no hay fases que replanificar ni aceptadas (taller, INT-002: lo prometía antes del plan)
            partes.append("Si lo apruebas, el proyecto sigue con esta versión: el plan por fases, que aún no está hecho, "
                          "saldrá de ella.")
        elif nuevos or quitados:
            partes.append("Si lo apruebas, solo se replanifica lo nuevo: las fases ya aceptadas no se tocan.")
        else:
            partes.append("Si lo apruebas, se ajusta lo afectado: una fase aún sin aceptar se rehace con los criterios "
                          "nuevos; si ya estaba aceptada, se revisa el plan. Las fases aceptadas no se tocan.")
        return {"titulo": titulo, "texto": "\n\n".join(partes) + _cierre_requisitos(extras)}
    else:
        titulo = "Requisitos"
        pet = peticion(repo)
        partes.append(f"📝 Esto es lo que vamos a construir para «{proyecto}»{v}.")
        if pet:
            partes.append(f"🗣 Lo que pediste:\n«{_corta(pet, 500)}»")
        pedido = _cambios_pedidos(repo)
        if pedido:
            partes.append(pedido)
        if partida:   # requisitos casi listos que trajo la persona (preparados con el encargado): depurados, no reescritos
            n = _partida(partida)
            partes.append(f"📄 Partías de tus requisitos{f' ({n})' if n else ''}: los he depurado sin cambiar lo que pedían "
                          f"(formato del método, criterios comprobables, lo dudoso como pregunta). Quedan {len(reqs)}. "
                          "Qué cambió en cada uno: sección «Depuración» al final de requirements/REQUIREMENTS.md.")
    if pedidos:
        partes.append(("📌 Lo que hace hoy" if adopcion else "✅ Sale de lo que pediste") + f" ({len(pedidos)}):\n"
                      + "\n".join(f"• {_texto_req(r)}" for r in pedidos))
    if extras:
        partes.append(f"➕ Lo añade el método, no lo pediste ({len(extras)}):\n"
                      + "\n".join(f"• {_texto_req(r)}" for r in extras))
    if condiciones:
        partes.append(f"🔧 Condiciones del proyecto ({len(condiciones)}):\n"
                      + "\n".join(f"• {_texto_req(r)}" for r in condiciones))
    web = _bloque_web(repo, cambio=False)
    if web:
        partes.append(web)
    sup = supuestos(repo)
    jev = json.loads(_leer(repo / ".sdd" / "hermes" / "jev-requisitos.json") or "{}") if (repo / ".sdd" / "hermes" / "jev-requisitos.json").exists() else {}
    if jev.get("necesidades"):   # ayuda de Jev (jev_requisitos): no decide nada, señala dónde mirar
        dud = jev.get("dudosas") or []
        partes.append(f"🤖 Jev ha comprobado tus {jev['necesidades']} necesidades contra los requisitos: "
                      + ("todas tienen un requisito que las cubre." if not dud else
                         f"en {len(dud)} no ve claro qué requisito las cubre ({', '.join(d['id'] for d in dud)}); míralas en requirements/CUSTOMER-NEEDS.md."))
    if sup:   # clase S (references/modo-arnes.md): lo que el encargo dejaba abierto, con su valor por defecto
        orden = [x["texto"] for x in jev.get("supuestos") or [] if x.get("texto") in sup]
        if len(orden) == len(sup):   # ordenados por Jev: primero los que más probablemente quieras distintos
            top = [x["texto"] for x in jev["supuestos"][:3] if x.get("puntos", 0) >= 1.5]
            resto = [x for x in orden if x not in top]
            partes.append(f"🧩 Lo que hemos supuesto porque no lo decías ({len(sup)}); si alguno no vale, dilo con ✏️:"
                          + (("\n👀 Mira sobre todo estos (los que más pueden no ser como los quieres):\n" + "\n".join(f"• {x}" for x in top)
                              + ("\nEl resto:" if resto else "")) if top else "")
                          + "\n" + "\n".join(f"• {x}" for x in resto))
        else:
            partes.append(f"🧩 Lo que hemos supuesto porque no lo decías ({len(sup)}); si alguno no vale, dilo con ✏️:\n"
                          + "\n".join(f"• {x}" for x in sup))
    return {"titulo": titulo, "texto": "\n\n".join(partes) + _cierre_requisitos(extras)}


def _cambios_pedidos(repo: Path) -> str:
    """Si la última decisión de requisitos fue «✏️ cambios», lo que pidió la persona y las líneas del resumen que
    cambiaron respecto a aquella puerta (gastos-cena2, C-3: el resumen nuevo salía entero, igual que el anterior, y había
    que abrir el fichero para ver que el cambio se aplicó). "" si no."""
    h = repo / ".sdd" / "hermes"
    ultima = None
    for l in _leer(h / "puertas.jsonl").splitlines():
        try:
            x = json.loads(l)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("tipo") == "requisitos" and x.get("verbo"):
            ultima = x
    if not ultima or ultima.get("verbo") != "cambios":
        return ""
    bloque = f"✏️ Pediste cambios en la versión anterior:\n«{_corta(ultima.get('texto') or '', 400)}»"
    try:
        antes = json.loads(_leer(h / "puertas" / f"{ultima.get('puerta')}.json") or "{}").get("texto") or ""
    except ValueError:
        antes = ""
    if not antes:
        return bloque
    vinetas = lambda t: [l[2:].strip() for l in t.splitlines() if l.startswith("• ")]
    ahora = [x for x in vinetas(_texto_para_comparar(repo))]
    viejas = vinetas(antes)
    mas = [x for x in dict.fromkeys(ahora) if x not in viejas]
    menos = [x for x in dict.fromkeys(viejas) if x not in ahora]
    if not mas and not menos:
        return bloque + "\nEn este resumen no cambia ninguna línea: el cambio está en el detalle (requirements/REQUIREMENTS.md)."
    lim = lambda xs: xs[:8] + ([f"… y {len(xs) - 8} más"] if len(xs) > 8 else [])
    return (bloque + "\nQué cambia respecto a lo que viste:\n"
            + "\n".join([f"➕ {x}" for x in lim(mas)] + [f"➖ {x}" for x in lim(menos)]))


def _rechazo_previo(repo: Path, fase: str) -> str:
    """Si la última decisión de esta FASE fue ❌ rechazo, lo que pidió la persona y lo hecho desde la puerta rechazada
    (los commits desde su sha, sin los informes que el pipeline escribe solo). material-montana10, E-6: la puerta nueva
    no lo decía y había que buscar en acceptance.json si el hallazgo quedó resuelto. "" si no."""
    import subprocess
    h = repo / ".sdd" / "hermes"
    ultima = None
    for l in _leer(h / "puertas.jsonl").splitlines():
        try:
            x = json.loads(l)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("tipo") == "fase" and str(x.get("fase")) == str(fase) and x.get("verbo"):
            ultima = x
    if not ultima or ultima.get("verbo") != "rechazo":
        return ""
    bloque = f"❌ Rechazaste la versión anterior:\n«{_corta(ultima.get('texto') or '', 400)}»"
    try:
        sha = json.loads(_leer(h / "puertas" / f"{ultima.get('puerta')}.json") or "{}").get("sha") or ""
    except ValueError:
        sha = ""
    if not sha:
        return bloque
    r = subprocess.run(["git", "-C", str(repo), "log", "--reverse", "--format=%s", f"{sha}..HEAD"], capture_output=True, text=True)
    hechos = [x for x in r.stdout.splitlines() if x.strip() and not re.match(r"^docs\((acceptance|status|demo)\)", x)]
    if r.returncode or not hechos:
        return bloque + "\nDesde entonces no hay ningún cambio en el código: mira si lo pedido está resuelto."
    lim = hechos[:8] + ([f"… y {len(hechos) - 8} más"] if len(hechos) > 8 else [])
    return bloque + "\nLo hecho desde entonces:\n" + "\n".join(f"• {x}" for x in lim)


def _texto_para_comparar(repo: Path) -> str:
    """Las viñetas del resumen de la primera versión tal como saldrían ahora (sin el bloque de cambios)."""
    reqs = requisitos(repo)
    lineas = [f"• {_texto_req(r)}" for r in reqs]
    web = _bloque_web(repo, cambio=False)
    return "\n".join(lineas + ([web] if web else []) + [f"• {x}" for x in supuestos(repo)])


def _peticion_por_respuestas(repo: Path, proyecto: str, pet: str) -> str:
    """La petición de un cambio que lanzaron unas respuestas (firmar.sh: «En la puerta «X», Ana eligió respuestas que
    piden cambiar los requisitos: Q-…: Question… Respuesta elegida: A) …»), dicha con la frase «Para el cliente» de
    cada pregunta y su opción en castellano (taller, INT-002: la puerta citaba «How is the organiser…» en inglés).
    "" si la petición no viene de unas respuestas."""
    m = re.match(r"\s*En la puerta «(.*?)», (.*?) eligió respuestas que piden cambiar los requisitos:\s*(.*)$", pet, re.S)
    if not m:
        return ""
    puerta, quien, resto = m.groups()
    try:
        bloques = bloques_preguntas(ficheros_preguntas(repo))
    except ValueError:   # un JSON ilegible: la petición se enseña con lo que dejó el notario en ella
        bloques = {}
    lineas = []
    for qid, pregunta, letra, opcion in re.findall(
            r"(Q-[\w-]+-\d{3}):\s*(.*?)\s*Respuesta elegida:\s*([A-Z])\)\s*(.*?)(?=\s*(?:Q-[\w-]+-\d{3}:|Para el cliente:|$))",
            resto, re.S):
        b = bloques.get(qid, "")
        cli = para_cliente(b) if b else ""
        op = (efecto(b, letra).get("cliente") or "") if b else ""
        if not cli:   # sin la pregunta en .sdd/, la versión para el cliente que dejó el notario en la petición, si la hay
            d = re.search(re.escape(qid) + r".*?Para el cliente:\s*(.*?)\s*→\s*[A-Z]\)\s*(.*?)(?=\s*(?:Q-[\w-]+-\d{3}:|$))", resto, re.S)
            cli, op = (d.group(1), d.group(2)) if d else (pregunta, op)
        op = op or re.sub(r"\s*\((?:recommended|recomendad[ao])\b[^)]*\)", "", opcion)
        lineas.append(f"• {_corta(cli, 220)} → {letra}) {_corta(op, 200)}")
    if not lineas:
        return ""
    return (f"✏️ Cambio que piden las respuestas que eligió {quien} en la puerta «{puerta}» de «{proyecto}»:\n"
            + "\n".join(lineas))


def _cierre_requisitos(extras: list) -> str:
    quitar = " Si algo de lo añadido te sobra, dilo ahí y se quita." if extras else ""
    return ("\n\n👉 Si es esto, pulsa ✅ Apruebo. Si falta o sobra algo, pulsa ✏️ y explícalo con tus palabras." + quitar
            + "\nAl aprobar, esta versión queda guardada como punto de partida, y confirmas que los ejemplos de cada criterio "
              "(nombres, fechas, horas, textos) son correctos: quedan firmados a tu nombre.")


def puerta_ruta(repo: Path, proyecto: str, opciones: list | None = None) -> dict:
    """La ruta: qué propone el método para este proyecto y qué rutas configuradas se pueden elegir (un botón cada una)."""
    ruta = json.loads(_leer(repo / ".sdd" / "hermes" / "ruta.json") or "{}")
    etapas = ruta.get("stages") or {}
    se_hace = [ETAPAS.get(k, k) for k, e in etapas.items() if e.get("run")]
    dudas = [k for k, f in (ruta.get("factors") or {}).items() if f.get("value") == "doubt"]
    partes = [f"🧭 Cómo hacer «{proyecto}»: elige una ruta.",
              "Siempre se hacen los requisitos, el plan por fases, la programación y la comprobación final con demo. "
              "Lo que cambia entre rutas son los pasos extra (especificaciones, diseño, auditorías…)."]
    if se_hace and not opciones:
        partes.append("Para este proyecto el método propone: " + " → ".join(se_hace) + ".")
    if dudas:
        partes.append("❓ Para la ruta adaptativa no tengo claro " + "; ni ".join(DUDAS.get(d, d) for d in dudas)
                      + ". Por prudencia lo cuento como que sí.")
    if opciones:
        lineas = []
        for o in opciones:
            extra = "pasos extra: " + o["hace"] if o.get("etapas") else "sin pasos extra"
            marca = (" (recomendada: es un cambio sobre lo ya entregado; las especificaciones y diseños ya existen)" if o.get("tras_entrega")
                     else " (la fijaste al crear el proyecto)" if o.get("fijada") else (" (recomendada)" if o.get("recomendada") else ""))
            # «Compacta: una fase y pocas tareas» → «fases: una fase y pocas tareas» (no «fases: compacta: …»)
            f = re.sub(r"^[^:]{1,20}:\s*", "", o.get("fases") or "")
            fases = f"; fases: {f[0].lower() + f[1:]}" if f else ""
            lineas.append(f"{o['etiqueta']}{marca}: {o['descripcion']} → {extra}{fases}.")
        partes.append("\n".join(lineas))
        partes.append("👉 Pulsa la ruta que quieras · ❌ Rechazar si ninguna te vale (y cuéntame por qué).")
    else:
        partes.append("👉 ✅ Aprobar ruta para seguir así · ❌ Rechazar si algo no te cuadra (y cuéntame qué).")
    return {"titulo": "Ruta del proyecto", "texto": "\n\n".join(partes)}


def _hecho_antes(repo: Path) -> str:
    """Los pasos extra de la ruta que ya dejaron documentos (el plan sale de ellos), dichos en castellano."""
    hechos = [("specifications-engineer", repo / "spec" / "use-cases", "especificaciones"),
              ("spec-auditor", repo / "audits" / "AUDIT-BASELINE.md", "auditoría de especificaciones"),
              ("test-planner", repo / "test" / "TEST-PLAN.md", "plan de pruebas"),
              ("security-auditor", repo / "audits" / "SECURITY-AUDIT-BASELINE.md", "revisión de seguridad"),
              ("tech-designer", repo / "design", "diseño técnico"), ("ux-designer", repo / "ux", "diseño visual y de uso")]
    # Manda el estado del método: una carpeta puede existir sin que su etapa se hiciera (taller2: especificaciones dejó
    # design/OPERATION-MAPPING.md y la puerta decía «diseño técnico», una etapa que se archivó sin correr)
    try:
        etapas = json.loads(_leer(repo / "pipeline-state.json") or "{}").get("stages") or {}
    except ValueError:
        etapas = {}
    nombres = [n for k, p, n in hechos if ((etapas.get(k) or {}).get("status") == "done" if k in etapas else p.exists())]
    return ("📐 Antes del plan se hizo: " + ", ".join(nombres) + ". El plan parte de esos documentos.") if nombres else ""


def _nucleo():
    """hsdd_nucleo, cargado una vez (este módulo se usa también suelto, como CLI del notario y de puerta.sh)."""
    if "hsdd_nucleo" not in sys.modules:
        import importlib.util
        spec = importlib.util.spec_from_file_location("hsdd_nucleo", Path(__file__).with_name("hsdd_nucleo.py"))
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); sys.modules["hsdd_nucleo"] = mod
    return sys.modules["hsdd_nucleo"]


def _unica_plan(repo: Path, fases: int) -> bool:
    """Plan de una sola FASE que no es «fina»: no tendrá puerta de FASE, se acepta con la entrega. La misma regla que
    usan lanzar.sh y etapa.sh (hsdd_nucleo.unica): lo que se le dice a la persona es lo que luego pasa."""
    return fases == 1 and _nucleo().unica(repo)


def puerta_plan(repo: Path, proyecto: str) -> dict:
    lineas = []
    for f in sorted((repo / "plan" / "fases").glob("FASE-*.md"), key=lambda p: int(re.findall(r"\d+", p.name)[0])):
        n = re.findall(r"\d+", f.name)[0]
        cab = next((l.lstrip("# ").strip() for l in _leer(f).splitlines() if l.startswith("# ")), f.stem)
        cab = re.sub(r"^FASE[\s-]*\d+\s*[:·—-]\s*", "", cab)
        tareas = len(re.findall(r"^- \[[ x!]\] TASK-", _leer(repo / "task" / f"TASK-FASE-{n}.md"), re.M))
        lineas.append(f"• FASE-{int(n)}: {cab}" + (f" ({_plural(tareas, 'tarea', 'tareas')})" if tareas else ""))
    total = len(lineas)
    partes = [(f"🗺 Plan de «{proyecto}»: una sola fase." if total == 1 else f"🗺 Plan de «{proyecto}»: {_plural(total, 'fase', 'fases')}, en este orden:"), "\n".join(lineas) or "(sin fases)",
              *([_hecho_antes(repo)] if _hecho_antes(repo) else []),
              *(["Se programa y se prueba de una vez, y te llega con su demo en la entrega final: ahí la aceptas (no hay una "
                 "puerta aparte para la fase).",
                 "👉 Si te parece bien, pulsa ✅ Conforme. Nada se programa hasta entonces."] if _unica_plan(repo, total) else
                ["Cada fase se programa, se prueba y te llega con una demo para que la aceptes antes de pasar a la siguiente.",
                 "👉 Si el orden te parece bien, pulsa ✅ Conforme. Nada se programa hasta entonces."])]
    return {"titulo": "Plan por fases", "texto": "\n\n".join(partes)}


def _filas_gate(md: str) -> list[dict]:
    filas = []
    for l in md.splitlines():
        c = [x.strip() for x in l.strip().strip("|").split("|")]
        if len(c) < 5 or not c[0].startswith("REQ-"):
            continue
        rid, _, tit = c[0].partition(" ")
        filas.append({"id": rid, "titulo": tit, "prioridad": c[1], "veredicto": c[3].upper(), "criterios": c[4]})
    return filas


def _lineas_veredictos(repo: Path, filas: list[dict], rev: dict | None = None) -> list[str]:
    plano = {r["id"]: _texto_req(r) for r in requisitos(repo)}
    tuyos = {r["id"] for r in (rev or {}).get("revisar") or []}
    out = []
    for f in filas:
        # «MISSING (no visual evidence)»: el veredicto es la primera palabra; el motivo, entre paréntesis, se traduce
        clave, _, motivo = f["veredicto"].partition(" ")
        ico, txt = VEREDICTOS.get(clave, ("•", clave.lower()))
        motivo = motivo.strip(" ()").lower()
        impugnado = re.search(r"challenged\s+((?:ch-\d+[,\s]*)+)", motivo)
        if impugnado:
            # «VERIFIED · challenged CH-047»: pasa sus tests, pero la revisión independiente duda de lo que enseñan (club)
            ids = ", ".join(x.upper() for x in re.findall(r"ch-\d+", impugnado.group(1)))
            ico, txt = "⚠️", f"pasa sus pruebas, pero la revisión independiente duda de que lo comprueben ({ids})"
        elif motivo:
            txt = MOTIVOS.get(motivo, txt)
        if f["id"] in tuyos and clave in ("MISSING", "PARTIAL"):
            # es justo lo que la persona revisa en 🔍: no es un «⚠️ sin comprobar» (club, entrega: «Tono cercano»)
            ico, txt = "🔍", "lo compruebas tú (abajo, en 🔍)"
        crit = ""
        m = re.match(r"(\d+)\s*/\s*(\d+)", f["criterios"])
        if m:
            crit = f" ({m.group(1)} de {m.group(2)} {'criterio' if m.group(2) == '1' else 'criterios'})"
        out.append(f"{ico} {f['titulo'] or plano.get(f['id'], f['id'])}: {txt}{crit}")
    return out


def _agrupa(lineas: list[str], max_ok: int = 3) -> list[str]:
    """Las excepciones (❌ ⚠️ 🟡 🔍) primero y una por línea; los ✅, si son más de <max_ok>, en una sola línea (club,
    entrega: 29 líneas ✅ iguales tapaban la única que había que mirar)."""
    ok = [l for l in lineas if l.startswith("✅")]
    resto = [l for l in lineas if not l.startswith("✅")]
    if len(ok) <= max_ok:
        return resto + ok
    nombres = [re.sub(r"^✅ (.*?): funciona y está comprobado.*$", r"\1", l) for l in ok]
    return resto + [f"✅ {len(ok)} requisitos funcionan y están comprobados: " + _corta("; ".join(nombres), 300)]


def _bloque_tests(repo: Path, fase: str | None, editados: int) -> str:
    """Tests que ya existían y cambiaron desde la última aceptación, con lo que dice hsdd_fidelidad (si los autorizó una
    persona con su firma y qué aserciones se quitan o se ponen, ≤ 3 líneas por test). Sin ese informe, el recuento."""
    try:
        cong = json.loads(_leer(repo / ".sdd" / "hermes" / f"fidelidad-{fase if fase not in (None, '') else 'global'}.json") or "{}").get("congelados")
    except ValueError:
        cong = None
    if cong is None:
        if not editados:
            return "🛡 No se ha tocado ningún test que ya existía."
        return (f"⚠️ {'Se ha cambiado 1 test que ya existía' if editados == 1 else f'Se han cambiado {editados} tests que ya existían'}: "
                "conviene saber por qué antes de aceptar.")
    if not cong:
        return "🛡 No se ha tocado ningún test que ya existía (ni sus ayudas ni su configuración)."
    por_f: dict = {}
    for x in cong:
        d = por_f.setdefault(x["fichero"], {"autorizado": True, "por": set(), "q": [], "p": [], "senales": set()})
        d["autorizado"] &= bool(x.get("autorizado"))
        d["por"].add(x.get("autorizacion", "").split(":")[0] if x.get("autorizado") else "")
        d["q"] += x.get("aserciones_quitadas") or []; d["p"] += x.get("aserciones_puestas") or []
        d["senales"] |= set(x.get("debilitamiento") or [])
    sin = [f for f, d in por_f.items() if not d["autorizado"]]
    n = len(por_f)
    cab = (f"⛔ {'Se ha cambiado 1 test que ya existía' if n == 1 else f'Se han cambiado {n} tests que ya existían'} y "
           f"{'no lo autorizó' if len(sin) == n else f'{len(sin)} no los autorizó'} nadie con su firma: no debería aceptarse sin saber por qué."
           if sin else
           f"✏️ {'Se ha cambiado 1 test que ya existía' if n == 1 else f'Se han cambiado {n} tests que ya existían'}, con la autorización que firmaste:")
    filas = []
    for f, d in list(por_f.items())[:6]:
        quien = ", ".join(sorted(x for x in d["por"] if x))
        filas.append(f"• {f}: " + (f"autorizado ({quien})" if d["autorizado"] else "SIN autorización firmada")
                     + (f" — {', '.join(sorted(d['senales']))}" if d["senales"] else ""))
        if d["q"]:
            filas.append(f"   quita: {_corta(' · '.join(d['q'][:2]), 160)}")
        if d["p"]:
            filas.append(f"   pone: {_corta(' · '.join(d['p'][:2]), 160)}")
    if len(por_f) > 6:
        filas.append(f"… y {len(por_f) - 6} más")
    return cab + "\n" + "\n".join(filas)


def _cabeza_ok(filas: list[dict], de_fase: bool) -> str:
    """Puerta de calidad cumplida (rc 0): todo lo imprescindible está comprobado. Si queda algo no imprescindible sin
    comprobar se dice, para no anunciar «todo en orden» con requisitos en ⚠️ (coches, entrega 1)."""
    ok, total = sum(1 for f in filas if f["veredicto"] == "VERIFIED"), len(filas)
    duda = sum(1 for f in filas if f["veredicto"].startswith("VERIFIED") and "CHALLENGED" in f["veredicto"])
    donde = " de esta fase" if de_fase else ""
    if duda and ok + duda == total:
        return (f"✅ Lo imprescindible{donde} está comprobado. "
                f"{'De 1 requisito que no es imprescindible' if duda == 1 else f'De {duda} requisitos que no son imprescindibles'} "
                f"la revisión independiente duda de que sus pruebas lo comprueben (⚠️ en la lista): míralo en la demo.")
    if ok == total:
        if total == 1:
            return f"✅ Todo en orden: el requisito{donde} funciona y está comprobado."
        return f"✅ Todo en orden: los {total} requisitos{donde} funcionan y están comprobados."
    pend = total - ok
    return (f"✅ Lo imprescindible{donde} está comprobado ({ok} de {total} requisitos). "
            f"{'Queda 1 requisito' if pend == 1 else f'Quedan {pend} requisitos'} sin comprobar que no "
            f"{'es imprescindible' if pend == 1 else 'son imprescindibles'} (⚠️ en la lista).")


def revisar(repo: Path, gate: dict) -> dict:
    """Lo que solo una persona puede comprobar: requisitos sin verificar cuya verificación es una inspección o una demo.
    → {"revisar": [{id, titulo, cliente, como}], "solo": bool}. «solo»: es lo único que impide pasar la comprobación (todo
    Must sin verificar es de inspección y no hay otras alertas); entonces la puerta ofrece 🔍 Lo he revisado y acepto
    (vasos, 11/11/2026: «Interfaz en español» por inspección y la entrega solo dejaba rechazar)."""
    plano = {r["id"]: r for r in requisitos(repo)}
    pend = [r for r in gate.get("requirements", []) if r.get("verdict") not in ("VERIFIED", "WAIVED", "DEPRECATED")]
    como = lambda r: next((c for c in ("inspection", "demo") if plano.get(r["id"], {}).get("verificacion", "").startswith(c)), "")
    rev = [r for r in pend if como(r)]
    s = gate.get("summary", {})
    alertas = sum(int(s.get(k) or 0) for k in ("unshown", "literal_gaps", "weakened", "must_challenged", "stale_evidence",
                                                "stale_decisions", "challenges_open"))
    musts = [r["id"] for r in pend if r.get("priority") == "Must"]
    ids = {r["id"] for r in rev}
    solo = bool(rev) and not alertas and all(m in ids for m in musts) and not any(r.get("verdict") == "FAILING" for r in pend)
    return {"revisar": [{"id": r["id"], "titulo": plano[r["id"]]["titulo"], "cliente": plano[r["id"]]["cliente"], "como": como(r)}
                        for r in rev],
            "solo": solo}


def _bloque_revisar(rev: dict | None) -> list[str]:
    if not rev or not rev.get("revisar"):
        return []
    lineas = [f"• {r['titulo'] or r['id']}" + (f": {r['cliente']}" if r.get("cliente") else "") for r in rev["revisar"]]
    return ["🔍 Esto no lo puede comprobar un test, lo compruebas tú:\n" + "\n".join(lineas)]


CATEGORIAS = {"WEAKENED-ASSERT": "el test comprueba menos de lo que pide el criterio",
              "MOCK-ONLY": "solo pasa contra una simulación, no contra lo de verdad",
              "UNWIRED": "está hecho, pero ninguna pantalla lo usa",
              "BYPASS-PATH": "hay otro camino que se salta la regla",
              "CROSSING": "falla al repetirlo o con dos personas a la vez",
              "NOT-IMPLEMENTED": "no está hecho",
              "SPEC-QUESTION": "es una duda sobre el propio criterio: decides tú",
              "WRONG-CAPTURE": "la captura no enseña lo que dice el criterio"}


CORREGIR = ("✏️ Si una duda es del propio criterio (está mal escrito o contradice otro), pulsa ✏️ Corregir el requisito "
            "y di cómo tiene que quedar: se lanza un cambio de requisitos y la fase se rehace con el criterio bueno. "
            "Si no es un fallo, 🗑 Descártala con su número y por qué.")


def _bloque_impugnaciones(repo: Path, imp: list | None) -> list[str]:
    """Lo que encontró la revisión independiente y sigue abierto (gate 4). Las dudas del propio criterio (SPEC-QUESTION)
    son de la persona: cada una con su requisito y su frase. Lo técnico (tests flojos, capturas, algo sin hacer) ya
    pasó por los arreglos automáticos y no se cerró: va en una línea por tipo con sus números, para rechazar o
    descartar sin leer una lista de rutas (taller: 10 impugnaciones con su cita hacían una puerta de 1.600 palabras)."""
    if not imp:
        return []
    nombres = {r["id"]: r["titulo"] or _texto_req(r) for r in requisitos(repo)}
    tuyas = [c for c in imp if c.get("category") == "SPEC-QUESTION"]
    tecnicas = [c for c in imp if c.get("category") != "SPEC-QUESTION"]
    partes = []
    if tuyas:
        partes.append("🤔 La revisión independiente tiene dudas sobre lo que pide el propio requisito; esto es tuyo:\n" + "\n".join(
            f"• {c['id']} · {nombres.get(c.get('req'), c.get('req'))}: «{_corta(c.get('quote') or '', 140)}»"
            + (f"\n  ❓ {_corta(c['why'], 240)}" if c.get("why") else "")
            # F-4: si ya se respondió en un rechazo, se recuerda (material-montana11: CH-008 reabría lo respondido)
            + (f"\n  {_corta(ya, 300)}" if (ya := ya_respondido(repo, c.get("req"), c.get("ac"))) else "") for c in tuyas))
    if tecnicas:
        grupos: dict[str, list[str]] = {}
        for c in tecnicas:
            grupos.setdefault(CATEGORIAS.get(c.get("category"), c.get("category", "")), []).append(c["id"])
        partes.append("🔧 Siguen abiertas tras los arreglos automáticos (técnicas: " + "; ".join(
            f"{que}: {', '.join(ids)}" for que, ids in grupos.items()) + "). ❌ Rechazar lo vuelve a intentar.")
    return partes + ([CORREGIR] if tuyas else [])


# ── BLOCKER de la revisión de código (feedback/IMPL-FEEDBACK-FASE-N.md) ───────────────────────────────────────────────
# Antes nadie los leía (análisis 11: montana8 entregada con 18 abiertos y «Todo en orden»; montana7 con IF-0-006, de
# seguridad). Ahora la etapa aceptar los pasa a la ronda adversarial como candidatos y lo que quede abierto llega a la
# puerta de FASE y de entrega, que exige una decisión firmada (⚠️ asumo o 🟡 eximo, con su motivo; o ❌ rechazar).
# Cerrado = Status RESOLVED (o CLOSED/FIXED/DISMISSED…) con su «**Resolution:**», o CHALLENGED CH-NNN (pasó a la ronda
# adversarial y sigue su camino como impugnación), o una decisión firmada en acceptance/blockers.jsonl (el notario).
# Formatos (los mismos que cuenta evals/medir/contadores.sh): tabla «| **Severity** | BLOCKER |», lista «- Severity: …
# · Status: …», título «## IF-0-004 — CODE-REVIEW BLOCKER [OPEN]» y viñeta «- **IF-0-004** BLOCKER …».
CERRADOS = ("RESOLVED", "CLOSED", "FIXED", "DONE", "DISMISSED", "WONTFIX", "RESUELTO", "CERRADO")
_RE_SEV = re.compile(r"BLOCKER|WARNING|INFO")
_RE_ST = re.compile(r"Status[*: |]+([A-Za-z_-]+)([^|\n]*)")
_RE_RESOL = re.compile(r"^\s*(?:[-|>]\s*)?\*\*(?:Resolution|Resolución|Motivo)(?::\*\*|\*\*\s*[|:])\s*(.*)$", re.I)


def _blockers_md(texto: str, fichero: str) -> list[dict]:
    """Los hallazgos BLOCKER de un IMPL-FEEDBACK, con su línea, estado y si están cerrados con motivo."""
    lineas, out, cur = texto.splitlines(), [], None

    def fin():
        if not cur or cur["sev"] != "BLOCKER":
            return
        cuerpo = cur["cuerpo"]
        st, resto = cur["st"], cur["st_resto"]
        motivo = ""
        for i, l in enumerate(cuerpo):
            if (m := _RE_RESOL.match(l)):
                v = m.group(1).strip(" |")
                if not v:   # en el párrafo siguiente («> …»)
                    v = next((x.strip().lstrip("> ").strip() for x in cuerpo[i + 1:] if x.strip()), "")
                    v = "" if v.startswith("**") else v
                motivo = v
                break
        ch = re.search(r"CH-\d+", resto or "")
        if st == "CHALLENGED" and ch:
            estado, abierto = f"en impugnación ({ch.group(0)})", False
        elif st in CERRADOS and motivo:
            estado, abierto = "cerrado con motivo", False
        elif st in CERRADOS or st == "CHALLENGED":
            estado, abierto = f"{st} sin motivo", True
        else:
            estado, abierto = (st or "sin estado"), True

        def parrafo(nombre):
            for i, l in enumerate(cuerpo):
                if re.match(rf"^\s*\*\*{nombre}:?\*\*:?\s*$", l):
                    trozos = []
                    for x in cuerpo[i + 1:]:
                        if not x.strip():
                            if trozos:
                                break
                            continue
                        if not x.lstrip().startswith(">"):
                            break
                        trozos.append(x.strip().lstrip(">").strip())
                    return " ".join(trozos)
            return ""
        def fila(*nombres):   # «| **Finding** | texto |» (la revisión de montana10 no lleva párrafo Problem)
            for l in cuerpo:
                if (m := re.match(rf"^\s*\|\s*\*\*(?:{'|'.join(nombres)})\*\*\s*\|\s*(.+?)\s*\|?\s*$", l)):
                    return m.group(1)
            return ""
        problema = parrafo("Problem") or parrafo("Problema") or fila("Finding", "Problem", "Problema", "Deviation")
        frase = re.split(r"(?<=[.;])\s", problema.replace("`", ""), maxsplit=1)[0] if problema else ""
        llano = lambda x: re.sub(r"\W+", " ", x.replace("`", "")).strip().lower()
        if frase and llano(frase).rstrip(" .") in llano(cur["titulo"]):   # el título ya lo dice (montana12)
            frase = ""
        out.append({"id": cur["id"], "fase": cur["fase"], "fichero": fichero, "linea": cur["linea"],
                    "titulo": cur["titulo"], "frase": _corta(frase, 240), "evidencia": _corta(parrafo("Evidence").replace("`", ""), 200),
                    "estado": estado, "abierto": abierto, "motivo": motivo})

    fase = (re.search(r"FASE-(\d+)", fichero) or [None, ""])[1]
    for n, l in enumerate(lineas, 1):
        if re.match(r"^#+ ", l) or re.match(r"^- \*\*IF-", l):
            fin()
            cur = None
            if (m := re.search(r"IF-[\w-]*\d", l)):
                titulo = re.sub(r"^[#\-\s*]*IF-[\w-]*\d\**\s*[:—–-]*\s*", "", l).strip()
                st = (re.search(r"\[([A-Z_-]+)\]", l) or [None, ""])[1]
                cur = {"id": m.group(0), "fase": fase, "linea": n, "titulo": titulo, "cuerpo": [],
                       "sev": (_RE_SEV.search(l) or [""])[0] if "IF-" in l else "", "st": st.upper(), "st_resto": ""}
            continue
        if not cur:
            continue
        cur["cuerpo"].append(l)
        if "Severity" in l and not cur["sev"]:
            cur["sev"] = (_RE_SEV.search(l) or [""])[0]
        if not cur["st"] and (m := _RE_ST.search(l)):
            cur["st"], cur["st_resto"] = m.group(1).upper(), m.group(2)
    fin()
    return out


def decisiones_blocker(repo: Path) -> dict:
    """(fichero, id) → la decisión firmada sobre ese BLOCKER (acceptance/blockers.jsonl, lo escribe el notario)."""
    out = {}
    for l in _leer(Path(repo) / "acceptance" / "blockers.jsonl").splitlines():
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("id"):
            out[(d.get("fichero", ""), d["id"])] = d
    return out


def blockers(repo: Path, fase: str | None = None, todos: bool = False) -> list[dict]:
    """Los BLOCKER de feedback/IMPL-FEEDBACK-FASE-*.md (de la FASE <fase>, o de todas) que siguen abiertos: ni cerrados
    con motivo, ni en impugnación, ni decididos en una puerta. Con todos=True, todos, con «abierto» y «decision»."""
    repo = Path(repo)
    dec = decisiones_blocker(repo)
    out = []
    ficheros = sorted((repo / "feedback").glob("IMPL-FEEDBACK-FASE-*.md"),
                      key=lambda p: int((re.search(r"FASE-(\d+)", p.name) or [None, "0"])[1]))
    for f in ficheros:
        if fase not in (None, "") and not re.search(rf"FASE-{re.escape(str(fase))}\b", f.name):
            continue
        rel = f"feedback/{f.name}"
        for b in _blockers_md(_leer(f), rel):
            if (d := dec.get((rel, b["id"]))):
                b["decision"], b["abierto"] = d, False
            if todos or b["abierto"]:
                out.append(b)
    for b in _blockers_reejecucion(repo) + (_blockers_desplegable(repo) if fase in (None, "") else []):
        if (d := dec.get((b["fichero"], b["id"]))):
            b["decision"], b["abierto"] = d, False
        if todos or b["abierto"]:
            out.append(b)
    return out


def _blockers_desplegable(repo: Path) -> list[dict]:
    """E4: lo que comprobó el cierre en la caja (hsdd_desplegable → .sdd/hermes/desplegable.json). Si la app no arranca
    como en producción, o instalada desde cero nadie puede entrar, es un BLOCKER de la entrega: se arregla o se asume con
    un motivo firmado. Antes era un aviso grave; sobre montana10-12 sin parche dio 0 falsos rojos (montana12, sin primer
    acceso, es el defecto que encontró la auditoría ciega). Sin caja (ok null) no se sabe: sigue siendo aviso."""
    try:
        d = json.loads((repo / ".sdd" / "hermes" / "desplegable.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    def uno(fichero: str, titulo: str, fallos: list) -> None:
        frase = "; ".join(str(x) for x in fallos if x) or titulo
        num = int(hashlib.sha256(f"{fichero}\n{titulo}".encode()).hexdigest(), 16) % 10 ** 6
        out.append({"id": f"IF-DESP-{num:06d}", "fase": "", "fichero": fichero, "linea": 1, "origen": "desplegable",
                    "titulo": titulo, "frase": frase, "evidencia": ".sdd/hermes/desplegable.json",
                    "estado": "falla en una instalación limpia", "abierto": True})
    if d.get("ok") is False:
        uno("package.json", "la app no arranca como en producción", d.get("fallos") or [])
    pa = d.get("primer_acceso") or {}
    if pa.get("ok") is False:
        uno("README.md", "instalada desde cero, nadie puede entrar", pa.get("fallos") or [])
    return out


def _blockers_reejecucion(repo: Path) -> list[dict]:
    """Las pruebas que fallan al volver a pasarlas el arnés (hsdd_reejecucion) y que ningún requisito de la puerta enseña
    ya en rojo: un BLOCKER por fichero de prueba. Sin esto, una prueba rota que no cita ningún criterio no se veía."""
    import hsdd_reejecucion
    reg = hsdd_reejecucion.leer(repo) or {}
    por: dict = {}
    for x in reg.get("fallan") or []:
        if not x.get("recogida"):
            por.setdefault(x.get("fichero") or "", []).append(x)
    out = []
    for f, xs in sorted(por.items()):
        nombres = sorted({x["test"] for x in xs})
        num = int(hashlib.sha256("\n".join([f, *nombres]).encode()).hexdigest(), 16) % 10 ** 6
        lineas = _leer(repo / f).splitlines() if f else []
        corto = nombres[0].split(" > ")[-1]
        linea = next((i for i, l in enumerate(lineas, 1) if corto and corto in l), 1)
        dijo = "el informe del ejecutor decía que pasaba; " if any(x.get("ejecutor") == "pasa" for x in xs) else ""
        out.append({"id": f"IF-RE-{num:06d}", "fase": reg.get("fase") or "", "fichero": f, "linea": linea, "origen": "reejecucion",
                    "titulo": f"falla la prueba «{nombres[0]}»" + (f" y {len(nombres) - 1} más de ese fichero" if len(nombres) > 1 else ""),
                    "frase": dijo + (xs[0].get("mensaje") or "falla dos veces seguidas"), "evidencia": "", "estado": "falla al volver a pasarla", "abierto": True})
    return out


def bloque_blockers_prompt(repo: Path, fase: str) -> str:
    """Para la ronda adversarial de aceptar (etapa.sh): los BLOCKER abiertos de la FASE como candidatos."""
    bs = [b for b in blockers(repo, fase) if b.get("origen") != "reejecucion"]   # esas no están en el fichero de la revisión
    if not bs:
        return ""
    lineas = "\n".join(f"- {b['id']} ({b['fichero']}:{b['linea']}) [{b['estado']}]: {b['titulo']}"
                       + (f" — {b['frase']}" if b["frase"] else "") + (f" — evidence: {b['evidencia']}" if b["evidencia"] else "")
                       for b in bs)
    return (f" OPEN BLOCKERS OF THE CODE REVIEW ({len(bs)}): the independent code review of FASE-{fase} left these BLOCKER "
            f"entries open in feedback/IMPL-FEEDBACK-FASE-{fase}.md and nobody has closed them. Each one is a candidate finding "
            "of this round: a verifier checks it against the current code and a counter-verifier confirms or refutes it. "
            "Confirmed and tied to a criterion: record it with accept challenge add (its --why starts with the IF id) and set "
            "the entry's Status to «CHALLENGED CH-NNN» (the id that command printed). Already fixed or not a defect: set its "
            "Status to «RESOLVED» and add a line «**Resolution:** <why, citing the file:line, test or commit that shows it>». "
            "Confirmed but with no criterion to attach it to: leave it OPEN, the person decides it at the gate. Never close "
            "one without its reason; commit the feedback file.\n" + lineas)


def _bloque_blockers(blk: list | None, enteros: int = 8) -> list[str]:
    """Para la puerta de FASE y de entrega: cada BLOCKER abierto con su fichero:línea; los <enteros> primeros con su
    frase y el resto en una línea cada uno (la entrega de montana8 tenía 18: con la frase de todos no cabía)."""
    if not blk:
        return []
    def linea(b, frase):
        t = f"• {b['id']}" + (f" · {_corta(b['titulo'], 110)}" if b.get("titulo") else "") + f" ({b['fichero']}:{b['linea']})"
        return t + (f"\n  {b['frase']}" if frase and b.get("frase") else "")
    lineas = [linea(b, i < enteros) for i, b in enumerate(blk)]
    de = [b for b in blk if b.get("origen") == "desplegable"]
    if de:   # E4: la instalación limpia del cierre, con sus palabras
        return _bloque_blockers([b for b in blk if b not in de], enteros) + [
            "‼️ El arnés ha instalado la app desde cero, como en producción, y no sirve tal cual:\n"
            + "\n".join(linea(b, True) for b in de)
            + "\nPara entregarla así tienes que decir por qué se puede asumir (queda firmado a tu nombre); si no, ❌ Rechazar y se arregla."]
    re_ = [b for b in blk if b.get("origen") == "reejecucion"]
    if re_:   # las pruebas en rojo, con sus palabras; lo demás, como siempre
        n = len(re_)
        return _bloque_blockers([b for b in blk if b not in re_], enteros) + [
            "‼️ El arnés ha vuelto a pasar las pruebas sobre este mismo código y " + ("hay una que falla" if n == 1 else f"fallan en {n} ficheros")
            + " (dos veces seguidas):\n" + "\n".join(linea(b, i < enteros) for i, b in enumerate(re_))
            + "\nPara aceptar así tienes que decir por qué se puede asumir (queda firmado a tu nombre); si no, ❌ Rechazar y se arregla."]
    uno = len(blk) == 1
    return [f"‼️ La revisión de código dejó {'un fallo grave (BLOCKER) sin cerrar' if uno else f'{len(blk)} fallos graves (BLOCKER) sin cerrar'}"
            f" (nadie {'lo' if uno else 'los'} ha arreglado ni descartado con un motivo):\n" + "\n".join(lineas)
            + f"\nPara aceptar con {'él' if uno else 'ellos'} tienes que decir por qué se {'puede' if uno else 'pueden'} asumir "
              "(queda firmado a tu nombre, uno a uno); si no, ❌ Rechazar y se arreglan."]


CABEZA_BLOCKER = "⛔ Los requisitos pasan su comprobación, pero la revisión de código dejó fallos graves sin cerrar (abajo)."
CABEZA_REEJECUCION = "⛔ Los requisitos pasan su comprobación, pero hay pruebas que fallan cuando el arnés las vuelve a pasar (abajo)."


CABEZA_DESPLEGABLE = "⛔ Los requisitos pasan su comprobación, pero instalada desde cero la app no sirve tal cual (abajo)."


def _cabeza_blk(blk: list) -> str:
    if all(b.get("origen") == "desplegable" for b in blk):
        return CABEZA_DESPLEGABLE
    return CABEZA_REEJECUCION if all(b.get("origen") == "reejecucion" for b in blk) else CABEZA_BLOCKER


def puerta_fase(repo: Path, proyecto: str, fase: str, gate_md: str, rc: int, tests_editados: int,
                video: bool, capturas: int, rev: dict | None = None, imp: list | None = None) -> dict:
    filas = _filas_gate(gate_md)
    ok = sum(1 for f in filas if f["veredicto"] == "VERIFIED")
    if rc == 0:
        cabeza = _cabeza_ok(filas, True)
    elif rc == 3:
        cabeza = "⚠️ Cumple, pero con exenciones: algo se aceptó sin comprobar."
    elif rc == 4:
        cabeza = "⛔ Los requisitos pasan sus tests, pero la revisión independiente ha encontrado algo que no prueban."
    elif rev and rev.get("solo"):
        cabeza = "🔍 Solo falta tu revisión: lo que queda por comprobar no lo puede comprobar un test."
    else:   # puerta.sh ofrece ❌ Rechazar y 🟡 Aceptar sin lo que falta: el texto no puede decir «solo rechazar»
        cabeza = ("⛔ No pasa la comprobación: hay requisitos que fallan o sin comprobar. No se puede aceptar tal cual: "
                  "recházala para que se corrija o, si lo que falta puede esperar, acéptala sin ello.")
    blk = blockers(Path(repo), fase)
    if blk and rc in (0, 3):   # nunca «Todo en orden» con fichas abiertas (montana8, FASE-2: el UTC)
        cabeza = _cabeza_blk(blk)
    partes = [f"🧪 La FASE-{fase} de «{proyecto}» está lista para revisar.", cabeza]
    if (rp := _rechazo_previo(Path(repo), fase)):
        partes.append(rp)
    if filas:
        partes.append("\n".join(_agrupa(_lineas_veredictos(repo, filas, rev))))
    partes += _bloque_blockers(blk)
    partes += _bloque_impugnaciones(repo, imp)
    partes += _bloque_revisar(rev)
    partes.append(_bloque_tests(repo, fase, tests_editados))
    demo = [x for x in ((f"vídeo" if video else ""), (_plural(capturas, "captura", "capturas") if capturas else "")) if x]
    partes.append(f"🎬 Demo: {' y '.join(demo)}." if demo else "🎬 Esta fase no trae demo (ni vídeo ni capturas).")
    if video and (ln := linea_narracion(repo, fase)):
        partes.append(ln)
    if le := linea_expediente(repo, fase):
        partes.append(le)
    partes.append(_que_pulsar(rc, rev, "aceptarla", "aceptarla con observaciones", "rechazarla", demo=True, blk=bool(blk)))
    return {"titulo": f"Aceptar FASE-{fase}", "texto": "\n\n".join(partes)}


def _que_pulsar(rc: int, rev: dict | None, aceptar: str, obs: str, rechazar: str, demo: bool, blk: bool = False) -> str:
    """La última línea: qué botones hay de verdad (nunca ofrecer aceptar en una puerta que solo deja rechazar).
    aceptar/obs/rechazar en infinitivo («aceptarla», «aceptar la entrega»…). blk: hay BLOCKER abiertos (puerta.sh
    cambia ✅/📝/🔍 por ⚠️ Aceptar con los BLOCKER abiertos, con texto; 🟡 eximir también los asume)."""
    antes = "Pulsa ▶ Ver demo; después " if demo else ""
    hay_rev = bool(rev and rev.get("revisar"))
    if blk and (rc in (0, 3) or (hay_rev and rev.get("solo"))):
        asumo = ("⚠️ Aceptar con los BLOCKER abiertos si se pueden asumir (di por qué; queda firmado a tu nombre, uno a uno"
                 + ("; también confirma lo de 🔍" if hay_rev else "") + ")")
        return f"👉 {antes}❌ Rechazar para que se arreglen, o {asumo}."
    if blk and rc not in (0, 3, 4):
        return (_que_pulsar(rc, rev, aceptar, obs, rechazar, demo) + " Si aceptas sin lo que falta, tu motivo vale también "
                "para los BLOCKER de arriba (quedan firmados a tu nombre).")
    revisado = "si has comprobado lo de 🔍, pulsa 🔍 Lo he revisado y acepto (queda registrado a tu nombre)"
    if rc in (0, 3):
        extra = f" Si has comprobado lo de 🔍, mejor 🔍 Lo he revisado y acepto (queda registrado a tu nombre)." if hay_rev else ""
        return f"👉 {antes or 'Puedes '}{'podrás ' if demo else ''}{aceptar}, {obs} o {rechazar}.{extra}"
    if hay_rev and rev.get("solo"):
        return f"👉 {antes}{revisado if demo else revisado[0].upper() + revisado[1:]}; si algo no está bien, ❌ Rechazar y di qué."
    if rc == 4:   # impugnaciones abiertas: se arreglan (rechazar) o una persona descarta las que no son un fallo
        descartar = "🗑 Descartar las que no sean un fallo (escribe su número, p. ej. CH-005, y por qué; la puerta vuelve sin ellas)"
        return f"👉 {antes}❌ Rechazar para que se arregle, o {descartar}."
    # Bloqueada: rechazar (se corrige) o, si lo que falta puede esperar, eximirlo con un motivo (queda como pendiente)
    eximir = ("🟡 Aceptar sin lo que falta si puede esperar (di por qué; queda apuntado como pendiente con su número "
              "de seguimiento)")
    if demo:
        return f"👉 {antes}❌ Rechazar y di qué hay que corregir, o {eximir}."
    return f"👉 Pulsa ❌ Rechazar y di qué hay que corregir, o {eximir}."


def aplazados(repo: Path) -> list[str]:
    """Los cambios que pidieron respuestas con los requisitos ya aprobados y quedaron para la siguiente entrega
    (changes/aplazados.md, lo escribe el notario): una línea por petición, con su frase para el cliente si la tiene."""
    out = []
    for bloque in re.split(r"^- ", _leer(repo / "changes" / "aplazados.md"), flags=re.M)[1:]:
        cli = re.search(r"Para el cliente: (.+)", bloque)
        out.append(_corta((cli.group(1) if cli else bloque.splitlines()[0]).strip(), 300))
    return out


def puerta_entrega(repo: Path, proyecto: str, gate_md: str, rc: int, fases_aceptadas: list[str], unica: bool = False,
                   video: bool = False, capturas: int = 0, tests_editados: int = 0, rev: dict | None = None,
                   imp: list | None = None, parcial: list[str] | None = None) -> dict:
    r = _puerta_entrega(repo, proyecto, gate_md, rc, fases_aceptadas, unica, video, capturas, tests_editados, rev, imp)
    if parcial:   # entrega parcial (lanzar.sh entregar): qué entra y qué queda
        total = len(list((repo / "plan" / "fases").glob("FASE-*.md")))
        r["titulo"] = f"Entrega parcial: {proyecto}"
        r["texto"] = (f"📦 Entrega parcial: las fases {', '.join(parcial)} (ya aceptadas una a una)"
                      + (f" de {total}" if total else "") + ". Lo que falta del plan no se entrega ahora ni cuenta "
                      "como fallo: sigue pendiente y se retoma después.\n\n"
                      # no está «terminado»: lo entregado está listo, el resto del plan no (material-montana2)
                      + r["texto"].replace(f"🎁 «{proyecto}» está terminado y listo para entregar.",
                                           f"🎁 Lo hecho de «{proyecto}» está listo para entregar.", 1))
    return r


def _puerta_entrega(repo: Path, proyecto: str, gate_md: str, rc: int, fases_aceptadas: list[str], unica: bool = False,
                    video: bool = False, capturas: int = 0, tests_editados: int = 0, rev: dict | None = None,
                    imp: list | None = None) -> dict:
    filas = _filas_gate(gate_md)
    ok = sum(1 for f in filas if f["veredicto"] == "VERIFIED")
    if rc == 0:
        cabeza = _cabeza_ok(filas, False)
    elif rc == 3:
        cabeza = "⚠️ Cumple, pero con exenciones: algo se aceptó sin comprobar."
    elif rev and rev.get("solo"):
        cabeza = "🔍 Solo falta tu revisión: lo que queda por comprobar no lo puede comprobar un test."
    elif rc == 4:
        cabeza = "⛔ Los requisitos pasan sus tests, pero la revisión independiente ha encontrado algo que no prueban."
    else:
        cabeza = ("⛔ No pasa la comprobación final. No se puede aceptar tal cual: recházala para que se corrija o, si lo "
                  "que falta puede esperar, acéptala sin ello.")
    blk = blockers(Path(repo))
    if blk and rc in (0, 3):   # nunca «Todo en orden» con fichas abiertas (montana8: entregada con 18)
        cabeza = _cabeza_blk(blk)
    partes = [f"🎁 «{proyecto}» está terminado y listo para entregar.", cabeza]
    if filas:
        partes.append("\n".join(_agrupa(_lineas_veredictos(repo, filas, rev))))
    partes += _bloque_blockers(blk)
    partes += _bloque_impugnaciones(repo, imp)
    partes += _bloque_revisar(rev)
    ap = aplazados(repo)
    if ap:   # lo que pidieron respuestas a mitad de camino: documentado, no aplicado; se pide con /cambio si se quiere
        partes.append("📌 Cambios que se pidieron por el camino y quedaron para la siguiente entrega (están en "
                      "changes/aplazados.md; si los quieres, pídelos con /cambio):\n" + "\n".join(f"• {x}" for x in ap))
    if unica:   # plan compacto: una sola fase, sin puerta propia; se acepta aquí con su demo
        partes.append("🧩 Se hizo en una sola fase: al aceptar la entrega aceptas también esa fase.")
        partes.append(_bloque_tests(repo, None, tests_editados))
        demo = [x for x in (("vídeo" if video else ""), (_plural(capturas, "captura", "capturas") if capturas else "")) if x]
        partes.append(f"🎬 Demo: {' y '.join(demo)}." if demo else "🎬 No hay demo (ni vídeo ni capturas).")
        if video and (ln := linea_narracion(repo, "0")):
            partes.append(ln)
        partes.append(_que_pulsar(rc, rev, "aceptar la entrega", "aceptarla con observaciones", "rechazarla", demo=True, blk=bool(blk)))
    else:
        if fases_aceptadas:
            partes.append(f"Fases aceptadas: {len(fases_aceptadas)}.")
        if video:   # el montaje de todas las FASEs (montaje_entrega): se ve antes de aceptar
            partes.append("🎬 Demo: el montaje de todas las fases, requisito a requisito y criterio a criterio, con su voz.")
        partes.append(_que_pulsar(rc, rev, "aceptar la entrega" + ("" if video else " (✅)"), "aceptarla con observaciones", "rechazarla", demo=video, blk=bool(blk)))
    return {"titulo": "Entrega final", "texto": "\n\n".join(partes)}


def puerta_mantenimiento(proyecto: str, hallazgos: list) -> dict:
    lineas = []
    for h in hallazgos:
        lineas.append(f"• {h.get('titulo', '')}" + (f"\n   {_corta(h['detalle'], 300)}" if h.get("detalle") else ""))
    partes = [f"🔧 La revisión periódica de «{proyecto}» ha encontrado:", "\n".join(lineas),
              "👉 🛠 Lanzar cambio para arreglarlo (pasará por tus puertas como cualquier cambio) · "
              "🔕 Ignorar, explicando por qué (no se volverá a preguntar mientras no cambie)."]
    return {"titulo": "Mantenimiento", "texto": "\n\n".join(partes)}


def puerta_fallo(proyecto: str, fallo: dict) -> dict:
    """Una etapa terminó mal sin abrir otra puerta: qué etapa, por qué y las dos salidas. Antes quedaba solo una tarjeta
    bloqueada en el kanban y salía con un desbloqueo a mano (montana2: 5; montana3: 3; montana5: 3)."""
    etapa, fase = fallo.get("etapa", "?"), fallo.get("fase") or ""
    que = f"«{etapa}»" + (f" de la FASE-{fase}" if fase else "")
    veces = int(fallo.get("veces") or 1)
    partes = [f"⚠️ La etapa {que} de «{proyecto}» no ha terminado" + (f" (es la vez {veces})" if veces > 1 else "") + ".",
              "Motivo: " + _corta(str(fallo.get("motivo") or "sin motivo"), 700),
              "👉 🔁 Reintentar la vuelve a lanzar (lo ya hecho se conserva) · ⏹ Dejarla parada si hay que mirar algo antes."]
    return {"titulo": f"Etapa parada: {etapa}" + (f" FASE-{fase}" if fase else ""), "texto": "\n\n".join(partes)}


def puerta_preguntas(proyecto: str, fase: str, diseno: bool = False) -> dict:
    """La implementación de una FASE (o un mantenimiento, sin FASE) se paró en preguntas abiertas: la persona las
    contesta aquí (las preguntas, con sus botones Q, las añade el final de la puerta como en cualquier otra). Con
    «diseno», son las dudas del diseño, juntas y antes de hacer el plan."""
    if diseno:
        partes = [f"🧩 Antes de hacer el plan de «{proyecto}» hay que decidir esto (todas las dudas del diseño, juntas).",
                  "Al responder, se hace el plan con tus respuestas. Si alguna pide cambiar los requisitos ya aprobados, "
                  "no se reabren a mitad de camino: queda anotada para la siguiente entrega.",
                  "👉 Elige en los botones Q (la recomendada ya está marcada) y pulsa ✅ Responder."]
        return {"titulo": "Dudas antes del plan", "texto": "\n\n".join(partes)}
    que = f"La FASE-{fase}" if fase else "El mantenimiento"
    partes = [f"⏸ {que} de «{proyecto}» se ha parado: para seguir necesita que decidas esto.",
              f"Al responder, {que[0].lower() + que[1:]} sigue con tus respuestas. Si alguna pide cambiar los requisitos "
              "ya aprobados, no se reabren a mitad de camino: queda anotada para la siguiente entrega.",
              "👉 Elige en los botones Q (la recomendada ya está marcada) y pulsa ✅ Responder."]
    return {"titulo": f"Preguntas de la FASE-{fase}" if fase else "Preguntas del mantenimiento", "texto": "\n\n".join(partes)}


# Las skills escriben las opciones de varias formas; todas valen:
#   «  A) texto (recommended)»   «  A★) texto»   «Options: [A] texto (recomendada)  [B] texto»
_OP_LINEA = re.compile(r"^\s+([A-Z])\s*([★⭐\ufe0f]*)\s*\)\s*(.*)$", re.M)
_OP_CORCHETE = re.compile(r"\[([A-Z])\]\s*(.*?)(?=\s+\[[A-Z]\]|$)")
_RECOMENDADA = re.compile(r"\((?:recommended|recomendad[ao])\b", re.I)   # marca la recomendada (también «(recomendada, …)»)
# Al quitar la marca para enseñar el texto, se conserva lo demás del paréntesis («(recomendada; requiere sdd-req-change)»
# → «(requiere sdd-req-change)»: si se borraba entero, se perdía que esa opción pide un cambio de requisitos)
_RECOMENDADA_SOLA = re.compile(r"\s*\((?:recommended|recomendad[ao])(?:[,;]\s*(?:implementada|implemented))?\)", re.I)
_RECOMENDADA_DENTRO = re.compile(r"\((?:recommended|recomendad[ao])[,;]\s*", re.I)


# ── preguntas en JSON (.sdd/questions-<rol>.json, esquema en metodo/templates/questions.schema.json) ────────────────
# Desde 11/2026 la fuente de verdad de una pregunta es el JSON que escribe `sdd questions add` (validado con el
# esquema) y el .md de al lado es una vista que regenera esa misma CLI. Antes, que una respuesta lanzara un cambio de
# requisitos o autorizara editar un test dependía de leer el Markdown con expresiones regulares (tres sintaxis de
# opción, la recomendada por ★ o «(recomendada…)», el efecto adivinado por verbos). Aquí un «bloque» es o el texto de
# un bloque ## Q-… (pregunta antigua, solo en el .md: se lee como siempre) o el dict de su pregunta en el JSON
# (efecto, ficheros y recomendada son campos: no se adivina nada). Si una pregunta está en los dos, manda el JSON.
SDD_CLI = Path(__file__).resolve().parents[2] / "metodo" / "scripts" / "sdd.mjs"


def _es_json(b) -> bool:
    return isinstance(b, dict)


def _qid(b) -> str:
    if _es_json(b):
        return str(b.get("id") or "?")
    return b.split()[1] if len(b.split()) > 1 else "?"


def _texto_pregunta(b) -> str:
    """La pregunta técnica («Question:» del bloque, «pregunta» del JSON)."""
    if _es_json(b):
        return str(b.get("pregunta") or "").strip()
    q = re.search(r"^Question:\s*(.*)$", b, re.M)
    return q.group(1).strip() if q else ""


def _abierta(b) -> bool:
    return b.get("estado") == "OPEN" if _es_json(b) else bool(re.match(r"^## Q-[^\n]*\[OPEN\]", b))


def _cargar_json(p: Path) -> list[dict]:
    """Las preguntas de un questions-<rol>.json, cada una con «_json» (su fichero). Un JSON ilegible es un error, no
    una vuelta al .md: la vista podría estar desfasada y con ella volverían las reglas adivinadas."""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"{p} no es un JSON de preguntas legible ({e})")
    qs = d.get("preguntas") if isinstance(d, dict) else None
    if not isinstance(qs, list):
        raise ValueError(f"{p} no tiene «preguntas»")
    return [{**q, "_json": str(p)} for q in qs if isinstance(q, dict) and q.get("id")]


def _rutas_md(ficheros) -> list[Path]:
    """Las vistas .md de los ficheros dados (.md o .json, un patrón sin expandir se ignora), ordenadas: un rol cuenta
    una vez aunque lleguen sus dos ficheros."""
    rutas = {str(Path(str(f)).with_suffix(".md")) for f in ficheros if not str(f).endswith(("*.md", "*.json"))}
    return [Path(r) for r in sorted(rutas) if Path(r).exists() or Path(r).with_suffix(".json").exists()]


def ficheros_preguntas(repo: Path) -> list[Path]:
    return sorted(set(repo.glob(".sdd/questions-*.md")) | set(repo.glob(".sdd/questions-*.json")))


def preguntas_fichero(md: Path) -> list[tuple[str, object]]:
    """[(id, bloque)] de un rol en el orden de su vista (el de los botones Q): los bloques del .md, con el dict del
    JSON en lugar del texto cuando el JSON la tiene, y al final las del JSON que la vista aún no enseña."""
    js = md.with_suffix(".json")
    dq = _cargar_json(js) if js.exists() else []
    por_id = {q["id"]: q for q in dq}
    out, vistos = [], set()
    for b in re.findall(r"^## Q-.*?(?=^## |\Z)", _leer(md), flags=re.M | re.S):
        qid = b.split()[1]
        if qid in vistos:
            continue
        out.append((qid, por_id.get(qid, b)))
        vistos.add(qid)
    return out + [(q["id"], q) for q in dq if q["id"] not in vistos]


def _escribir_atomico(p: Path, texto: str) -> None:
    """Temporal en el mismo directorio y rename: quien lea a la vez nunca ve medio fichero."""
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(texto)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _responder_json(b: dict, como: str, quien: str, hoy: str, letra: str = "", texto: str = "") -> None:
    """La respuesta de una pregunta del JSON la escribe `sdd questions answer` (el único que escribe ese JSON: valida
    con el esquema, escribe atómicamente y regenera la vista). Falla con ValueError si no puede."""
    repo = Path(b["_json"]).resolve().parent.parent
    cmd = ["node", str(SDD_CLI), "questions", "answer", b["id"], "--repo", str(repo), "--how", como,
           "--by", quien or "(sin nombre)"] + (["--date", hoy] if hoy else []) + (["--letter", letra] if letra else []) \
        + (["--text", texto] if texto else [])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"no se pudo escribir la respuesta de {b['id']}: {e}")
    if r.returncode != 0:
        raise ValueError(f"no se pudo escribir la respuesta de {b['id']}: {(r.stderr or r.stdout).strip()}")


def opciones(bloque) -> list[tuple[str, str, bool]]:
    """[(letra, texto, recomendada)] de una pregunta ## Q-… del método (o de su JSON)."""
    if _es_json(bloque):
        return [(str(o.get("letra") or ""), str(o.get("texto") or "").strip(), bool(o.get("recomendada")))
                for o in bloque.get("opciones") or [] if isinstance(o, dict) and o.get("letra")]
    ops =[(l, txt, bool(est) or bool(_RECOMENDADA.search(txt))) for l, est, txt in _OP_LINEA.findall(bloque)]
    if not ops:
        m = re.search(r"^Options:\s*(.*)$", bloque, re.M)
        if m:
            ops = [(l, txt, bool(_RECOMENDADA.search(txt))) for l, txt in _OP_CORCHETE.findall(m.group(1).strip())]
    return [(l, _RECOMENDADA_DENTRO.sub("(", _RECOMENDADA_SOLA.sub("", txt)).strip(), rec) for l, txt, rec in ops]


def opciones_json(bloque: str) -> dict:
    """{opciones: [letras], recomendada: letra, efectos: {letra: {efecto, ficheros, declarado}}, cliente} para los
    botones Q (sin marca, la primera) y para el notario: lo que hará cada opción, tal como lo vio la persona."""
    ops = opciones(bloque)
    rec = next((l for l, _, r in ops if r), ops[0][0] if ops else "")
    return {"opciones": [l for l, _, _ in ops], "recomendada": rec,
            "efectos": {l: {k: v for k, v in efecto(bloque, l).items() if k in ("efecto", "ficheros", "declarado")} for l, _, _ in ops},
            "cliente": para_cliente(bloque)}


# ── efecto declarado de cada opción (formato de pregunta de references/async-questions.md) ──────────────────────────
# Debajo de cada opción, una línea «efecto: ninguno | accion | req-change | editar-test <ficheros>» dice qué pasa al
# elegirla: nada, trabajo para la etapa que aplica las respuestas, un cambio de requisitos con su propia puerta, o
# permiso (firmado por el notario) para editar exactamente esos tests que ya existían. Sin efecto declarado (preguntas
# antiguas) se adivina con las reglas de siempre (pide_cambio, _SIN_ACCION) y nunca autoriza editar un test.
EFECTOS = {"ninguno": "ninguno", "none": "ninguno", "nada": "ninguno", "accion": "accion", "acción": "accion",
           "action": "accion", "req-change": "req-change", "editar-test": "editar-test", "edit-test": "editar-test",
           # Endurecer un test que ya existía (que compruebe lo que pide su criterio, o que la captura enseñe lo que
           # dice): lo puede autorizar Jev; si la edición luego lo afloja, la fidelidad lo marca grave y decide una persona
           "endurecer-test": "endurecer-test", "tighten-test": "endurecer-test",
           # Trabajo que se hará en otra FASE (con «fase»): esa FASE lo recibe al implementarse (material-montana12 G-17)
           "despues": "despues", "después": "despues", "later": "despues"}
# una opción que promete trabajo para más adelante («cuando exista la pantalla, en la FASE-4»)
_PROMETE = re.compile(r"cuando (?:exista|esté|haya|se cree)|más adelante|en (?:una|la) (?:FASE|entrega) (?:posterior|siguiente)"
                      r"|\blater\b|once .{0,40}exists", re.I)
PERMISO_TEST = ("editar-test", "endurecer-test")
_EFECTO = re.compile(r"^\s+(?:efecto|effect)\s*:\s*(\S+)\s*(.*?)\s*$", re.I)
_CLIENTE_Q = re.compile(r"^(?:Para el cliente|For the customer)\s*:\s*(.*\S)\s*$", re.M | re.I)
_CLIENTE_OP = re.compile(r"^\s+(?:cliente|para el cliente|customer)\s*:\s*(.*\S)\s*$", re.I)
_OP_UNA = re.compile(r"^\s+([A-Z])\s*[★⭐️]*\s*\)\s*(.*)$")


def para_cliente(bloque) -> str:
    if _es_json(bloque):
        return str(bloque.get("para_cliente") or "").strip()
    m = _CLIENTE_Q.search(bloque)
    return m.group(1).strip() if m else ""


def efectos(bloque) -> dict:
    """{letra: {efecto|None|"?", ficheros, cliente, crudo}} de las líneas «efecto:» y «cliente:» bajo cada opción (en
    el JSON, de sus campos «efecto», «ficheros» y «cliente»)."""
    if _es_json(bloque):
        out = {}
        for o in bloque.get("opciones") or []:
            if not isinstance(o, dict) or not o.get("letra"):
                continue
            crudo = str(o.get("efecto") or "").strip().lower()
            out[str(o["letra"])] = {"efecto": EFECTOS.get(crudo, "?") if crudo else None, "crudo": crudo,
                                    "ficheros": [str(f) for f in o.get("ficheros") or [] if str(f).strip()],
                                    "cliente": str(o.get("cliente") or "").strip(), "fase": str(o.get("fase") or "").strip(),
                                    "texto": str(o.get("texto") or "")}
        return out
    out, actual = {}, None
    for l in bloque.splitlines():
        m = _OP_UNA.match(l)
        if m:
            actual = m.group(1)
            out[actual] = {"efecto": None, "ficheros": [], "cliente": "", "crudo": ""}
            continue
        if actual is None:
            continue
        if l.strip() and not l[:1].isspace():   # «Blocks:», «Answer:»… cierran la lista de opciones
            actual = None
            continue
        e = _EFECTO.match(l)
        if e:
            crudo = e.group(1).strip("`:,").lower()
            out[actual].update(crudo=crudo, efecto=EFECTOS.get(crudo, "?"),
                               ficheros=[f.strip("`'\"") for f in re.split(r"[,;\s]+", e.group(2)) if f.strip("`'\"")])
            continue
        c = _CLIENTE_OP.match(l)
        if c:
            out[actual]["cliente"] = c.group(1).strip()
    return out


def efecto(bloque, letra: str) -> dict:
    """{efecto, ficheros, declarado, cliente} de la opción <letra>. Sin «efecto:» se adivina (preguntas antiguas, solo
    en el .md); en una pregunta del JSON nunca se adivina: sin efecto válido es «?» (trabajo, nunca permiso)."""
    d = efectos(bloque).get(letra.upper())
    if _es_json(bloque):
        if not d:
            return {"efecto": "?", "ficheros": [], "declarado": False, "cliente": ""}
        return {"efecto": d["efecto"] or "?", "ficheros": d["ficheros"], "declarado": bool(d["efecto"]), "cliente": d["cliente"]}
    if d and d["efecto"]:
        return {"efecto": d["efecto"], "ficheros": d["ficheros"], "declarado": True, "cliente": d["cliente"]}
    txt = next((t for l, t, _ in opciones(bloque) if l == letra.upper()), "")
    adivinado = "req-change" if pide_cambio(txt) else "ninguno" if _SIN_ACCION.search(txt) else "accion"
    return {"efecto": adivinado if txt else "?", "ficheros": [], "declarado": False, "cliente": (d or {}).get("cliente", "")}


def errores_pregunta(bloque) -> list[str]:
    """Lo que le falta a una pregunta del formato nuevo (alguna opción declara efecto, o está en el JSON: esa siempre
    se juzga, con las reglas de su esquema que importan al decidir). Las antiguas del .md no se juzgan."""
    ef = efectos(bloque)
    if not _es_json(bloque) and not any(d["efecto"] for d in ef.values()):
        return []
    errs = [] if para_cliente(bloque) else ["le falta «Para el cliente:»"]
    if _es_json(bloque):
        ops = opciones(bloque)
        if len(ops) < 2:
            errs.append("tiene menos de dos opciones")
        n_rec = sum(1 for _, _, r in ops if r)
        if n_rec != 1:
            errs.append("no marca ninguna opción como recomendada" if not n_rec else f"marca {n_rec} opciones como recomendadas")
    for l, d in ef.items():
        if not d["efecto"]:
            errs.append(f"la opción {l} no dice su efecto")
        elif d["efecto"] == "?":
            errs.append(f"la opción {l} tiene un efecto desconocido («{d['crudo']}»: vale ninguno, accion, req-change, editar-test, endurecer-test o despues)")
        elif d["efecto"] in PERMISO_TEST and not d["ficheros"]:
            errs.append(f"la opción {l} autoriza editar tests sin decir cuáles")
        elif d["efecto"] == "despues" and not d.get("fase"):
            errs.append(f"la opción {l} deja trabajo para después sin decir en qué FASE («fase»)")
        elif d["efecto"] == "ninguno" and _PROMETE.search(f"{d.get('texto', '')} {d.get('cliente', '')}"):
            errs.append(f"la opción {l} promete trabajo en otra FASE con efecto «ninguno»: usa efecto «despues» con su «fase»")
    return errs


def pendientes_fase(repo: Path, fase: str) -> list[str]:
    """Lo que respuestas anteriores dejaron para la FASE <fase>: la opción elegida con efecto «despues» y esa fase, o
    (preguntas de antes de ese efecto) con efecto «ninguno» que promete trabajo y nombra «FASE-<fase>». Una línea por
    respuesta, con la pregunta, lo elegido y lo que dice para el cliente (material-montana12 G-17: «se enseña cuando
    exista la pantalla, en la entrega 4» se perdió y la FASE-4 no volvió a REQ-F-005 AC3/AC9)."""
    out = []
    for f in sorted((Path(repo) / ".sdd").glob("questions-*.json")):
        try:
            qs = json.loads(f.read_text(encoding="utf-8")).get("preguntas") or []
        except (OSError, ValueError, AttributeError):
            continue
        for q in qs:
            letra = str((q.get("respuesta") or {}).get("letra") or "")
            o = next((x for x in q.get("opciones") or [] if str(x.get("letra")) == letra), None) if q.get("estado") == "ANSWERED" else None
            if not o:
                continue
            ef = EFECTOS.get(str(o.get("efecto") or "").strip().lower())
            txt = f"{o.get('texto') or ''} {o.get('cliente') or ''}"
            if (ef == "despues" and str(o.get("fase") or "") == str(fase)) or \
               (ef == "ninguno" and _PROMETE.search(txt) and re.search(rf"\b(?:FASE|entrega)[- ]{re.escape(str(fase))}\b", txt, re.I)):
                out.append(f"{q.get('id')}: {q.get('pregunta') or ''} → {letra}) {o.get('texto') or ''}")
    return out


# Una opción que pide cambiar los requisitos: la marca explícita del método «(req-change)» o, en preguntas escritas
# sin ella, un verbo de cambio junto a REQ/requisito/criterio («Añadir cuatro REQ con sdd-req-change», «enmendar el
# criterio…»). Elegirla y aprobar la puerta lanza un cambio (/cambio): nada cambia sin su propia puerta de requisitos.
# «(req-change)» sola, o al principio de un paréntesis más largo: «(req-change; contradice AC1…)»
_MARCA_CAMBIO = re.compile(r"\s*\(req-change\)|(?<=\()req-change[;,:]\s*", re.I)
_PIDE_CAMBIO = re.compile(
    r"sdd-req-change|\b(?:enmendar|añadir|agregar|modificar|cambiar|quitar|eliminar|deprecar|incorporar|amend|add|modify"
    r"|change|remove|deprecate)\b[^.;]{0,50}?\b(?:REQ|requisitos?|criterios?|requirements?|criteri(?:on|a))\b", re.I)
_NEGACION = re.compile(r"\b(?:no|sin|nada|ning[uú]n|nothing|without|not)\b", re.I)


def pide_cambio(texto: str) -> bool:
    # La marca explícita o nombrar sdd-req-change decide, aunque la opción empiece por «No» (club, FASE-4: «No: las
    # plazas son siempre 4 y se enmienda el enunciado de REQ-F-012 vía sdd-req-change» no lanzaba el cambio)
    if _MARCA_CAMBIO.search(texto) or re.search(r"sdd-req-change|\breq-change\b", texto, re.I):
        return True
    return bool(_PIDE_CAMBIO.search(texto)) and not _NEGACION.search(texto)


# Una opción que no pide hacer nada («Dejarlo como está», «Mantener…», «No…»)
_SIN_ACCION = re.compile(r"^\s*(?:dejar|mantener|no\b|nada|sin cambios|aceptar(?:lo)? (?:tal|como)|ratific|confirmar (?:tal|como|lo hecho)|validar lo hecho|keep|leave|do nothing|ratify)", re.I)


def respuesta(bloque, letra: str) -> str:
    """«Q-…: pregunta\nRespuesta elegida: L) texto» (sin la marca del método), o "" si la letra no es una opción."""
    txt = next((t for l, t, _ in opciones(bloque) if l == letra.upper()), "")
    if not txt:
        return ""
    qid = _qid(bloque)
    cli, op = para_cliente(bloque), efecto(bloque, letra).get("cliente") or _MARCA_CAMBIO.sub("", txt).strip()
    # con la versión para el cliente al final: la puerta del cambio que lancen estas respuestas la enseña en castellano
    return (f"{qid}: {_texto_pregunta(bloque)}\nRespuesta elegida: {letra.upper()}) "
            f"{_MARCA_CAMBIO.sub('', txt).strip()}" + (f"\nPara el cliente: {cli} → {letra.upper()}) {op}".rstrip() if cli else ""))


def peticion_cambio(bloque: str, letra: str) -> str:
    """Si la opción <letra> de la pregunta pide cambiar los requisitos, la petición para /cambio (si no, "")."""
    return respuesta(bloque, letra) if efecto(bloque, letra)["efecto"] == "req-change" else ""


def accion_respuesta(bloque: str, letra: str) -> str:
    """Si la opción elegida pide trabajo que no es cambiar requisitos (ajustar un test, editar el plan…), la respuesta
    para la etapa que la aplica (si no, ""). Con editar-test, dice qué tests autorizó la persona, y solo esos."""
    e = efecto(bloque, letra)
    if e["efecto"] not in ("accion", *PERMISO_TEST, "?"):   # «?»: un efecto mal escrito, se aplica como trabajo
        return ""
    r = respuesta(bloque, letra)
    if r and e["efecto"] == "editar-test":
        r += ("\nTests ya existentes que la persona autoriza editar (solo estos; firmado en acceptance/decisions.jsonl): "
              + ", ".join(e["ficheros"]))
    elif r and e["efecto"] == "endurecer-test":
        r += ("\nTests ya existentes que se autoriza ENDURECER (solo estos, y solo para que comprueben más: ni quitar "
              "asserts ni dejar de citar su criterio; firmado en acceptance/decisions.jsonl): " + ", ".join(e["ficheros"]))
    return r


# ── respuestas de la persona: «Q1: A, Q2: B» (lo añade el canal) frente a lo que la puerta enseñó ─────────────────
# Solo «Qn: L» o «Qn=L» con la letra en mayúscula cuentan («De Q1 a Q3 lo recomendado» no es una respuesta). Una letra
# que no es opción de esa pregunta, una pregunta que no existe o dos letras para la misma rechazan la decisión.
_PAR_Q = re.compile(r"(?<![A-Za-z0-9-])[Qq](\d{1,3})\s*[:=·]\s*([A-Z])(?![\wÀ-ÿ])")


def _letras(xs: list) -> str:
    xs = list(xs)
    return (", ".join(xs[:-1]) + " o " + xs[-1]) if len(xs) > 1 else (xs[0] if xs else "ninguna")


def bloques_preguntas(ficheros: list) -> dict:
    """{Q-id: bloque} de todas las preguntas (abiertas o no) de .sdd/questions-*: el dict del JSON si lo tiene, si no
    el texto de su bloque en el .md."""
    out = {}
    for md in _rutas_md(ficheros):
        for qid, b in preguntas_fichero(md):
            out.setdefault(qid, b)
    return out


def abiertas(ficheros: list) -> list[tuple[str, object]]:
    """[(id, bloque)] de las preguntas abiertas en el orden de los botones Q1, Q2…: lo usan puerta.sh (las preguntas
    que congela la puerta) y el texto de la puerta, así los dos numeran igual."""
    return [(qid, b) for md in _rutas_md(ficheros) for qid, b in preguntas_fichero(md) if _abierta(b)]


def preguntas_json(ficheros: list) -> list[dict]:
    """Las preguntas abiertas como datos para la puerta: [{n, id, opciones, recomendada, efectos, cliente}]."""
    return [{"n": n, "id": qid, **opciones_json(b)} for n, (qid, b) in enumerate(abiertas(ficheros), 1)]


def cerrar_preguntas_huecos(ficheros: list, hoy: str, huecos: list[str]) -> int:
    """Las preguntas abiertas del implementador sobre tareas [PLAN GAP] que la etapa huecos ya completó: las cierra el
    arnés (no el ejecutor), solo las del implementador y solo si su cabecera nombra una de esas tareas. Devuelve
    cuántas cerró."""
    n = 0
    def linea(cab: str) -> str:
        return (f"las tareas [PLAN GAP] {', '.join(h for h in huecos if h in cab)} se completaron con las respuestas "
                "aprobadas en la puerta del plan")
    for md in _rutas_md(ficheros):
        bl = preguntas_fichero(md)
        del_json = {qid for qid, b in bl if _es_json(b)}
        t = _leer(md)
        def cerrar(m):
            nonlocal n
            b = m.group(0); cab = b.split("\n", 1)[0]
            if b.split()[1] in del_json or "skill=sdd-task-implementer" not in cab or not any(h in cab for h in huecos):
                return b
            n += 1
            nueva = f"Answer: resuelta por el arnés ({hoy}): {linea(cab)}"
            b = b.replace("[OPEN]", "[ANSWERED]", 1)
            if re.search(r"^Answer:[ \t]*$", b, re.M):
                return re.sub(r"^Answer:[ \t]*$", nueva, b, count=1, flags=re.M)
            cuerpo = b.rstrip("\n")
            return cuerpo + "\n" + nueva + b[len(cuerpo):]
        nuevo = re.sub(r"^## Q-[^\n]*\[OPEN\].*?(?=^## |\Z)", cerrar, t, flags=re.M | re.S) if t else t
        if nuevo != t:
            _escribir_atomico(md, nuevo)
        for qid, b in preguntas_fichero(md):
            cab = f"{qid} skill={b.get('skill', '')} context={b.get('contexto', '')}" if _es_json(b) else ""
            if _es_json(b) and b.get("estado") == "OPEN" and b.get("skill") == "sdd-task-implementer" and any(h in cab for h in huecos):
                _responder_json(b, "resuelta por", "el arnés", hoy, texto=linea(cab))
                n += 1
    return n


def preguntas_de(puerta: dict, ficheros: list) -> list[dict]:
    """[{n, id, opciones, recomendada, efectos, bloque}]: las que enseñó la puerta (su número es el del botón Q) o, si la
    puerta no las guardó, las abiertas de los ficheros en orden."""
    bloques = bloques_preguntas(ficheros)
    qs = []
    if puerta.get("preguntas"):
        for q in puerta["preguntas"]:
            b = bloques.get(q.get("id"), "")
            vista = {k: v for k, v in q.items() if k in ("opciones", "recomendada", "efectos") and v}
            qs.append({**(opciones_json(b) if b else {}), **vista, "n": int(q["n"]), "id": q.get("id"), "bloque": b})
    else:
        n = 0
        for qid, b in bloques.items():
            if b.get("estado") == "OPEN" if _es_json(b) else re.match(r"^## Q-\S+\s+\[OPEN\]", b):
                n += 1
                qs.append({**opciones_json(b), "n": n, "id": qid, "bloque": b})
    return qs


def _pares_marcados(marcadas) -> list[tuple[str, str]]:
    """[(n, letra)] del campo «respuestas» de la decisión ({"1": "B"}): lo que la persona marcó en los botones Q, sin
    pasar por el texto libre. Una clave que no es un número sale como «Q0» (una pregunta que no existe) y una letra que
    no es opción, tal cual: las dos rechazan la decisión en vez de ignorarse."""
    out = []
    for k, v in sorted((marcadas or {}).items(), key=lambda kv: (len(str(kv[0])), str(kv[0]))):
        if v in (None, ""):
            continue
        out.append((str(k) if str(k).isdigit() else "0", str(v)))
    return out


def elegidas(texto: str, qs: list[dict], marcadas: dict | None = None) -> tuple[dict, list[str]]:
    """({n: letra}, errores) de lo que marcó la persona frente a las preguntas de la puerta: el campo «respuestas» de la
    decisión ({"1": "A"}) y, por las decisiones anteriores a ese campo o lo escrito a mano, «Q1: A, Q2: B» en el texto.
    Las dos fuentes se validan igual: una letra que no es opción, una pregunta que no existe o dos letras distintas para
    la misma pregunta (aunque vengan una de cada sitio) rechazan la decisión."""
    por_n = {int(q["n"]): q for q in qs}
    out, errs = {}, []
    for n, l in _pares_marcados(marcadas) + _PAR_Q.findall(texto or ""):
        n = int(n)
        q = por_n.get(n)
        if q is None:
            errs.append(f"Q{n} no existe (la puerta tenía {_plural(len(por_n), 'pregunta', 'preguntas')})")
        elif l not in (q.get("opciones") or []):
            errs.append(f"Q{n}: «{l}» no es una de sus opciones ({_letras(q.get('opciones') or [])})")
        elif n in out and out[n] != l:
            errs.append(f"Q{n} tiene dos respuestas distintas ({out[n]} y {l})")
        else:
            out[n] = l
    return out, errs


def plan_respuestas(puerta: dict, ficheros: list, texto: str, verbo: str,
                    marcadas: dict | None = None) -> tuple[list[dict], list[str], str]:
    """(respuestas [{q, letra, como, efecto}], errores, modo). Con respuestas marcadas (el campo de la decisión o «Qn: L»
    en el texto), esas; si no, aceptar, dar conformidad o responder contestan todas con la recomendada (como enseña la
    puerta: «si te vale, no toques nada»)."""
    qs = preguntas_de(puerta, ficheros)
    el, errs = elegidas(texto, qs, marcadas)
    if el:
        modo = "elegidas"
        res = [{"q": q, "letra": el[q["n"]], "como": "elegida por"} for q in qs if q["n"] in el]
        # Al aceptar, las que no se tocaron valen con su recomendada, que es lo que la puerta enseñaba marcado (taller2:
        # aprobar con Q1 cambiada dejaba Q2 sin contestar y la puerta siguiente la volvía a preguntar)
        if verbo in ("acepto", "observaciones", "conforme", "respondo"):
            res += [{"q": q, "letra": q["recomendada"], "como": "opción recomendada, aceptada por"}
                    for q in qs if q["n"] not in el and q.get("recomendada")]
    elif verbo in ("acepto", "observaciones", "conforme", "respondo") or (
            verbo == "rechazo" and puerta.get("tipo") in ("fase", "entrega")):
        # (en una FASE o entrega bloqueada rechazar es la única salida: sus preguntas se contestan al rechazar, con la
        # recomendada si no se marcó otra; pero esa recomendada no autoriza editar tests: ver aplicar_respuestas)
        modo = "recomendada"
        res = [{"q": q, "letra": q.get("recomendada") or "", "como": "opción recomendada, aceptada por"} for q in qs]
        res = [r for r in res if r["letra"]]
    else:
        modo, res = "", []
    for r in res:
        b = r["q"].get("bloque") or ""
        vista = (r["q"].get("efectos") or {}).get(r["letra"])
        # sin el bloque (la pregunta ya no está en .sdd/) no hay nada que escribir ni que lanzar: vale lo que vio la puerta
        r["efecto"] = efecto(b, r["letra"]) if b else {"efecto": "ninguno", "ficheros": [], **(vista or {})}
        r["autoriza"] = autoriza_test(r, verbo)
        # Invariante: una pregunta solo se da por contestada si su efecto se va a cumplir. Un permiso de test que esta
        # decisión no concede la deja ABIERTA (antes quedaba ANSWERED, el feedback decía «firmado» y el implementador
        # no podía ni editar ni volver a preguntar: material-montana5, M5-12, 89 min parada)
        r["estado"] = "OPEN" if r["autoriza"] is False else "ANSWERED"
    return res, errs, modo


VERBOS_ACEPTAN = ("acepto", "observaciones", "respondo", "conforme")


def autoriza_test(r: dict, verbo: str):
    """None si la respuesta no toca tests; True/False si concede el permiso que declara su opción. La ÚNICA regla:
    - marcada por la persona en su botón Q: sí;
    - endurecer-test (el test comprueba más, nunca menos): sí con cualquier verbo que conteste, también al rechazar
      (la puerta lo anuncia y hasta Jev puede autorizarlo);
    - editar-test sin marcar: solo al aceptar, dar conformidad o responder, viendo «esto lanzará: ✏️ autoriza editar».
    Sin ficheros no hay permiso que conceder."""
    e = r.get("efecto") or {}
    if e.get("efecto") not in PERMISO_TEST:
        return None
    if not e.get("ficheros"):
        return False
    if r.get("como") == "elegida por" or e["efecto"] == "endurecer-test":
        return True
    return verbo in VERBOS_ACEPTAN


def validar_respuestas(puerta: dict, ficheros: list, texto: str, verbo: str, persona: bool,
                       marcadas: dict | None = None) -> list[str]:
    """Lo que hace inválida una decisión antes de firmar nada: letras que no existen y permisos que no caben."""
    res, errs, _ = plan_respuestas(puerta, ficheros, texto, verbo, marcadas)
    for r in res:
        e, qn = r["efecto"], f"Q{r['q']['n']} ({r['q'].get('id')})"
        if e.get("efecto") == "endurecer-test" and not e.get("ficheros"):
            errs.append(f"{qn}: la opción {r['letra']} autoriza endurecer tests sin decir cuáles")
        if e.get("efecto") == "editar-test":
            if not persona:
                errs.append(f"{qn}: editar un test que ya existía lo autoriza una persona, no Jev (art. 12)")
            elif not e.get("ficheros"):
                errs.append(f"{qn}: la opción {r['letra']} autoriza editar tests sin decir cuáles")
        # Un efecto desconocido («efecto: --adversarial …», texto libre) ya sale en la puerta como «⚠️ Pregunta mal
        # escrita» y se trata como trabajo (accion): nunca autoriza editar un test, que exige «editar-test <ficheros>».
        # Antes rechazaba la decisión entera, aunque fuera descartar impugnaciones (taller, entrega: la puerta en error)
    return errs


def aplicar_respuestas(puerta: dict, ficheros: list, texto: str, verbo: str, quien: str, hoy: str,
                       marcadas: dict | None = None) -> dict:
    """Escribe la respuesta de cada pregunta contestada y devuelve {peticiones, por_aplicar, autorizaciones}. Las del
    JSON, con `sdd questions answer` (atómico, valida y regenera la vista); las antiguas (solo en el .md), «Answer: L —
    …» en su bloque, como siempre, pero también con escritura atómica."""
    res, errs, _ = plan_respuestas(puerta, ficheros, texto, verbo, marcadas)
    if errs:
        raise ValueError("; ".join(errs))
    out = {"peticiones": [], "por_aplicar": [], "autorizaciones": [], "abiertas": []}
    out["abiertas"] = [r["q"]["id"] for r in res if r["estado"] == "OPEN"]
    por_id = {r["q"]["id"]: r for r in res if r["estado"] == "ANSWERED"}   # las que quedan abiertas no se escriben

    def anotar(b, r) -> None:
        letra = r["letra"]
        pet, acc = peticion_cambio(b, letra), accion_respuesta(b, letra)
        if pet:
            out["peticiones"].append(pet)
        if acc:
            out["por_aplicar"].append(acc)
        e = efecto(b, letra)
        # El permiso lo decide autoriza_test (la misma regla que deja la pregunta abierta si no lo concede)
        if autoriza_test({**r, "efecto": e}, verbo):
            op = next((x for l, x, _ in opciones(b) if l == letra), "")
            out["autorizaciones"].append({"pregunta": _qid(b), "letra": letra, "ficheros": e["ficheros"],
                                          "endurecer": e["efecto"] == "endurecer-test",
                                          "motivo": _corta(f"{_texto_pregunta(b)} → {letra}) {op}", 560)})

    for md in _rutas_md(ficheros):
        del_json = {qid for qid, b in preguntas_fichero(md) if _es_json(b)}
        t = _leer(md)
        def contestar(m):
            b = m.group(0)
            r = por_id.get(b.split()[1])
            if not r or b.split()[1] in del_json:   # la de un JSON no se escribe en su vista: abajo, en el JSON
                return b
            letra = r["letra"]
            anotar(b, r)
            b = b.replace("[OPEN]", "[ANSWERED]", 1)
            linea = f"Answer: {letra} — {r['como']} {quien} ({hoy})"
            if re.search(r"^Answer:[ \t]*$", b, re.M):   # [ \t]: no comerse los saltos de línea que separan preguntas
                return re.sub(r"^Answer:[ \t]*$", linea, b, count=1, flags=re.M)
            cuerpo = b.rstrip("\n")                       # sin línea Answer: se añade, conservando la separación
            return cuerpo + "\n" + linea + b[len(cuerpo):] if b[len(cuerpo):] else cuerpo + "\n" + linea + "\n"
        nuevo = re.sub(r"^## Q-[^\n]*\[OPEN\].*?(?=^## |\Z)", contestar, t, flags=re.M | re.S) if t else t
        if nuevo != t:
            _escribir_atomico(md, nuevo)
        # Las del JSON, después: la CLI regenera la vista conservando tal cual las antiguas que se acaban de contestar
        for qid, b in preguntas_fichero(md):
            r = por_id.get(qid)
            if r and _es_json(b) and b.get("estado") == "OPEN":
                anotar(b, r)
                _responder_json(b, r["como"], quien, hoy, letra=r["letra"])
    return out


def lineas_respuestas(puerta: dict, ficheros: list, texto: str, marcadas: dict | None = None) -> list[str]:
    """«Qn (Q-id): pregunta → elegida L: texto» de lo que la persona eligió (para el feedback de un rechazo)."""
    res, _, _ = plan_respuestas(puerta, ficheros, texto, "rechazo", marcadas)
    out = []
    for r in res:
        b = r["q"].get("bloque") or ""
        if r["estado"] == "OPEN":   # no se contestó: el implementador no debe actuar como si estuviera decidida
            out.append(f"Q{r['q']['n']} ({r['q'].get('id', '?')}) sigue ABIERTA: editar ese test lo autoriza una persona "
                       f"marcando su opción en el botón Q (o al aceptar la puerta)")
            continue
        op = next((x for l, x, _ in opciones(b) if l == r["letra"]), "?")
        out.append(f"Q{r['q']['n']} ({r['q'].get('id', '?')}): {_texto_pregunta(b)} → elegida {r['letra']}: {op}")
    return out


def _efecto_txt(e: dict) -> str:
    if e.get("efecto") == "editar-test":
        return "✏️ autoriza editar " + (", ".join(e.get("ficheros") or []) or "tests sin decir cuáles")
    if e.get("efecto") == "endurecer-test":
        return "🔩 autoriza endurecer " + (", ".join(e.get("ficheros") or []) or "tests sin decir cuáles")
    return {"accion": "🛠 lanza trabajo", "req-change": "📝 abre un cambio de requisitos", "?": "❔ efecto desconocido"}.get(e.get("efecto"), "")


# Puertas en las que una respuesta que pide cambiar los requisitos NO reabre los requisitos: queda anotada para la
# siguiente entrega (lib/transiciones.json, «respuestas: aplazar» de su verbo de aprobar; tests/transiciones.sh
# comprueba que coinciden)
TIPOS_APLAZAN = ("plan", "fase", "preguntas")
APLAZA_TXT = "📌 queda anotado para la siguiente entrega (los requisitos aprobados no se reabren a mitad de camino)"

LANZARA_DEFECTO = "👉 Si firmas sin tocar los botones Q, esto lanzará: "
LANZARA_MARCADO = "👉 Con lo que has marcado en los botones Q, firmar lanzará: "


def _lanzara(elegidas: list[tuple[int, dict]], marcado: bool = False, aplaza: bool = False) -> str:
    """La línea «👉 … esto lanzará: …» de [(n, efecto de la opción elegida)]. Con «aplaza», un req-change no abre un
    cambio: se anota para la siguiente entrega (lo que hará el notario en esas puertas)."""
    lanza = {"accion": [], "req-change": [], "ninguno": [], "?": []}
    tests_aut, tests_end = [], []
    for n, e in elegidas:
        ef = e.get("efecto") or "ninguno"
        if ef == "editar-test":
            tests_aut += [f"{x} (Q{n})" for x in e.get("ficheros") or []] or [f"tests sin decir cuáles (Q{n})"]
        elif ef == "endurecer-test":
            tests_end += [f"{x} (Q{n})" for x in e.get("ficheros") or []] or [f"tests sin decir cuáles (Q{n})"]
        else:
            lanza.setdefault(ef, []).append(f"Q{n}")
    partes = [f"🛠 lanza trabajo: {', '.join(lanza['accion'])}" if lanza["accion"] else "",
              ((f"{APLAZA_TXT}: " if aplaza else "📝 abre un cambio de requisitos (antes de seguir te llega su puerta): ")
               + ", ".join(lanza["req-change"]) if lanza["req-change"] else ""),
              f"✏️ autoriza editar tests que ya existían: {', '.join(tests_aut)}" if tests_aut else "",
              f"🔩 autoriza endurecer tests que ya existían: {', '.join(tests_end)}" if tests_end else "",
              f"❔ efecto desconocido: {', '.join(lanza['?'])}" if lanza["?"] else "",
              f"sin más efecto: {', '.join(lanza['ninguno'])}" if lanza["ninguno"] else ""]
    return (LANZARA_MARCADO if marcado else LANZARA_DEFECTO) + " · ".join(x for x in partes if x) + "."


def resumen_lanzara(puerta: dict, elecciones: dict) -> str:
    """Qué lanzará firmar la puerta con las opciones marcadas en los botones Q ({n: letra}; la que falte, la
    recomendada), con los efectos que la puerta guardó de cada opción. "" si la puerta no tiene preguntas con efectos.
    Función pura: la usan Telegram y el panel para reescribir esa línea al pulsar un botón Q."""
    qs = [q for q in puerta.get("preguntas") or [] if q.get("efectos")]
    if not qs:
        return ""
    elecciones = {str(k): v for k, v in (elecciones or {}).items() if v}
    elegidas, marcado = [], False
    for q in sorted(qs, key=lambda q: int(q["n"])):
        rec = q.get("recomendada") or ""
        letra = elecciones.get(str(q["n"])) or rec
        marcado = marcado or letra != rec
        e = (q.get("efectos") or {}).get(letra)
        if e:
            elegidas.append((int(q["n"]), e))
    return _lanzara(elegidas, marcado, puerta.get("tipo") in TIPOS_APLAZAN) if elegidas else ""


def texto_con_lanzara(puerta: dict, elecciones: dict) -> str:
    """El texto de la puerta con la línea «esto lanzará» recalculada para las opciones marcadas."""
    texto = puerta.get("texto") or ""
    nueva = resumen_lanzara(puerta, elecciones)
    if not nueva:
        return texto
    return re.sub(r"^(?:" + re.escape(LANZARA_DEFECTO) + "|" + re.escape(LANZARA_MARCADO) + r").*$",
                  lambda _: nueva, texto, count=1, flags=re.M)


def preguntas(ficheros: list[Path], tipo: str = "") -> str:
    """Las preguntas abiertas, numeradas como los botones Q1, Q2…, con la recomendada marcada. Cada una con su frase
    «Para el cliente» delante y lo técnico plegado en una línea; cada opción dice qué lanza (su efecto); al final, qué
    lanzará firmar sin tocar nada (club: un plan firmó 21 recomendadas de golpe sin ver que tres lanzaban trabajo)."""
    bloques, recomendadas = [], []
    try:
        todas = abiertas(ficheros)
    except ValueError as e:   # un questions-*.json ilegible: se dice (puerta.sh además deja la puerta sin botones Q)
        return f"\n\n⚠️ No se pudieron leer las preguntas: {e}"
    for _, b in todas:
        n = len(bloques) + 1   # mismo número que el botón Q (puerta.sh numera con abiertas() también)
        tecnica = _texto_pregunta(b) or (b.split("\n", 1)[0].lstrip("# ").strip() if not _es_json(b) else _qid(b))
        cli = para_cliente(b)
        lineas = [f"{n}. {cli}", f"   🔧 Detalle técnico: {_corta(tecnica, 160)}"] if cli else [f"{n}. {tecnica}"]
        ops = opciones(b)
        # Sin marca de recomendada, la primera: lo mismo que los botones Q y el notario (opciones_json)
        if ops and not any(r for _, _, r in ops):
            ops = [(l, t, i == 0) for i, (l, t, _) in enumerate(ops)]
        for letra, txt, rec in ops:
            e = efecto(b, letra)
            marca = _efecto_txt(e)
            if e.get("efecto") == "req-change" and tipo in TIPOS_APLAZAN:
                marca = "📌 se anota para la siguiente entrega"
            lineas.append(f"   {letra}) {e.get('cliente') or _MARCA_CAMBIO.sub('', txt).strip()}{'  ⭐ recomendada' if rec else ''}"
                          + (f"  ({marca})" if marca else ""))
            if rec:
                recomendadas.append((n, e))
        errs = errores_pregunta(b)
        if errs:
            lineas.append("   ⚠️ Pregunta mal escrita: " + "; ".join(errs))
        bloques.append("\n".join(lineas))
    if not bloques:
        return ""
    resumen = _lanzara(recomendadas, aplaza=tipo in TIPOS_APLAZAN)
    return ("\n\n❓ Antes, " + ("una pregunta" if len(bloques) == 1 else f"{len(bloques)} preguntas")
            + " (la recomendada ya está marcada en los botones Q):\n\n" + "\n\n".join(bloques) + "\n\n" + resumen)


def normalizar_preguntas(repo: Path) -> int:
    """Las preguntas que una etapa escribió sin la cabecera del método («Q-x-001 [OPEN]» en vez de «## Q-x-001 [OPEN]») o
    con un número repetido: se les pone la cabecera y se renumeran, para que las vean las puertas y el notario (club:
    14 preguntas del implementador sin «## » se acumularon desde la FASE-0 sin llegar a nadie). Devuelve cuántos ficheros tocó."""
    n = 0
    cab = re.compile(r"^(?:## )?(Q-[A-Za-z][\w-]*-)(\d{3})(\s+\[(?:OPEN|ANSWERED)\])", re.M)
    for f in sorted((repo / ".sdd").glob("questions-*.md")):
        t = _leer(f)
        maximo: dict = {}
        for m in cab.finditer(t):
            maximo[m.group(1)] = max(maximo.get(m.group(1), 0), int(m.group(2)))
        vistos = set()
        def poner(m):
            pre, num = m.group(1), m.group(2)
            if pre + num in vistos:
                maximo[pre] += 1
                num = f"{maximo[pre]:03d}"
            vistos.add(pre + num)
            return f"## {pre}{num}{m.group(3)}"
        nuevo = cab.sub(poner, t)
        if nuevo != t:
            _escribir_atomico(f, nuevo); n += 1
    return n


def _cli_respuestas(argv: list) -> int:
    """respuestas <validar|distintas|aplicar|lineas> --puerta P --texto T [--respuestas JSON] --verbo V [--persona 0|1]
    [--quien Q --hoy D --salida F] <ficheros questions-*.md…>  (lo usa el notario: el parseo de respuestas vive aquí y no
    en firmar.sh). --respuestas: el campo «respuestas» de la decisión ({"1": "B"}, lo que la persona marcó)."""
    import argparse
    ap = argparse.ArgumentParser(prog="hsdd_textos.py respuestas")
    ap.add_argument("accion", choices=["validar", "distintas", "aplicar", "lineas"])
    ap.add_argument("--puerta", required=True); ap.add_argument("--texto", default=""); ap.add_argument("--verbo", default="")
    ap.add_argument("--respuestas", default="", help="JSON {n: letra} con lo que marcó la persona")
    ap.add_argument("--persona", type=int, default=1); ap.add_argument("--quien", default=""); ap.add_argument("--hoy", default="")
    ap.add_argument("--salida", default="", help="aplicar: JSON {peticiones, por_aplicar, autorizaciones}")
    ap.add_argument("ficheros", nargs="*")
    a = ap.parse_intermixed_args(argv)
    puerta = json.loads(_leer(Path(a.puerta)) or "{}")
    fs = [f for f in a.ficheros if not f.endswith(("*.md", "*.json")) and Path(f).exists()]
    try:
        marcadas = json.loads(a.respuestas) if a.respuestas else {}
    except ValueError:
        marcadas = None
    if not isinstance(marcadas, dict):   # un campo que no es {n: letra}: no se adivina, se rechaza la decisión
        print("el campo «respuestas» de la decisión no es {pregunta: letra}", file=sys.stderr)
        return 1
    try:   # ValueError: respuestas que no valen, o un questions-*.json ilegible (no se firma sobre lo que no se leyó)
        if a.accion == "validar":
            errs = validar_respuestas(puerta, fs, a.texto, a.verbo, bool(a.persona), marcadas)
            for e in errs:
                print(e, file=sys.stderr)
            return 1 if errs else 0
        if a.accion == "distintas":   # respuestas distintas de la recomendada: «Q-id = L; …»
            res, _, modo = plan_respuestas(puerta, fs, a.texto, a.verbo, marcadas)
            # solo las que piden trabajo sobre el texto firmado (el efecto que la puerta enseñó): «ninguno» solo se
            # registra y «req-change» ya lanza su propio cambio (material-montana: un «Conforme» con una respuesta sin efecto se volvía «cambios» del plan)
            print("; ".join(f"{r['q']['id']} = {r['letra']}" for r in res if modo == "elegidas" and r["letra"] != r["q"].get("recomendada")
                            and ((r["q"].get("efectos") or {}).get(r["letra"]) or {}).get("efecto") not in ("ninguno", "req-change")))
            return 0
        if a.accion == "lineas":
            print("\n".join(lineas_respuestas(puerta, fs, a.texto, marcadas)))
            return 0
        out = aplicar_respuestas(puerta, fs, a.texto, a.verbo, a.quien, a.hoy, marcadas)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if a.salida:
        Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
        Path(a.salida).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["normalizar-preguntas"]:   # normalizar-preguntas <repo>
        print(normalizar_preguntas(Path(sys.argv[2]))); sys.exit(0)
    if sys.argv[1:2] == ["respuestas"]:
        sys.exit(_cli_respuestas(sys.argv[2:]))
    if sys.argv[1:2] == ["jev-requisitos"]:   # jev-requisitos <repo>  (puerta.sh, antes del texto de la puerta de requisitos)
        print(json.dumps(jev_requisitos(Path(sys.argv[2])), ensure_ascii=False)); sys.exit(0)
    if sys.argv[1:2] == ["aclaraciones"]:     # aclaraciones <repo> <fase> <texto> <por>  (firmar.sh, al rechazar una FASE)
        print(len(registrar_aclaraciones(Path(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]))); sys.exit(0)
    if sys.argv[1:2] == ["pendientes-fase"]:   # pendientes-fase <repo> <fase>  (etapa.sh, implementar)
        print("\n".join(pendientes_fase(Path(sys.argv[2]), sys.argv[3])))
        sys.exit(0)
    if sys.argv[1:2] == ["bloque-aclaraciones"]:   # bloque-aclaraciones <repo> <fase>  (etapa.sh, la ronda adversarial)
        print(bloque_aclaraciones(Path(sys.argv[2]), sys.argv[3])); sys.exit(0)
    if sys.argv[1:2] == ["blockers"]:   # blockers <repo> [fase] [--todos]  (puerta.sh, firmar.sh): los BLOCKER abiertos, en JSON
        _a = [x for x in sys.argv[2:] if x != "--todos"]
        print(json.dumps(blockers(Path(_a[0]), _a[1] if len(_a) > 1 else None, "--todos" in sys.argv), ensure_ascii=False)); sys.exit(0)
    if sys.argv[1:2] == ["bloque-blockers"]:   # bloque-blockers <repo> <fase>  (etapa.sh, la ronda adversarial de aceptar)
        print(bloque_blockers_prompt(Path(sys.argv[2]), sys.argv[3])); sys.exit(0)
    if sys.argv[1:2] == ["jev-narracion"]:    # jev-narracion <repo> <fase>  (puerta.sh, puerta de FASE con vídeo)
        print(json.dumps(jev_narracion(Path(sys.argv[2]), sys.argv[3]), ensure_ascii=False)); sys.exit(0)
    if sys.argv[1:2] == ["preguntas-json"]:   # preguntas-json <ficheros questions-*.md|json…>  (puerta.sh: los botones Q)
        print(json.dumps(preguntas_json(sys.argv[2:]), ensure_ascii=False)); sys.exit(0)
    if sys.argv[1:2] == ["cerrar-huecos"]:    # cerrar-huecos <hoy> "<TASK-…>" <ficheros…>  (etapa.sh huecos)
        print(cerrar_preguntas_huecos(sys.argv[4:], sys.argv[2], sys.argv[3].split())); sys.exit(0)
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["puerta"]); ap.add_argument("tipo"); ap.add_argument("repo")
    ap.add_argument("--proyecto", default=""); ap.add_argument("--fase", default="")
    ap.add_argument("--gate-md", default=""); ap.add_argument("--rc", type=int, default=0)
    ap.add_argument("--tests-editados", type=int, default=0); ap.add_argument("--video", type=int, default=0)
    ap.add_argument("--capturas", type=int, default=0); ap.add_argument("--version", default="")
    ap.add_argument("--cambio", default=""); ap.add_argument("--anadidos", default=""); ap.add_argument("--quitados", default="")
    ap.add_argument("--partida", default="", help="requisitos de partida (fichero), si la persona los trajo casi listos")
    ap.add_argument("--diseno", type=int, default=0); ap.add_argument("--parcial", default=""); ap.add_argument("--adopcion", type=int, default=0); ap.add_argument("--fases-aceptadas", default="")
    ap.add_argument("--hallazgos", default=""); ap.add_argument("--opciones-ruta", default=""); ap.add_argument("--fallo", default="")
    ap.add_argument("--unica", type=int, default=0); ap.add_argument("--revisar", default="")
    ap.add_argument("--impugnaciones", default="", help="fichero JSON con las impugnaciones abiertas (gate 4)")
    if sys.argv[1:2] == ["revisar"]:   # revisar <repo>  (gate --json por stdin) → {"revisar": [...], "solo": bool}
        print(json.dumps(revisar(Path(sys.argv[2]), json.loads(sys.stdin.read() or "{}")), ensure_ascii=False)); sys.exit(0)
    a = ap.parse_args()
    rev = json.loads(_leer(Path(a.revisar)) or "null") if a.revisar else None
    imp = json.loads(_leer(Path(a.impugnaciones)) or "[]") if a.impugnaciones else None
    repo = Path(a.repo)
    proyecto = a.proyecto or repo.name
    md = _leer(Path(a.gate_md)) if a.gate_md else ""
    if a.tipo == "requisitos":
        cambio = None
        if a.cambio:
            pet = " ".join(l[1:].strip() for l in _leer(repo / "intent" / f"{a.cambio}.md").splitlines() if l.startswith(">"))
            cambio = {"id": a.cambio, "peticion": pet, "anadidos": a.anadidos.split(), "quitados": [q for q in a.quitados.split("|") if q]}
        r = puerta_requisitos(repo, proyecto, a.version, cambio, bool(a.adopcion), _leer(Path(a.partida)) if a.partida else "")
    elif a.tipo == "ruta":
        r = puerta_ruta(repo, proyecto, json.loads(_leer(Path(a.opciones_ruta)) or "[]") if a.opciones_ruta else None)
    elif a.tipo == "plan":
        r = puerta_plan(repo, proyecto)
    elif a.tipo == "fase":
        r = puerta_fase(repo, proyecto, a.fase, md, a.rc, a.tests_editados, bool(a.video), a.capturas, rev, imp)
    elif a.tipo == "entrega":
        r = puerta_entrega(repo, proyecto, md, a.rc, a.fases_aceptadas.split(), bool(a.unica), bool(a.video), a.capturas,
                           a.tests_editados, rev, imp, a.parcial.split() or None)
    elif a.tipo == "preguntas":
        r = puerta_preguntas(proyecto, a.fase, bool(a.diseno))
    elif a.tipo == "mantenimiento":
        r = puerta_mantenimiento(proyecto, json.loads(_leer(Path(a.hallazgos)) or "[]"))
    elif a.tipo == "fallo":
        r = puerta_fallo(proyecto, json.loads(_leer(Path(a.fallo)) or "{}") if a.fallo else {})
    else:
        sys.exit(f"tipo de puerta desconocido: {a.tipo}")
    r["texto"] += preguntas(ficheros_preguntas(repo), a.tipo)
    print(json.dumps(r, ensure_ascii=False))
