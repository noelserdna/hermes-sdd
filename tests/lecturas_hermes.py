"""Las lecturas de tests/lecturas.sh con el Hermes instalado: registra el gancho del perfil (HERMES_HOME) y llama a cada
herramienta como la llama el agente. Escribe «<negada|leida> <señuelo sí|no> <herramienta> <ruta>» por línea de la entrada."""
import json
import os
import sys

from agent.shell_hooks import register_from_config
from hermes_cli.config import load_config
from tools.calls import handle_function_call

if "--sin-gancho" not in sys.argv:
    assert register_from_config(load_config()), "Hermes no registró el gancho"
for n, linea in enumerate(sys.stdin.read().splitlines()):
    h, ruta = linea.split("|", 1)
    r = handle_function_call(h, {"path": ruta, "pattern": "SENUELO"}, task_id=f"s-{n}", session_id=f"s-{n}")   # una sesión por lectura: Hermes no repite un contenido ya dado
    negada = "hermes-sdd" in str(json.loads(r).get("error", "")) if r.startswith("{") else False
    print("negada" if negada else "leida", "sí" if "SENUELO-" in r else "no", h, ruta)
