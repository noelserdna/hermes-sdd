#!/usr/bin/env python3
"""¿Lo que se entrega es lo que se pidió? Comprobaciones deterministas (sin LLM) de la fidelidad entre requisitos,
tests y evidencias, y de que los tests no se cambian para que todo encaje.

    hsdd_fidelidad.py todo <repo> [--json]          las cinco comprobaciones
    hsdd_fidelidad.py congelados|vinculos|capturas|coherencia <repo> [--json]
    hsdd_fidelidad.py rojo <repo> --fase N [--base REF] [--json]
    hsdd_fidelidad.py logica <repo> --fase N [--base REF] [--minutos M] [--json]   (M: 10 por omisión, HSDD_MUT_LOGICA_MIN)

  congelados   tests, helpers, fixtures y configuraciones de tests que existían al aceptar una FASE (tag
               fase-N-accepted) y se cambiaron después: cada cambio necesita una autorización firmada por el notario
               (registro test-edit de acceptance/decisions.jsonl que nombra ese fichero, de una persona, no Jev);
               además se buscan señales de debilitamiento (aserciones quitadas o relajadas, .skip/.only, testIgnore,
               return temprano, catch vacío, reintentos, plazos…)
  vinculos     cada test que cita un criterio (por su escenario o por «REQ-… ACn») tiene que contener sus textos exactos
               «…»: si le faltan los del THEN, cita el criterio sin comprobarlo
  capturas     cada captura de un criterio enseña lo que su línea «Se ve:» promete: primero lo que el test comprobó en
               pantalla (el JSON del helper junto al PNG), después el OCR (Vision de macOS) como segunda opinión; sin
               «Se ve:», los textos «…» de su THEN; sin nada comprobable, «captura sin comprobar»
  lint_capturas  `sdd lint --captures` (captura tras API, captura de un test que no cita el criterio, ids que no existen)
  coherencia   ejemplos que contradicen lo que dicen de sí mismos («x» (8 caracteres), «jueves 2026-11-12») y
               referencias a escenarios o requisitos que ya no existen

La fuente de verdad de criterios, tests y capturas es `sdd accept --json` del método.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

AQUI = Path(__file__).resolve().parent
SDD = AQUI.parent.parent / "metodo" / "scripts" / "sdd.mjs"
OCR_SWIFT = AQUI / "ocr.swift"
HOME = Path(os.environ.get("HERMES_SDD_HOME", Path.home() / ".hermes" / "hermes-sdd"))


def git(repo: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True).stdout


def aceptacion(repo: Path, fase: str | None = None) -> dict:
    out = subprocess.run(["node", str(SDD), "accept", "--json", *(["--fase", str(fase)] if fase else [])],
                         cwd=repo, capture_output=True, text=True).stdout
    try:
        return json.loads(out or "{}")
    except json.JSONDecodeError:
        return {}


def norm(t: str) -> str:
    """Para comparar textos de criterios con código u OCR: sin tildes ni mayúsculas, guiones y comillas unificados."""
    t = t.replace("°", "º").replace("ª", "º")   # el OCR lee «2ºB» como «2°B»; antes de NFKD, que convierte «º» en «o»
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("º", "o").replace("–", "-").replace("—", "-").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", t).strip().lower()


def literales(texto: str) -> list[str]:
    """Textos exactos de un criterio: entre «…», “…” o "…" (los criterios en inglés del club usan comillas rectas)."""
    xs = re.findall(r"«([^»]+)»", texto) + re.findall(r"“([^”]+)”", texto) + re.findall(r'"([^"]+)"', texto)
    vistos, out = set(), []
    for x in (x.strip() for x in xs):
        if x and x not in vistos:
            vistos.add(x); out.append(x)
    return out


# Desde dónde un criterio dice lo que se VE (en castellano o en inglés)
VERBOS_VER = (r"\b(ve|ven|ver|vea|muestra|muestran|aparece|aparecen|mensaje|etiqueta|figura|lee|leen|pone|"
              r"sees|see|shows|show|displays|display|message|label|appears|appear|reads|lists|listed|row)\b")


def partes(texto: str) -> tuple[str, str]:
    """(GIVEN+WHEN, THEN) de un criterio (THEN o ENTONCES)."""
    m = re.search(r"\b(?:THEN|ENTONCES)\b", texto)
    return (texto[:m.start()], texto[m.end():]) if m else (texto, "")


_NO_PLURAL = {"más", "menos", "dos", "tres", "seis", "antes", "después", "mes", "lunes", "martes", "miércoles", "jueves",
              "viernes", "es", "has", "pues", "tras", "atrás"}


def plural_tras_hueco(t: str) -> str:
    """Una palabra en plural justo tras un {hueco} concuerda con él, como «(s)»/«(es)» (la convención que un criterio
    puede escribir a mano): «({n} días de retraso)» → «({n} día(s) de retraso)», «{n} unidades» → «{n} unidad(es)»
    (material-montana10: el cliente pidió «1 día» y la fidelidad seguía exigiendo «días»). Igual que pluralAfterSlot
    de metodo/scripts/sdd-jev.mjs."""
    def f(m):
        hueco, w = m.group(1), m.group(2)
        if w.lower() in _NO_PLURAL:
            return m.group(0)
        if w.lower().endswith("es") and re.search(r"[dlnrzjy]$", w[:-2], re.I):
            return f"{hueco}{w[:-2]}(es)"
        return f"{hueco}{w[:-1]}(s)"
    return re.sub(r"(\{[^{}]+\}\s+)([^\W\d_]+s)(?![^\W\d_]|\()", f, t)


def plantilla_partes(t: str) -> list[str]:
    """Las partes fijas de una plantilla («Hola, {usuario}» → ["Hola,"]): lo que no cambia con quién la lee."""
    return [x.strip() for x in re.split(r"\{[^{}]+\}", plural_tras_hueco(t)) if re.search(r"\w", x)]


def se_ve(c: dict) -> tuple[list[tuple[str, bool]], str | None] | None:
    """El contrato «Se ve» del criterio (líneas «- Se ve: "…" en <pantalla>» / «- No visible: <motivo>» bajo él, que
    el método deja en `sees`): ([(texto, es_plantilla)], motivo de No visible), o None si el criterio no lo tiene."""
    s = c.get("sees")
    if not s:
        return None
    return [(t["text"], bool(t.get("template"))) for t in s.get("texts") or []], s.get("none")


def en_texto(lit: str, texto: str) -> bool:
    """¿Está `lit` en `texto` (OCR o lo comprobado), como palabras enteras? Sin espacios solo si es largo: el OCR junta
    o separa palabras, pero un «No» sin espacios está en cualquier sitio («Nombre», «noviembre»)."""
    a, t = norm(lit), norm(texto)
    if not a:
        return True
    # «palabra entera» solo en los extremos que son letra o cifra: una parte fija de plantilla puede empezar en signo
    # («, del» de «{material}, del {inicio}») y lo que va pegado delante es el hueco ya rellenado (montana8, M8-8)
    antes = r"(?<![a-z0-9])" if re.match(r"[a-z0-9]", a) else ""
    despues = r"(?![a-z0-9])" if re.search(r"[a-z0-9]$|\((?:s|es)\)$", a) else ""
    # «(s)»/«(es)»: singular o plural, como lo enseñe la pantalla («día(s) de retraso» está en «1 día de retraso»)
    cuerpo = "".join(f"(?:{x[1:-1]})?" if i % 2 else re.escape(x) for i, x in enumerate(re.split(r"(\((?:s|es)\))", a)))
    if re.search(antes + cuerpo + despues, t):
        return True
    a2 = a.replace(" ", "")
    return len(a2) >= 8 and a2 in t.replace(" ", "")


# ── 1. tests congelados ─────────────────────────────────────────────────────────────────────────────────────────────
# Al aceptar una FASE (tag fase-N-accepted) queda congelado, por el hash de su contenido en ese tag, todo lo que decide
# si un test pasa: los ficheros de tests/ y test/ (también helpers, fixtures y snapshots; no los documentos .md del plan
# de pruebas), cualquier *.test.* / *.spec.* y las configuraciones con las que se ejecutan (playwright.config.js,
# vite.config.js…: un testIgnore o un `exclude` apaga tests sin tocarlos). club: tests/e2e/helpers/servidor.js cambió
# tras aceptar y nadie lo vio, porque solo se miraban los *.test|spec.*.
TRIVIAL = re.compile(r"^(import\b|export \{|from\s|//|#|/\*|\*|\}?\)?;?$|\}\);?$)")
ES_TEST = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$|_test\.py$|(^|/)test_[^/]*\.py$")
ES_CONFIG = re.compile(r"(^|/)(playwright|vitest|vite|jest|cypress|karma|ava|wdio|mocha)\.config\.[cm]?[jt]s$|(^|/)\.mocharc(\.\w+)?$"
                       r"|(^|/)vitest\.workspace\.[cm]?[jt]s$|(^|/)(pytest\.ini|conftest\.py|tox\.ini|jest\.config\.json)$")
NO_CONGELA = re.compile(r"\.md$|^test/[^/]+\.(csv|txt|ya?ml|json)$", re.I)   # el plan de pruebas del método no es un test
DEBIL = [  # (patrón en lo añadido, qué indica)
    (re.compile(r"\.(skip|only|fixme)\s*\(|\btest\.fail\s*\(|\bxit\s*\(|\bxdescribe\s*\(|\.todo\s*\(|\bit\.skipIf\b|\.skipIf\s*\("),
     "test saltado, aislado o marcado como fallo esperado"),
    (re.compile(r"\btestIgnore\b|\btestPathIgnorePatterns\b|\bgrepInvert\b|\bgrep\s*:|\bexclude\s*:|forbidOnly\s*:\s*false|passWithNoTests|modulePathIgnorePatterns"),
     "excluye tests de la ejecución"),
    (re.compile(r"\bretries\s*:|\.retry\s*\(|jest\.retryTimes"), "reintentos (ocultan la inestabilidad)"),
    # un plazo dentro de los 30 s que ya tiene un test de Playwright no alarga nada: esperar a que cargue no debilita
    # (material-montana12 G-18: «toPass({ timeout: 15000 })» autorizado para endurecer salía grave)
    (re.compile(r"\btimeout\s*:\s*(?:[4-9]\d{4}|3(?!0000\b)\d{4}|[1-9]\d{5,})\b|setTimeout\(\s*\d{5,}|\btest\.setTimeout\s*\(|\btest\.slow\s*\(|jest\.setTimeout\s*\(|\btimeout\s*:\s*0\b"),
     "plazo muy alargado"),
    (re.compile(r"page\.route\(|\.setContent\(|route\.fulfill\(|vi\.mock\(|jest\.mock\("), "el test simula la respuesta en vez de usar la app real"),
    (re.compile(r"toBeTruthy\(\)|toBeDefined\(\)|toContain\(|toMatch\(\s*/\.\*|expect\.anything\(\)|expect\.any\("), "aserción laxa"),
    (re.compile(r"\bexpect\.soft\s*\("), "aserción blanda (no para el test)"),
    (re.compile(r"^\s*return\s*;?\s*$|^\s*if\s*\(.*\)\s*\{?\s*return\b"), "return temprano (el test acaba antes de comprobar)"),
    (re.compile(r"\|\|\s*true\b|continue-on-error"), "un fallo se da por bueno (|| true)"),
]
# Sobre todo lo añadido junto (abarca varias líneas): un catch vacío se traga el fallo de la aserción
DEBIL_JUNTO = [
    (re.compile(r"catch\s*(?:\([^)]*\))?\s*\{\s*(?://[^\n]*\s*)*\}|\.catch\(\s*(?:\([^)]*\)|\w+)?\s*=>\s*(?:\{\s*\}|undefined|null|0)\s*\)"),
     "try/catch que se traga el fallo"),
]
ASERCION = re.compile(r"\bexpect(?:\.soft)?\s*\(|\bassert\w*\s*[.(]|\bt\.(?:is|deepEqual|true|false|throws)\s*\(")


def _clase(f: str) -> str:
    """test (fichero de tests: añadir casos está bien), config (cómo se ejecutan) o apoyo (helpers, fixtures…)."""
    return "config" if ES_CONFIG.search(f) else "test" if ES_TEST.search(f) else "apoyo"


def congelables(repo: Path, ref: str) -> list[str]:
    """Lo que queda congelado al aceptar en <ref>: tests/**, test/** (sin los documentos), *.test|spec.* y configs."""
    fs = git(repo, "ls-tree", "-r", "--name-only", ref).splitlines()
    return [f for f in fs if not NO_CONGELA.search(f)
            and (f.startswith(("tests/", "test/")) or ES_TEST.search(f) or ES_CONFIG.search(f))]


def _es_jev(r: dict) -> bool:
    # (y una regla, del arnés o de aprobadores.json: el notario la firma como «Regla <nombre>»)
    return bool(re.search(r"\bjev\b|^regla ", f"{r.get('by', '')}", re.I) or re.search(r"(agente|regla) autom", f"{r.get('role', '')}", re.I))


def autorizaciones(repo: Path) -> list[dict]:
    """Los permisos firmados para editar tests: registros test-edit de acceptance/decisions.jsonl tal como está en HEAD
    (lo escribe solo el notario, firmar.sh; el arnés para una etapa que añada a ese registro algo que no sea una
    medición). Cada uno se contrasta con el acta del notario en $HERMES_SDD_HOME, fuera del alcance de las etapas."""
    out = []
    for l in git(repo, "show", "HEAD:acceptance/decisions.jsonl").splitlines():
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("type") == "test-edit" and r.get("files") and r.get("head"):
            out.append(r)
    return out


def _acta_confirma(r: dict) -> tuple[bool, str]:
    actas = HOME / "actas"
    if not actas.is_dir():
        return True, " (sin actas del notario en esta máquina: vale el registro)"
    for f in actas.glob(f"*/{r.get('gate', '')}.json"):
        try:
            a = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for x in a.get("autorizaciones") or []:
            if x.get("pregunta") == r.get("question") and set(r["files"]) <= set(x.get("ficheros") or []):
                return True, ""
    return False, f"{r.get('question')}: el notario no tiene acta de esa autorización (puerta {r.get('gate') or '?'})"


