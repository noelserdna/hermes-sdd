"""«Hecho» significa desplegable: la app arranca como en producción y responde fuera de localhost.

El taller se entregó con todos los criterios verificados y no se podía desplegar: su servidor escuchaba solo en
127.0.0.1, package.json no tenía `start` ni `build` y no había README. Esta comprobación, sin LLM, la hace el cierre
antes de abrir la puerta de entrega; la revisión del encargado la enseña en la puerta (y un fallo es grave: Jev no
entrega sola una app que no arranca).

  python3 hsdd_desplegable.py <repo>   → {"ok": true|false|null, "fallos": [...], "hecho": [...], "url": …}

ok null: no se sabe arrancar este tipo de proyecto (hoy, solo Node con package.json), o no hay caja («sin_caja»).
Dónde: instalar, construir, el primer acceso y arrancar ejecutan código que escribió el agente (scripts de ciclo de vida de
npm, el build, npm start, la orden del README), así que corren en la caja (la imagen de executors/caja.sh, sin token ni
acceso a ~/.hermes: templates/caja/desplegable.sh), como la re-ejecución de las pruebas (hsdd_reejecucion). Sin caja
no se ejecuta nada en este ordenador: sale «sin comprobar» (ok null, sin_caja) y la puerta lo enseña como aviso grave.
primer_acceso: {"ok", "fallos", "hecho", "paso"}: si la app tiene cuentas, el README dice cómo crear la primera y, en la
copia limpia, ese paso funciona (no cambia «ok»; la puerta de entrega lo enseña como aviso grave).
Proyecto Node: README.md que diga cómo arrancarla; script `start`; si hay `build`, se construye; `npm start` con
PORT libre, HOST=0.0.0.0 y NODE_ENV=production tiene que responder por HTTP en ese puerto y no escuchar solo en
localhost. Un proyecto puede desactivarla con `"desplegable": false` en .sdd/hermes/hermes-sdd.json.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ESPERA_ARRANQUE_S = 40
ESPERA_BUILD_S = 300


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _solo_local(salida: Path, puerto: int) -> bool | None:
    """True si todo lo que escucha en el puerto es 127.0.0.1/::1, según lo que dejó la caja (/proc/net/tcp* o lsof);
    None si no se puede saber."""
    dirs = []
    f = salida / "escucha"
    if f.is_file():   # «sl local_address rem_address st …»: dirección en hex (IPv4 al revés), st 0A = LISTEN
        for l in f.read_text(errors="replace").splitlines():
            c = l.split()
            if len(c) > 3 and ":" in c[1] and c[3] == "0A" and int(c[1].rsplit(":", 1)[1], 16) == puerto:
                dirs.append(c[1].rsplit(":", 1)[0])
        return all(d.endswith("7F") or d == "00000000000000000000000001000000" for d in dirs) if dirs else None
    f = salida / "escucha.lsof"
    if f.is_file():
        dirs = [l.split()[8] for l in f.read_text(errors="replace").splitlines()[1:] if len(l.split()) > 8]
        return all(d.startswith(("127.", "[::1]", "localhost")) for d in dirs) if dirs else None
    return None


# ------------------------------------------------------------------ primer acceso desde cero
# montana12 constaba Must 13/13 y no se podía usar desde cero: nada creaba al encargado ni a la junta, salvo el sembrador
# de la demo (análisis 11; auditoría ciega M3a). Una app con cuentas tiene que decir en su README cómo se crea la primera
# (o con qué se entra la primera vez), y en la copia limpia ese paso tiene que funcionar. Va aparte de «ok»: no dispara
# la pasada de arreglo del cierre (podría dar falsos rojos) y la puerta de entrega lo enseña como aviso grave.
CUENTAS = re.compile(r"scrypt|bcrypt|argon2|pbkdf2|contrase[ñn]a|password|passwd", re.I)
DIRS_CODIGO = ("src", "server", "app", "lib", "api", "backend")
EXT_CODIGO = {".js", ".mjs", ".cjs", ".ts", ".mts", ".jsx", ".tsx", ".vue", ".svelte", ".py", ".rb", ".go", ".php"}
SECCION_ACCESO = re.compile(r"cuenta|usuari|encargad|administr|\badmin|primer|inicial|semilla|\bseed|\balta\b|acceso|"
                            r"credencial|account|\buser|sign ?up|registr|login|entrar", re.I)
# órdenes de instalar, probar o arrancar: no crean la primera cuenta
BASICA = re.compile(r"^(?:npm (?:ci|install|i|test|t|start|run (?:build|start|dev|test|lint|preview|format|typecheck|"
                    r"test:\S+|e2e\S*|serve))\b|npx (?:playwright|vitest|eslint|vite|prettier)\b|(?:yarn|pnpm)(?: (?:install|"
                    r"build|start|dev|test|lint))?$|cd\b|git\b|open\b|curl\b)")
PERMITIDAS = {"npm", "npx", "node", "yarn", "pnpm", "cp", "mkdir"}
CREDENCIAL_EN_TEXTO = re.compile(r"(?:usuari[oa]|correo|e-?mail|user)\W[^\n]{0,80}(?:contrase[ñn]a|password|clave)", re.I)
ESPERA_PASO_S = 120
CLAVE_DE_PRUEBA = "Hsdd-Prueba-2026!"


def _tiene_cuentas(repo: Path) -> str | None:
    """Fichero de código (no de pruebas) que maneja contraseñas, o None si la app no tiene cuentas."""
    candidatos = [p for p in sorted(repo.glob("*")) if p.is_file() and p.suffix in EXT_CODIGO]
    for d in DIRS_CODIGO:
        if (repo / d).is_dir():
            candidatos += [p for p in sorted((repo / d).rglob("*")) if p.is_file() and p.suffix in EXT_CODIGO
                           and not {"node_modules", "dist", "build", "test", "tests", "__tests__"} & set(p.relative_to(repo).parts)]
    for p in candidatos[:3000]:
        try:
            if CUENTAS.search(p.read_text(errors="replace")[:400_000]):
                return str(p.relative_to(repo))
        except OSError:
            continue
    return None


def _secciones(texto: str) -> list[dict]:
    """El README por secciones: [{titulo, prosa, bloques: [[orden, …]]}]; un bloque es un ``` o un sangrado de 4."""
    secs, cur = [], {"titulo": "", "prosa": "", "bloques": []}
    lineas, i = texto.splitlines(), 0
    while i < len(lineas):
        l = lineas[i]
        if l.lstrip().startswith("```"):
            j = i + 1
            while j < len(lineas) and not lineas[j].lstrip().startswith("```"):
                j += 1
            cur["bloques"].append(lineas[i + 1:j]); i = j + 1; continue
        if l.startswith(("    ", "\t")) and l.strip() and (i == 0 or not lineas[i - 1].strip() or lineas[i - 1].startswith(("    ", "\t"))):
            j = i
            while j < len(lineas) and (lineas[j].startswith(("    ", "\t")) or not lineas[j].strip()):
                j += 1
            cur["bloques"].append([x.strip() for x in lineas[i:j] if x.strip()]); i = j; continue
        if re.match(r"#{1,6}\s", l):
            secs.append(cur); cur = {"titulo": l.lstrip("#").strip(), "prosa": "", "bloques": []}
        else:
            cur["prosa"] += l + "\n"
        i += 1
    secs.append(cur)
    return secs


