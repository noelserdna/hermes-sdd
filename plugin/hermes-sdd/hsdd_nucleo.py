"""Núcleo de las puertas, común a todos los canales (Telegram, dashboard…).

Un canal solo presenta la puerta y traduce un gesto de una persona en una llamada a este módulo; aquí se valida
(estado, persona autorizada en ESE canal, demo vista antes de aceptar) y se guarda la decisión normalizada que luego
firma el notario. Los canales viven en procesos distintos (gateway, dashboard): el índice se protege con un cerrojo
de fichero, no con un lock de asyncio.
"""
from __future__ import annotations

import contextlib
import copy
import fcntl
import json
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HOME = Path(os.environ.get("HERMES_SDD_HOME", Path.home() / ".hermes" / "hermes-sdd"))
log = logging.getLogger("hermes_plugins.hermes_sdd.nucleo")   # hijo del logger del plugin: llega a gateway.log
DESHACER_DEFECTO_S = 180
# Quién toma las tarjetas de etapa (EJ-2): la estación LLM (perfil sdd-estacion) o el despachador sin LLM
# (lib/despachador.py; «sdd-despacho» no es un perfil y Hermes la salta). Lo elige «despachador» en sdd.json.
ESTACIONES = ("sdd-estacion", "sdd-despacho")


def de_etapa(t: dict) -> bool:
    """¿Es una tarjeta de etapa del arnés (de cualquiera de las dos estaciones)?"""
    return t.get("assignee") in ESTACIONES


def despachador() -> str:
    """«directo» (lib/despachador.py) o «llm» (la estación de Hermes, por defecto), según sdd.json."""
    try:
        d = (json.loads((HOME / "sdd.json").read_text()) or {}).get("despachador")
    except Exception:
        d = None
    return "directo" if d == "directo" else "llm"
DESHACER_JEV_DEFECTO_S = 60   # Jev decide en piloto y auto: su ventana es aparte (más corta, para no frenar el pipeline)
DESHACER_MIN_S, DESHACER_MAX_S = 10, 86400


def deshacer_s() -> int:
    """Segundos para deshacer una decisión antes de que el notario la firme. Se lee en cada decisión: cambiarlo no pide
    reiniciar nada. HERMES_SDD_DESHACER_S (pruebas, operación) manda sobre sdd.json → "deshacer_s"."""
    if os.environ.get("HERMES_SDD_DESHACER_S"):
        return int(os.environ["HERMES_SDD_DESHACER_S"])
    try:
        v = int((leer(HOME / "sdd.json", {}) or {}).get("deshacer_s") or DESHACER_DEFECTO_S)
    except (TypeError, ValueError):
        return DESHACER_DEFECTO_S
    return min(max(v, DESHACER_MIN_S), DESHACER_MAX_S)


def deshacer_jev_s() -> int:
    """Segundos para deshacer una decisión de Jev. HERMES_SDD_DESHACER_S (pruebas) manda; si no, sdd.json → deshacer_jev_s."""
    if os.environ.get("HERMES_SDD_DESHACER_S"):
        return int(os.environ["HERMES_SDD_DESHACER_S"])
    try:
        v = int((leer(HOME / "sdd.json", {}) or {}).get("deshacer_jev_s") or DESHACER_JEV_DEFECTO_S)
    except (TypeError, ValueError):
        return DESHACER_JEV_DEFECTO_S
    return min(max(v, DESHACER_MIN_S), DESHACER_MAX_S)


def duracion(s: int) -> str:
    """180 → «3 min», 90 → «1 min 30 s», 45 → «45 s», 7200 → «2 h»."""
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    partes = [f"{h} h"] * bool(h) + [f"{m} min"] * bool(m) + [f"{s} s"] * bool(s)
    return " ".join(partes) or "0 s"


_ROTOS_AVISADOS: set = set()   # (ruta, mtime) de los JSON ilegibles ya avisados: un aviso por versión del fichero


def leer(p: Path, defecto=None):
    """El JSON de `p`, o `defecto` si no existe. Uno que existe pero no se puede leer (JSON roto, permisos) también
    devuelve `defecto`, pero ya no en silencio: antes una puerta del índice con el JSON roto se saltaba en cada vuelta
    del bucle sin dejar rastro, y la persona esperaba una decisión que nunca le llegaba."""
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        return defecto
    except Exception as e:
        try:
            marca = (str(p), p.stat().st_mtime_ns)
        except OSError:
            marca = (str(p), 0)
        if marca not in _ROTOS_AVISADOS:
            _ROTOS_AVISADOS.add(marca)
            log.warning("hermes-sdd: no se puede leer %s (%s): se trata como vacío hasta que se arregle", p, e)
        return defecto