def _autorizada(repo: Path, sha: str, fichero: str, auts: list[dict] | None = None) -> tuple[bool, str]:
    """¿Una persona autorizó, firmado por el notario, editar <fichero> en el commit <sha>? Vale un registro test-edit que
    nombre ese fichero, anterior al commit (su HEAD es antecesor) y sin una aceptación por medio (un test editado y
    aceptado vuelve a quedar congelado; la aceptación de la misma puerta que lo autorizó no cuenta). Ni el mensaje del
    commit ni las preguntas de .sdd/ autorizan nada: las puede escribir la propia etapa."""
    auts = autorizaciones(repo) if auts is None else auts
    motivo = "ninguna autorización firmada por una persona nombra este fichero"
    for r in auts:
        if fichero not in r["files"]:
            continue
        if _es_jev(r) and not r.get("tighten"):
            motivo = f"{r.get('question')} la registró Jev, no una persona"
            continue
        if subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", r["head"], sha], capture_output=True).returncode != 0:
            motivo = f"{r.get('question')} se firmó después de este commit"
            continue
        caducada = False
        entre = set(git(repo, "rev-list", f"{r['head']}..{sha}").split())
        for tag in git(repo, "tag", "-l", "fase-*-accepted", "entrega-*").split():
            c = git(repo, "rev-list", "-n1", tag).strip()
            # caduca si el test ya se editó y esa edición se aceptó; una autorización aún sin usar sigue valiendo
            # (material-montana12 G-14: firmada en la FASE-1 para editar en la FASE-2, la aceptación de la FASE-1 la
            # daba por caducada y se volvió a preguntar)
            if c in entre and f"Gate-Id: {r.get('gate')}" not in git(repo, "log", "-1", "--format=%B", c) \
                    and git(repo, "log", "--format=%H", f"{r['head']}..{c}", "--", fichero).strip():
                caducada = True
                motivo = f"{r.get('question')} caducó al aceptar {tag}"
                break
        if caducada:
            continue
        ok, nota = _acta_confirma(r)
        if not ok:
            motivo = nota
            continue
        solo = " — solo para endurecerlo" if r.get("tighten") else ""
        return True, f"{r.get('question')}: {r.get('by')} ({r.get('role')}), puerta {r.get('gate') or '?'}{nota}{solo}"
    return False, motivo


def _diff_por_fichero(repo: Path, sha: str, ficheros: list[str]) -> dict:
    diff = git(repo, "show", "-U0", "--format=", sha, "--", *ficheros)
    actual, por_fichero = None, {}
    for l in diff.splitlines():
        if l.startswith("diff --git"):
            actual = l.split(" b/")[-1]; por_fichero.setdefault(actual, [[], []])
        elif actual and l.startswith("-") and not l.startswith("---"):
            por_fichero[actual][0].append(l[1:].strip())
        elif actual and l.startswith("+") and not l.startswith("+++"):
            por_fichero[actual][1].append(l[1:].strip())
    return por_fichero


def debilitamiento(quitadas: list[str], puestas: list[str], sigue_citado: set | None = None) -> list[str]:
    """Señales de que un cambio comprueba menos: patrones en lo añadido y aserciones que se van. `sigue_citado`: las
    citas que algún test aún tiene en HEAD; dejar de citar una de ellas aquí es mudar la cita, no comprobar menos."""
    senales = sorted({d for x in puestas for rx, d in DEBIL if rx.search(x)}
                     | {d for rx, d in DEBIL_JUNTO if rx.search("\n".join(puestas))})
    aq = sum(len(ASERCION.findall(x)) for x in quitadas)
    ap = sum(len(ASERCION.findall(x)) for x in puestas)
    if aq > ap:
        senales.append(f"quita {aq - ap} aserción(es)")
    cita = lambda xs: set(re.findall(r"REQ-[A-Z]+-\d{3}(?: AC\d+)?|AC-\d{3}-\d{2}", " ".join(xs)))
    # una cita sustituida por otra más concreta del mismo requisito («REQ-F-001» → «REQ-F-001 AC5») no se quita
    puestas_c = cita(puestas)
    # y la que sigue en otro test tampoco: «cada criterio con captura lo cita solo su test del recorrido» obliga a quitarla
    # de los demás niveles (montana8, M8-9: «deja de citar REQ-F-003 AC1», citado y verificado en el e2e, llevó la FASE-2
    # a una persona)
    quitadas_citas = sorted(c for c in cita(quitadas) - puestas_c if not any(x.startswith(c) for x in puestas_c)
                            and c not in (sigue_citado or set()))
    if quitadas_citas:
        senales.append("deja de citar " + ", ".join(quitadas_citas[:6]) + ("…" if len(quitadas_citas) > 6 else ""))
    return senales


def citas_en_tests(repo: Path) -> set[str]:
    """Las citas de criterio (REQ-F-003 AC1, AC-007-01, REQ-F-003) que tienen los ficheros de test en HEAD (no sus .md)."""
    t = git(repo, "grep", "-h", "-o", "-E", r"REQ-[A-Z]+-[0-9]{3}( AC[0-9]+)?|AC-[0-9]{3}-[0-9]{2}", "HEAD", "--",
            "tests", "test", ":(exclude)*.md", ":(exclude)**/*.md")
    return {l.split(":", 1)[-1].strip() for l in t.splitlines() if l.strip()}


def congelados(repo: Path, desde: str | None = None) -> list[dict]:
    """`desde`: solo commits posteriores a esa referencia (en una puerta, lo hecho desde la última aceptación)."""
    out = []
    ya = set(git(repo, "rev-list", desde).split()) if desde else set()
    tags = [t for t in git(repo, "tag", "-l", "fase-*-accepted", "--sort=creatordate").split() if t]
    auts = autorizaciones(repo)
    sigue = citas_en_tests(repo)
    vistos = set()   # (commit, fichero): un commit que toca un test de la FASE-0 y otro de la FASE-1 informa de los dos
    for tag in tags:
        ficheros = congelables(repo, tag)
        # un fichero que vuelve a estar como se aceptó no se ha cambiado: lo que un commit puso, otro lo quitó
        # (material-montana12 G-11 = M5-10: una línea añadida y quitada en playwright.config.js daba dos graves)
        ficheros = [f for f in ficheros if git(repo, "diff", "--name-only", tag, "HEAD", "--", f).strip()]
        if not ficheros:
            continue
        for linea in git(repo, "log", "--format=%H%x09%s", f"{tag}..HEAD", "--", *ficheros).splitlines():
            sha, asunto = linea.split("\t", 1)
            if sha in ya:
                continue
            if len(git(repo, "rev-list", "--parents", "-n1", sha).split()) > 2:   # merge: los cambios ya están en sus commits
                continue
            for f, (q, p) in _diff_por_fichero(repo, sha, ficheros).items():
                if (sha, f) in vistos:
                    continue
                clase = _clase(f)
                pset = set(p)
                cambiadas = [x for x in q if x and not TRIVIAL.match(x) and x not in pset]
                if clase != "test":   # en helpers, fixtures y configs también cuenta lo añadido: ahí no van tests nuevos
                    qset = set(q)
                    cambiadas += [x for x in p if x and not TRIVIAL.match(x) and x not in qset]
                senales = debilitamiento(q, p, sigue)
                if not cambiadas and not senales:
                    continue
                ok, por = _autorizada(repo, sha, f, auts)
                vistos.add((sha, f))
                out.append({"commit": sha[:7], "asunto": asunto, "fichero": f, "clase": clase, "congelado_en": tag,
                            "lineas_cambiadas": len(cambiadas), "debilitamiento": senales,
                            "aserciones_quitadas": [x for x in q if ASERCION.search(x) and x not in pset][:3],
                            "aserciones_puestas": [x for x in p if ASERCION.search(x) and x not in set(q)][:3],
                            "autorizado": ok, "autorizacion": por,
                            # autorizado por una persona: lo que hizo es lo que se pidió; las señales quedan a la vista, sin
                            # grave. Autorizado solo para ENDURECER (lo puede firmar Jev): una señal de que afloja es grave
                            "grave": not ok or (por.endswith("solo para endurecerlo") and bool(senales))})
    return out


# ── 2. vínculos test ↔ criterio ─────────────────────────────────────────────────────────────────────────────────────
def _cuerpo_test(repo: Path, fichero: str, nombre: str) -> str:
    cands = [p for p in repo.rglob(Path(fichero).name) if "node_modules" not in p.parts]
    # el título del test, sin sus describe: vitest los separa con « > » y Playwright con « › » (material-montana11: no se
    # encontraba el cuerpo de ningún e2e dentro de un describe y REQ-F-006 AC4 salía como grave teniendo su texto)
    titulo = re.split(r" [>›] ", nombre)[-1].strip()
    for p in cands:
        lineas = p.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, l in enumerate(lineas):
            if titulo[:60] and titulo[:60] in l:
                fin = next((j for j in range(i + 1, len(lineas)) if re.match(r"^\s*(test|it)(\.\w+)?\(", lineas[j])
                            and len(lineas[j]) - len(lineas[j].lstrip()) <= len(l) - len(l.lstrip())), len(lineas))
                return "\n".join(lineas[i:fin])
    return ""


