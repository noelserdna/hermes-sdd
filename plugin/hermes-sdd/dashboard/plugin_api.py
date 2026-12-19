"""hermes-sdd — canal DASHBOARD: las puertas en una pestaña del panel web de Hermes (/api/plugins/hermes-sdd/).

Como Telegram, este canal no firma: registra la decisión normalizada y el gateway la firma al acabar la ventana de
deshacer. La identidad sale de la sesión del panel: con login (modo con autenticación) es el email o el id de la
cuenta; con login y Hermes Desktop (o un token de servicio), la que trae la credencial que Hermes ya verificó, con su
fuerza anotada; en modo local (127.0.0.1, sin login) es el usuario del sistema que arrancó el panel. Todas deben figurar
en aprobadores.json como canal "dashboard". Es una identidad más débil que la de Telegram y así queda registrado.
"""
from __future__ import annotations

import getpass
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

_PLUGIN = Path(__file__).resolve().parent.parent
if "hsdd_carga" not in sys.modules:   # el cargador del plugin (hsdd_carga.py): lo único que se carga a mano
    _spec = importlib.util.spec_from_file_location("hsdd_carga", _PLUGIN / "hsdd_carga.py")
    _mod = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_mod); sys.modules["hsdd_carga"] = _mod
C = sys.modules["hsdd_carga"]
N = C.hermano("hsdd_nucleo", _PLUGIN)
PR = C.hermano("hsdd_proyectos", _PLUGIN)
TX = C.hermano("hsdd_textos", _PLUGIN)

router = APIRouter()
# Estas rutas corren en el loop del gateway, el mismo de las puertas, la firma, Jev y los avisos: lo que lanza procesos o
# lee ficheros grandes va a un hilo (run_in_threadpool). Las altas de encargado, de una en una: encargado.sh reescribe
# encargados.json entero.
_ALTA = threading.Lock()
CAMPOS = ("id", "tipo", "fase", "tablero", "titulo", "texto", "opciones", "preguntas", "estado", "creada", "sha",
          "firmar_en", "ver_at", "adopcion", "unica", "tarjeta")


_SUJETO_LOGIN = "auth:v1:"   # gateway/session_identity.py (Hermes 1.0): auth:v1:["proveedor","emisor","usuario"]


def _sujeto_nativo(grant) -> tuple[str, dict] | None:
    """Identidad del grant nativo de Hermes 1.0 (gateway/runtime_bootstrap.py) con login activo, o None.
    `uid:<uid>`: la app Desktop del mismo usuario por el socket de control (el núcleo comprobó el uid del par);
    `auth:v1:[…]`: una sesión de login que un panel del mismo usuario reenvía. Cualquier otra cosa no es persona."""
    sujeto = grant.get("subject") if isinstance(grant, dict) else None
    if not isinstance(sujeto, str):
        return None
    if hasattr(os, "getuid") and sujeto == f"uid:{os.getuid()}":
        return getpass.getuser(), {"modo": "desktop", "fuerza": "usuario-de-la-maquina",
                                   "host": socket.gethostname().split(".")[0]}
    if sujeto.startswith(_SUJETO_LOGIN):
        try:
            proveedor, emisor, usuario = json.loads(sujeto[len(_SUJETO_LOGIN):])
        except (ValueError, TypeError):
            return None
        if isinstance(usuario, str) and usuario:
            return usuario, {"modo": "desktop", "fuerza": "login", "proveedor": proveedor, "emisor": emisor}
    return None