def _ordenes(bloque: list[str]) -> list[str]:
    """Órdenes de un bloque: une las líneas que acaban en «\\», quita el «$ » del prompt y los comentarios."""
    out, acc = [], ""
    for l in bloque:
        l = re.sub(r"^\s*\$\s+", "", l.rstrip())
        if l.endswith("\\"):
            acc += l[:-1] + " "; continue
        l = (acc + l).strip(); acc = ""
        l = re.sub(r"\s+#.*$", "", l) if not l.startswith("#") else ""
        if l:
            out.append(l)
    return out


def _sin_variables(orden: str) -> str:
    return re.sub(r"^(?:[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"]*\"|'[^']*'|\S*)\s+)+", "", orden).strip()


def _es_basica(orden: str) -> bool:
    return all(BASICA.match(_sin_variables(p.strip())) or not p.strip() for p in re.split(r"&&|\|\||;", orden))


def claves_del_readme(texto: str) -> list[str]:
    """Las variables de contraseña que nombra el README: reciben una clave de prueba al ejecutar el paso."""
    return sorted(set(re.findall(r"\b([A-Z][A-Z0-9_]*(?:CONTRASE[NÑ]A|PASSWORD|PASS|CLAVE|SECRET)[A-Z0-9_]*)\b", texto)))


def no_permitida(paso: list[str]) -> str | None:
    """La primera orden del paso que no es de Node ni de copiar ficheros dentro de la copia (el README lo escribió el agente)."""
    return next((o for o in paso for p in re.split(r"&&|\|\||;|\|", o) if p.strip()
                 and ((_sin_variables(p).split() or [""])[0] not in PERMITIDAS
                      or re.search(r"(?:^|\s)(?:/|~|\.\.)", _sin_variables(p)))), None)