def escribir(p: Path, datos) -> None:
    """Escritura atómica: temporal único y rename. El temporal lleva pid, hilo y un aleatorio: con solo el pid, el
    bucle sin Telegram (en su hilo) y el loop del gateway (mismo proceso) compartían temporal y uno podía renombrar
    a medio escribir el del otro. fsync antes del rename: un apagón no deja el índice vacío con el nombre bueno."""
    tmp = p.with_name(f".{p.name}.{os.getpid()}.{threading.get_ident()}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "w") as f:
            f.write(json.dumps(datos, ensure_ascii=False, indent=2))
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    with contextlib.suppress(OSError):   # el rename también, en el directorio (best effort: no todo FS lo permite)
        fd = os.open(p.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_CERROJO_LOCAL = threading.local()   # cuántas veces lo tiene ya este hilo (reentrante)


@contextlib.contextmanager
def cerrojo():
    """Exclusión entre procesos (y entre hilos: cada uno abre su descriptor) para leer-modificar-escribir el índice de
    puertas y los ficheros de estado del plugin. Sección corta y sin esperas. Reentrante en el mismo hilo: flock sobre
    un segundo descriptor del mismo proceso se bloquearía a sí mismo (actualizar() dentro de un `with cerrojo()`)."""
    if getattr(_CERROJO_LOCAL, "n", 0):
        _CERROJO_LOCAL.n += 1
        try:
            yield
        finally:
            _CERROJO_LOCAL.n -= 1
        return
    (HOME / "puertas").mkdir(parents=True, exist_ok=True)
    with open(HOME / "puertas" / ".cerrojo", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        _CERROJO_LOCAL.n = 1
        try:
            yield
        finally:
            _CERROJO_LOCAL.n = 0
            fcntl.flock(f, fcntl.LOCK_UN)


def actualizar(p: Path, fn, defecto=None):
    """Lee-modifica-escribe `p` bajo el cerrojo: fn(valor actual o copia de `defecto`) devuelve el valor nuevo, o None
    para no escribir nada. Devuelve lo que queda en disco. Es el único camino para cambiar un fichero que tocan a la
    vez varios hilos o procesos (índice de puertas, pendientes.json, avisos.json, reintentos.json): antes /puertas
    reescribía las abiertas enteras sin cerrojo y una decisión que entraba a la vez se pisaba (el índice volvía a
    «abierta» con la decisión ya escrita en el repo)."""
    with cerrojo():
        actual = leer(p, None)
        if actual is None:
            actual = copy.deepcopy(defecto)
        nuevo = fn(actual)
        if nuevo is None:
            return actual
        escribir(p, nuevo)
        return nuevo


def _arranque(pid: int) -> str:
    """Hora de arranque de `pid` como la escribe lib/candado.sh (ps -o lstart, en UTC y C). "" si no se sabe."""
    import subprocess
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=10,
                             env={**os.environ, "TZ": "UTC", "LC_ALL": "C"}).stdout
    except Exception:
        return ""
    return " ".join(out.split())


def candado_vivo(repo) -> bool:
    """¿Alguien vivo tiene el candado del repo (<repo>/.sdd/hermes/lock)? La misma regla que lib/candado.sh: el pid
    vive y, si el candado guardó su hora de arranque, coincide (tras un reinicio el pid puede ser de otro proceso y
    el candado quedaba vivo para siempre); recién creado sin pid, 60 s de gracia; más de HERMES_SDD_CANDADO_MAX_S
    (24 h por defecto, 0 = sin tope) se da por abandonado."""
    lock = Path(repo) / ".sdd" / "hermes" / "lock"
    if not lock.is_dir():
        return False
    try:
        pid = int((lock / "pid").read_text().strip())
    except (OSError, ValueError):
        try:
            return (time.time() - lock.stat().st_mtime) < 60   # recién creado, sin pid aún
        except OSError:
            return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        pass   # existe, de otro usuario
    except OSError:
        return False
    try:
        guardado = " ".join((lock / "arranque").read_text().split())
    except OSError:
        guardado = ""
    if guardado:
        ahora = _arranque(pid)
        if ahora and ahora != guardado:
            return False
    try:
        maximo = int(os.environ.get("HERMES_SDD_CANDADO_MAX_S") or 86400)
    except ValueError:
        maximo = 86400
    if maximo > 0:
        try:
            desde = int((lock / "desde").read_text().strip())
        except (OSError, ValueError):
            desde = int(lock.stat().st_mtime)
        if time.time() - desde > maximo:
            log.warning("hermes-sdd: el candado de %s (pid %s) tiene más de %s s: se da por abandonado", repo, pid, maximo)
            return False
    return True


def indice(gid: str) -> Path:
    if not gid or "/" in gid or gid.startswith("."):
        raise ValueError("id de puerta no válido")
    return HOME / "puertas" / f"{gid}.json"


def personas_de(canal: str, ident) -> dict:
    """Entradas de aprobadores.json cuya identidad en `canal` es `ident`. Puede haber más de una: en el canal local, una
    persona y el agente que decide por ella («tipo»: «delegado») entran con el mismo usuario del sistema."""
    return {clave: p for clave, p in (leer(HOME / "aprobadores.json", {}) or {}).items()
            if str(p.get("canales", {}).get(canal, "")) == str(ident) and str(ident)}


def persona_de(canal: str, ident, como: str = "") -> tuple:
    """Quién es `ident` en `canal` → (clave, datos) o (None, None). Con `como` (decidir.sh: HERMES_SDD_ACTOR), esa
    entrada y solo si la identidad es suya; si no, la primera."""
    suyas = personas_de(canal, ident)
    clave = como or next(iter(suyas), None)
    return (clave, suyas[clave]) if clave in suyas else (None, None)


def respuestas(puerta: dict) -> dict:
    """Opción elegida por pregunta: la que marcó la persona o, si no, la recomendada."""
    elegidas = puerta.get("respuestas") or {}
    return {str(q["n"]): elegidas.get(str(q["n"]), q.get("recomendada", "")) for q in puerta.get("preguntas") or []}


def escalonada(puerta: dict) -> bool:
    return any(o.get("paso") for o in puerta.get("opciones", []))


def paso_actual(puerta: dict) -> int:
    return 2 if (puerta.get("ver_at") or not escalonada(puerta)) else 1


def clave_vista(puerta: dict) -> str:
    """Resume lo que un canal debe enseñar; si cambia (p. ej. se decidió desde otro canal), el canal se actualiza."""
    dec = puerta.get("decision") or {}
    return "|".join([puerta.get("estado", ""), str(paso_actual(puerta)), dec.get("at", ""),
                     json.dumps(puerta.get("respuestas") or {}, sort_keys=True)])


class Rechazo(Exception):
    """La acción no procede; el mensaje se enseña tal cual a la persona."""


# ── Estados de una puerta: un único camino para cambiarlos ────────────────────────────────────────────────────────
# Todos los escritores del campo «estado» (canales, notario, decidir.sh, puerta.sh, lanzar.sh) pasan por aquí, con el
# cerrojo: la CLI `hsdd_nucleo.py transicion` para los scripts, transicion() para el plugin.
#   abierta  → decidida (un canal registra la decisión) | superada (otra puerta la sustituye)
#   decidida → abierta (deshacer) | firmada | error (el notario no pudo firmar)
#   error    → abierta (puerta.sh recuperar: no llegó a validarse) | firmada (el acta se reanudó y terminó)
#   firmada  → firmada (repetir la firma es idempotente)            superada: final
TRANSICIONES = {
    "abierta": ("decidida", "superada"),
    "decidida": ("abierta", "firmada", "error"),
    "error": ("abierta", "firmada", "error"),
    "firmada": ("firmada",),
    "superada": (),
}


def _cambiar(puerta: dict, estado: str) -> dict:
    """Valida y aplica el cambio de estado (con el cerrojo ya tomado). Lanza Rechazo si la tabla no lo permite."""
    actual = puerta.get("estado") or "abierta"
    if estado not in TRANSICIONES.get(actual, ()):
        raise Rechazo(f"La puerta {puerta.get('id', '')} está «{actual}»: no puede pasar a «{estado}»")
    puerta["estado"] = estado
    return puerta


def transicion(gid: str, estado: str, desde=None, **campos) -> dict:
    """Cambia el estado de una puerta del índice según TRANSICIONES y actualiza campos (None borra el campo).
    `desde`: estados de partida admitidos (además de la tabla). Devuelve la puerta actualizada."""
    with cerrojo():
        idx = indice(gid)
        puerta = leer(idx)
        if not puerta:
            raise Rechazo(f"No conozco la puerta {gid}")
        if desde and (puerta.get("estado") or "abierta") not in desde:
            raise Rechazo(f"La puerta {gid} está «{puerta.get('estado')}», no {' ni '.join(desde)}")
        _cambiar(puerta, estado)
        for k, v in campos.items():
            if v is None:
                puerta.pop(k, None)
            else:
                puerta[k] = v
        escribir(idx, puerta)
        return puerta


def superar(repo: str, tipo: str, fase: str, por: str, excepto: str = "") -> list:
    """Una puerta nueva (o un cambio) sustituye a las abiertas del mismo proyecto, tipo y FASE: quedan «superadas»
    (sin botones). Devuelve las superadas (quien llama archiva sus tarjetas)."""
    hechas = []
    with cerrojo():
        for f in sorted((HOME / "puertas").glob("*.json")):
            p = leer(f)
            if not p or p.get("id") == excepto or p.get("estado") != "abierta":
                continue
            if p.get("repo") != repo or p.get("tipo") != tipo or str(p.get("fase") or "") != str(fase or ""):
                continue
            _cambiar(p, "superada")
            p["superada_por"] = por
            escribir(f, p)
            hechas.append(p)
    return hechas


def _registrar(idx: Path, puerta: dict, verbo: str, texto: str, actor: dict, prueba: dict, ventana_s: int | None = None) -> dict:
    """Guarda la decisión normalizada (la lee el notario) y abre la ventana de deshacer. Con el cerrojo tomado."""
    # Solo lo que la persona MARCÓ en los botones Q va al texto («Q1: B»): las recomendadas las aplica el notario según
    # el verbo, y así distingue lo elegido de lo aceptado por defecto. Antes se escribían también las recomendadas, con
    # cualquier verbo: al descartar impugnaciones en el taller, «Q1: A» por defecto se firmó como una autorización
    # explícita de editar tests que nadie había dado. Descartar o ver la demo no contestan preguntas.
    # (rechazar unos requisitos o un plan no contesta sus preguntas; rechazar una FASE o entrega bloqueada, sí: es la
    # única salida)
    # Lo marcado va además como campo estructurado, «respuestas» ({"1": "B"}): el notario lo lee de ahí sin volver a
    # parsear el texto libre. El «Q1: B» del texto se queda para quien lo lee (y para las decisiones de antes del campo).
    # Una pregunta que la persona ya contestó a mano en el texto no se repite en ninguno de los dos.
    elegidas = {}
    if puerta.get("preguntas") and verbo not in ("descarto", "ver", "deshacer") and (
            verbo != "rechazo" or puerta.get("tipo") in ("fase", "entrega")):
        marcadas = {str(k): v for k, v in (puerta.get("respuestas") or {}).items() if v}
        ya = {n for n in re.findall(r"[Qq][A-Za-z]?\s*(\d+)\W{0,3}\s*[A-Za-z]\b", texto or "")}
        elegidas = {n: l for n, l in sorted(marcadas.items(), key=lambda x: int(x[0])) if n not in ya}
        resp = ", ".join(f"Q{n}: {l}" for n, l in elegidas.items())
        texto = (f"{texto}. {resp}" if texto else resp) if resp else texto
    decision = {"verbo": verbo, "texto": texto, "actor": actor, "prueba": prueba, "at": ahora()}
    if elegidas:
        decision["respuestas"] = elegidas
    dirdec = Path(puerta["repo"]) / ".sdd" / "hermes" / "decisiones"
    dirdec.mkdir(parents=True, exist_ok=True)
    escribir(dirdec / f"{puerta['id']}.json", decision)
    if puerta.get("ver_at"):
        decision["dwell_s"] = int(time.time() - puerta["ver_at"])
    _cambiar(puerta, "decidida")
    puerta.update(decision=decision, firmar_en=time.time() + (ventana_s or deshacer_s()))
    escribir(idx, puerta)
    return puerta


def decidir(gid: str, verbo: str, texto: str, persona: str, canal: str, ident: str, prueba: dict,
            ventana_s: int | None = None, firma_gateway: bool = False) -> dict:
    """Registra la decisión de `persona` (ya identificada por el canal) y abre la ventana de deshacer (`ventana_s`, o la
    configurada). Devuelve la puerta actualizada. Lanza Rechazo si no procede. `firma_gateway` (canal local con
    `decidir.sh --en`): la firma el gateway al vencer la ventana, como las de Telegram, en vez de decidir.sh."""
    if canal == JEV:
        raise Rechazo("Jev decide solo con aplicar_jev")
    with cerrojo():
        idx = indice(gid)
        puerta = leer(idx)
        if not puerta:
            raise Rechazo("No conozco esta puerta")
        if puerta.get("estado") != "abierta":
            raise Rechazo("Esta puerta ya está resuelta")
        if persona not in personas_de(canal, ident):
            raise Rechazo("No estás autorizado para decidir esta puerta")
        opcion = next((o for o in puerta.get("opciones", []) if o["verbo"] == verbo and verbo != "ver"), None)
        if not opcion:
            raise Rechazo("Opción no válida")
        if opcion.get("paso", 1) == 2 and not puerta.get("ver_at"):
            if canal != "local":
                raise Rechazo("Mira la demo antes de decidir")
            prueba = {**prueba, "demo": "no vista"}   # la persona está en la máquina: queda dicho que no la vio aquí
        texto = (texto or "").strip()
        if opcion.get("texto") and not texto:
            raise Rechazo(f"«{opcion['etiqueta']}» necesita un motivo")
        puerta = _registrar(idx, puerta, verbo, texto, {"persona": persona, "canal": canal, "id": str(ident)}, prueba,
                            ventana_s=ventana_s)
        if firma_gateway:
            puerta["firma_gateway"] = True
            escribir(idx, puerta)
        return puerta


def deshacer(gid: str, persona: str) -> dict:
    """Quien decidió, o cualquier persona autorizada si decidió Jev; solo mientras no se haya firmado. Deshacer una
    decisión de Jev la veta: esa puerta ya solo la decide una persona."""
    with cerrojo():
        idx = indice(gid)
        puerta = leer(idx) or {}
        dec = puerta.get("decision") or {}
        de_jev = dec.get("actor", {}).get("canal") == JEV
        if puerta.get("estado") != "decidida" or not persona or (dec.get("actor", {}).get("persona") != persona and not de_jev):
            raise Rechazo("Ya no se puede deshacer")
        (Path(puerta["repo"]) / ".sdd" / "hermes" / "decisiones" / f"{gid}.json").unlink(missing_ok=True)
        _cambiar(puerta, "abierta")
        if de_jev:
            puerta["jev_vetado"] = {"por": persona, "at": ahora()}
        puerta.pop("decision", None)
        puerta.pop("firmar_en", None)
        puerta.pop("firma_gateway", None)
        escribir(idx, puerta)
        return puerta


# ── Jev (TypeSafe) en las puertas: consejo, piloto automático o todo automático ─────────────────────────────────────
# Modos por proyecto (jev.json en $HERMES_SDD_HOME, nunca en el repo: el ejecutor no debe poder cambiarlo):
#   humano   Jev no interviene (por defecto)
#   consejo  Jev recomienda en cada puerta; decide siempre una persona
#   piloto   como consejo, y Jev decide él mismo las puertas de los tipos de "piloto" (ruta y plan por defecto)
#   auto     Jev decide cualquier puerta, FASEs y entrega incluidas
# En todos los modos Jev solo puede dar por buena una puerta (verbos sin texto): si se inclina por pedir cambios o
# rechazar, o no llega al umbral, la puerta queda para una persona. Las reglas duras de puede_jev mandan sobre el modo.
JEV = "jev"
MODOS = ("humano", "consejo", "piloto", "auto")
# umbrales_auto: en auto, un umbral propio por tipo de puerta. El plan, 0.6: equivocarse es barato (se rehace con
# «cambios», nada se ha programado) y lo que importa ya lo comprueban reglas duras (lint del plan, tamaño, pantallas de
# otra FASE); material-montana4: Jev dio el plan por bueno con 0.56 y esperó a una persona
# demo_persona: una FASE con vídeo la acepta una persona que lo vea (Andrés, tras material-montana11: 17 decisiones y
# ninguna demo vista; «cuando se pide que el humano revise», en las pruebas lo hace quien supervisa, viéndolo)
JEV_DEFECTO = {"defecto": "humano", "proyectos": {}, "piloto": ["ruta", "plan"], "umbral": 0.9, "umbral_auto": 0.8,
               "umbrales_auto": {"plan": 0.6}, "demo_persona": True}


def config_jev() -> dict:
    return {**JEV_DEFECTO, **(leer(HOME / "jev.json", {}) or {})}


def modo_jev(tablero: str, cfg: dict | None = None) -> str:
    cfg = cfg or config_jev()
    modo = (cfg.get("proyectos") or {}).get(tablero or "local", cfg.get("defecto", "humano"))
    return modo if modo in MODOS else "humano"


def poner_modo(modo: str, tablero: str | None = None) -> dict:
    """Cambia el modo de un proyecto (o el de por defecto si tablero es None)."""
    if modo not in MODOS:
        raise Rechazo(f"Modo desconocido: {modo}. Modos: {', '.join(MODOS)}")
    cfg = config_jev()
    if tablero:
        cfg["proyectos"] = {**(cfg.get("proyectos") or {}), tablero: modo}
    else:
        cfg["defecto"] = modo
    escribir(HOME / "jev.json", cfg)
    return cfg


TIPOS_PUERTA = ("requisitos", "ruta", "plan", "fase", "entrega", "preguntas", "mantenimiento", "fallo")


def umbral_jev(modo: str, cfg: dict | None = None, tipo: str | None = None) -> float:
    """Probabilidad mínima para que Jev decida. En auto la persona delegó la decisión: su propio umbral (umbral_auto,
    o el de ese tipo de puerta en umbrales_auto); si no lo fija, el general. Lo usan quien decide y el notario: tienen
    que medir igual."""
    cfg = cfg if cfg is not None else config_jev()
    if modo == "auto":
        por_tipo = (cfg.get("umbrales_auto") or {}).get(tipo or "")
        if por_tipo is not None:
            return float(por_tipo)
        return float(cfg.get("umbral_auto") or cfg.get("umbral", 0.9))
    return float(cfg.get("umbral", 0.9))


def ajustar_jev(defecto: str | None = None, umbral=None, piloto: list | None = None, umbral_auto=None) -> dict:
    """Ajustes generales de Jev (los modos por proyecto, con poner_modo). Valida todo antes de escribir."""
    cfg = config_jev()
    if defecto is not None:
        if defecto not in MODOS:
            raise Rechazo(f"Modo desconocido: {defecto}. Modos: {', '.join(MODOS)}")
        cfg["defecto"] = defecto
    for clave, valor in (("umbral", umbral), ("umbral_auto", umbral_auto)):
        if valor is None:
            continue
        try:
            u = float(valor)
        except (TypeError, ValueError):
            raise Rechazo("El umbral es un número entre 0 y 1")
        if not 0.5 <= u <= 1:
            raise Rechazo("El umbral va de 0.5 a 1: por debajo, Jev decidiría casi a cara o cruz")
        cfg[clave] = u
    if piloto is not None:
        if not isinstance(piloto, list) or any(t not in TIPOS_PUERTA for t in piloto):
            raise Rechazo(f"Tipos de puerta: {', '.join(TIPOS_PUERTA)}")
        cfg["piloto"] = [t for t in TIPOS_PUERTA if t in piloto]
    escribir(HOME / "jev.json", cfg)
    return cfg


def verbos_jev(puerta: dict) -> dict:
    """Opciones que Jev puede elegir: las que no piden un motivo escrito."""
    # «revisado» confirma una inspección: es un registro humano, Jev nunca puede hacerlo
    ops = [o for o in puerta.get("opciones", []) if o["verbo"] not in ("ver", "revisado") and not o.get("texto")]
    # Una ruta que fijó el cliente al crear el proyecto es una decisión suya: Jev solo puede confirmarla; si cree que
    # hace falta otra, lo dice y decide una persona (taller2: Jev cambió la «ligera» fijada por la «adaptativa»)
    fijadas = [o for o in ops if o.get("fijada")]
    if puerta.get("tipo") == "ruta" and fijadas:
        ops = fijadas
    # Una etapa que falló: Jev solo puede reintentarla (dejarla parada es de una persona, que mira por qué)
    if puerta.get("tipo") == "fallo":
        ops = [o for o in ops if o["verbo"] == "reintento"]
    return {o["verbo"]: o["etiqueta"] for o in ops}


def puede_jev(puerta: dict, cfg: dict | None = None) -> tuple[bool, str]:
    """¿Puede Jev decidir esta puerta (si está seguro)? → (sí/no, motivo). Lo usan el gateway y el notario."""
    cfg = cfg or config_jev()
    modo = modo_jev(puerta.get("tablero", ""), cfg)
    tipo = puerta.get("tipo", "")
    if modo in ("humano", "consejo"):
        return False, f"modo {modo}"
    if modo == "piloto" and tipo not in (cfg.get("piloto") or []):
        return False, f"en modo piloto las puertas de {tipo} las decide una persona"
    if puerta.get("jev_vetado"):
        return False, "una persona deshizo la decisión de Jev"
    if puerta.get("preguntas_error"):
        return False, "no se pudieron leer las preguntas de esta puerta (lo decide una persona)"
    # La misma etapa ya falló antes: reintentar otra vez a ciegas es un bucle; lo mira una persona
    if tipo == "fallo" and int((puerta.get("fallo") or {}).get("veces") or 1) > 1:
        return False, "la etapa ya falló antes: lo mira una persona"
    # Que la recomendada autorice editar tests (dato de la puerta, no su texto): la elige una persona. Solo cuenta la que
    # se aplicaría (Jev firma sin tocar los botones Q, o sea, con las recomendadas): una B «editar-test» que nadie va a
    # elegir no quita la puerta a Jev (material-montana, FASE-1 y FASE-2); el notario sigue rechazando editar-test de Jev
    if any(((q.get("efectos") or {}).get(q.get("recomendada")) or {}).get("efecto") == "editar-test" for q in puerta.get("preguntas") or []):
        return False, "la opción recomendada autoriza editar tests que ya existían: la elige una persona"
    if modo == "piloto" and puerta.get("preguntas"):
        return False, "hay preguntas abiertas (clase C): en modo piloto las contesta una persona"
    # Campos de la puerta (puerta.sh ≥ 0.3.1); en puertas anteriores, lo que decía su texto
    texto = puerta.get("texto", "")
    if puerta.get("bloqueo") or ("bloqueo" not in puerta and "⛔" in texto):
        return False, "la puerta no pasa la comprobación de calidad"
    m = re.search(r"Tests existentes con líneas borradas o cambiadas: (\d+)", texto)
    editados = puerta.get("tests_editados") if "tests_editados" in puerta else (int(m.group(1)) if m else 0)
    if editados:
        return False, "se modificaron tests que ya existían (lo revisa una persona)"
    # Una pregunta que el método reserva a una persona (editar un test que ya existía, art. 12): la contesta una persona
    # aunque el modo sea auto (sala, mantenimiento: Jev autorizó editar un test e2e y el implementador, con razón, no lo
    # aplicó porque la opción decía «una persona autoriza»)
    # Formato nuevo: una opción con «efecto: editar-test» (la puerta la enseña con ✏️ autoriza editar). El notario rechaza
    # que Jev la elija; mejor no intentarlo y dejar la puerta a una persona desde el principio.
    # Preguntas antiguas, sin efectos declarados: solo queda su texto para saber si una opción es de una persona. Con
    # efectos (puerta.sh ≥ 0.3.2) manda el dato de arriba: una frase del texto no da ni quita permisos a Jev
    antiguas = [q for q in puerta.get("preguntas") or [] if not any((e or {}).get("declarado") for e in (q.get("efectos") or {}).values())]
    if antiguas and "✏️ autoriza editar" in texto:
        return False, "una opción autoriza editar tests que ya existían: la elige una persona"
    if antiguas and re.search(r"art\.?\s*12\b|decisi[oó]n humana|una persona autoriza|human decision", texto, re.I):
        return False, "una pregunta la reserva el método a una persona (editar tests que ya existían)"
    if graves_jev(puerta):   # revisión mecánica del encargado (hsdd_revision.py)
        return False, "el encargado marcó un aviso grave (lo decide una persona)"
    # La entrega con vídeo la acepta una persona que lo ha visto: Jev no puede verlo (gastos-cena y gastos-cena2, G-6:
    # Jev la aceptó por regla a los 3 s y la entrega salió sin que nadie viera la demo)
    if tipo == "entrega" and (puerta.get("demo") or any(o.get("verbo") == "ver" for o in puerta.get("opciones") or [])):
        return False, "la entrega tiene demo: la acepta una persona que la haya visto"
    # Una FASE con vídeo: Jev no lo ve, pero lee su texto en off (hsdd_textos.jev_narracion). Solo la firma si esa
    # revisión se hizo y ningún texto contradice su criterio; si no, la decide una persona que vea el vídeo. Un texto
    # incompleto (cuenta bien, pero no dice todo el THEN) solo se avisa en la puerta
    if tipo == "fase" and puerta.get("demo"):
        if cfg.get("demo_persona", JEV_DEFECTO["demo_persona"]):
            return False, "la FASE tiene demo: la acepta una persona que vea el vídeo y oiga la voz (demo_persona)"
        nar = puerta.get("narracion") or {}
        if not nar or nar.get("error"):
            return False, "Jev no ha podido revisar el texto en off de la demo: la acepta una persona que la vea"
        if not nar.get("revisados"):
            return False, "la demo no tiene texto en off que Jev pueda revisar: la acepta una persona que la vea"
        if nar.get("contradicen"):
            mal = ", ".join(str(x.get("criterio")) for x in nar["contradicen"][:5])
            return False, f"Jev ve que el texto en off contradice su criterio ({mal}): lo mira una persona en el vídeo"
    # Un requisito que solo comprueba una persona a mano (inspección o demo): su «🔍 Lo he revisado» es de una persona
    if puerta.get("revisar"):
        return False, "hay algo que solo puede comprobar una persona a mano (inspección)"
    if not verbos_jev(puerta):
        return False, "ninguna opción de esta puerta se puede elegir sin escribir un motivo"
    return True, f"modo {modo}"


def graves_jev(puerta: dict) -> int:
    """Avisos graves del encargado que quitan la puerta a Jev. En la entrega no cuentan los de capturas
    («captura-mal-tomada») de FASEs que ya pasaron su puerta: se aceptaron una a una (montana3, montana4 y taller2: tres
    entregas a una persona por 10 avisos así, y las tres se aceptaron tal cual)."""
    enc = puerta.get("encargado") or {}
    if puerta.get("tipo") == "entrega" and isinstance(enc.get("avisos"), list):
        return sum(1 for a in enc["avisos"] if a.get("grave") and a.get("codigo") != "captura-mal-tomada")
    return int(enc.get("graves") or 0)


# Las reglas que firman sin preguntar al modelo: nombre (lo que queda en el tag: «Regla <nombre>») → por qué vale
REGLAS_JEV = {
    "ruta-fijada": "la ruta la fijó el cliente al crear el proyecto",
    "cambio-por-respuestas": "el cambio sale de respuestas que la persona ya eligió",
    "respuestas-recomendadas": "las respuestas recomendadas: la persona delegó en ellas",
    "plan-sin-avisos": "plan sin avisos graves de la revisión",
    "puerta-limpia": "sin bloqueo, sin tests tocados, sin inspecciones ni avisos graves",
    "primer-fallo": "primer fallo de la etapa",
}


def regla_jev(puerta: dict) -> tuple[str, str] | None:
    """(verbo, regla) cuando la decisión no necesita juicio: una regla la firma en nombre de Jev, con la misma ventana
    para deshacer, sin preguntar al modelo. None: lo juzga Jev (requisitos iniciales, ruta no fijada, mantenimiento).
    Se llama solo si puede_jev no la veta. Sobre las 113 puertas decididas de 5 pruebas montana, club y los talleres,
    esta política firma 55 (hoy 21) sin firmar ninguna que la persona rechazara (análisis del 18-nov-2026): Jev, con
    p 0,5-0,8, pedía persona en puertas que la persona aceptaba tal cual."""
    tipo, ops = puerta.get("tipo"), verbos_jev(puerta)
    if tipo == "ruta":
        fijada = next((o["verbo"] for o in puerta.get("opciones") or [] if o.get("fijada") and o["verbo"] in ops), None)
        return (fijada, REGLAS_JEV["ruta-fijada"]) if fijada else None
    if tipo == "requisitos" and puerta.get("por_respuestas") and "acepto" in ops:
        return "acepto", REGLAS_JEV["cambio-por-respuestas"]
    if tipo == "preguntas" and "respondo" in ops:
        return "respondo", REGLAS_JEV["respuestas-recomendadas"]
    if tipo == "plan" and "conforme" in ops:
        return "conforme", REGLAS_JEV["plan-sin-avisos"]
    if tipo in ("fase", "entrega") and "acepto" in ops:
        return "acepto", REGLAS_JEV["puerta-limpia"]
    if tipo == "fallo" and "reintento" in ops:
        return "reintento", REGLAS_JEV["primer-fallo"]
    return None


def _preguntas_jev() -> dict:
    return leer(Path(__file__).with_name("jev_puertas.json"), {}) or {}


def pregunta_jev(puerta: dict) -> dict:
    """La pregunta de TypeSafe para esta puerta: una Choice entre los verbos sin texto y «persona»."""
    q = _preguntas_jev()
    tipo = (q.get("tipos") or {}).get(puerta.get("tipo", ""), {})
    propios = {o["verbo"]: o.get("criterio") for o in puerta.get("opciones", []) if o.get("criterio")}
    criterios = {v: tipo.get("verbos", {}).get(v) or propios.get(v) or f"Choose «{e}»" for v, e in verbos_jev(puerta).items()}
    # Preguntas abiertas: en auto la persona delegó sus respuestas (aprobar acepta las recomendadas) y Jev juzga si son
    # aceptables; en los demás modos, que haya preguntas ya es motivo para que decida una persona.
    # En auto la persona delegó la decisión: Jev aprueba lo que responde fielmente a lo pedido y solo devuelve la puerta
    # ante un problema concreto (instructions_auto); en consejo y piloto, ante cualquier duda.
    auto = modo_jev(puerta.get("tablero", "")) == "auto"
    delegadas = bool(puerta.get("preguntas")) and auto
    if auto:
        criterios["persona"] = q.get("persona_auto") or q.get("persona", "A person must decide")
    elif puerta.get("preguntas"):
        criterios["persona"] = q.get("persona_preguntas") or q.get("persona", "A person must decide")
    else:
        criterios["persona"] = q.get("persona", "A person must decide")
    base = (q.get("instructions_auto") if auto else None) or q.get("instructions", "")
    instrucciones = f"{base} {tipo.get('contexto', '')}"
    if delegadas:
        instrucciones += " " + q.get("preguntas_auto", "")
    return {"decision": {"type": "choice", "criteria": criterios, "instructions": instrucciones.strip()}}


def estado_jev(puerta: dict, max_chars: int = 90000) -> dict:
    """Lo que Jev lee: la puerta tal como la vería la persona y los documentos que hay detrás."""
    repo = Path(puerta.get("repo", "."))
    tipo = puerta.get("tipo", "")
    ficheros = {"requisitos": ["requirements/CUSTOMER-NEEDS.md", "requirements/REQUIREMENTS.md"],
                "ruta": [".sdd/hermes/ruta.json"],
                "plan": sorted(str(p.relative_to(repo)) for p in (repo / "plan" / "fases").glob("FASE-*.md"))
                        if (repo / "plan" / "fases").is_dir() else [],
                "fase": ["acceptance/ACCEPTANCE-REPORT.md"],
                "entrega": ["acceptance/ACCEPTANCE-REPORT.md"],
                "preguntas": sorted(str(p.relative_to(repo)) for p in (repo / ".sdd").glob("questions-*.md"))
                             if (repo / ".sdd").is_dir() else []}.get(tipo, [])
    contexto, resto = {}, max_chars
    for f in ficheros:
        try:
            t = (repo / f).read_text(errors="replace")
        except OSError:
            continue
        contexto[f] = t[:max(0, resto)]
        resto -= len(contexto[f])
    for f in sorted(repo.glob(".sdd/questions-*.md")) if puerta.get("preguntas") else []:
        try:   # las preguntas abiertas con sus opciones (la recomendada, marcada)
            contexto[str(f.relative_to(repo))] = f.read_text(errors="replace")[:max(0, resto)]
            resto -= len(contexto[str(f.relative_to(repo))])
        except OSError:
            pass
    if puerta.get("hallazgos"):
        contexto["hallazgos"] = json.dumps(puerta["hallazgos"], ensure_ascii=False)[:min(20000, max(2000, max_chars // 4))]
    return {"puerta": {k: puerta.get(k) for k in ("tipo", "titulo", "texto")},
            "opciones": {**verbos_jev(puerta), "persona": "Que lo decida una persona"}, "contexto": contexto}


def aplicar_jev(gid: str, juicio: dict) -> dict:
    """Guarda el juicio de Jev en la puerta y, si el modo lo permite y Jev está seguro, registra su decisión.
    juicio: {"choice", "p", "confidence", "modelo"} o {"error"}. Devuelve la puerta actualizada."""
    with cerrojo():
        idx = indice(gid)
        puerta = leer(idx)
        if not puerta:
            raise Rechazo("No conozco esta puerta")
        cfg = config_jev()
        modo = modo_jev(puerta.get("tablero", ""), cfg)
        # En auto la persona delegó la decisión: su propio umbral (umbral_auto); si no lo fija, el general
        umbral = umbral_jev(modo, cfg, puerta.get("tipo"))
        jev = {**juicio, "modo": modo, "umbral": umbral, "at": ahora()}
        if puerta.get("estado") != "abierta":
            jev["decide"], jev["motivo"] = False, "la puerta ya estaba resuelta"
        elif juicio.get("error"):
            jev["decide"], jev["motivo"] = False, "Jev no respondió"
        else:
            puede, motivo = puede_jev(puerta, cfg)
            eleccion, p = juicio.get("choice"), float(juicio.get("p") or 0)
            if not puede:
                jev["decide"], jev["motivo"] = False, motivo
            elif eleccion not in verbos_jev(puerta):
                jev["decide"], jev["motivo"] = False, "Jev pide que lo decida una persona"
            elif p < umbral:
                jev["decide"], jev["motivo"] = False, f"Jev no está seguro (p {p:.2f} < {umbral:.2f})"
            else:
                jev["decide"], jev["motivo"] = True, motivo
        puerta["jev"] = jev
        if not jev["decide"]:
            escribir(idx, puerta)
            return puerta
        prueba = {"modelo": juicio.get("modelo", ""), "p": f"{float(juicio['p']):.3f}", "modo": modo, "regla": juicio.get("regla", ""),
                  "nombre_regla": next((n for n, r in REGLAS_JEV.items() if r == juicio.get("regla")), ""),
                  "demo": "no vista" if puerta.get("tipo") == "fase" or puerta.get("unica") else ""}
        return _registrar(idx, puerta, juicio["choice"], "",
                          {"persona": JEV, "canal": JEV, "id": juicio.get("modelo") or "jev"},
                          {k: v for k, v in prueba.items() if v}, ventana_s=deshacer_jev_s())


def rejuzgar_jev(gid: str) -> dict:
    """Borra el juicio de Jev de una puerta abierta para que el gateway le vuelva a preguntar (p. ej. tras cambiar el
    modo o sus instrucciones). No vale para una puerta en la que una persona deshizo a Jev."""
    with cerrojo():
        idx = indice(gid)
        puerta = leer(idx)
        if not puerta:
            raise Rechazo("No conozco esta puerta")
        if puerta.get("estado") != "abierta":
            raise Rechazo("Solo se puede volver a preguntar a Jev en una puerta abierta")
        if puerta.get("jev_vetado"):
            raise Rechazo("Una persona deshizo a Jev en esta puerta: ya solo la decide una persona")
        puerta.pop("jev", None)
        escribir(idx, puerta)
        return puerta


def describir_jev(puerta: dict) -> str:
    """Una línea para los canales: qué dijo Jev en esta puerta."""
    j = puerta.get("jev") or {}
    if not j:
        return ""
    if j.get("error"):
        apagado = "apagado" in j["error"].lower()
        return ("🤖 Jev, el asistente que decide por ti, está apagado (falta su clave): decides tú." if apagado
                else "🤖 Jev, el asistente que decide por ti, no ha podido responder: decides tú.")
    seguro = f"{round(float(j.get('p') or 0) * 100)} %"
    eleccion = j.get("choice")
    if eleccion in verbos_jev(puerta) and j.get("regla"):
        linea = f"🤖 Jev lo aprueba por regla ({verbos_jev(puerta)[eleccion]}): {j['regla']}."
    elif eleccion in verbos_jev(puerta):
        linea = f"🤖 Jev aprobaría esto ({verbos_jev(puerta)[eleccion]}), con un {seguro} de seguridad."
    else:
        # Una regla le impide decidir (no pasa la comprobación, aviso grave…): eso, no «está seguro al 100 %»
        regla = j.get("motivo") or ""
        regla = "" if j.get("decide") or regla.startswith(("modo ", "Jev ", "la puerta ya")) else regla
        linea = f"🤖 Jev no puede decidirla: {regla}." if regla else f"🤖 Jev prefiere que lo mires tú (está seguro al {seguro})."
    if not j.get("decide") and j.get("modo") in ("piloto", "auto") and eleccion in verbos_jev(puerta):
        umbral = f"{round(float(j.get('umbral') or 0.9) * 100)} %"
        linea += (f" No lo decide él: necesita al menos un {umbral}." if "seguro" in (j.get("motivo") or "")
                  else f" No lo decide él: {j.get('motivo')}.")
    return linea


def marcar(gid: str, **campos) -> dict:
    """Actualiza campos de presentación (ver_at, respuestas, telegram…) de una puerta."""
    with cerrojo():
        idx = indice(gid)
        puerta = leer(idx)
        if not puerta:
            raise Rechazo("No conozco esta puerta")
        for k, v in campos.items():
            if k == "respuesta":
                if puerta.get("estado") != "abierta":
                    raise Rechazo("Esta puerta ya está resuelta")
                n, letra = v
                q = next((q for q in puerta.get("preguntas") or [] if str(q["n"]) == str(n)), None)
                if not q or letra not in q.get("opciones", []):
                    raise Rechazo("Respuesta no válida")
                puerta.setdefault("respuestas", {})[str(n)] = letra
            elif v is None:
                puerta.pop(k, None)
            else:
                puerta[k] = v
        escribir(idx, puerta)
        return puerta


def puertas(estados=("abierta", "decidida")) -> list:
    return [p for p in (leer(f) for f in sorted((HOME / "puertas").glob("*.json"))) if p and p.get("estado") in estados]


def fase_demo(puerta: dict) -> str:
    """La FASE cuya demo enseña la puerta: la suya o, en la entrega de una sola FASE, la FASE-0 ("" si ninguna). Un solo
    sitio: el canal de Telegram buscaba «evidencias/FASE-» en la entrega única y decía que no había demo (taller2)."""
    return str(puerta.get("fase") or ("0" if puerta.get("unica") else ""))


def carpeta_demo(puerta: dict) -> Path | None:
    fase = fase_demo(puerta)
    carpeta = Path(puerta["repo"]) / "evidencias" / f"FASE-{fase}" if fase else None
    # la entrega de varias FASEs: su demo es el montaje de todas (evidencias/ENTREGA/MONTAJE-ENTREGA.mp4)
    if carpeta is None and puerta.get("tipo") == "entrega" and str(puerta.get("demo") or "").startswith("evidencias/ENTREGA/"):
        carpeta = Path(puerta["repo"]) / "evidencias" / "ENTREGA"
    return carpeta if carpeta is not None and carpeta.is_dir() else None


def video_demo(puerta: dict) -> Path | None:
    """El vídeo que se enseña: el de la puerta (el montaje, si lo hay) o, si no, el primero de su carpeta."""
    d = puerta.get("demo")
    if d and (Path(puerta["repo"]) / d).is_file():
        return Path(puerta["repo"]) / d
    carpeta = carpeta_demo(puerta)
    if carpeta is None:
        return None
    vs = sorted([*carpeta.glob("MONTAJE-*.mp4")]) or sorted([*carpeta.glob("*.mp4"), *carpeta.glob("*.webm"), *carpeta.glob("*.mov")])
    return vs[0] if vs else None


LIMITE_TELEGRAM = 49_000_000   # bytes que un bot puede mandar como vídeo


def videos_para_telegram(puerta: dict, limite: int = LIMITE_TELEGRAM) -> tuple:
    """(los vídeos que se mandan, los que no caben). La demo de la puerta si cabe; si es el montaje de la entrega y no
    cabe, el montaje de cada FASE (material-montana12 G-20: 60 MB de entrega y Telegram admite 49)."""
    v = video_demo(puerta)
    if v is None:
        return [], []
    if v.stat().st_size < limite:
        return [v], []
    if v.name != "MONTAJE-ENTREGA.mp4":
        return [], [v]
    ev = v.parent.parent
    fases = sorted((d for d in ev.glob("FASE-*") if (d / f"MONTAJE-{d.name}.mp4").is_file()), key=lambda d: int(d.name[5:]) if d.name[5:].isdigit() else 1e9)
    ms = [d / f"MONTAJE-{d.name}.mp4" for d in fases]
    return [m for m in ms if m.stat().st_size < limite], [m for m in ms if m.stat().st_size >= limite]


def evidencias(puerta: dict) -> list:
    """Ficheros de la demo de una FASE (nombres; el canal decide cómo enseñarlos)."""
    carpeta = carpeta_demo(puerta)
    if carpeta is None:
        return []
    return sorted(p.name for p in carpeta.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".mp4", ".webm", ".mov"))


def fichero_evidencia(puerta: dict, nombre: str) -> Path:
    if nombre not in evidencias(puerta):
        raise Rechazo("No existe esa evidencia")
    return carpeta_demo(puerta) / nombre


# ── nombres y forma del plan, comunes a bash y Python ─────────────────────────────────────────────────────────────
# Un solo sitio: antes el tablero salía de un sed en cinco scripts (que dejaba «Café» en «caf») y de slug() aquí
# («cafe»): un repo con tildes tenía un tablero para bash y otro para el panel. Los scripts usan lib/comun.sh, que
# llama a esta CLI (`hsdd_nucleo.py slug|unica`).
def slug(nombre: str) -> str:
    """Nombre del tablero de un proyecto: minúsculas sin tildes, y lo que no sea letra o número, un guion."""
    import unicodedata
    plano = "".join(c for c in unicodedata.normalize("NFD", nombre or "") if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", plano.lower()).strip("-")


def unica(repo) -> bool:
    """¿Plan de una sola FASE, aún sin aceptar y no «fino»? Entonces no tiene puerta de FASE: su aceptación (veredictos y
    demo) va en la puerta de la entrega. Lo preguntan lanzar.sh (qué tramo crea), etapa.sh (el cierre hace la demo) y la
    puerta del plan (lo que se le dice a la persona): antes eran tres copias con matices distintos."""
    import subprocess
    r = Path(repo)
    g = r / ".sdd" / "hermes" / "granularidad-plan"
    if not g.is_file() or g.read_text(errors="replace").strip() == "fina":
        return False
    if len(list((r / "plan" / "fases").glob("FASE-*.md"))) != 1:
        return False
    try:
        tags = subprocess.run(["git", "-C", str(r), "tag", "-l", "fase-*-accepted"], capture_output=True, text=True,
                              timeout=30).stdout
    except Exception:
        tags = ""
    return not tags.strip()


if __name__ == "__main__":   # CLI del notario y de jev.sh
    import sys
    a = sys.argv[1:]
    try:
        if a[:1] == ["slug"]:             # slug <nombre>: el nombre del tablero (lib/comun.sh)
            print(slug(a[1] if len(a) > 1 else "")); sys.exit(0)
        if a[:1] == ["unica"]:            # unica <repo>: sale con 0 si el plan es de una sola FASE sin aceptar
            sys.exit(0 if unica(a[1]) else 1)
        if a[:1] == ["permite-jev"]:      # permite-jev <puerta.json> <verbo> <p>: ¿vale una decisión de Jev?
            puerta, verbo, p = leer(Path(a[1])) or {}, a[2], float(a[3] or 0)
            # El veto (una persona deshizo a Jev) vive en el índice global, no en la copia del repo
            global_ = (leer(indice(puerta["id"]), {}) or {}) if puerta.get("id") else {}
            ok, motivo = puede_jev({**puerta, "jev_vetado": global_.get("jev_vetado")})
            if ok and verbo not in verbos_jev(puerta):
                ok, motivo = False, f"Jev no puede elegir «{verbo}»"
            if ok and p < umbral_jev(modo_jev(puerta.get("tablero", "")), None, puerta.get("tipo")):
                ok, motivo = False, f"p {p} por debajo del umbral"
            print(f"{modo_jev(puerta.get('tablero', ''))}" if ok else motivo)
            sys.exit(0 if ok else 1)
        if a[:1] == ["rejuzgar"]:         # rejuzgar <puerta>
            rejuzgar_jev(a[1]); print(f"El gateway volverá a preguntar a Jev por {a[1]} en unos segundos"); sys.exit(0)
        if a[:1] == ["transicion"]:       # transicion <puerta> <estado> [--desde a,b] [k=v | k:=json | -k]...
            gid, estado, campos, desde = a[1], a[2], {}, None
            resto = a[3:]
            while resto:
                x = resto.pop(0)
                if x == "--desde":
                    desde = resto.pop(0).split(",")
                elif x.startswith("-"):
                    campos[x[1:]] = None
                elif ":=" in x:
                    k, v = x.split(":=", 1); campos[k] = json.loads(v)
                elif "=" in x:
                    k, v = x.split("=", 1); campos[k] = v
                else:
                    raise Rechazo(f"campo no válido: {x}")
            transicion(gid, estado, desde, **campos)
            sys.exit(0)
        if a[:1] == ["superar"]:          # superar <repo> <tipo> <fase|""> <por> [excepto]: imprime las tarjetas a archivar
            for p in superar(a[1], a[2], a[3], a[4], a[5] if len(a) > 5 else ""):
                if p.get("tarjeta"):
                    print(p["tarjeta"])
            sys.exit(0)
        if a[:1] == ["vuelta"]:           # vuelta <clave> <tope>|fin: cuenta una vuelta (reintentos.json) e imprime cuál es;
            clave, tope = a[1], a[2]      # 0 = tope gastado. Al gastarlo, o con «fin», la cuenta se olvida
            vez = []

            def contar(r):
                r = r or {}
                n = 0 if tope == "fin" or r.get(clave, 0) >= int(tope) else r.get(clave, 0) + 1
                r[clave] = n
                if not n:
                    del r[clave]
                vez.append(n)
                return r

            actualizar(HOME / "reintentos.json", contar, {})
            print(vez[0])
            sys.exit(0)
        if a[:1] == ["decidir"]:          # decidir <puerta> <verbo> <texto> <canal> <id> [prueba-json]: lo que hace un canal
            gid, verbo, texto, canal, ident = a[1:6]
            como = os.environ.get("HERMES_SDD_ACTOR", "")
            persona = persona_de(canal, ident, como)[0]
            if not persona:
                raise Rechazo(f"{ident} no está en aprobadores.json con canal {canal}" + (f" como «{como}»" if como else ""))
            # Sin [ventana]: decidir.sh firma en el acto (el gateway no firma el canal local) y la ventana solo aparta al
            # gateway. Con [ventana] (decidir.sh --en): segundos para deshacer, o «config» (la de nuevo.sh config
            # --deshacer); al vencer la firma el gateway, como las de Telegram.
            ventana = a[7] if len(a) > 7 and a[7] != "" else None
            if ventana is None:
                p = decidir(gid, verbo, texto, persona, canal, ident, json.loads(a[6]) if len(a) > 6 and a[6] else {},
                            ventana_s=86400 if canal == "local" else None)
            else:
                if ventana != "config" and not (ventana.isdigit() and 1 <= int(ventana) <= DESHACER_MAX_S):
                    raise Rechazo(f"--en: segundos entre 1 y {DESHACER_MAX_S}, o «config» (no «{ventana}»)")
                p = decidir(gid, verbo, texto, persona, canal, ident, json.loads(a[6]) if len(a) > 6 and a[6] else {},
                            ventana_s=deshacer_s() if ventana == "config" else int(ventana), firma_gateway=True)
            print(json.dumps(p["decision"], ensure_ascii=False))
            sys.exit(0)
        if a[:1] == ["deshacer"]:         # deshacer <puerta> <canal> <id>: vuelve a «abierta» mientras no esté firmada
            gid, canal, ident = a[1:4]
            como = os.environ.get("HERMES_SDD_ACTOR", "")
            persona = persona_de(canal, ident, como)[0]
            if not persona:
                raise Rechazo(f"{ident} no está en aprobadores.json con canal {canal}" + (f" como «{como}»" if como else ""))
            dec = (leer(indice(gid), {}) or {}).get("decision") or {}
            if dec.get("actor", {}).get("canal") == "local" and not (leer(indice(gid), {}) or {}).get("firma_gateway"):
                raise Rechazo("Ya no se puede deshacer: decidir.sh sin --en la firma en el acto")
            deshacer(gid, persona)
            sys.exit(0)
        if a[:1] == ["modo"]:             # modo [<modo> [<tablero>]]
            if len(a) > 1:
                poner_modo(a[1], a[2] if len(a) > 2 else None)
            print(json.dumps(config_jev(), ensure_ascii=False, indent=2))
            sys.exit(0)
    except (Rechazo, ValueError) as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    print("uso: hsdd_nucleo.py permite-jev <puerta.json> <verbo> <p> | modo [<modo> [<tablero>]] | rejuzgar <puerta>\n"
          "       | slug <nombre> | unica <repo> | vuelta <clave> <tope>|fin\n"
          "       | transicion <puerta> <estado> [--desde a,b] [k=v | k:=json | -k]... | superar <repo> <tipo> <fase> <por> [excepto]\n"
          "       | decidir <puerta> <verbo> <texto> <canal> <id> [prueba-json] [segundos|config] | deshacer <puerta> <canal> <id>",
          file=sys.stderr)
    sys.exit(2)