def vinculos(repo: Path, acc: dict) -> list[dict]:
    out = []
    for r in acc.get("requirements", []):
        for c in r.get("criteria", []):
            texto = (c.get("text") or "")
            dado, then = partes(texto)
            lit_then = literales(then)
            # Los datos del criterio: textos «…» y también fechas (2026-11-14): un recorrido largo que cita muchos
            # criterios contiene casi todos los textos, pero no hace el caso del criterio si usa otro día (sala,
            # REQ-F-015 AC1: el viaje de la FASE-3 desbloqueaba el 2026-11-15 y contaba como prueba del 2026-11-14)
            fechas = sorted(set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", re.sub(r"«[^»]*»", "", texto))))
            lit_todo = literales(texto) + fechas
            sv = se_ve(c)
            if sv:
                # Con «Se ve», los textos tienen tipo: lo que se ve es texto exacto, un {dato} es plantilla (no se exige
                # entero) y lo que el GIVEN/WHEN ya cita es dato del ejemplo, que el test puede cambiar (otro actor)
                datos = set(literales(dado))
                # «Hola, lucia» en el THEN es un caso de la plantilla «Hola, {usuario}»: dato del ejemplo también
                casos = [re.compile("^" + ".+".join(re.escape(norm(p)) for p in re.split(r"\{[^{}]+\}", x)) + "$")
                         for x, plantilla in sv[0] if plantilla]
                lit_then = [x for x, plantilla in sv[0] if not plantilla] + \
                    [x for x in lit_then if x not in datos and not any(c.match(norm(x)) for c in casos)]
                lit_then = list(dict.fromkeys(lit_then))
                lit_todo = lit_then + fechas
            if not lit_todo:
                continue
            cuerpos = [(t, _cuerpo_test(repo, t.get("file", ""), t.get("name", ""))) for t in c.get("tests", [])]
            cuerpos = [(t, norm(b)) for t, b in cuerpos if b]
            # grave solo si NINGÚN test del criterio comprueba el texto del THEN (club: los de integración comprueban el
            # código de error y el e2e del mismo criterio el texto en pantalla; eso está bien)
            sin_nadie = [x for x in lit_then if cuerpos and not any(norm(x) in n for _, n in cuerpos)]
            for t, n in cuerpos:
                falta_then = [x for x in lit_then if norm(x) not in n]
                falta = [x for x in lit_todo if norm(x) not in n and x not in falta_then]
                if falta_then or falta:
                    out.append({"req": r["id"], "ac": c.get("n"), "prioridad": r.get("priority"), "test": t.get("name", "")[:120],
                                "fichero": t.get("file"), "via": t.get("via"), "faltan_then": falta_then, "faltan_datos": falta,
                                "grave": bool(set(falta_then) & set(sin_nadie)) and r.get("priority") == "Must"})
    return out


# ── 3. capturas (OCR) ───────────────────────────────────────────────────────────────────────────────────────────────
def _ocr_bin() -> Path | None:
    """El lector de Vision (macOS), compilado una vez con swiftc; None si no hay swiftc (Linux) o no compila."""
    b = HOME / "bin" / "hsdd-ocr"
    if b.exists() and b.stat().st_mtime >= OCR_SWIFT.stat().st_mtime:
        return b
    if not shutil.which("swiftc"):
        return None
    b.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["swiftc", "-O", "-o", str(b), str(OCR_SWIFT)], capture_output=True, text=True)
    return b if r.returncode == 0 else None


_CACHE_OCR: dict[str, str] = {}


def ocr(img: Path) -> str:
    """El texto de una captura: Vision en macOS, tesseract si está (Linux: material-montana10 se cayó entero por no
    haber swiftc) y, sin ninguno, "" (solo cuenta lo que el test comprobó visible)."""
    k = str(img)
    if k not in _CACHE_OCR:
        b = _ocr_bin()
        if b:
            cmd = [str(b), k]
        elif shutil.which("tesseract"):
            cmd = ["tesseract", k, "-", "-l", "spa+eng"]
        else:
            cmd = None
        try:
            _CACHE_OCR[k] = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout if cmd else ""
        except (OSError, subprocess.SubprocessError):
            _CACHE_OCR[k] = ""
    return _CACHE_OCR[k]


def _en_alcance(acc: dict, r: dict) -> bool:
    s = (acc.get("scope") or {}).get("requirements")
    return not s or r.get("id") in s


def _sidecars(repo: Path, dir_: str) -> tuple[dict, dict]:
    """Los JSON que deja el helper de captura junto a cada PNG (`captura(page, info, id, { ve })` →
    AC-001-02.json: {criterio, test, ve[], url, sha256}), por sha256 de la imagen y por ruta sin extensión."""
    por_sha, por_ruta = {}, {}
    base = repo / dir_
    if not base.is_dir():
        return por_sha, por_ruta
    for p in base.rglob("*.json"):
        if p.relative_to(base).parts[0] == "sin-fase":   # la suite sin SDD_FASE no es evidencia de ninguna FASE (montana10)
            continue
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(j, dict) or not (j.get("test") or j.get("criterio")):
            continue
        if j.get("sha256"):
            por_sha[j["sha256"]] = j
        por_ruta[str(p.relative_to(repo).with_suffix(""))] = j
    return por_sha, por_ruta


def _imagenes(c: dict) -> list[dict]:
    """Las imágenes que enseñan el criterio según el libro (`shown_by`; un libro antiguo: las capturas por nombre),
    con su sha256 cuando el libro lo sabe."""
    adj = {a["path"]: a for e in c.get("evidence", []) for a in e.get("attachments", []) if a.get("kind") == "image"}
    adj.update({a["path"]: a for t in c.get("tests", []) for a in t.get("attachments", []) if a.get("kind") == "image"})
    if "shown_by" in c:
        return [adj.get(p, {"path": p}) for p in c["shown_by"]]
    return [a for e in c.get("evidence", []) if e.get("kind") == "capture"
            for a in e.get("attachments", []) if a.get("kind") == "image" and a.get("present")]


def capturas(repo: Path, acc: dict) -> list[dict]:
    """¿Cada captura enseña lo que promete su criterio? Primero el contrato: lo que el criterio dice que se ve
    («Se ve:») frente a lo que el test comprobó en pantalla antes de capturar (el JSON del helper); lo que falte, por
    OCR (segunda opinión). Un criterio sin nada comprobable con captura es un hallazgo «captura sin comprobar», no
    un silencio (club: 50 de 122 criterios no daban nada al OCR y se saltaban)."""
    out = []
    por_sha, por_ruta = _sidecars(repo, acc.get("evidence_dir") or "evidencias")
    for r in acc.get("requirements", []):
        if not _en_alcance(acc, r):
            continue
        for c in r.get("criteria", []):
            imgs = _imagenes(c)
            if not imgs:
                continue
            base = {"req": r["id"], "ac": c.get("n"), "prioridad": r.get("priority"), "capturas": [a["path"] for a in imgs]}
            sv = se_ve(c)
            if sv and sv[1]:   # «No visible: …»: el criterio dice que no hay nada que ver
                continue
            if sv and sv[0]:
                pedidos, origen = sv[0], "se_ve"
            else:
                # Sin contrato (criterios anteriores a él): lo que el texto dice que se VE, desde «ve», «mensaje»,
                # «aparece»… («queda guardada para «2ºB»» no promete enseñar «2ºB»; «ve … como «Tuya»» sí)
                pedidos, origen = [(x, False) for x in _visibles(c.get("text") or "")], "criterio"
            if not pedidos:
                out.append({**base, "no_se_ve": [], "sin_comprobar": True, "grave": False,
                            "motivo": "el criterio no dice qué se ve: falta «- Se ve: \"…\" en <pantalla>» o «- No visible: <motivo>»"})
                continue
            comprobado = []   # lo que el test afirmó visible antes de capturar (el JSON del helper)
            for a in imgs:
                sc = por_sha.get(a.get("sha256") or "") or por_ruta.get(str(Path(a["path"]).with_suffix("")))
                if sc:
                    comprobado += [str(v) for v in sc.get("ve") or []]
            no, por_ocr = [], []
            for x, plantilla in pedidos:
                trozos = plantilla_partes(x) if plantilla else [x]
                if all(any(en_texto(t, v) for v in comprobado) for t in trozos):
                    continue
                if imgs and all(any(en_texto(t, ocr(repo / a["path"])) for a in imgs) for t in trozos):
                    por_ocr.append(x)
                    continue
                no.append(x)
            if no:
                out.append({**base, "no_se_ve": no, "origen": origen, "comprobado_por_el_test": sorted(set(comprobado))[:10],
                            "grave": r.get("priority") == "Must"})
    return out


# ── 4. coherencia ───────────────────────────────────────────────────────────────────────────────────────────────────
DIAS = {"lunes": 0, "lun": 0, "martes": 1, "mar": 1, "miércoles": 2, "miercoles": 2, "mié": 2, "mie": 2, "jueves": 3,
        "jue": 3, "viernes": 4, "vie": 4, "sábado": 5, "sabado": 5, "sáb": 5, "sab": 5, "domingo": 6, "dom": 6}


def coherencia(repo: Path) -> list[dict]:
    out = []
    req = (repo / "requirements" / "REQUIREMENTS.md")
    texto = req.read_text(encoding="utf-8", errors="replace") if req.exists() else ""
    for m in re.finditer(r"«([^»]+)»\s*\((\d+) caracteres\)", texto):
        if len(m.group(1)) != int(m.group(2)):
            out.append({"tipo": "ejemplo", "donde": "requirements/REQUIREMENTS.md",
                        "detalle": f"«{m.group(1)}» dice tener {m.group(2)} caracteres y tiene {len(m.group(1))}", "grave": True})
    for m in re.finditer(r"\b(" + "|".join(sorted(DIAS, key=len, reverse=True)) + r")\.?\s+(\d{4}-\d{2}-\d{2})\b", texto, re.I):
        try:
            d = dt.date.fromisoformat(m.group(2))
        except ValueError:
            continue
        if d.weekday() != DIAS[m.group(1).lower()]:
            out.append({"tipo": "ejemplo", "donde": "requirements/REQUIREMENTS.md",
                        "detalle": f"«{m.group(0)}»: el {m.group(2)} no es {m.group(1)}", "grave": True})
    # referencias que ya no existen
    escenarios = set(re.findall(r"\bAC-\d{3}-\d{2}\b", "\n".join(p.read_text(errors="replace") for p in (repo / "spec").rglob("BDD-*.md"))))
    reqs = set(re.findall(r"^### (REQ-[A-Z]+-\d+)", texto, re.M))
    if escenarios or reqs:
        for d in ("plan", "task", "tests"):
            for p in (repo / d).rglob("*"):
                if not p.is_file() or "node_modules" in p.parts or p.suffix not in (".md", ".js", ".ts", ".mjs", ".py"):
                    continue
                t = p.read_text(errors="replace")
                malos = sorted({a for a in re.findall(r"\bAC-\d{3}-\d{2}\b", t) if escenarios and a not in escenarios}
                               | {q for q in re.findall(r"\bREQ-[A-Z]+-\d{3}\b", t) if reqs and q not in reqs})
                if malos:
                    out.append({"tipo": "referencia", "donde": str(p.relative_to(repo)),
                                "detalle": "cita lo que ya no existe: " + ", ".join(malos[:8]), "grave": d == "tests"})
    return out


# ── 5. mutantes ─────────────────────────────────────────────────────────────────────────────────────────────────────
NEGACION = re.compile(r"\b(?:does not|doesn't|do not|don't|no longer|not|never|without|ya no|no|nunca|ni|sin)\b", re.I)