def _actor(request: Request) -> tuple[str, str, dict]:
    """(persona, id en el canal, prueba). Sin persona autorizada → 403. La identidad, de la más fuerte a la más débil:
    sesión de login del panel; con login activo, el grant nativo de Desktop o un token de servicio verificado por
    Hermes (PL-2; la fuerza queda en la prueba); sin login, la credencial nativa o 127.0.0.1 como usuario local.
    Siempre contra aprobadores.json (canal dashboard)."""
    sesion = getattr(request.state, "session", None)
    con_login = getattr(request.app.state, "auth_required", None) is True
    nativo = getattr(request.state, "native_http_principal", None)
    token = getattr(request.state, "token_principal", None) if getattr(request.state, "token_authenticated", False) else None
    if sesion is not None:
        ident = sesion.email or sesion.user_id
        prueba = {"proveedor": sesion.provider, "cuenta": sesion.user_id}
    elif con_login and nativo:
        hallado = _sujeto_nativo(nativo)
        if not hallado:
            raise HTTPException(403, "la credencial de Desktop no trae una identidad reconocible")
        ident, prueba = hallado
    elif con_login and token is not None and getattr(token, "principal", None):
        ident = token.principal
        prueba = {"modo": "token", "fuerza": "servicio", "proveedor": getattr(token, "provider", "")}
    elif nativo and getattr(request.app.state, "auth_required", None) is False:
        # Hermes Desktop contra su backend local: Hermes ya verificó que es el mismo usuario de esta máquina (credencial
        # nativa de la app), así que la identidad es la del modo local, marcada como desktop
        ident = getpass.getuser()
        prueba = {"modo": "desktop", "host": socket.gethostname().split(".")[0]}
    else:
        # Solo en modo local explícito (panel sin login, petición desde esta máquina); si no, no hay persona
        local = getattr(request.app.state, "auth_required", None) is False
        cliente = request.client.host if request.client else ""
        if not local or cliente not in ("127.0.0.1", "::1", "localhost"):
            raise HTTPException(403, "sin sesión del panel no hay persona autorizada")
        ident = getpass.getuser()
        prueba = {"modo": "local", "host": socket.gethostname().split(".")[0]}
    persona, _ = N.persona_de("dashboard", ident)
    if not persona:
        raise HTTPException(403, f"{ident} no figura en aprobadores.json con canal dashboard")
    return persona, ident, prueba


def _vista(p: dict, persona: str) -> dict:
    v = {k: p.get(k) for k in CAMPOS}
    v["paso"] = N.paso_actual(p)
    v["respuestas"] = N.respuestas(p)
    # «👉 … esto lanzará» con lo marcado en los botones Q (la misma función que Telegram)
    v["texto"] = TX.texto_con_lanzara(p, v["respuestas"])
    v["evidencias"] = N.evidencias(p)
    v["jev"] = p.get("jev")
    v["jev_linea"] = N.describir_jev(p)
    dec = p.get("decision")
    if dec:
        canal = dec.get("actor", {}).get("canal")
        v["decision"] = {"verbo": dec.get("verbo"), "texto": dec.get("texto"), "at": dec.get("at"),
                         "persona": dec.get("actor", {}).get("persona"), "canal": canal,
                         "prueba": dec.get("prueba") if canal == N.JEV else None}
        v["puedo_deshacer"] = dec.get("actor", {}).get("persona") == persona or canal == N.JEV
    return v


def _puerta(gid: str) -> dict:
    try:
        p = N.leer(N.indice(gid))
    except ValueError:
        p = None
    if not p:
        raise HTTPException(404, "No conozco esta puerta")
    return p


def _accion(fn):
    try:
        return fn()
    except N.Rechazo as e:
        raise HTTPException(409, str(e))


@router.get("/puertas")
async def puertas(request: Request):
    persona, ident, _ = _actor(request)
    abiertas = N.puertas(("abierta", "decidida"))
    recientes = sorted(N.puertas(("firmada", "error")), key=lambda p: p.get("creada", ""))[-8:]
    lat = N.leer(N.HOME / "latido.json", {}) or {}
    alertas = (N.leer(N.HOME / "alertas.json", {}) or {}).get("proyectos") or {}   # el vigía del gateway: etapas sin latido
    return {"persona": persona, "identidad": ident, "ahora": time.time(),
            "alertas": [f"{b}: {l}" for b, ls in sorted(alertas.items()) for l in ls],
            "canal_vivo": lat.get("ts"), "puertas": [_vista(p, persona) for p in abiertas],
            "recientes": [{"id": p["id"], "titulo": p.get("titulo"), "tablero": p.get("tablero"), "estado": p.get("estado"),
                           "resultado": p.get("resultado") or p.get("error", "")} for p in reversed(recientes)]}