def primer_acceso(repo: Path) -> dict:
    """¿Puede alguien entrar por primera vez en la app recién instalada? (solo lee: el paso lo ejecuta la caja)
    → {"ok": True|False, "fallos": [...], "hecho": [...], "paso": [órdenes del README]}
    Sin cuentas en el código: ok. Con cuentas: el README tiene que tener una sección de la primera cuenta (o del primer
    acceso) con su orden o con las credenciales."""
    repo = Path(repo)
    donde = _tiene_cuentas(repo)
    if not donde:
        return {"ok": True, "fallos": [], "hecho": ["la app no tiene cuentas: se entra sin crear nada"], "paso": []}
    readme = next((p for p in (repo / "README.md", repo / "readme.md", repo / "README") if p.exists()), None)
    texto = readme.read_text(errors="replace") if readme else ""
    paso, credenciales, seccion = [], False, ""
    for s in _secciones(texto):
        if not SECCION_ACCESO.search(s["titulo"] + "\n" + s["prosa"]):
            continue
        ordenes = [o for b in s["bloques"] for o in _ordenes(b) if not _es_basica(o)]
        if ordenes:
            paso, seccion = ordenes, s["titulo"]; break
        if not credenciales and CREDENCIAL_EN_TEXTO.search(s["prosa"]):
            credenciales, seccion = True, s["titulo"]
    if not paso and not credenciales:
        return {"ok": False, "paso": [], "hecho": [], "fallos": [
            f"la app tiene cuentas (contraseñas en {donde}) y el README no dice cómo crear la primera cuenta ni con qué se "
            "entra la primera vez: instalada desde cero, nadie puede usarla"]}
    if not paso:
        return {"ok": True, "fallos": [], "paso": [], "hecho": [f"el README da con qué se entra la primera vez («{seccion}»)"]}
    return {"ok": True, "fallos": [], "paso": paso, "hecho": [f"el README dice cómo crear la primera cuenta («{seccion}»): " + " ; ".join(paso)]}


def _acceso_hecho(pa: dict, rc: str | None, log: str) -> dict:
    """El primer acceso con lo que pasó al ejecutar su paso en la caja (rc None: no se llegó a ejecutar)."""
    paso, hecho = pa["paso"], pa["hecho"]
    if rc is None:
        return pa
    if rc == "124":
        return {"ok": False, "paso": paso, "hecho": hecho, "fallos": [f"crear la primera cuenta como dice el README ({' ; '.join(paso)[:200]}) tarda más de {ESPERA_PASO_S} s"]}
    if rc != "0":
        return {"ok": False, "paso": paso, "hecho": hecho, "fallos": [
            f"crear la primera cuenta como dice el README falla en una copia limpia ({' ; '.join(paso)[:200]}, salida {rc}): " + log.strip()[-300:]]}
    return {"ok": True, "fallos": [], "paso": paso, "hecho": hecho + [f"en la copia limpia funciona: {' ; '.join(paso)[:200]}"]}


def comprobar(repo: Path) -> dict:
    """Comprueba el despliegue en una copia limpia del commit (git clone de HEAD en un temporal), como haría quien la
    despliega: `npm ci` (o `npm install` sin lockfile), build si lo hay, la primera cuenta y start. Nunca en el repo:
    taller2, el `build` del proyecto hacía `npm install` y, en macOS, reescribía el package-lock.json que generó la caja
    (Linux); el notario se negó luego a firmar con el árbol sucio. Y nunca en este ordenador: en la caja (E2b)."""
    import tempfile
    repo = Path(repo)
    conf = {}
    try:
        conf = json.loads((repo / ".sdd/hermes/hermes-sdd.json").read_text())
    except Exception:
        pass
    if conf.get("desplegable") is False:
        return {"ok": None, "fallos": [], "hecho": [], "motivo": "desactivada en .sdd/hermes/hermes-sdd.json"}
    if not (repo / "package.json").exists():
        return {"ok": None, "fallos": [], "hecho": [], "motivo": "no es un proyecto Node: no sé arrancarlo"}
    with tempfile.TemporaryDirectory(prefix="hsdd-despliegue-") as tmp:
        copia = Path(tmp) / "app"
        if (repo / ".git").exists():
            r = subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(repo), str(copia)], capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "fallos": ["no se pudo copiar el commit para probar el despliegue: " + r.stderr.strip()[-200:]], "hecho": []}
            subprocess.run(["git", "-C", str(copia), "remote", "remove", "origin"], capture_output=True)
        else:   # sin git: lo que hay, sin node_modules
            shutil.copytree(repo, copia, symlinks=True, ignore=shutil.ignore_patterns("node_modules", ".git"))
        res = _comprobar_en(copia, repo, Path(tmp))
        if res.get("ok") is not None and (repo / ".git").exists():
            res["hecho"] = ["en una copia limpia del commit"] + res.get("hecho", [])
        return res