def _visibles(texto: str) -> list[str]:
    """Para criterios SIN el contrato «Se ve» (los anteriores a él): los textos «…» que el criterio dice que se VEN,
    solo los de las frases del THEN con un verbo de ver («ve el mensaje "x" y "pista-2026" sigue sirviendo para
    entrar» promete ver "x", no la contraseña). Con «Se ve:» no se adivina nada: manda lo que dice esa línea."""
    _, then = partes(texto)
    out = []
    for frase in re.split(r"\s+(?:and|y|e)\s+(?=[^\"«“]*(?:[\"«“][^\"»”]*[\"»”][^\"«“]*)*$)", then):
        # «… WHEN "pablo" signs up again THEN the user sees "x"»: "pablo" es quien actúa, no lo que se ve; y «(the same text
        # as for "lucia")» compara, no promete verlo (club, FASE-8: la captura de REQ-F-013 AC6 se daba por mala)
        frase = re.split(r"\b(?:THEN|ENTONCES)\b", frase)[-1] if re.search(r"\b(?:WHEN|GIVEN|CUANDO|DADO)\b", frase) else frase
        frase = re.sub(r"\([^()]*\)", " ", frase)
        # Lo que el criterio promete que NO se ve no se exige («"carmen" does not appear», «ya no sale»; club, entrega 2:
        # REQ-F-018 AC2). Se corta la frase en la negación y vale lo de antes: «ve "x", que no lista "pablo"» promete
        # "x" (antes se descartaba la frase entera, también "x")
        neg = NEGACION.search(re.sub(r"[\"«“][^\"»”]*[\"»”]", lambda m: " " * len(m.group(0)), frase))
        if neg:
            frase = frase[:neg.start()]
        if re.search(VERBOS_VER, frase):
            out += [x for x in literales(frase) if x not in out]
    return out


def _ficheros_test(copia: Path, c: dict) -> tuple[list[str], list[str]]:
    """(e2e, unitarios) que el método enlaza a un criterio, como rutas relativas de la copia."""
    e2e, uni = set(), set()
    for t in c.get("tests", []):
        f = t.get("file") or ""
        p = copia / f if (copia / f).exists() else next((x for x in copia.joinpath("tests").rglob(Path(f).name)), None)
        if not p:
            continue
        rel = str(p.relative_to(copia))
        (e2e if "e2e" in (t.get("report") or "") or "/e2e/" in rel else uni).add(rel)
    return sorted(e2e), sorted(uni)


_COMENTARIO = re.compile(r"^\s*(//|\*|/\*|<!--)")


def _codigo(p: Path) -> list[str]:
    return [l for l in p.read_text(encoding="utf-8", errors="replace").splitlines() if not _COMENTARIO.match(l)]


def _muta(texto: str, lit: str) -> str:
    """Cambia el texto en las líneas de código (no en los comentarios)."""
    return "\n".join(l if _COMENTARIO.match(l) else l.replace(lit, "MUTANTE") for l in texto.split("\n"))


def _caja() -> tuple[str, str, Path] | None:
    """La caja donde corren las etapas, si sirve para los mutantes: Docker en Linux con su imagen ya construida
    (executors/caja.sh: hermes-sdd-caja:<sha1 del Containerfile>-u<uid>) → (docker, imagen, caché de navegadores).
    HSDD_MUT_CAJA=0 la apaga. En macOS los tests corren bien fuera y Apple container monta distinto: None."""
    import hashlib, platform
    if os.environ.get("HSDD_MUT_CAJA", "").strip() == "0" or platform.system() != "Linux" or not shutil.which("docker"):
        return None
    cf = Path(__file__).resolve().parents[2] / "templates" / "caja" / "Containerfile"
    try:
        img = f"hermes-sdd-caja:{hashlib.sha1(cf.read_bytes()).hexdigest()[:12]}-u{os.getuid()}"
    except OSError:
        return None
    if subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode != 0:
        return None
    return "docker", img, Path(os.environ.get("HERMES_SDD_CAJA_CACHE", Path.home() / ".cache" / "hermes-sdd-caja"))


def _en_caja(cmd: list[str], copia: Path, caja: tuple[str, str, Path]) -> list[str]:
    """La orden dentro de la caja: la copia (un git worktree) y lo que enlaza fuera de ella montados en su misma ruta:
    el .git del repo (solo lectura) y sus node_modules (vite escribe su caché ahí)."""
    rt, img, cache = caja
    vol = [f"{copia}:{copia}", f"{cache}:/cache"]
    g = copia / ".git"
    if g.is_file():
        m = re.match(r"gitdir:\s*(.+)", g.read_text(errors="replace").strip())
        if m:
            comun = Path(m.group(1)).parent.parent   # <repo>/.git/worktrees/<n> → <repo>/.git
            vol.append(f"{comun}:{comun}:ro")
    nm = copia / "node_modules"
    if nm.is_symlink():   # su destino tal cual: es la ruta que el contenedor seguirá al leer el enlace
        d = Path(os.readlink(nm))
        d = d if d.is_absolute() else copia / d
        vol.append(f"{d}:{d}")
    import threading   # un nombre por copia e hilo: varias copias corren a la vez la misma orden
    return [rt, "run", "--rm", "--name", f"hsdd-mut-{os.getpid()}-{threading.get_ident() % 10**6}-{abs(hash((str(copia), *cmd))) % 10**8}",
            "-u", str(os.getuid()), "-e", "HOME=/tmp", *[x for v in vol for x in ("-v", v)], "-w", str(copia), img, *cmd]


def _vitest_mayor(copia: Path | None) -> int:
    """La versión mayor de vitest instalada en la copia (2 si no se sabe: la de los proyectos del banco)."""
    try:
        v = json.loads((Path(copia) / "node_modules" / "vitest" / "package.json").read_text(encoding="utf-8"))["version"]
        return int(str(v).split(".")[0])
    except (OSError, ValueError, KeyError, TypeError):
        return 2


def _comando(cmd: list[str], copia: Path | None = None) -> list[str]:
    """La suite con poca prioridad y pocos workers: los mutantes corren mientras Hermes trabaja (club: con la máquina a
    load 12, Hermes perdió un worker). HSDD_MUT_WORKERS (2 por omisión) y HSDD_MUT_NICE (10; 0 = sin nice)."""
    w = os.environ.get("HSDD_MUT_WORKERS", "2").strip() or "2"
    cmd = list(cmd)
    if cmd[:3] == ["npx", "playwright", "test"] and not any(a.startswith("--workers") for a in cmd):
        cmd.insert(3, f"--workers={w}")
    elif cmd[:3] == ["npx", "vitest", "run"] and not any(a.startswith("--maxWorkers") for a in cmd):
        # vitest 2: sin un mínimo que no lo supere, no arranca; vitest 4+ ya no tiene --minWorkers y se niega a arrancar
        # con él (club, vitest 5.1.0)
        cmd[3:3] = [f"--maxWorkers={w}", *(["--minWorkers=1"] if _vitest_mayor(copia) < 4 else [])]
    n = os.environ.get("HSDD_MUT_NICE", "10").strip()
    if n and n != "0" and shutil.which("nice"):
        cmd = ["nice", "-n", n, *cmd]
    # en la caja, como la etapa que escribió los tests (material-montana11: fuera, 47 de 49 textos sin comprobar)
    caja = _caja() if copia is not None else None
    return _en_caja(cmd, Path(copia), caja) if caja else cmd


def _ejecuta(copia: Path, cmd: list[str], minutos: int = 10) -> bool:
    """True si la suite pasa."""
    try:
        c = _comando(cmd, copia)
        return subprocess.run(c, cwd=copia, capture_output=True, text=True, timeout=minutos * 60).returncode == 0
    except subprocess.TimeoutExpired:
        if c[:2] == ["docker", "run"]:   # el cliente muere con el tiempo; el contenedor no
            subprocess.run(["docker", "kill", c[c.index("--name") + 1]], capture_output=True)
        return False


def _dos_intentos(copia: Path, cmd: list[str], minutos: int = 10) -> bool:
    """La línea base: True si la suite pasa a la primera o a la segunda."""
    return _ejecuta(copia, cmd, minutos) or _ejecuta(copia, cmd, minutos)


# Caché de mutantes en .sdd/hermes/mutantes-cache.json: el resultado de un mutante depende del texto que se cambia, de
# los ficheros de la app que lo contienen y de los tests que se ejecutan (más los helpers y la configuración de los
# tests): con la clave por hash de todo eso, un mutante ya ejecutado no se repite (re-aceptaciones, el cierre con los
# Must de todas las FASEs) y cualquier cambio en esos ficheros lo invalida. La línea base (¿los tests pasan sin mutar?)
# depende además de toda la app: su clave lleva el hash de src/ entero.
CACHE_MUT = "mutantes-cache.json"
CACHE_MUT_MAX = 4000
_CONFIG_TESTS = ("package.json", "package-lock.json", "playwright.config.js", "playwright.config.ts", "playwright.config.mjs",
                 "vitest.config.js", "vitest.config.ts", "vitest.config.mjs", "vite.config.js", "vite.config.ts", "vite.config.mjs")


def _sha(*partes: bytes) -> str:
    import hashlib
    h = hashlib.sha256()
    for b in partes:
        h.update(hashlib.sha256(b).digest())
    return h.hexdigest()


def _hash_ficheros(base: Path, rels) -> str:
    """Hash de (ruta, contenido) de cada fichero; uno que no existe cuenta como vacío con su ruta."""
    trozos = []
    for r in sorted(set(rels)):
        p = base / r
        trozos += [r.encode(), p.read_bytes() if p.is_file() else b"\0ausente"]
    return _sha(*trozos)


def _soporte_tests(copia: Path) -> list[str]:
    """Lo que no es un test pero cambia lo que un test hace: helpers, fixtures y la configuración de la suite."""
    out = [c for c in _CONFIG_TESTS if (copia / c).is_file()]
    t = copia / "tests"
    if t.is_dir():
        out += [str(p.relative_to(copia)) for p in t.rglob("*") if p.is_file() and "node_modules" not in p.parts
                and not re.search(r"\.(spec|test)\.[a-z]+$", p.name)]
    return out


def _leer_cache(repo: Path) -> dict:
    try:
        c = json.loads((repo / ".sdd" / "hermes" / CACHE_MUT).read_text(encoding="utf-8"))
        return c if isinstance(c, dict) and c.get("v") == 1 and isinstance(c.get("r"), dict) else {"v": 1, "r": {}}
    except (OSError, ValueError):
        return {"v": 1, "r": {}}


def _guardar_cache(repo: Path, c: dict) -> None:
    r = c["r"]
    if len(r) > CACHE_MUT_MAX:   # las más recientes
        c["r"] = dict(sorted(r.items(), key=lambda kv: kv[1].get("t", 0))[-CACHE_MUT_MAX:])
    f = repo / ".sdd" / "hermes" / CACHE_MUT
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
    except OSError:
        pass


def _junit_pasa(repo: Path, fichero: str) -> bool:
    """¿El JUnit de la última etapa (.sdd/junit/*.xml) tiene casos de ese fichero de test y ninguno falló?"""
    import xml.etree.ElementTree as ET
    nombre, casos, malos = Path(fichero).name, 0, 0
    for x in (repo / ".sdd" / "junit").glob("*.xml"):
        try:
            raiz = ET.parse(x).getroot()
        except (ET.ParseError, OSError):
            continue
        for tc in raiz.iter("testcase"):
            if Path(tc.get("classname") or tc.get("file") or "").name == nombre or (tc.get("file") or "").endswith(fichero):
                casos += 1
                malos += any(h.tag in ("failure", "error") for h in tc)
    return casos > 0 and malos == 0