@router.post("/ver/{gid}")
async def ver(gid: str, request: Request):
    persona, _, _ = _actor(request)
    p = _puerta(gid)
    return _vista(_accion(lambda: N.marcar(gid, ver_at=p.get("ver_at") or time.time())), persona)


@router.post("/respuesta/{gid}")
async def respuesta(gid: str, request: Request):
    persona, _, _ = _actor(request)
    body = await request.json()
    return _vista(_accion(lambda: N.marcar(gid, respuesta=(str(body.get("n")), str(body.get("letra"))))), persona)


@router.post("/decidir/{gid}")
async def decidir(gid: str, request: Request):
    persona, ident, prueba = _actor(request)
    body = await request.json()
    prueba = {**prueba, "ua": (request.headers.get("user-agent") or "")[:60]}
    p = _accion(lambda: N.decidir(gid, str(body.get("verbo", "")), str(body.get("texto", "")), persona, "dashboard",
                                  ident, prueba))
    return _vista(p, persona)


@router.post("/deshacer/{gid}")
async def deshacer(gid: str, request: Request):
    persona, _, _ = _actor(request)
    return _vista(_accion(lambda: N.deshacer(gid, persona)), persona)


@router.get("/evidencia/{gid}/{nombre}")
async def evidencia(gid: str, nombre: str, request: Request):
    _actor(request)
    return FileResponse(_accion(lambda: N.fichero_evidencia(_puerta(gid), nombre)))


ENTERA_MAX = 25 * 1024 * 1024   # hasta aquí la evidencia va entera como data URL
TROZO = 8 * 1024 * 1024         # más grande, por trozos (PL-6): Desktop en el Mac contra hermes-win no ve su disco


@router.get("/evidencia64/{gid}/{nombre}")
async def evidencia64(gid: str, nombre: str, request: Request, desde: int | None = None):
    """La evidencia como data URL (Hermes Desktop: ctx.rest devuelve JSON). Un vídeo grande no va entero: va su ruta y
    su tamaño, y la pestaña lo pide por trozos (?desde=<byte>) y lo monta en el navegador. La ruta sola no basta: con
    Desktop contra el backend de hermes-win es de WSL y en el Mac no existe."""
    _actor(request)
    return await run_in_threadpool(_evidencia64, gid, nombre, desde)


def _evidencia64(gid: str, nombre: str, desde: int | None = None) -> dict:
    import base64, mimetypes
    ruta = _accion(lambda: N.fichero_evidencia(_puerta(gid), nombre))
    mime = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
    tamano = ruta.stat().st_size
    base = {"nombre": nombre, "mime": mime, "ruta": str(ruta), "tamano": tamano}
    if desde is not None:
        if desde < 0 or desde > tamano:
            raise HTTPException(416, "trozo fuera del fichero")
        with open(ruta, "rb") as f:
            f.seek(desde)
            trozo = f.read(TROZO)
        return {**base, "desde": desde, "trozo": base64.b64encode(trozo).decode()}
    if tamano > ENTERA_MAX:
        return {**base, "datos": None, "trozo_max": TROZO}
    return {**base, "datos": f"data:{mime};base64,{base64.b64encode(ruta.read_bytes()).decode()}"}


@router.get("/jev")
async def jev(request: Request):
    _actor(request)
    return N.config_jev()


@router.post("/encargado")
async def encargado(request: Request):
    """Crea (o pone al día) el encargado de un proyecto: perfil sdd-p-<proyecto> y su wiki (encargado.sh crear)."""
    _actor(request)
    body = await request.json()
    return await run_in_threadpool(_crear_encargado, str(body.get("tablero") or ""))


def _tableros() -> list:
    try:
        return json.loads(subprocess.run(["hermes", "kanban", "boards", "list", "--json"], capture_output=True,
                                         text=True, timeout=30).stdout or "[]")
    except Exception:
        return []


