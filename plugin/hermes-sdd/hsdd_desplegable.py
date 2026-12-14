"""«Hecho» significa desplegable: la app arranca como en producción y responde fuera de localhost.

El taller se entregó con todos los criterios verificados y no se podía desplegar: su servidor escuchaba solo en
127.0.0.1, package.json no tenía `start` ni `build` y no había README. Esta comprobación, sin LLM, la hace el cierre
antes de abrir la puerta de entrega; la revisión del encargado la enseña en la puerta (y un fallo es grave: Jev no
entrega sola una app que no arranca).

  python3 hsdd_desplegable.py <repo>   → {"ok": true|false|null, "fallos": [...], "hecho": [...], "url": …}

ok null: no se sabe arrancar este tipo de proyecto (hoy, solo Node con package.json).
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
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ESPERA_ARRANQUE_S = 40
ESPERA_BUILD_S = 300


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _responde(url: str) -> int | None:
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:   # 404 en «/» también es una app que responde
        return e.code
    except Exception:
        return None


def _solo_local(puerto: int) -> bool | None:
    """True si todo lo que escucha en el puerto es 127.0.0.1/::1; None si no se puede saber (sin lsof)."""
    if not shutil.which("lsof"):
        return None
    try:
        out = subprocess.run(["lsof", "-nP", f"-iTCP:{puerto}", "-sTCP:LISTEN"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return None
    dirs = [l.split()[8] for l in out.splitlines()[1:] if len(l.split()) > 8]
    if not dirs:
        return None
    return all(d.startswith(("127.", "[::1]", "localhost")) for d in dirs)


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


def primer_acceso(repo: Path, ejecutar: bool = False, entorno: dict | None = None) -> dict:
    """¿Puede alguien entrar por primera vez en la app recién instalada?
    → {"ok": True|False, "fallos": [...], "hecho": [...], "paso": [órdenes del README], "motivo"?}
    Sin cuentas en el código: ok. Con cuentas: el README tiene que tener una sección de la primera cuenta (o del primer
    acceso) con su orden o con las credenciales; con `ejecutar` (solo en la copia limpia) la orden se ejecuta allí."""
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
    hecho = [f"el README dice cómo crear la primera cuenta («{seccion}»): " + " ; ".join(paso)]
    if not ejecutar:
        return {"ok": True, "fallos": [], "hecho": hecho, "paso": paso}
    # Solo órdenes de Node o de copiar ficheros dentro de la copia: el README lo escribió el agente
    raras = [o for o in paso for p in re.split(r"&&|\|\||;|\|", o) if p.strip()
             and ((_sin_variables(p).split() or [""])[0] not in PERMITIDAS
                  or re.search(r"(?:^|\s)(?:/|~|\.\.)", _sin_variables(p)))]
    if raras:
        return {"ok": True, "fallos": [], "paso": paso, "hecho": hecho + [f"no ejecutado en la copia limpia (orden no permitida: {raras[0][:120]})"]}
    env = {**(entorno or os.environ), "CI": "1"}
    for v in re.findall(r"\b([A-Z][A-Z0-9_]*(?:CONTRASE[NÑ]A|PASSWORD|PASS|CLAVE|SECRET)[A-Z0-9_]*)\b", texto):
        env.setdefault(v, CLAVE_DE_PRUEBA)
    orden = " && ".join(f"( {o} )" for o in paso)
    try:
        r = subprocess.run(["bash", "-c", orden], cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=ESPERA_PASO_S)
    except subprocess.TimeoutExpired:
        return {"ok": False, "paso": paso, "hecho": hecho, "fallos": [f"crear la primera cuenta como dice el README ({' ; '.join(paso)[:200]}) tarda más de {ESPERA_PASO_S} s"]}
    if r.returncode != 0:
        return {"ok": False, "paso": paso, "hecho": hecho, "fallos": [
            f"crear la primera cuenta como dice el README falla en una copia limpia ({' ; '.join(paso)[:200]}, salida {r.returncode}): "
            + (r.stderr or r.stdout).strip()[-300:]]}
    return {"ok": True, "fallos": [], "paso": paso, "hecho": hecho + [f"en la copia limpia funciona: {' ; '.join(paso)[:200]}"]}


def comprobar(repo: Path) -> dict:
    """Comprueba el despliegue en una copia limpia del commit (git clone de HEAD en un temporal), como haría quien la
    despliega: `npm ci` (o `npm install` sin lockfile), build si lo hay y start. Nunca en el repo: taller2, el `build`
    del proyecto hacía `npm install` y, en macOS, reescribía el package-lock.json que generó la caja (Linux); el notario
    se negó luego a firmar con el árbol sucio."""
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
    if not (repo / ".git").exists():
        return _comprobar_en(repo, repo)
    with tempfile.TemporaryDirectory(prefix="hsdd-despliegue-") as tmp:
        copia = Path(tmp) / "app"
        r = subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(repo), str(copia)], capture_output=True, text=True)
        if r.returncode != 0:
            return {"ok": False, "fallos": ["no se pudo copiar el commit para probar el despliegue: " + r.stderr.strip()[-200:]], "hecho": []}
        res = _comprobar_en(copia, repo)
        if res.get("ok") is not None:
            res["hecho"] = ["en una copia limpia del commit"] + res.get("hecho", [])
        return res


def _comprobar_en(repo: Path, original: Path) -> dict:
    res = _comprobar_base(repo, original)
    if res.get("ok") is not None and "primer_acceso" not in res:   # se paró antes: lo que diga el README, sin ejecutar
        res["primer_acceso"] = primer_acceso(repo, ejecutar=False)
    return res


def _comprobar_base(repo: Path, original: Path) -> dict:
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
    if not readme or not readme.read_text(errors="replace").strip():
        fallos.append("no hay README.md que diga cómo instalarla y arrancarla")
    elif not re.search(r"npm (run )?start|npm ci|npm install", readme.read_text(errors="replace")):
        fallos.append("el README no dice cómo arrancarla (npm install / npm start)")
    else:
        hecho.append("README con cómo arrancarla")
    if "start" not in scripts:
        fallos.append("package.json no tiene script «start» (solo hay: " + (", ".join(sorted(scripts)) or "ninguno") + ")")
        return {"ok": False, "fallos": fallos, "hecho": hecho}
    if re.search(r"\b(vite|next dev|nodemon|webpack serve)\b(?! (preview|build|start))", scripts["start"]):
        fallos.append(f"«npm start» arranca el servidor de desarrollo ({scripts['start']}), no la app para producción")
    entorno = {**os.environ, "NODE_ENV": "production", "HOST": "0.0.0.0", "CI": "1"}
    # Las dependencias, como en un despliegue: npm ci con lockfile (no lo reescribe), si no npm install. Las de
    # desarrollo también, porque el build suele necesitarlas
    instalar = ["npm", "ci", "--include=dev", "--no-audit", "--no-fund"] if (repo / "package-lock.json").exists() \
        else ["npm", "install", "--include=dev", "--no-audit", "--no-fund"]
    if not (repo / "node_modules").exists():
        try:
            r = subprocess.run(instalar, cwd=repo, env={**os.environ, "CI": "1"}, capture_output=True, text=True, timeout=ESPERA_BUILD_S)
            if r.returncode != 0:
                fallos.append(f"«{' '.join(instalar[:2])}» falla: " + (r.stderr or r.stdout).strip()[-300:])
                return {"ok": False, "fallos": fallos, "hecho": hecho}
            hecho.append(f"instala sus dependencias ({' '.join(instalar[:2])})")
        except subprocess.TimeoutExpired:
            fallos.append(f"instalar las dependencias tarda más de {ESPERA_BUILD_S} s")
            return {"ok": False, "fallos": fallos, "hecho": hecho}
    if "build" in scripts:
        try:
            r = subprocess.run(["npm", "run", "build"], cwd=repo, env=entorno, capture_output=True, text=True, timeout=ESPERA_BUILD_S)
            if r.returncode != 0:
                fallos.append("«npm run build» falla: " + (r.stderr or r.stdout).strip()[-300:])
                return {"ok": False, "fallos": fallos, "hecho": hecho}
            hecho.append("se construye (npm run build)")
        except subprocess.TimeoutExpired:
            fallos.append(f"«npm run build» tarda más de {ESPERA_BUILD_S} s")
            return {"ok": False, "fallos": fallos, "hecho": hecho}
    # La primera cuenta, como diría el README, antes de arrancar (como quien la instala); solo en la copia limpia
    pa = primer_acceso(repo, ejecutar=Path(repo).resolve() != Path(original).resolve())
    puerto = _puerto_libre()
    url = f"http://127.0.0.1:{puerto}/"
    log = original / ".sdd/hermes/desplegable.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as salida:
        p = subprocess.Popen(["npm", "start"], cwd=repo, env={**entorno, "PORT": str(puerto)}, stdout=salida,
                             stderr=subprocess.STDOUT, start_new_session=True)
    try:
        estado, t0 = None, time.time()
        while time.time() - t0 < ESPERA_ARRANQUE_S and p.poll() is None:
            estado = _responde(url)
            if estado is not None:
                break
            time.sleep(1)
        if estado is None:
            cola = log.read_text(errors="replace").strip()[-300:]
            fallos.append(f"«npm start» con PORT={puerto} no responde en {ESPERA_ARRANQUE_S} s"
                          + (" (el proceso terminó)" if p.poll() is not None else "")
                          + (f": {cola}" if cola else "") + " — ¿lee el puerto de la variable PORT?")
        else:
            hecho.append(f"arranca con npm start y responde (HTTP {estado})")
            local = _solo_local(puerto)
            if local:
                fallos.append("solo escucha en localhost (127.0.0.1): nadie más puede entrar; tiene que escuchar en HOST (0.0.0.0)")
            elif local is False:
                hecho.append("escucha fuera de localhost")
    finally:
        try:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(timeout=10)
        except Exception:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except Exception:
                pass
    return {"ok": not fallos, "fallos": fallos, "hecho": hecho, "url": url, "primer_acceso": pa}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        sys.exit(2)
    print(json.dumps(comprobar(Path(sys.argv[1]).resolve()), ensure_ascii=False))