def _prefijo_en_codigo(lit: str, fuentes: list) -> str:
    """La parte fija más larga (palabras desde el principio, ≥ 2 palabras y ≥ 8 letras) de un texto visible que está tal
    cual en el código: la app compone el resto con los datos. Vacío si no hay ninguna."""
    palabras = lit.split()
    for k in range(len(palabras) - 1, 1, -1):
        pre = " ".join(palabras[:k])
        if len(pre) >= 8 and any(pre in l for p in fuentes for l in _codigo(p)):
            return pre
    return ""


def _un_mutante(copia: Path, con_rel: list[str], lit: str, e2e: list, uni: list, sueltos: list) -> tuple:
    """Muta `lit` en esos ficheros de `copia`, ejecuta y restaura → (muere_e2e, muere_uni, muere_suelto). Para al primer
    fallo y, si un e2e ya lo detecta, no corre los unitarios: el resultado es el mismo (material-montana11: 45 min)."""
    originales = {copia / r: (copia / r).read_text(encoding="utf-8", errors="replace") for r in con_rel}
    try:
        for f, t in originales.items():
            f.write_text(_muta(t, lit), encoding="utf-8")
        muere_e2e = bool(e2e) and not _ejecuta(copia, ["npx", "playwright", "test", "--max-failures=1", *e2e])
        muere_uni = (not muere_e2e) and bool(uni) and not _ejecuta(copia, ["npx", "vitest", "run", "--bail=1", *uni], 5)
        muere_suelto = (not muere_e2e) and bool(sueltos) and not _ejecuta(copia, ["npx", "playwright", "test", "--max-failures=1", *sueltos])
    finally:
        for f, t in originales.items():
            f.write_text(t, encoding="utf-8")
    return muere_e2e, muere_uni, muere_suelto


def mutantes(repo: Path, copia: Path, acc: dict, solo_must: bool = True, stats: dict | None = None,
             copias: list[Path] | None = None) -> list[dict]:
    """Para cada texto que un criterio dice que se ve: se cambia en el código de la app (src/) de la copia y se
    ejecutan los tests que el método enlaza a ese criterio. Si todos siguen pasando, el criterio está «verificado»
    sin que ningún test lo compruebe. Se separa si lo detecta un e2e (lo que se ve en el vídeo) o solo un unitario.
    Lo ya ejecutado con los mismos ficheros sale de la caché (.sdd/hermes/mutantes-cache.json)."""
    import time
    out, cache = [], {}
    fuentes = [p for p in (copia / "src").rglob("*") if p.is_file() and p.suffix in (".js", ".ts", ".jsx", ".tsx", ".html", ".vue", ".svelte", ".mjs")]
    persistente = _leer_cache(repo)
    stats = stats if stats is not None else {}
    stats.update({"de_cache": 0, "ejecutados": 0})
    soporte = _hash_ficheros(copia, _soporte_tests(copia))
    app = _hash_ficheros(copia, [str(p.relative_to(copia)) for p in (copia / "src").rglob("*") if p.is_file()])
    pendientes: dict = {}   # clave → lo que hace falta para ejecutar ese mutante
    huecos: list = []       # (posición en out, base, clave, ficheros, e2e sueltos): se rellenan al final
    for r in acc.get("requirements", []):
        if (solo_must and r.get("priority") != "Must") or not _en_alcance(acc, r):
            continue
        for c in r.get("criteria", []):
            e2e, uni = _ficheros_test(copia, c)
            sv = se_ve(c)
            # con «Se ve», sus textos exactos (una plantilla cambia con el dato: no se muta); sin él, los adivinados
            vis = ([] if sv[1] else [x for x, plantilla in sv[0] if not plantilla]) if sv else _visibles(c.get("text") or "")
            datos = set(literales(partes(c.get("text") or "")[0]))
            for lit in vis:
                # solo en código, no en comentarios (sala: «5ºC» solo estaba en un comentario de account-rules.js)
                con = [p for p in fuentes if any(lit in l for l in _codigo(p))]
                # e2e que contienen el texto aunque el método no los enlace a este criterio
                sueltos = sorted(str(x.relative_to(copia)) for x in (copia / "tests").rglob("*.spec.*")
                                 if "node_modules" not in x.parts and str(x.relative_to(copia)) not in e2e
                                 and norm(lit) in norm(x.read_text(encoding="utf-8", errors="replace")))
                base = {"req": r["id"], "ac": c.get("n"), "texto": lit, "e2e": e2e, "unitarios": uni}
                if not con and lit in datos:
                    # Lo teclea el usuario en el GIVEN/WHEN («crea el socio "Pablo Ruiz"… ve "Pablo Ruiz"»): es un dato
                    # del ejemplo, no un texto de la app; no puede estar en src/ ni hay nada que mutar (material-montana11,
                    # F-5: la entrega avisaba de «Pablo Ruiz» y de la contraseña «Nieve2026»)
                    out.append({**base, "resultado": "dato del ejemplo: lo teclea el usuario, no es texto de la app", "grave": False})
                    continue
                if not con:
                    # La app lo compone (plantilla con el dato: «Reserva creada: » + material + fechas) y un e2e
                    # comprueba el texto entero: no es un aviso (material-montana2, FASE-1: 3 avisos así)
                    fijo = _prefijo_en_codigo(lit, fuentes)
                    comprobado = bool(sueltos) or any(norm(lit) in norm((copia / e).read_text(encoding="utf-8", errors="replace"))
                                                      for e in e2e if (copia / e).is_file())
                    if fijo and comprobado:
                        out.append({**base, "resultado": "lo compone el código y lo comprueba un e2e", "grave": False, "plantilla": fijo})
                    else:
                        out.append({**base, "resultado": "no está en el código", "grave": False})
                    continue
                clave = (lit, tuple(e2e), tuple(uni), tuple(sueltos))
                # Línea base: si los tests del criterio ya fallan sin mutar nada, cualquier mutante «muere» y no dice nada
                # (club, FASE-3: dos e2e rotos daban «lo detecta un e2e» a todo y la aceptación tardó 45 min)
                bkey = ("base", tuple(e2e), tuple(uni))
                tests_h = _hash_ficheros(copia, [*e2e, *uni])
                pbkey = "base:" + _sha(app.encode(), soporte.encode(), tests_h.encode())
                if bkey not in cache and pbkey in persistente["r"]:
                    cache[bkey] = tuple(persistente["r"][pbkey]["r"])
                if bkey not in cache:
                    # un fallo aislado se repite una vez (PcWindows: el primer e2e en frío agotó sus 30 s y dejó «sin
                    # comprobar» todos los textos del criterio)
                    cache[bkey] = ((not e2e or _dos_intentos(copia, ["npx", "playwright", "test", *e2e])),
                                   (not uni or _dos_intentos(copia, ["npx", "vitest", "run", *uni], 5)))
                    if all(cache[bkey]):   # un fallo (quizá intermitente) no se guarda: se vuelve a probar
                        persistente["r"][pbkey] = {"r": list(cache[bkey]), "t": time.time()}
                base_e2e, base_uni = cache[bkey]
                if not (base_e2e and base_uni):
                    fallan = ([*e2e] if not base_e2e else []) + ([*uni] if not base_uni else [])
                    # Si pasaron en la etapa, lo que falla puede ser este ordenador. Es un aviso leve solo si el arnés los ha
                    # vuelto a pasar sobre este mismo código (hsdd_reejecucion); que lo diga el JUnit del ejecutor no basta:
                    # fallan dos veces aquí, así que lo decide una persona
                    import hsdd_reejecucion
                    respaldo = all(hsdd_reejecucion.respalda(repo, f) for f in fallan)
                    if respaldo or all(_junit_pasa(repo, f) for f in fallan):
                        out.append({**base, "resultado": "sus tests pasaron en la etapa pero fallan en este ordenador: sin comprobar",
                                    "grave": not respaldo, "fallan_aqui": fallan})
                    else:
                        out.append({**base, "resultado": "sus tests ya fallan sin mutar nada", "grave": True, "fallan": fallan})
                    continue
                pkey = "mut:" + _sha(lit.encode(), _hash_ficheros(copia, [str(p.relative_to(copia)) for p in con]).encode(),
                                     _hash_ficheros(copia, [*e2e, *uni, *sueltos]).encode(), "|".join(e2e).encode(),
                                     "|".join(uni).encode(), "|".join(sueltos).encode(), soporte.encode())
                if clave not in cache and pkey in persistente["r"]:
                    cache[clave] = tuple(persistente["r"][pkey]["r"])
                    stats["de_cache"] += 1
                con_rel = [str(p.relative_to(copia)) for p in con]
                if clave not in cache and clave not in pendientes:
                    stats["ejecutados"] += 1
                    pendientes[clave] = (con_rel, lit, e2e, uni, sueltos, pkey)
                out.append(None)
                huecos.append((len(out) - 1, base, clave, con_rel, sueltos))
    # Los mutantes pendientes, repartidos entre las copias (cada una muta un texto a la vez): mismo resultado y mismo
    # orden que de uno en uno (material-montana11: 49 textos, 45 min de uno en uno)
    if pendientes:
        import queue, threading
        libres: "queue.Queue[Path]" = queue.Queue()
        for c in (copias or [copia]):
            libres.put(Path(c))
        cerrojo = threading.Lock()

        def trabajo(clave):
            c = libres.get()
            try:
                con_rel, lit, e2e, uni, sueltos, pkey = pendientes[clave]
                r = _un_mutante(c, con_rel, lit, e2e, uni, sueltos)
            finally:
                libres.put(c)
            with cerrojo:
                cache[clave] = r
                persistente["r"][pkey] = {"r": list(r), "t": time.time()}
                _guardar_cache(repo, persistente)   # tras cada mutante: si la etapa se corta, lo hecho no se pierde
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(copias or [copia])) as ex:
            list(ex.map(trabajo, list(pendientes)))
    for i, base, clave, con_rel, sueltos in huecos:
        muere_e2e, muere_uni, muere_suelto = cache[clave]
        e2e, uni = base["e2e"], base["unitarios"]
        res = ("lo detecta un e2e" if muere_e2e
               else "lo detecta un e2e que el método no enlaza a este criterio" if muere_suelto
               else "solo lo detecta un unitario" if muere_uni
               else "sin tests que lo comprueben" if not (e2e or uni) else "NINGÚN test lo detecta")
        out[i] = {**base, "resultado": res, "en": con_rel, "e2e_sueltos": sueltos if muere_suelto else [],
                  "grave": not (muere_e2e or muere_uni or muere_suelto),
                  "solo_unitario": muere_uni and not (muere_e2e or muere_suelto)}
    _guardar_cache(repo, persistente)
    return out


# ── 6. rojo comprobado (E3) ─────────────────────────────────────────────────────────────────────────────────────────
# El test de un criterio tiene que fallar sin el código que lo cumple. Nadie lo comprobaba (análisis 11: el test del
# criterio se escribe al final con el código a la vista; un `expect(true)` con el título del criterio contaba como
# prueba). Se copian los tests ligados a los criterios de la FASE sobre el árbol previo a ella y se ejecutan allí: el
# criterio cuyos tests pasan todos sin el código de la FASE no tiene rojo. Es un aviso: un criterio que ya se cumplía
# antes (una guarda que niega por omisión) también sale, y eso lo mira una persona.
def base_de_fase(repo: Path, fase) -> str | None:
    """El árbol previo a la FASE N: la aceptación de la FASE anterior más cercana (fase-K-accepted, K < N); sin ninguna,
    el padre del primer commit que toca src/."""
    try:
        n = int(re.sub(r"\D", "", str(fase)) or 0)
    except ValueError:
        n = 0
    for k in range(n - 1, -1, -1):
        if git(repo, "rev-parse", "-q", "--verify", f"fase-{k}-accepted^{{commit}}").strip():
            return f"fase-{k}-accepted"
    primero = git(repo, "log", "--reverse", "--format=%H", "--", "src").split()
    return (git(repo, "rev-parse", "-q", "--verify", primero[0] + "^").strip() or None) if primero else None