def _crear_encargado(tablero: str) -> dict:
    repo = next((b.get("default_workdir") for b in _tableros() if b.get("slug") == tablero), None)
    if not repo:
        raise HTTPException(404, f"no conozco el proyecto {tablero}")
    raiz = Path((N.leer(N.HOME / "instalacion.json", {}) or {}).get("root") or "")
    with _ALTA:
        r = subprocess.run(["bash", str(raiz / "encargado.sh"), "crear", repo], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise HTTPException(500, (r.stderr or r.stdout).strip()[-400:] or "encargado.sh falló")
    return {"salida": r.stdout.strip()}


@router.post("/jev")
async def jev_modo(request: Request):
    """Cambia el modo de Jev (de un proyecto, o el de por defecto sin tablero). Solo una persona autorizada."""
    persona, _, _ = _actor(request)
    body = await request.json()
    cfg = _accion(lambda: N.poner_modo(str(body.get("modo", "")), body.get("tablero") or None))
    return {**cfg, "cambiado_por": persona}


@router.post("/jev/ajustes")
async def jev_ajustes(request: Request):
    """Modo por defecto, umbral y puertas del modo piloto."""
    _actor(request)
    body = await request.json()
    return _accion(lambda: N.ajustar_jev(body.get("defecto"), body.get("umbral"), body.get("piloto"), body.get("umbral_auto")))


@router.get("/config")
async def config(request: Request):
    _actor(request)
    return {**PR.config(), "jev": N.config_jev(), "modos_jev": list(N.MODOS), "tipos_puerta": list(N.TIPOS_PUERTA)}


@router.post("/config")
async def config_guardar(request: Request):
    """Carpeta y stack por defecto, lista de stacks y ventana para deshacer (lo que venga; lo demás no cambia)."""
    _actor(request)
    body = await request.json()
    _accion(lambda: PR.guardar_config(body.get("carpeta"), body.get("stack_defecto"), body.get("stacks"), body.get("deshacer_s"),
                                      body.get("perfil_modelos"), body.get("modelos"), body.get("deshacer_jev_s"),
                                      body.get("rutas"), body.get("ruta_defecto")))
    return {**PR.config(), "jev": N.config_jev(), "modos_jev": list(N.MODOS), "tipos_puerta": list(N.TIPOS_PUERTA)}


@router.post("/nuevo")
async def nuevo(request: Request):
    """Crea y lanza un proyecto (carpeta, git, AGENTS.md del stack, petición literal, lanzar.sh iniciar).
    Lanzar no decide nada: lo primero que llegará es la puerta de requisitos."""
    persona, _, _ = _actor(request)
    body = await request.json()
    r = await run_in_threadpool(lambda: _accion(lambda: PR.nuevo_proyecto(
        str(body.get("nombre", "")), str(body.get("que", "")), body.get("stack") or None,
        body.get("carpeta") or None, body.get("jev") or None, lanzar=not body.get("preparar"),
        ruta=body.get("ruta") or None, preparar=bool(body.get("preparar")))))
    return {**r, "creado_por": persona}


@router.get("/proyectos")
async def proyectos(request: Request):
    """Proyectos del arnés con sus hitos (tags) y su estado de pausa; el detalle de tarjetas está en la pestaña Kanban."""
    _actor(request)
    return await run_in_threadpool(_proyectos)


def _proyectos() -> dict:
    res = []
    for b in _tableros():
        wd = b.get("default_workdir") or ""
        if not wd or not (Path(wd) / ".sdd" / "hermes").is_dir():
            continue
        tags = subprocess.run(["git", "-C", wd, "tag", "-l", "requirements-v*", "fase-*-accepted", "entrega-*"],
                              capture_output=True, text=True).stdout.split()
        enc = next((pf for pf, r in (N.leer(N.HOME / "encargados.json", {}) or {}).items() if r == wd), None)
        res.append({"tablero": b["slug"], "repo": wd, "hitos": tags, "jev": N.modo_jev(b["slug"]), "encargado": enc,
                    "pausado": (N.HOME / "pausa" / b["slug"]).exists() or (N.HOME / "pausa" / "_todo").exists()})
    return {"proyectos": res}
