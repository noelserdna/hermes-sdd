#!/usr/bin/env python3
"""Despachador sin LLM (EJ-2): hace lo que la estación de Hermes (profiles/sdd-estacion), sin modelo.

Toma las tarjetas listas del tablero asignadas a `sdd-despacho` (que no es un perfil: el despachador de Hermes las
salta, `kanban_db_dispatch.py`, «control-plane lanes waiting on claim_task»), ejecuta la línea «Ejecuta:» de su cuerpo
y mueve la tarjeta según el JSON de la última línea, con la misma tabla que el SOUL de la estación:

    done       → complete_task, summary = resumen (+ « · Puerta abierta: <puerta>»)
    failed     → block_task kind=capability, reason
    waiting    → block_task kind=needs_input, reason
    scheduled  → schedule_task reason y until tal cual
    busy       → block_task kind=capability, reason
    sin JSON   → block_task kind=capability con las últimas líneas

Por qué un proceso propio y la API de Python (sección 4 del informe 12): el `hermes kanban heartbeat` de la CLI solo
toca `last_heartbeat_at`, no alarga el claim, y un `hermes kanban claim` deja el claim a nombre de un pid que muere al
salir. Con eso una etapa de 60-120 min se recuperaría a mitad (`release_stale_claims`) y contaría como fallo. Aquí el
claim es de este proceso (`claim_task` con un claimer fijo) y un hilo lo alarga (`heartbeat_claim`) mientras dura la
etapa. Si este proceso muere, nadie lo alarga y Hermes la recupera al caducar, como con un worker caído.

Como Hermes no conoce el pid de la etapa, el tope de la tarjeta (`max_runtime_seconds`) lo hace cumplir este proceso:
TERM a la etapa (que lo atiende y queda «interrumpida»), y la tarjeta vuelve a su estado con un fallo contado, como
`enforce_max_runtime`.

    python despachador.py [--board B] [--una]

Corre con el Python de Hermes (importa hermes_cli). Un solo despachador por tablero (candado en
$HERMES_SDD_HOME/despacho/<tablero>.lock): si otro lo tiene, sale sin hacer nada. Con --una, una tarjeta como mucho.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ASIGNADO = "sdd-despacho"
TARJETA_MAX_S = 7200   # lib/plazos.sh PLAZO_TARJETA_MAX_S: si la tarjeta no trae --max-runtime


def _ttl() -> int:
    try:
        return max(1, int(os.environ.get("HERMES_SDD_DESPACHO_TTL", "") or 900))
    except ValueError:
        return 900


def _redact(texto: str) -> str:
    """El mismo filtro que aplican las herramientas kanban_* de la estación (tools/kanban_tools.py `_redact`)."""
    try:
        from agent.redact import redact_sensitive_text
        return redact_sensitive_text(str(texto), force=True)
    except Exception:
        return str(texto)


def orden_de(body: str | None) -> str | None:
    for linea in (body or "").splitlines():
        if linea.startswith("Ejecuta: "):
            return linea[len("Ejecuta: "):].strip() or None
    return None


def resultado(salida: str) -> dict:
    """La acción que toca según la última línea de la salida (la tabla del SOUL de la estación)."""
    lineas = [l for l in salida.splitlines() if l.strip()]
    j = None
    if lineas:
        try:
            j = json.loads(lineas[-1])
        except ValueError:
            j = None
    if not isinstance(j, dict) or not isinstance(j.get("outcome"), str):
        cola = "\n".join(lineas[-20:])[-2000:] or "la etapa no dio salida"
        return {"accion": "block", "kind": "capability", "reason": "La salida no termina en un JSON:\n" + cola}
    o = j["outcome"]
    if o == "done":
        s = str(j.get("resumen") or "hecho")
        if j.get("puerta"):
            s += f" · Puerta abierta: {j['puerta']}"
        return {"accion": "complete", "summary": s}
    if o == "scheduled":
        return {"accion": "schedule", "reason": str(j.get("reason") or "") or None, "until": j.get("until") or None}
    if o == "waiting":
        return {"accion": "block", "kind": "needs_input", "reason": str(j.get("reason") or "espera a una persona")}
    # failed, busy y cualquier otro: capability con el reason
    return {"accion": "block", "kind": "capability", "reason": str(j.get("reason") or f"outcome {o} sin reason")}


def aplicar(kb, conn, tid: str, run_id, r: dict) -> bool:
    if r["accion"] == "complete":
        return bool(kb.complete_task(conn, tid, summary=_redact(r["summary"]), expected_run_id=run_id))
    if r["accion"] == "schedule":
        from hermes_cli.kanban_db_schedule import schedule_task
        reason = _redact(r["reason"]) if r.get("reason") else None
        try:
            return bool(schedule_task(conn, tid, reason=reason, expected_run_id=run_id, until=r.get("until")))
        except ValueError as e:   # un until que Hermes no entiende: la estación habría recibido el mismo error
            return bool(kb.block_task(conn, tid, reason=_redact(f"No se pudo aparcar: {e}"), kind="capability",
                                      expected_run_id=run_id))
    return bool(kb.block_task(conn, tid, reason=_redact(r["reason"]), kind=r["kind"], expected_run_id=run_id))


def _registrar(board, titulo: str, salida: str) -> None:
    """Una línea por tarjeta en $HERMES_SDD_HOME/despacho/<tablero>.log: «título → última línea de la salida»."""
    try:
        ult = ([l for l in salida.splitlines() if l.strip()] or [""])[-1]
        with open(_home() / "despacho" / f"{board or 'default'}.log", "a") as f:
            f.write(f"{titulo} → {ult}\n")
    except OSError:
        pass


def _home() -> Path:
    return Path(os.environ.get("HERMES_SDD_HOME") or Path.home() / ".hermes" / "hermes-sdd")


# Si no se puede usar la limpieza de Hermes, solo pasa esto (sin claves ni tokens)
_ENTORNO_BASICO = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TMPDIR", "TZ",
                   "HERMES_SDD_HOME", "HERMES_KANBAN_HOME", "HERMES_HOME", "HERMES_DISABLE_LAZY_INSTALLS")


def entorno_de_etapa(tid: str, run_id) -> dict:
    """El entorno con el que corre la etapa: el mismo filtro que la terminal de Hermes, con la que la estación LLM corre
    etapa.sh (build_subprocess_env: fuera tokens y claves). Quien lanza el despachador es el gateway, que los lleva."""
    extra = {"HERMES_KANBAN_TASK": tid}
    if run_id is not None:
        extra["HERMES_KANBAN_RUN_ID"] = str(run_id)
    try:
        from terminal_backends.local import build_subprocess_env
        env = build_subprocess_env(scrub_secrets=True)
    except Exception:
        env = {k: v for k, v in os.environ.items() if k in _ENTORNO_BASICO or k.startswith("LC_")}
    # La terminal de Hermes también quita HERMES_KANBAN_*; aquí se pone: etapa.sh sabe así su tarjeta sin adivinarla
    # (con la estación LLM la busca entre las que están en marcha: tarjeta_id)
    env.update(extra)
    return env


def _matar(p: subprocess.Popen, gracia: float = 10.0) -> None:
    if p.poll() is not None:
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        pass
    try:
        p.wait(gracia)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()


class Latido(threading.Thread):
    """Alarga el claim (heartbeat_claim) y marca el latido (heartbeat_worker) cada ttl/3 mientras dura la etapa."""

    def __init__(self, board, tid: str, claimer: str, ttl: int):
        super().__init__(daemon=True)
        self.board, self.tid, self.claimer, self.ttl = board, tid, claimer, ttl
        self.parar = threading.Event()
        self.perdida = threading.Event()

    def run(self) -> None:
        from hermes_cli import kanban_db as kb
        from hermes_cli import kanban_db_connect as kbc
        from hermes_cli.kanban_db_dispatch import heartbeat_worker
        conn = kbc.connect(board=self.board)
        try:
            while not self.parar.wait(max(1.0, self.ttl / 3)):
                try:
                    if not kb.heartbeat_claim(conn, self.tid, ttl_seconds=self.ttl, claimer=self.claimer):
                        self.perdida.set()   # ya no es nuestra (la recuperó alguien, o se movió a mano)
                        return
                    heartbeat_worker(conn, self.tid, note="despachador")
                except Exception as e:   # una base ocupada un momento no es perderla: se reintenta en la vuelta
                    print(f"despachador: latido de {self.tid}: {e}", file=sys.stderr)
        finally:
            conn.close()


def una(kb, board, claimer: str, ttl: int) -> str | None:
    """Toma y despacha una tarjeta lista. Devuelve su id, o None si no había ninguna."""
    from hermes_cli import kanban_db_connect as kbc
    conn = kbc.connect(board=board)
    try:
        listas = sorted(kb.list_tasks(conn, assignee=ASIGNADO, status="ready"),
                        key=lambda t: (-(t.priority or 0), t.created_at or 0))
        t = None
        for c in listas:
            t = kb.claim_task(conn, c.id, ttl_seconds=ttl, claimer=claimer, expect_assignee=ASIGNADO)
            if t is not None:
                break
        if t is None:
            return None
        tid, run_id = t.id, t.current_run_id
        cmd = orden_de(t.body)
        if cmd is None:
            aplicar(kb, conn, tid, run_id, {"accion": "block", "kind": "capability",
                                            "reason": "La tarjeta no trae la línea «Ejecuta:»"})
            return tid
        tope = int(t.max_runtime_seconds or TARJETA_MAX_S)
    finally:
        conn.close()

    env = entorno_de_etapa(tid, run_id)
    cwd = t.workspace_path if t.workspace_path and os.path.isdir(t.workspace_path) else None
    latido = Latido(board, tid, claimer, ttl)
    latido.start()
    t0 = time.time()
    p = subprocess.Popen(["bash", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         errors="replace", cwd=cwd, env=env, start_new_session=True)
    _EN_MARCHA[:] = [p]
    trozos: list[str] = []
    lector = threading.Thread(target=lambda: trozos.extend(iter(p.stdout.readline, "")), daemon=True)
    lector.start()
    pasado = False
    while p.poll() is None:
        if latido.perdida.is_set():
            break
        if time.time() - t0 > tope:
            pasado = True
            break
        time.sleep(0.5)
    if p.poll() is None:
        _matar(p)
    lector.join(5)
    latido.parar.set()
    latido.join(10)
    conn = kbc.connect(board=board)
    try:
        if latido.perdida.is_set():
            print(f"despachador: {tid} dejó de ser nuestra a mitad; no se toca", file=sys.stderr)
            return tid
        if pasado:   # como enforce_max_runtime: vuelve a su estado (o se bloquea) con un fallo contado
            from hermes_cli.kanban_db_dispatch import _record_task_failure
            _record_task_failure(conn, tid, f"elapsed {int(time.time() - t0)}s > limit {tope}s", outcome="timed_out",
                                 release_claim=True, end_run=True)
            return tid
        r = resultado("".join(trozos))
        _registrar(board, t.title, "".join(trozos))
        if not aplicar(kb, conn, tid, run_id, r):
            print(f"despachador: {tid}: el kanban no aceptó {r['accion']}", file=sys.stderr)
    finally:
        conn.close()
    return tid


_EN_MARCHA: list = []   # la etapa que corre ahora (para pararla si paran al despachador)


def _al_parar(signum, _frame) -> None:
    """TERM/INT/HUP: para la etapa (atiende TERM y queda «interrumpida») y sale sin tocar la tarjeta. Nadie alarga ya
    el claim: Hermes la recupera al caducar, como la de un worker caído."""
    for p in _EN_MARCHA:
        _matar(p)
    os._exit(128 + signum)


def main() -> int:
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, _al_parar)
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", default=None)
    ap.add_argument("--una", action="store_true")
    a = ap.parse_args()
    from hermes_cli import kanban_db as kb
    nombre = a.board or "default"
    home = _home()
    (home / "despacho").mkdir(parents=True, exist_ok=True)
    candado = open(home / "despacho" / f"{nombre}.lock", "w")
    try:
        fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0   # otro despachador lleva este tablero
    candado.write(str(os.getpid()))
    candado.flush()
    claimer = kb._claimer_id()   # «host:pid» de este proceso: Hermes lo ve como un claim de esta máquina
    ttl = _ttl()
    hechas = 0
    while una(kb, a.board, claimer, ttl) is not None:
        hechas += 1
        if a.una:
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