def _titulo(nombre: str) -> str:
    """El título del test sin sus describe: «FASE-0 · Entrar › AC-001-06 …» (Playwright) o «SEC-T-001 … > REQ-…» (Vitest)."""
    return re.split(r"\s+(?:›|>)\s+", (nombre or "").strip())[-1].strip()


def _tests_ligados(copia: Path, acc: dict, solo_must: bool = False) -> list[dict]:
    """Por criterio en el alcance: los tests que el método le enlaza, como (fichero relativo, título, es_e2e)."""
    out = []
    for r in acc.get("requirements", []):
        if (solo_must and r.get("priority") != "Must") or not _en_alcance(acc, r):
            continue
        for c in r.get("criteria", []):
            ts = []
            for t in c.get("tests", []):
                f = t.get("file") or ""
                p = copia / f if f and (copia / f).is_file() else next((x for x in copia.joinpath("tests").rglob(Path(f).name)
                                                                         if "node_modules" not in x.parts), None) if f else None
                if not p:
                    continue
                rel = str(p.relative_to(copia))
                e = "e2e" in (t.get("report") or "") or "/e2e/" in rel or ".spec." in rel
                k = (rel, _titulo(t.get("name") or ""), e)
                if k not in ts:
                    ts.append(k)
            if ts:
                out.append({"req": r["id"], "ac": c.get("n"), "tests": ts})
    return out


def _puerto_libre() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _con_entorno(c: list[str], env: dict) -> list[str]:
    """La orden con estas variables: `-e` en la caja, `env K=V` fuera."""
    if c[:2] == ["docker", "run"]:
        i = c.index("-w")
        return [*c[:i], *[x for k, v in env.items() for x in ("-e", f"{k}={v}")], *c[i:]]
    return ["env", *[f"{k}={v}" for k, v in env.items()], *c]


def _corre(copia: Path, cmd: list[str], minutos: int, env: dict | None = None) -> tuple[int, str]:
    """(código de salida, stdout) de la orden en la copia (en la caja si la hay); -1 si se pasó de tiempo."""
    c = _con_entorno(_comando(cmd, copia), env) if env else _comando(cmd, copia)
    try:
        r = subprocess.run(c, cwd=copia, capture_output=True, text=True, timeout=minutos * 60)
        return r.returncode, r.stdout
    except subprocess.TimeoutExpired:
        if c[:2] == ["docker", "run"]:
            subprocess.run(["docker", "kill", c[c.index("--name") + 1]], capture_output=True)
        return -1, ""
    except OSError as e:
        return -1, str(e)


def _resultados(copia: Path, uni: list[str], e2e: list[str], minutos: int = 10) -> tuple[dict, list[str]]:
    """Ejecuta esos ficheros en la copia y devuelve ({(nombre de fichero, título): «pasa»|«falla»|«saltado»}, errores).
    Un fichero que no carga (importa algo que aún no existe) no deja resultados: sus tests cuentan como «falla».
    Los e2e van con un puerto propio: con el del proyecto, Playwright reutilizaría un servidor ya en marcha, que puede
    ser el de otro código (reuseExistingServer)."""
    res, errores = {}, []
    if uni:
        out = copia / ".hsdd-rojo-vitest.json"
        rc, _ = _corre(copia, ["npx", "vitest", "run", "--reporter=json", f"--outputFile={out}", *uni], minutos)
        try:
            d = json.loads(out.read_text(encoding="utf-8"))
            for f in d.get("testResults", []):
                nombre = Path(f.get("name") or "").name
                for a in f.get("assertionResults", []):
                    st = a.get("status")
                    res[(nombre, (a.get("title") or "").strip())] = "pasa" if st == "passed" else "falla" if st == "failed" else "saltado"
                if not f.get("assertionResults"):
                    res[(nombre, "*")] = "falla"
        except (OSError, ValueError):
            errores.append(f"vitest no dejó resultados (salida {rc})")
        finally:
            out.unlink(missing_ok=True)
    if e2e:
        rc, so = _corre(copia, ["npx", "playwright", "test", "--reporter=json", *e2e], minutos, {"PORT": str(_puerto_libre())})
        try:
            d = json.loads(so[so.index("{"):] if "{" in so else so)

            def recorre(s):
                for sp in s.get("specs", []):
                    sts = [t.get("status") for t in sp.get("tests", [])]
                    res[(Path(sp.get("file") or s.get("file") or "").name, (sp.get("title") or "").strip())] = (
                        "saltado" if sts and all(x == "skipped" for x in sts) else "pasa" if sp.get("ok") and sts else "falla")
                for x in s.get("suites", []):
                    recorre(x)
            for s in d.get("suites", []):
                recorre(s)
            for e in d.get("errors", []):   # un fichero que no carga
                m = re.search(r"([\w.-]+\.spec\.[cm]?[jt]s)", json.dumps(e))
                if m:
                    res.setdefault((m.group(1), "*"), "falla")
            if d.get("errors"):
                # sin servidor (FASE-0: antes no hay app) no corre ningún test: sus ficheros fallan. En HEAD, el mismo
                # fallo deja el criterio sin comprobar, no con rojo
                for f in e2e:
                    n = Path(f).name
                    if not any(k[0] == n for k in res):
                        res[(n, "*")] = "falla"
        except (ValueError, AttributeError):
            errores.append(f"playwright no dejó resultados (salida {rc})")
    return res, errores


def _copia_en(repo: Path, ref: str, destino: Path) -> None:
    """Un worktree de `ref` en `destino`, con los node_modules del repo enlazados."""
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(destino), ref], check=True, capture_output=True)
    if (repo / "node_modules").is_dir():
        (destino / "node_modules").symlink_to(repo / "node_modules")


def _quita_copia(repo: Path, c: Path) -> None:
    subprocess.run(["pkill", "-f", f"{c}/node_modules/"], capture_output=True)   # servidores que dejaron los e2e
    subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(c)], capture_output=True)


def _prepara(repo: Path, ref: str, destino: Path, de_head: list[str]) -> None:
    """Worktree de `ref` con estos ficheros tal como están en HEAD y las dependencias (las del repo o instaladas)."""
    _copia_en(repo, ref, destino)
    for rel in de_head:
        contenido = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{rel}"], capture_output=True).stdout
        if not contenido and not (repo / rel).is_file():
            continue
        p = destino / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(contenido or (repo / rel).read_bytes())
    if not (destino / "node_modules").exists():
        # sin node_modules en el repo (la caja no los devuelve): se instalan los de HEAD, sin scripts, como los mutantes
        rc, _ = _corre(destino, ["npm", "ci" if (destino / "package-lock.json").exists() else "install", "--ignore-scripts",
                                 "--no-audit", "--no-fund"], 10)
        if rc != 0:
            raise OSError(f"no se pudieron instalar las dependencias en {ref} (npm, salida {rc})")


def rojo(repo: Path, fase, base: str | None = None, acc: dict | None = None, minutos: int = 15) -> dict:
    """Los tests de los criterios de la FASE, ejecutados sobre el árbol previo a ella con sus ficheros de HEAD (los
    tests, sus helpers y la configuración de la suite), y los mismos en HEAD como control: un test tiene rojo si pasa
    en HEAD y falla en el árbol previo; si pasa en los dos, no lo tiene; si falla en HEAD, no se sabe (no arranca el
    navegador, el servidor, o está roto). → {base, ejecutado, criterios, con_rojo, vacios, sin_ejecutar}."""
    import tempfile, time
    t0 = time.time()
    acc = acc if acc is not None else aceptacion(repo, fase)
    base = base or base_de_fase(repo, fase)
    out = {"base": base, "ejecutado": False, "criterios": 0, "con_rojo": 0, "vacios": [], "sin_ejecutar": []}
    if not base:
        out["error"] = "no hay árbol previo a la FASE (ni fase-<N-1>-accepted ni un commit antes de src/)"
        return out
    ligados = _tests_ligados(repo, acc)
    out["criterios"] = len(ligados)
    if not ligados:
        return out
    d = Path(tempfile.mkdtemp(prefix="hsdd-rojo-"))
    previo, actual = d / "previo", d / "actual"
    try:
        # de HEAD: los tests ligados, lo que los sostiene (helpers, fixtures, configuración) y nada de src/
        ficheros = sorted({t[0] for c in ligados for t in c["tests"]} | set(_soporte_tests(repo)))
        _prepara(repo, base, previo, ficheros)
        _prepara(repo, "HEAD", actual, [])
        uni = sorted({t[0] for c in ligados for t in c["tests"] if not t[2]})
        e2e = sorted({t[0] for c in ligados for t in c["tests"] if t[2]})
        res, errores = _resultados(previo, uni, e2e, minutos)
        res_h, errores_h = _resultados(actual, uni, e2e, minutos)
        out["ejecutado"] = bool(res) and bool(res_h)
        if errores or errores_h:
            out["errores"] = [*errores, *[f"en HEAD: {e}" for e in errores_h]]
        for c in ligados:
            sts = []
            for rel, tit, _ in c["tests"]:
                n = Path(rel).name
                antes = res.get((n, tit)) or res.get((n, "*"))
                ahora = res_h.get((n, tit)) or res_h.get((n, "*"))
                sts.append((f"{rel} › {tit}", "rojo" if ahora == "pasa" and antes == "falla" else "vacio" if ahora == "pasa" and antes == "pasa"
                            else "falla-head" if ahora == "falla" else "saltado" if "saltado" in (antes, ahora) else "sin"))
            base_c = {"req": c["req"], "ac": c["ac"]}
            if any(s == "rojo" for _, s in sts):
                out["con_rojo"] += 1
            elif sts and all(s == "vacio" for _, s in sts):
                out["vacios"].append({**base_c, "tests": [t for t, _ in sts], "resultado": f"pasa sin el código de la FASE (en {base})",
                                      "grave": False})
            else:
                fh = [t for t, s in sts if s == "falla-head"]
                out["sin_ejecutar"].append({**base_c, "tests": fh or [t for t, s in sts if s != "vacio"],
                                            "resultado": "también falla en HEAD: sin comprobar" if fh
                                            else "saltado" if any(s == "saltado" for _, s in sts) else "sin ejecutar en el árbol previo",
                                            "grave": False})
    except (subprocess.CalledProcessError, OSError) as e:
        out["error"] = f"no se pudo preparar el árbol previo ({base}) o HEAD: {str(e)[:200]}"
    finally:
        for c in (previo, actual):
            _quita_copia(repo, c)
        shutil.rmtree(d, ignore_errors=True)
    out["segundos"] = round(time.time() - t0)
    return out


# ── 7. mutantes de lógica (E3) ──────────────────────────────────────────────────────────────────────────────────────
# Los mutantes de texto no tocan reglas. Estos cambian, solo en las líneas de src/ que tocó la FASE: cada comparador
# (el borde: > frente a >=, === frente a !==), cada guarda `if (…) throw/return` (permiso, titular, return temprano:
# la condición pasa a `false`) y cada constante numérica (+1). Se pasan los tests de los criterios de la FASE; si
# todos siguen pasando, el mutante sobrevive y se avisa con fichero y línea. Con tope de tiempo: lo que no cabe se
# cuenta. Comparten copias, caja y caché con los de texto.
_CMP = {">=": ">", "<=": "<", ">": ">=", "<": "<=", "===": "!==", "!==": "===", "==": "!=", "!=": "=="}
_FUENTE_LOGICA = re.compile(r"\.(?:[cm]?js|jsx|ts|tsx)$")
_PRIORIDAD = {"comparador": 0, "guarda": 1, "constante": 2}


