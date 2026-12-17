"""El arnés vuelve a pasar las pruebas del proyecto, fuera de la sesión del modelo, y su resultado decide.

Hasta aquí VERIFIED salía del JUnit que escribe el propio ejecutor (.sdd/junit), con frescura por fecha: un informe a
mano en verde con el código roto daba la puerta por buena (análisis 11). etapa.sh llama a esto tras aceptar una FASE y en
el cierre, antes de abrir la puerta:

  python3 hsdd_reejecucion.py <repo> vale           → sale 0 si la última sigue valiendo para el código de HEAD
  python3 hsdd_reejecucion.py <repo> [--fase N]     → imprime el registro (JSON) y lo deja en .sdd/hermes/reejecucion.json

1. Copia limpia de HEAD en un temporal (git clone: ni lo ignorado ni lo que quedó sin commit).
2. templates/caja/pruebas.mjs corre allí `test` y `acceptance` del Stack Profile, los e2e contra el build de producción y
   lo que falle, dos veces. En la caja (la imagen de executors/caja.sh, SIN token ni acceso a ~/.hermes; Apple container
   se arranca y la imagen se construye como allí) si se puede; si no, en este ordenador con un entorno mínimo. Sus informes se guardan fuera del repo ($HERMES_SDD_HOME/reejecucion/…), donde
   el ejecutor no escribe; si el código no cambió desde la última vez, valen esos y no se repite nada.
3. Publica en .sdd/junit: los informes del ejecutor con el resultado del arnés en cada caso (conservan sus adjuntos: las
   capturas y los vídeos son de aquella ejecución). Un caso que no está en la suite se quita. Lo que el ejecutor no
   trajo va a .sdd/junit/arnes.xml. Un informe caducado no se toca: sigue caducado, y sus capturas con él.
4. Evalúa con `sdd accept --junit-sha HEAD` y anota cada discrepancia.

El registro: estado (hecha | no_se_pudo | no_aplica), sha, donde (caja | anfitrion), servidor (build | desarrollo),
segundos, reusada, suites, ficheros (los de prueba que se pasaron), discrepancias [{tipo: falla | no_existe | saltada | pasa, fichero, test, mensaje}], fallan (cada
prueba en rojo, con su ruta en el repo; «recogida» si un requisito de la puerta ya sale FAILING por ella; si no, hsdd_textos.blockers la enseña
como BLOCKER), inestables, solo_build (fallan contra la app construida y pasan con el servidor del proyecto) y sin_reejecutar (lo que el ejecutor dio por bueno y aquí no se pudo volver a pasar).

HSDD_REEJECUTA=0 la apaga (consta como «apagada»), HSDD_REEJECUTA_CAJA=0 la corre siempre en este ordenador y
HSDD_REEJECUTA_MAX_S es su tope de tiempo (1800).
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SDD = RAIZ / "metodo" / "scripts" / "sdd.mjs"
REGISTRO = Path(".sdd") / "hermes" / "reejecucion.json"
# lo que puede cambiar sin que cambie el resultado de las pruebas (documentos y registros del método)
_DOCS = ("acceptance", "status", "task", "plan", "feedback", "audits", "intent", "changes")


def _git(repo: Path, *a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)


def _sdd(repo: Path, *a: str) -> dict:
    r = subprocess.run(["node", str(SDD), *a], cwd=repo, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise RuntimeError(f"sdd {' '.join(a[:3])} sale con {r.returncode}: {(r.stderr or r.stdout).strip()[-300:]}")


def mismo_codigo(repo: Path, sha: str) -> bool:
    """¿El código de HEAD es el de <sha>? (sin contar documentos ni registros)"""
    return bool(sha) and _git(repo, "diff", "--quiet", sha, "HEAD", "--", ".", *[f":(exclude){d}" for d in _DOCS]).returncode == 0


def leer(repo: Path) -> dict | None:
    """El registro de la última re-ejecución, si sigue valiendo para el código de HEAD."""
    try:
        r = json.loads((Path(repo) / REGISTRO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) and (not r.get("sha") or mismo_codigo(Path(repo), r["sha"])) else None


def respalda(repo: Path, fichero: str) -> bool:
    """¿El arnés ha pasado entero ese fichero de test, sin ningún fallo, sobre el código de HEAD?"""
    r = leer(Path(repo)) or {}
    es = lambda f: bool(f) and (f == fichero or fichero.endswith("/" + f))
    return any(es(f) for f in r.get("ficheros") or []) and not any(es(x.get("fichero")) for k in ("fallan", "solo_build") for x in r.get(k) or [])


# ── ejecutar ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _almacen(repo: Path) -> Path:
    casa = Path(os.environ.get("HERMES_SDD_HOME") or Path.home() / ".hermes" / "hermes-sdd")
    r = str(Path(repo).resolve())
    return casa / "reejecucion" / f"{re.sub(r'[^A-Za-z0-9-]+', '-', Path(r).name)}-{hashlib.sha256(r.encode()).hexdigest()[:8]}"


def _parar_caja(rt: str) -> None:
    """Para Apple container (una máquina virtual: en un Mac de 8 GB no puede quedarse encendida). Solo se registra si lo
    arrancó este proceso; con otra caja en marcha, o sin poder saberlo, se deja como está."""
    r = subprocess.run([rt, "ls", "-q"], capture_output=True, text=True)
    if r.returncode == 0 and not r.stdout.strip():
        subprocess.run([rt, "system", "stop"], capture_output=True)


def caja_y_motivo(repo: Path) -> tuple[tuple[str, str] | None, str]:
    """((runtime, imagen), "") de la caja local, preparada como la prepara executors/caja.sh: Apple container parado (su
    estado normal en el Mac) se arranca con `container system start`, y se para al acabar el proceso, y la imagen que falta se construye (y se para el
    constructor). Si no se puede: (None, qué falta y cómo se arregla, con el mensaje del ejecutor)."""
    if os.environ.get("HSDD_REEJECUTA_CAJA", "").strip() == "0":
        return None, "apagada con HSDD_REEJECUTA_CAJA=0"
    conf = {}
    try:
        conf = json.loads((Path(repo) / ".sdd/hermes/hermes-sdd.json").read_text()).get("caja") or {}
    except (OSError, ValueError, AttributeError):
        pass
    rt = conf.get("runtime") or ("container" if shutil.which("container") else "docker")
    if rt not in ("container", "docker") or not shutil.which(rt):
        return None, f"no está «{rt}» para la caja local (Apple container o Docker)"
    if rt == "container" and subprocess.run([rt, "system", "status"], capture_output=True).returncode != 0:
        atexit.register(_parar_caja, rt)   # lo que enciende el arnés lo apaga el arnés, al acabar este proceso
        try:
            ok = subprocess.run([rt, "system", "start"], capture_output=True, timeout=300).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        if not ok:
            return None, "Apple container no está en marcha: «container system start»"
    img = "hermes-sdd-caja:" + hashlib.sha1((RAIZ / "templates/caja/Containerfile").read_bytes()).hexdigest()[:12]
    bargs = []
    if rt == "docker" and platform.system() == "Linux":   # el agente de la caja es el usuario de aquí (executors/caja.sh)
        img += f"-u{os.getuid()}"
        bargs = ["--build-arg", f"CAJA_UID={os.getuid()}"]
    if subprocess.run([rt, "image", "inspect", img], capture_output=True).returncode != 0:
        try:
            r = subprocess.run([rt, "build", "-t", img, *bargs, "-f", str(RAIZ / "templates/caja/Containerfile"),
                                str(RAIZ / "templates/caja")], capture_output=True, text=True, timeout=3600)
            err = "" if r.returncode == 0 else (r.stderr or r.stdout).strip()[-300:].replace("\n", " ")
        except subprocess.TimeoutExpired:
            err = "pasó de una hora"
        if rt == "container":   # el constructor es otra máquina de 2 GB: con 8 GB en el Mac no puede quedarse encendido
            subprocess.run([rt, "builder", "stop"], capture_output=True)
        if err:
            return None, f"no se pudo construir la imagen de la caja ({img}): {err}"
    return (rt, img), ""


def caja(repo: Path) -> tuple[str, str] | None:
    """(runtime, imagen) de la caja local, arrancada y con su imagen; None: no se pudo (el motivo, caja_y_motivo)."""
    return caja_y_motivo(repo)[0]


def _ejecutar(repo: Path, salida: Path) -> dict:
    """Corre pruebas.mjs sobre una copia limpia de HEAD; deja los informes en <salida> y devuelve su resultado.json."""
    c, motivo = caja_y_motivo(repo)
    tope = int(os.environ.get("HSDD_REEJECUTA_MAX_S") or 1800)
    tmp = Path(tempfile.mkdtemp(prefix="hsdd-pruebas-")).resolve()
    copia, sal = tmp / "proyecto", tmp / "salida"
    sal.mkdir()
    p = None
    nombre = f"sdd-pruebas-{os.getpid()}"
    t0 = time.time()
    try:
        r = subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(repo), str(copia)], capture_output=True, text=True)
        if r.returncode != 0:
            return {"error": "no se pudo copiar el commit: " + r.stderr.strip()[-200:], "donde": None}
        _git(copia, "checkout", "-q", _git(repo, "rev-parse", "HEAD").stdout.strip())
        _git(copia, "remote", "remove", "origin")
        if c:
            cache = Path(os.environ.get("HERMES_SDD_CAJA_CACHE") or Path.home() / ".cache" / "hermes-sdd-caja")
            cache.mkdir(parents=True, exist_ok=True)
            orden = [c[0], "run", "--rm", "--name", nombre, "-m", os.environ.get("HERMES_SDD_CAJA_MEMORIA") or "3G",
                     "--cpus", os.environ.get("HERMES_SDD_CAJA_CPUS") or "3", "-v", f"{copia}:/proyecto",
                     "--mount", f"type=bind,source={RAIZ},target=/arnes,readonly", "-v", f"{cache}:/cache", "-v", f"{sal}:/salida", c[1],
                     "bash", "-c", "git config --global --add safe.directory /proyecto; exec node /arnes/templates/caja/pruebas.mjs /proyecto /arnes /salida"]
            env = dict(os.environ)
        else:
            orden = ["node", str(RAIZ / "templates/caja/pruebas.mjs"), str(copia), str(RAIZ), str(sal)]
            # ni tokens ni claves de este ordenador: solo lo que npm, node y el navegador necesitan
            env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "SHELL", "npm_config_cache",
                                              "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "SystemRoot") if k in os.environ}
        with open(tmp / "orden.log", "wb") as log:
            p = subprocess.Popen(orden, cwd=tmp, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            cortada = False
            try:
                p.wait(timeout=tope)
            except subprocess.TimeoutExpired:
                cortada = True
        try:
            res = json.loads((sal / "resultado.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            res = {"suites": {}, "error": "no llegó a empezar: " + (tmp / "orden.log").read_text(errors="replace").strip()[-300:]}
        if cortada:
            res["error"] = f"pasó de su tope de tiempo ({tope} s)"
        elif not res.get("terminado") and not res.get("error"):
            res["error"] = "se cortó a medias: " + (tmp / "orden.log").read_text(errors="replace").strip()[-300:]
        res.update(donde="caja" if c else "anfitrion", total_s=round(time.time() - t0))
        if not c and motivo:
            res["sin_caja"] = motivo
        shutil.rmtree(salida, ignore_errors=True)
        shutil.copytree(sal, salida)
        return res
    finally:
        if c:
            subprocess.run([c[0], "stop" if c[0] == "container" else "kill", nombre], capture_output=True)
            subprocess.run([c[0], "rm", "-f", nombre], capture_output=True)
        if p:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (OSError, PermissionError):
                pass
            subprocess.run(["pkill", "-f", f"{copia}/"], capture_output=True)   # servidores que dejaron las pruebas
        shutil.rmtree(tmp, ignore_errors=True)


# ── informes ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _xml(f: Path) -> ET.Element:
    t = f.read_text(encoding="utf-8", errors="replace")
    return ET.fromstring(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t).lstrip("﻿"))


def _clave(tc: ET.Element) -> tuple[str, str]:
    """(fichero, nombre) de un caso. Con la ruta como la escribió cada informe: «tests/unit/a.test.js» o «a.spec.js»."""
    return (tc.get("classname") or tc.get("file") or "").replace("\\", "/").removeprefix("./"), tc.get("name") or ""


def _estado(tc: ET.Element) -> tuple[str, str]:
    for h in tc:
        if h.tag in ("failure", "error"):
            # el primer renglón que dice qué pasó, sin colores de terminal
            t = re.sub(r"\x1b?\[[0-9;]*m", "", (h.get("message") or "") + "\n" + (h.text or ""))
            return "falla", next((l.strip() for l in t.splitlines() if re.search(r"error|expected|timeout", l, re.I)), t.strip().split("\n")[0])[:240]
    return ("saltada", "") if tc.find("skipped") is not None else ("pasa", "")


def _peor(a: str, b: str) -> str:
    return max(a, b, key=["pasa", "saltada", "falla"].index)


def resultado_arnes(salida: Path, res: dict) -> tuple[dict, list, list]:
    """{clave: (estado, mensaje)} tras los intentos, las claves inestables (fallaron y, al repetirlas, pasaron) y las que
    fallan dos veces contra la app construida y pasan con el servidor del proyecto: cuentan como pasan (puede ser el
    cambio de servidor), con un aviso grave para que lo decida una persona."""
    out, inestables, solo_build = {}, [], []
    for s in res.get("suites") or {}:
        v = []
        for n in (1, 2, 3):
            d: dict = {}
            for f in sorted(salida.glob(f"{s}-{n}*.xml")):
                for tc in _xml(f).iter("testcase"):
                    e, m = _estado(tc)
                    k = _clave(tc)
                    d[k] = (_peor(e, d[k][0]), m or d[k][1]) if k in d else (e, m)
            v.append(d)
        for k, (e, m) in v[0].items():
            if e == "falla" and k in v[1]:
                e, m = v[1][k]
                if e == "pasa":
                    inestables.append(k)
                elif e == "falla" and v[2].get(k, ("",))[0] == "pasa":
                    solo_build.append({"fichero": k[0], "test": k[1], "mensaje": m})
                    e, m = "pasa", ""
            out[k] = (e, m)
    return out, inestables, solo_build


def _poner(tc: ET.Element, estado: str, mensaje: str) -> None:
    for h in [h for h in tc if h.tag in ("failure", "error", "skipped")]:
        tc.remove(h)
    if estado == "falla":
        ET.SubElement(tc, "failure", {"message": f"re-ejecutada por el arnés: {mensaje}"})
    elif estado == "saltada":
        ET.SubElement(tc, "skipped")


def _sha(f: Path) -> str:
    return hashlib.sha256(f.read_bytes()).hexdigest()


def publicar(repo: Path, almacen: Path, arnes: dict) -> dict:
    """Pone en .sdd/junit el resultado del arnés y devuelve {discrepancias, sin_reejecutar, decia}."""
    jd = repo / ".sdd" / "junit"
    jd.mkdir(parents=True, exist_ok=True)
    (jd / "arnes.xml").unlink(missing_ok=True)
    frescos = {str((repo / j["path"]).resolve()) for j in _sdd(repo, "accept", "--json", "--no-out").get("junit") or [] if j.get("fresh")}
    orig, fpub = almacen / "ejecutor", almacen / "publicado.json"
    try:
        pub = json.loads(fpub.read_text())
    except (OSError, ValueError):
        pub = {}
    orig.mkdir(parents=True, exist_ok=True)
    existen = {Path(x).name for x in _git(repo, "ls-files", "-z").stdout.split("\0") if x}
    corridos = {k[0] for k in arnes}
    cubiertos, dec, sin, decia, nuevo = set(), {}, {}, {}, {}
    for f in sorted(jd.rglob("*.xml")):
        if str(f.resolve()) not in frescos:
            continue
        rel = str(f.relative_to(jd))
        o = orig / rel.replace("/", "__")
        if not (pub.get(rel) == _sha(f) and o.is_file()):   # lo escribió el ejecutor (no es lo que se publicó la vez anterior)
            shutil.copyfile(f, o)
        try:
            raiz = _xml(o)
        except ET.ParseError as e:
            dec[(rel, "")] = {"tipo": "no_existe", "fichero": f".sdd/junit/{rel}", "test": "(el informe entero)", "mensaje": f"no es XML legible: {e}"}
            f.unlink()
            continue
        for padre in [raiz, *raiz.iter("testsuite")]:
            for tc in [x for x in padre if x.tag == "testcase"]:
                k = _clave(tc)
                antes = _estado(tc)[0]
                decia[k] = _peor(antes, decia.get(k, "pasa"))
                if k in arnes:
                    cubiertos.add(k)
                    e, m = arnes[k]
                    if e != antes:
                        _poner(tc, e, m)
                        dec[k] = {"tipo": e, "fichero": k[0], "test": k[1], **({"mensaje": m} if m else {})}
                elif k[0] in corridos or Path(k[0]).name not in existen:   # su fichero se pasó entero, o no está en el commit
                    padre.remove(tc)
                    if antes != "saltada":
                        dec[k] = {"tipo": "no_existe", "fichero": k[0], "test": k[1]}
                elif antes == "pasa":
                    sin[k] = {"fichero": k[0], "test": k[1]}
        ET.ElementTree(raiz).write(f, encoding="utf-8", xml_declaration=True)
        nuevo[rel] = _sha(f)
    faltan = {k: v for k, v in arnes.items() if k not in cubiertos}
    if faltan:
        raiz = ET.Element("testsuites", {"name": "arnes"})
        s = ET.SubElement(raiz, "testsuite", {"name": "pruebas pasadas por el arnés"})
        for (fich, nom), (e, m) in faltan.items():
            _poner(ET.SubElement(s, "testcase", {"classname": fich, "name": nom}), e, m)
        ET.ElementTree(raiz).write(jd / "arnes.xml", encoding="utf-8", xml_declaration=True)
    fpub.write_text(json.dumps(nuevo), encoding="utf-8")
    return {"discrepancias": list(dec.values()), "sin_reejecutar": list(sin.values()), "decia": decia}


# ── todo ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _recogidas(repo: Path, fase: str | None) -> set:
    """Las pruebas en rojo de un requisito que la puerta ya enseña sin cumplir (o que una persona ya eximió)."""
    parcial = repo / ".sdd" / "hermes" / "entrega-parcial"
    fases = [fase] if fase else (parcial.read_text().split() if parcial.is_file() and parcial.read_text().strip() else [None])
    out = set()
    for f in fases:
        for r in _sdd(repo, "accept", "--json", "--no-out", "--junit-sha", "HEAD", *(["--fase", f] if f else [])).get("requirements", []):
            if r.get("in_scope") and r.get("verdict") in ("FAILING", "WAIVED"):
                out |= {t.get("name") for c in r.get("criteria", []) for t in c.get("tests", []) if t.get("status") in ("fail", "error")}
    return out


def reejecutar(repo: Path, fase: str | None = None) -> dict:
    repo = Path(repo).resolve()
    sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
    base = {"estado": "no_aplica", "sha": sha, "fase": fase, "cuando": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if os.environ.get("HSDD_REEJECUTA", "").strip() == "0":
        return {**base, "estado": "apagada", "motivo": "apagada con HSDD_REEJECUTA=0"}
    if not (repo / "package.json").is_file():
        return {**base, "motivo": "no es un proyecto Node: el arnés no sabe instalar sus dependencias"}
    almacen = _almacen(repo)
    salida, meta = almacen / "salida", almacen / "meta.json"
    almacen.mkdir(parents=True, exist_ok=True)
    try:
        m = json.loads(meta.read_text())
    except (OSError, ValueError):
        m = {}
    reusada = m.get("completa") is True and mismo_codigo(repo, m.get("sha", ""))
    if reusada:
        res = m["res"]
    else:
        res = _ejecutar(repo, salida)
        suites = res.get("suites") or {}
        completa = not res.get("error") and bool(suites) and all(s["estado"] == "hecha" for s in suites.values())
        meta.write_text(json.dumps({"sha": sha, "completa": completa, "res": res}), encoding="utf-8")
    suites = res.get("suites") or {}
    if not suites and not res.get("error"):
        return {**base, "motivo": "el Stack Profile no dice cómo pasar las pruebas (test, acceptance)"}
    errores = [res["error"]] if res.get("error") else []
    errores += [f"{'las pruebas de recorrido' if n == 'e2e' else 'las pruebas unitarias'}: {s.get('error') or 'ningún caso'}" for n, s in suites.items() if s["estado"] != "hecha"]
    reg = {**base, "estado": "no_se_pudo" if errores else "hecha", "donde": res.get("donde"), "servidor": res.get("servidor"),
           "segundos": 0 if reusada else res.get("total_s"), "reusada": reusada, "pasos_s": res.get("segundos"), "suites": suites,
           "discrepancias": [], "fallan": [], "inestables": [], "solo_build": [], "sin_reejecutar": [], **({"error": "; ".join(errores)[:600]} if errores else {})}
    arnes, inestables, solo_build = resultado_arnes(salida, res) if salida.is_dir() else ({}, [], [])
    if not arnes:   # nada que publicar: el informe del ejecutor se queda como está y la puerta lo dice
        return reg
    p = publicar(repo, almacen, arnes)
    rojas = [k for k, (e, _) in arnes.items() if e == "falla"]
    rec = _recogidas(repo, fase) if rojas else set()
    en_repo: dict = {}
    for x in _git(repo, "ls-files", "-z").stdout.split("\0"):
        en_repo.setdefault(Path(x).name, []).append(x)
    def ruta(f):   # Playwright escribe solo el nombre del fichero: su ruta en el repo, si no hay dos iguales
        c = [x for x in en_repo.get(Path(f).name, []) if x.endswith(f)]
        return c[0] if len(c) == 1 else f
    reg.update(ficheros=sorted({ruta(k[0]) for k in arnes}), solo_build=solo_build, discrepancias=p["discrepancias"], sin_reejecutar=p["sin_reejecutar"], inestables=[{"fichero": k[0], "test": k[1]} for k in inestables],
               fallan=[{"fichero": ruta(k[0]), "test": k[1], "mensaje": arnes[k][1], "ejecutor": p["decia"].get(k), "recogida": k[1] in rec} for k in rojas])
    # el libro y, si algo cambia respecto a lo que escribió el ejecutor, su informe versionado
    informe = Path("acceptance") / "ACCEPTANCE-REPORT.md"
    cambia = bool(p["discrepancias"]) and (repo / informe).is_file()
    _sdd(repo, "accept", "--json", "--junit-sha", "HEAD", *(["--fase", fase] if fase else []), *(["--report", str(informe)] if cambia else []))
    if cambia:   # el informe y su manifiesto, en un commit: con el árbol sucio el notario no firma
        docs = [str(informe), f"acceptance/evidence-manifest-{f'FASE-{fase}' if fase else 'all'}.json"]
        docs = [d for d in docs if (repo / d).is_file()]
        _git(repo, "add", "--", *docs)
        if _git(repo, "diff", "--cached", "--quiet", "--", *docs).returncode and \
           _git(repo, "commit", "-qm", f"docs(acceptance): verdicts with the harness's own test run at {sha[:7]}", "--", *docs).returncode:
            _git(repo, "reset", "-q", "--", *docs)   # un hook lo rechaza: el informe versionado se queda como estaba
            _git(repo, "checkout", "-q", "--", *[d for d in docs if _git(repo, "ls-files", "--error-unmatch", d).returncode == 0])
    return reg


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # etapa cortada: pasa por los «finally» (contenedor, copia)
    _repo = Path(sys.argv[1]).resolve()
    if sys.argv[2:3] == ["vale"]:
        sys.exit(0 if leer(_repo) else 1)
    _fase = sys.argv[sys.argv.index("--fase") + 1] if "--fase" in sys.argv else None
    try:
        _r = reejecutar(_repo, _fase)
    except Exception as e:   # no saberlo no es «bien»: la puerta lo enseña y la decide una persona
        _r = {"estado": "no_se_pudo", "sha": _git(_repo, "rev-parse", "HEAD").stdout.strip(), "fase": _fase, "error": f"{type(e).__name__}: {e}"[:600]}
    _f = _repo / REGISTRO
    _f.parent.mkdir(parents=True, exist_ok=True)
    _f.write_text(json.dumps(_r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(_r, ensure_ascii=False))