def _comprobar_en(copia: Path, original: Path, tmp: Path) -> dict:
    res = _comprobar_base(copia, original, tmp)
    if res.get("ok") is not None and "primer_acceso" not in res:   # se paró antes: lo que diga el README, sin ejecutar
        res["primer_acceso"] = primer_acceso(copia)
    return res


SIN_CAJA = ("sin comprobar: no hay caja (Docker o Apple container con la imagen de executors/caja.sh) y la comprobación no "
            "ejecuta en este ordenador el código del proyecto (npm install, build, npm start, el primer acceso): podría leer "
            "la clave del notario y el token")


def _caja(original: Path, copia: Path, tmp: Path, entorno: dict) -> tuple[Path, str | None, str]:
    """Corre templates/caja/desplegable.sh en la caja sobre la copia → (salida, error, dónde)."""
    from hsdd_reejecucion import RAIZ, caja_y_motivo
    c, motivo = caja_y_motivo(original)
    sal = tmp / "salida"
    sal.mkdir(exist_ok=True)
    if not c:
        return sal, SIN_CAJA + (f". Falta: {motivo}" if motivo else ""), ""
    cache = Path(os.environ.get("HERMES_SDD_CAJA_CACHE") or Path.home() / ".cache" / "hermes-sdd-caja")
    cache.mkdir(parents=True, exist_ok=True)
    nombre = f"sdd-despliegue-{os.getpid()}"
    orden = [c[0], "run", "--rm", "--name", nombre, "-m", os.environ.get("HERMES_SDD_CAJA_MEMORIA") or "3G",
             "--cpus", os.environ.get("HERMES_SDD_CAJA_CPUS") or "3", "-v", f"{copia}:/proyecto",
             "--mount", f"type=bind,source={RAIZ},target=/arnes,readonly", "-v", f"{cache}:/cache", "-v", f"{sal}:/salida",
             *[x for k, v in entorno.items() for x in ("-e", f"{k}={v}")], c[1], "bash", "/arnes/templates/caja/desplegable.sh"]
    tope = 2 * ESPERA_BUILD_S + ESPERA_PASO_S + ESPERA_ARRANQUE_S + 120
    try:
        r = subprocess.run(orden, cwd=tmp, capture_output=True, text=True, timeout=tope)
        err = None if (sal / "instalar.rc").is_file() else "la caja no arrancó: " + (r.stderr or r.stdout).strip()[-300:]
    except subprocess.TimeoutExpired:
        err = f"la comprobación en la caja pasó de su tope ({tope} s)"
    finally:
        subprocess.run([c[0], "stop" if c[0] == "container" else "kill", nombre], capture_output=True)
        subprocess.run([c[0], "rm", "-f", nombre], capture_output=True)
    return sal, err, c[0]


def _leer(f: Path) -> str:
    try:
        return f.read_text(errors="replace")
    except OSError:
        return ""