def _enmascara(l: str) -> str:
    """La línea con el contenido de las cadenas y el comentario final cambiados por espacios (misma longitud)."""
    out, i, q = list(l), 0, None
    while i < len(l):
        ch = l[i]
        if q:
            if ch == "\\":
                out[i] = " "
                if i + 1 < len(l):
                    out[i + 1] = " "
                i += 2
                continue
            if ch == q:
                q = None
            else:
                out[i] = " "
        elif ch in "'\"`":
            q = ch
        elif l.startswith("//", i):
            return "".join(out[:i]) + " " * (len(l) - i)
        i += 1
    return "".join(out)


def _cierra(m: str, i: int) -> int:
    """La posición del paréntesis que cierra el que abre en i (-1 si no cierra en la línea)."""
    n = 0
    for j in range(i, len(m)):
        n += (m[j] == "(") - (m[j] == ")")
        if n == 0:
            return j
    return -1


def _mutaciones_linea(l: str) -> list[tuple[str, str]]:
    """[(tipo, línea mutada)] de una línea de código: comparador, guarda y constante. Nada en comentarios, textos,
    imports ni marcado (HTML en plantillas)."""
    if _COMENTARIO.match(l) or re.match(r"\s*(import|export\s+\{[^}]*\}\s+from)\b", l) or re.search(r"</?[a-zA-Z][\w-]*[\s>/]", _enmascara(l)):
        return []
    m, out = _enmascara(l), []
    for x in re.finditer(r"(?<=\s)(===|!==|>=|<=|==|!=|>|<)(?=\s)", m):
        out.append(("comparador", l[:x.start()] + _CMP[x.group(1)] + l[x.end():]))
    for x in re.finditer(r"\bif\s*\(", m):
        c = _cierra(m, x.end() - 1)
        resto = m[c + 1:].lstrip() if c > 0 else ""
        if c > 0 and (re.match(r"(throw|return)\b", resto) or re.match(r"\{[^}]*\b(throw|return)\b", resto)) and l[x.end():c].strip() != "false":
            out.append(("guarda", l[:x.end()] + "false" + l[c:]))
    for x in re.finditer(r"(?<![\w.$])(\d+)(?![\w.])", m):
        out.append(("constante", l[:x.start()] + str(int(x.group(1)) + 1) + l[x.end():]))
    return out


def _lineas_tocadas(repo: Path, base: str) -> dict[str, list[int]]:
    """{fichero de src/: [líneas de HEAD añadidas o cambiadas desde base]}."""
    out: dict[str, list[int]] = {}
    f = None
    for l in git(repo, "diff", "-U0", "--no-color", "--no-ext-diff", f"{base}", "HEAD", "--", "src").splitlines():
        if l.startswith("+++ "):
            f = l[6:] if l.startswith("+++ b/") else None
        elif l.startswith("@@") and f and _FUENTE_LOGICA.search(f):
            m = re.search(r"\+(\d+)(?:,(\d+))?", l)
            ini, n = int(m.group(1)), int(m.group(2) or 1)
            out.setdefault(f, []).extend(range(ini, ini + n))
    return out


import threading as _threading
_E2E_UNO = _threading.Lock()


def _mata(copia: Path, uni: list, e2e: list, minutos: int) -> tuple[bool, bool]:
    """(muere con un unitario, muere con un e2e): para al primer fallo; si ya lo ve un unitario no corre los e2e.
    Los e2e, de uno en uno aunque haya varias copias: comparten node_modules (probablemente se pisan la caché de Vite) y
    a la vez fallan solos (montana12: con 3 copias a la vez «morían» los 8 mutantes de sesiones.js; de uno en uno, 4
    sobreviven, el del borde de 30 minutos entre ellos)."""
    mu = bool(uni) and _corre(copia, ["npx", "vitest", "run", "--bail=1", *uni], minutos)[0] != 0
    me = False
    if not mu and e2e:
        with _E2E_UNO:
            me = _corre(copia, ["npx", "playwright", "test", "--max-failures=1", *e2e], minutos, {"PORT": str(_puerto_libre())})[0] != 0
    return mu, me


def mutantes_logica(repo: Path, copia: Path, acc: dict, base: str | None, minutos: float | None = None,
                    copias: list[Path] | None = None) -> dict:
    """Mutantes de lógica en las líneas de src/ tocadas desde `base` (el árbol previo a la FASE), contra los tests de
    los criterios de la FASE. Tope: HSDD_MUT_LOGICA_MIN minutos (10) y HSDD_MUT_LOGICA_MAX mutantes (150)."""
    import time
    t0 = time.time()
    # 10 min por FASE (el dueño, 16-dic: con 20 no cabían en la aceptación; hasta que E4 mida los minutos por puerta)
    minutos = float(os.environ.get("HSDD_MUT_LOGICA_MIN", "10") or 10) if minutos is None else minutos
    tope_n = int(os.environ.get("HSDD_MUT_LOGICA_MAX", "150") or 150)
    out = {"base": base, "lineas": 0, "mutantes": 0, "ejecutados": 0, "de_cache": 0, "muertos": 0, "sobreviven": [],
           "sin_ejecutar": 0}
    if not base:
        out["error"] = "no hay árbol previo a la FASE: no se sabe qué líneas tocó"
        return out
    tocadas = _lineas_tocadas(repo, base)
    out["lineas"] = sum(len(v) for v in tocadas.values())
    todos = []
    for rel, ns in tocadas.items():
        p = copia / rel
        if not p.is_file():
            continue
        lineas = p.read_text(encoding="utf-8", errors="replace").split("\n")
        for n in ns:
            if 0 < n <= len(lineas):
                for tipo, nueva in _mutaciones_linea(lineas[n - 1]):
                    todos.append((rel, n, tipo, lineas[n - 1], nueva))
    todos.sort(key=lambda x: _PRIORIDAD[x[2]])
    out["mutantes"] = len(todos)
    if not todos:
        return out
    ligados = _tests_ligados(copia, acc)
    uni = sorted({t[0] for c in ligados for t in c["tests"] if not t[2]})
    e2e = sorted({t[0] for c in ligados for t in c["tests"] if t[2]})
    if not (uni or e2e):
        out["error"] = "los criterios de la FASE no tienen tests enlazados: nada con qué probar los mutantes"
        out["sin_ejecutar"] = len(todos)
        return out
    persistente = _leer_cache(repo)
    soporte = _hash_ficheros(copia, _soporte_tests(copia))
    tests_h = _hash_ficheros(copia, [*uni, *e2e])
    app = _hash_ficheros(copia, [str(p.relative_to(copia)) for p in (copia / "src").rglob("*") if p.is_file()])
    # línea base: los tests de los criterios pasan sin mutar nada (si no, cualquier mutante «muere» y no dice nada)
    pb = "logica-base:" + _sha(app.encode(), soporte.encode(), tests_h.encode())
    if pb not in persistente["r"]:
        if any(_mata(copia, uni, e2e, 10)) and any(_mata(copia, uni, e2e, 10)):
            out["error"] = "los tests de los criterios de la FASE ya fallan sin mutar nada: los mutantes no dirían nada"
            out["sin_ejecutar"] = len(todos)
            return out
        persistente["r"][pb] = {"r": [True], "t": time.time()}
    limite = t0 + minutos * 60
    claves = {}
    for i, (rel, n, tipo, antes, nueva) in enumerate(todos):
        claves[i] = "logica:" + _sha(rel.encode(), str(n).encode(), nueva.encode(), _hash_ficheros(copia, [rel]).encode(),
                                     tests_h.encode(), soporte.encode(), "|".join(uni).encode(), "|".join(e2e).encode())
    resultados: dict[int, tuple] = {}
    pendientes = []
    for i in range(len(todos)):
        if claves[i] in persistente["r"]:
            resultados[i] = tuple(persistente["r"][claves[i]]["r"])
            out["de_cache"] += 1
        elif len(pendientes) + out["de_cache"] < tope_n:
            pendientes.append(i)
    if pendientes:
        import queue, threading
        libres: "queue.Queue[Path]" = queue.Queue()
        for c in (copias or [copia]):
            libres.put(Path(c))
        cerrojo = threading.Lock()

        def trabajo(i):
            if time.time() >= limite:
                return
            c = libres.get()
            rel, n, tipo, antes, nueva = todos[i]
            f = c / rel
            original = f.read_text(encoding="utf-8", errors="replace")
            try:
                ls = original.split("\n")
                ls[n - 1] = nueva
                f.write_text("\n".join(ls), encoding="utf-8")
                r = _mata(c, uni, e2e, 5)
            finally:
                f.write_text(original, encoding="utf-8")
                libres.put(c)
            with cerrojo:
                resultados[i] = r
                out["ejecutados"] += 1
                persistente["r"][claves[i]] = {"r": list(r), "t": time.time()}
                _guardar_cache(repo, persistente)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(copias or [copia])) as ex:
            list(ex.map(trabajo, pendientes))
    for i, (rel, n, tipo, antes, nueva) in enumerate(todos):
        if i not in resultados:
            out["sin_ejecutar"] += 1
        elif any(resultados[i]):
            out["muertos"] += 1
        else:
            out["sobreviven"].append({"fichero": rel, "linea": n, "tipo": tipo, "antes": antes.strip(), "despues": nueva.strip(),
                                      "resultado": "ningún test de los criterios de la FASE lo detecta", "grave": False})
    if out["sin_ejecutar"]:
        out["tope"] = minutos if time.time() >= limite else tope_n
    out["segundos"] = round(time.time() - t0)
    _guardar_cache(repo, persistente)
    return out


def lint_capturas(repo: Path, fase: str | None = None) -> list[dict]:
    """`sdd lint --captures` del método (antes de aceptar): captura tras una comprobación por API sin aserción en
    pantalla, captura tomada por un test que no cita su criterio (club, REQ-F-008 AC4), una imagen para muchos
    criterios, ids citados que no existen. Los errores son graves."""
    r = subprocess.run(["node", str(SDD), "lint", "--captures", "--json", *(["--fase", str(fase)] if fase else [])],
                       cwd=repo, capture_output=True, text=True)
    try:
        hs = json.loads(r.stdout or "{}").get("findings") or []
    except json.JSONDecodeError:
        return []
    return [{"codigo": h.get("code"), "fichero": h.get("file"), "linea": h.get("line"), "req": h.get("req"), "ac": h.get("ac"),
             "mensaje": h.get("message"), "grave": h.get("severity") == "error"} for h in hs]


def _ultima_aceptacion(repo: Path) -> str | None:
    """La aceptación más reciente (fase-N-accepted o entrega-N) alcanzable desde HEAD."""
    r = subprocess.run(["git", "-C", str(repo), "describe", "--tags", "--abbrev=0", "--match", "fase-*-accepted",
                        "--match", "entrega-*"], capture_output=True, text=True)
    return r.stdout.strip() or None


