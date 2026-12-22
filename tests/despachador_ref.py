"""Ayudante de tests/despachador.sh (corre con el Python de Hermes).

  ref <tarjeta> <fichero-json>   la estación LLM de referencia: toma la tarjeta como un worker del despachador de Hermes
                                 y llama a las MISMAS herramientas kanban_* que usa el agente de profiles/sdd-estacion,
                                 con los argumentos que manda su SOUL para esa salida (sin modelo: el modelo solo elige
                                 estos argumentos)
  foto <tarjeta>                 lo que queda de la tarjeta (estado, tipo de bloqueo, resumen, motivo, hora, comentarios,
                                 fallos, ejecuciones), sin ids ni horas, para comparar las dos estaciones
  tick                           una vuelta de recuperación de Hermes (release_stale_claims y compañía), sin lanzar workers
"""
import json
import os
import sys

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc


def ref(tid: str, fichero: str) -> None:
    conn = kbc.connect()
    t = kb.claim_task(conn, tid, claimer=kb._claimer_id())
    assert t is not None, "no se pudo tomar la tarjeta"
    os.environ["HERMES_KANBAN_TASK"] = tid
    os.environ["HERMES_KANBAN_RUN_ID"] = str(t.current_run_id)
    from tools import kanban_tools as kt
    salida = open(fichero).read()
    lineas = [l for l in salida.splitlines() if l.strip()]
    try:
        j = json.loads(lineas[-1]) if lineas else None
    except ValueError:
        j = None
    if not isinstance(j, dict) or "outcome" not in j:   # SOUL: «Si la salida no termina en un JSON»
        r = kt._handle_block({"kind": "capability",
                              "reason": "La salida no termina en un JSON:\n" + "\n".join(lineas[-20:])[-2000:]})
    elif j["outcome"] == "done":
        s = j.get("resumen") or "hecho"
        if j.get("puerta"):
            s += f" · Puerta abierta: {j['puerta']}"
        r = kt._handle_complete({"summary": s})
    elif j["outcome"] == "scheduled":
        a = {"reason": j.get("reason") or ""}
        if j.get("until"):
            a["until"] = j["until"]
        r = kt._handle_schedule(a)
    elif j["outcome"] == "waiting":
        r = kt._handle_block({"kind": "needs_input", "reason": j["reason"]})
    else:
        r = kt._handle_block({"kind": "capability", "reason": j.get("reason") or f"outcome {j['outcome']} sin reason"})
    if '"error"' in r:
        print(r, file=sys.stderr)
        sys.exit(1)


def foto(tid: str) -> None:
    conn = kbc.connect()
    t = kb.get_task(conn, tid)
    runs = kb.list_runs(conn, tid)
    r = runs[-1] if runs else None
    print(json.dumps({
        "status": t.status, "block_kind": t.block_kind, "result": t.result,
        "scheduled_until": conn.execute("SELECT scheduled_until FROM tasks WHERE id=?", (tid,)).fetchone()[0],
        "fallos": t.consecutive_failures, "ejecuciones": len(runs),
        "run": None if r is None else {"outcome": r.outcome, "status": r.status, "summary": r.summary, "error": r.error},
        "comentarios": [c.body for c in kb.list_comments(conn, tid)],
        "eventos": [e for (e,) in conn.execute(
            "SELECT kind FROM task_events WHERE task_id=? AND kind NOT IN ('heartbeat') ORDER BY id", (tid,))],
    }, ensure_ascii=False, sort_keys=True))


def tick() -> None:
    from hermes_cli import kanban_db_dispatch as d
    conn = kbc.connect()
    d.reconcile_orphaned_running(conn)
    kb.release_stale_claims(conn)
    d.detect_crashed_workers(conn)
    d.enforce_max_runtime(conn)


if __name__ == "__main__":
    {"ref": lambda: ref(sys.argv[2], sys.argv[3]), "foto": lambda: foto(sys.argv[2]), "tick": tick}[sys.argv[1]]()