def _comprobar_base(repo: Path, original: Path, tmp: Path) -> dict:
    conf = {}
    try:
        conf = json.loads((repo / ".sdd/hermes/hermes-sdd.json").read_text())
    except Exception:
        pass
    if conf.get("desplegable") is False:
        return {"ok": None, "fallos": [], "hecho": [], "motivo": "desactivada en .sdd/hermes/hermes-sdd.json"}
    pj = repo / "package.json"
    if not pj.exists():
        return {"ok": None, "fallos": [], "hecho": [], "motivo": "no es un proyecto Node: no sé arrancarlo"}
    fallos, hecho = [], []
    try:
        scripts = json.loads(pj.read_text()).get("scripts") or {}
    except Exception:
        return {"ok": False, "fallos": ["package.json no se puede leer"], "hecho": []}
    readme = next((p for p in (repo / "README.md", repo / "readme.md", repo / "README") if p.exists()), None)
    texto = readme.read_text(errors="replace") if readme else ""
    if not texto.strip():
        fallos.append("no hay README.md que diga cómo instalarla y arrancarla")
    elif not re.search(r"npm (run )?start|npm ci|npm install", texto):
        fallos.append("el README no dice cómo arrancarla (npm install / npm start)")
    else:
        hecho.append("README con cómo arrancarla")
    if "start" not in scripts:
        fallos.append("package.json no tiene script «start» (solo hay: " + (", ".join(sorted(scripts)) or "ninguno") + ")")
        return {"ok": False, "fallos": fallos, "hecho": hecho}
    if re.search(r"\b(vite|next dev|nodemon|webpack serve)\b(?! (preview|build|start))", scripts["start"]):
        fallos.append(f"«npm start» arranca el servidor de desarrollo ({scripts['start']}), no la app para producción")
    # Lo que dice el README se lee aquí, antes de ejecutar nada (como quien la instala); lo demás, en la caja
    pa = primer_acceso(repo)
    rara = no_permitida(pa["paso"]) if pa["paso"] else None
    if rara:
        pa["hecho"] = pa["hecho"] + [f"no ejecutado en la copia limpia (orden no permitida: {rara[:120]})"]
    # Las dependencias, como en un despliegue: npm ci con lockfile (no lo reescribe), si no npm install. Las de
    # desarrollo también, porque el build suele necesitarlas
    instalar = ["npm", "ci", "--include=dev", "--no-audit", "--no-fund"] if (repo / "package-lock.json").exists() \
        else ["npm", "install", "--include=dev", "--no-audit", "--no-fund"]
    puerto = _puerto_libre()
    url = f"http://127.0.0.1:{puerto}/"
    entorno = {"INSTALAR": " ".join(instalar), "BUILD": "1" if "build" in scripts else "0", "PUERTO": str(puerto),
               "PASO": " && ".join(f"( {o} )" for o in pa["paso"]) if pa["paso"] and not rara else "",
               "ESPERA_BUILD": str(ESPERA_BUILD_S), "ESPERA_PASO": str(ESPERA_PASO_S), "ESPERA_ARRANQUE": str(ESPERA_ARRANQUE_S),
               **({v: CLAVE_DE_PRUEBA for v in claves_del_readme(texto)} if pa["paso"] and not rara else {})}
    t0 = time.time()
    sal, error, donde = _caja(original, repo, tmp, entorno)
    if error:
        return {"ok": False if fallos else None, "sin_caja": True, "fallos": fallos, "hecho": hecho, "motivo": error, "primer_acceso": pa}
    base = {"donde": "caja", "runtime": donde, "segundos": round(time.time() - t0)}
    rc = lambda n: _leer(sal / f"{n}.rc").strip() or None
    cola = lambda n: _leer(sal / f"{n}.log").strip()[-300:]
    if rc("instalar") != "0":
        fallos.append(f"instalar las dependencias tarda más de {ESPERA_BUILD_S} s" if rc("instalar") == "124"
                      else f"«{' '.join(instalar[:2])}» falla: " + cola("instalar"))
        return {**base, "ok": False, "fallos": fallos, "hecho": hecho, "primer_acceso": pa}
    hecho.append(f"instala sus dependencias ({' '.join(instalar[:2])})")
    if "build" in scripts:
        if rc("build") != "0":
            fallos.append(f"«npm run build» tarda más de {ESPERA_BUILD_S} s" if rc("build") == "124" else "«npm run build» falla: " + cola("build"))
            return {**base, "ok": False, "fallos": fallos, "hecho": hecho, "primer_acceso": pa}
        hecho.append("se construye (npm run build)")
    pa = _acceso_hecho(pa, rc("acceso") if entorno["PASO"] else None, _leer(sal / "acceso.log"))
    log = original / ".sdd/hermes/desplegable.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(_leer(sal / "start.log"))
    estado = _leer(sal / "http").strip()
    if not estado:
        c = _leer(sal / "start.log").strip()[-300:]
        fallos.append(f"«npm start» con PORT={puerto} no responde en {ESPERA_ARRANQUE_S} s"
                      + (" (el proceso terminó)" if (sal / "start.fin").exists() else "")
                      + (f": {c}" if c else "") + " — ¿lee el puerto de la variable PORT?")
    else:
        hecho.append(f"arranca con npm start y responde (HTTP {estado})")
        local = _solo_local(sal, puerto)
        if local:
            fallos.append("solo escucha en localhost (127.0.0.1): nadie más puede entrar; tiene que escuchar en HOST (0.0.0.0)")
        elif local is False:
            hecho.append("escucha fuera de localhost")
    return {**base, "ok": not fallos, "fallos": fallos, "hecho": hecho, "url": url, "primer_acceso": pa}


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if len(sys.argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        sys.exit(2)
    print(json.dumps(comprobar(Path(sys.argv[1]).resolve()), ensure_ascii=False))