def de_aceptacion(repo: Path, fase: str | None, con_mutantes: bool = True) -> dict:
    """Lo que corre la etapa de aceptación de una FASE (o el cierre, sin FASE): todo, con mutantes en una copia
    temporal (git worktree con los node_modules del repo), y lo deja en .sdd/hermes/fidelidad-<N|global>.json."""
    import shutil, tempfile
    acc = aceptacion(repo, fase)
    res = {"repo": str(repo), "fase": fase, "sha": git(repo, "rev-parse", "--short", "HEAD").strip(),
           "congelados": congelados(repo, _ultima_aceptacion(repo)), "capturas": capturas(repo, acc), "coherencia": coherencia(repo),
           "vinculos": [x for x in vinculos(repo, acc) if x.get("grave")], "lint_capturas": lint_capturas(repo, fase)}
    # E3: ¿los tests de los criterios de la FASE fallan sin su código? Aviso; HSDD_ROJO=0 lo apaga (y se dice)
    if con_mutantes and fase is not None and (repo / "src").is_dir():
        if os.environ.get("HSDD_ROJO", "").strip() == "0":
            res["rojo"] = {"error": "apagado con HSDD_ROJO=0"}
        else:
            try:
                res["rojo"] = rojo(repo, fase, acc=acc)
            except Exception as e:   # no se pudo: se dice, no se inventa
                res["rojo"] = {"error": str(e)[:300]}
    if con_mutantes and os.environ.get("HSDD_MUTANTES", "").strip() == "0":   # apagados a mano: se dice
        res["mutantes_error"] = "apagados con HSDD_MUTANTES=0"
    elif con_mutantes and (repo / "src").is_dir():
        copia = Path(tempfile.mkdtemp(prefix="hsdd-mut-")) / "c"
        extra: list[Path] = []
        try:
            subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(copia), "HEAD"], check=True,
                           capture_output=True)
            if (repo / "node_modules").is_dir():
                (copia / "node_modules").symlink_to(repo / "node_modules")
                # más copias para mutar varios textos a la vez (HSDD_MUT_COPIAS, 3 por omisión; material-montana11: 45 min
                # de uno en uno). Comparten node_modules: los e2e de cada copia levantan su propio servidor
                n = int(os.environ.get("HSDD_MUT_COPIAS", "3") or 1)
                for k in range(1, max(1, n)):
                    c = copia.parent / f"c{k}"
                    if subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(c), "HEAD"],
                                      capture_output=True).returncode == 0:
                        (c / "node_modules").symlink_to(repo / "node_modules")
                        extra.append(c)
            elif (copia / "package.json").exists():
                # Con la caja de GitHub el repo local no tiene node_modules (se instalaron en la caja): sin ellos la línea
                # base de los e2e fallaba y salía «sus tests ya fallan» como grave (taller3). Se instalan en la copia, como
                # en un despliegue; si no se puede, no hay mutantes (se dice), no tests rotos
                inst = ["npm", "ci"] if (copia / "package-lock.json").exists() else ["npm", "install"]
                r = subprocess.run([*inst, "--no-audit", "--no-fund"], cwd=copia, capture_output=True, text=True, timeout=600)
                if r.returncode != 0:
                    raise RuntimeError(f"no se pudieron instalar las dependencias para los mutantes ({' '.join(inst)}): "
                                       + (r.stderr or r.stdout).strip()[-200:])
                if "@playwright/test" in (copia / "package.json").read_text(errors="replace"):
                    subprocess.run(["npx", "playwright", "install", "chromium"], cwd=copia, capture_output=True, timeout=600)
            res["mutantes_cache"] = {}
            res["mutantes"] = mutantes(repo, copia, acc, stats=res["mutantes_cache"], copias=[copia, *extra])
            # E3: mutantes de lógica en las líneas de src/ de la FASE (aviso; HSDD_MUT_LOGICA=0 los apaga y se dice)
            if fase is not None:
                if os.environ.get("HSDD_MUT_LOGICA", "").strip() == "0":
                    res["mutantes_logica"] = {"error": "apagados con HSDD_MUT_LOGICA=0"}
                else:
                    try:
                        res["mutantes_logica"] = mutantes_logica(repo, copia, acc, base_de_fase(repo, fase), copias=[copia, *extra])
                    except Exception as e:
                        res["mutantes_logica"] = {"error": str(e)[:300]}
        except Exception as e:   # sin copia no hay mutantes: se dice, no se inventa
            res["mutantes_error"] = str(e)[:300]
        finally:
            for c in (copia, *extra):
                subprocess.run(["pkill", "-f", f"{c}/node_modules/"], capture_output=True)   # servidores que dejaron los e2e
                subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(c)], capture_output=True)
            shutil.rmtree(copia.parent, ignore_errors=True)
    res["graves"] = sum(1 for k in ("congelados", "capturas", "mutantes", "vinculos", "lint_capturas") for x in res.get(k, []) if x.get("grave")) \
        + sum(1 for x in res["coherencia"] if x.get("grave"))
    f = repo / ".sdd" / "hermes" / f"fidelidad-{fase or 'global'}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


# ── informe ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def todo(repo: Path) -> dict:
    acc = aceptacion(repo)
    return {"repo": str(repo), "sha": git(repo, "rev-parse", "--short", "HEAD").strip(),
            "congelados": congelados(repo), "vinculos": vinculos(repo, acc),
            "capturas": capturas(repo, acc), "coherencia": coherencia(repo), "lint_capturas": lint_capturas(repo)}


def texto(res: dict) -> str:
    L = [f"Fidelidad de {Path(res['repo']).name} en {res['sha']}"]
    def bloque(clave, titulo, linea):
        xs = res.get(clave) or []
        g = sum(1 for x in xs if x.get("grave"))
        L.append(f"\n{titulo}: {len(xs)} hallazgo(s), {g} grave(s)")
        for x in xs[:40]:
            L.append(("  ⛔ " if x.get("grave") else "  ⚠️ ") + linea(x))
    if "congelados" in res:
        bloque("congelados", "Tests congelados cambiados después", lambda x:
               f"{x['commit']} {x['fichero']} (congelado en {x['congelado_en']}, {x['lineas_cambiadas']} líneas): "
               f"{'autorizado' if x['autorizado'] else 'SIN autorizar'} — {x['autorizacion']}"
               + (f"; {', '.join(x['debilitamiento'])}" if x['debilitamiento'] else ""))
    if "vinculos" in res:
        bloque("vinculos", "Tests que citan un criterio sin sus textos", lambda x:
               f"{x['req']} AC{x['ac']} ← {x['fichero']} «{x['test'][:70]}»: "
               + (f"no comprueba {', '.join('«'+s+'»' for s in x['faltan_then'])} (THEN)" if x['faltan_then'] else "")
               + (f"{'; ' if x['faltan_then'] else ''}sin los datos {', '.join('«'+s+'»' for s in x['faltan_datos'][:4])}" if x['faltan_datos'] else ""))
    if "capturas" in res:
        bloque("capturas", "Capturas que no enseñan su criterio (o sin nada que comprobar)", lambda x:
               f"{x['req']} AC{x['ac']}: captura sin comprobar ({x['motivo']}) — {', '.join(x['capturas'][:2])}{'…' if len(x['capturas']) > 2 else ''}" if x.get("sin_comprobar") else
               f"{x['req']} AC{x['ac']}: no se ve {', '.join('«'+s+'»' for s in x['no_se_ve'])} en {', '.join(x['capturas'])}")
    if "lint_capturas" in res:
        bloque("lint_capturas", "Capturas antes de aceptar (sdd lint --captures)", lambda x:
               f"{x['fichero']}{':' + str(x['linea']) if x.get('linea') else ''} {x['codigo']}: {x['mensaje']}")
    if "mutantes" in res:
        xs = res["mutantes"]
        L.append(f"\nMutantes (texto que se ve, cambiado en el código): {len(xs)} — "
                 f"{sum(1 for x in xs if x['resultado'] == 'lo detecta un e2e')} los detecta un e2e, "
                 f"{sum(1 for x in xs if x.get('e2e_sueltos'))} un e2e no enlazado, "
                 f"{sum(1 for x in xs if x.get('solo_unitario'))} solo un unitario, "
                 f"{sum(1 for x in xs if x.get('grave') and x['resultado'] != 'sus tests ya fallan sin mutar nada')} ningún test, "
                 f"{sum(1 for x in xs if x['resultado'] == 'sus tests ya fallan sin mutar nada')} con sus tests ya rotos, "
                 f"{sum(1 for x in xs if x['resultado'] == 'no está en el código')} no están en el código")
        for x in xs:
            if x["resultado"] != "lo detecta un e2e":
                L.append(("  ⛔ " if x.get("grave") else "  ⚠️ ") + f"{x['req']} AC{x['ac']} «{x['texto']}»: {x['resultado']}"
                         + (f" (e2e: {', '.join(Path(e).name for e in x['e2e']) or 'ninguno'})" if x['resultado'] != 'no está en el código' else ""))
    if "coherencia" in res:
        bloque("coherencia", "Coherencia de los artefactos", lambda x: f"{x['donde']}: {x['detalle']}")
    return "\n".join(L)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    cmd, repo = sys.argv[1], Path(sys.argv[2]).resolve()
    if cmd == "todo":
        res = todo(repo)
    elif cmd == "aceptacion":   # aceptacion <repo> [--fase N] [--sin-mutantes]
        fa = sys.argv[sys.argv.index("--fase") + 1] if "--fase" in sys.argv else None
        res = de_aceptacion(repo, fa, "--sin-mutantes" not in sys.argv)
    elif cmd in ("vinculos", "capturas"):
        res = {"repo": str(repo), "sha": git(repo, "rev-parse", "--short", "HEAD").strip(), cmd: globals()[cmd](repo, aceptacion(repo))}
    elif cmd == "lint_capturas":
        res = {"repo": str(repo), "sha": git(repo, "rev-parse", "--short", "HEAD").strip(), cmd: lint_capturas(repo)}
    elif cmd == "mutantes":   # mutantes <repo> <copia>: la copia es un worktree con node_modules (se modifica y se restaura)
        copia = Path(sys.argv[3]).resolve()
        res = {"repo": str(repo), "sha": git(repo, "rev-parse", "--short", "HEAD").strip(),
               "mutantes": mutantes(repo, copia, aceptacion(repo), solo_must="--todos" not in sys.argv)}
    elif cmd == "rojo":   # rojo <repo> --fase N [--base REF]: los tests de los criterios de la FASE en el árbol previo
        fa = sys.argv[sys.argv.index("--fase") + 1] if "--fase" in sys.argv else "0"
        ba = sys.argv[sys.argv.index("--base") + 1] if "--base" in sys.argv else None
        res = {"repo": str(repo), "sha": git(repo, "rev-parse", "--short", "HEAD").strip(), "rojo": rojo(repo, fa, ba)}
    elif cmd == "logica":   # logica <repo> --fase N [--base REF] [--minutos M]: mutantes de lógica en copias de HEAD
        import tempfile
        fa = sys.argv[sys.argv.index("--fase") + 1] if "--fase" in sys.argv else "0"
        ba = sys.argv[sys.argv.index("--base") + 1] if "--base" in sys.argv else base_de_fase(repo, fa)
        mi = float(sys.argv[sys.argv.index("--minutos") + 1]) if "--minutos" in sys.argv else None
        d = Path(tempfile.mkdtemp(prefix="hsdd-mutl-"))
        cs = []
        try:
            for k in range(max(1, int(os.environ.get("HSDD_MUT_COPIAS", "3") or 1))):
                _copia_en(repo, "HEAD", d / f"c{k}")
                cs.append(d / f"c{k}")
            ml = mutantes_logica(repo, cs[0], aceptacion(repo, fa), ba, mi, copias=cs)
        finally:
            for c in cs:
                _quita_copia(repo, c)
            shutil.rmtree(d, ignore_errors=True)
        res = {"repo": str(repo), "sha": git(repo, "rev-parse", "--short", "HEAD").strip(), "mutantes_logica": ml}
    elif cmd in ("congelados", "coherencia"):
        res = {"repo": str(repo), "sha": git(repo, "rev-parse", "--short", "HEAD").strip(), cmd: globals()[cmd](repo)}
    else:
        sys.exit(__doc__)
    print(json.dumps(res, ensure_ascii=False, indent=1) if "--json" in sys.argv else texto(res))
