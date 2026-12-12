"""hermes-sdd-encargado: al abrir sesión, el encargado de un proyecto (perfil ``sdd-p-<proyecto>``) encuentra en su prompt la
foto del proyecto y lo que pasó desde su última sesión.

Va aparte de hermes-sdd porque Hermes carga los plugins de cada perfil desde la carpeta de ese perfil (CA-5), y
hermes-sdd entero no puede estar en los dos: arrancaría otro bucle de puertas. ``encargado.sh crear`` lo copia en
``~/.hermes/profiles/sdd-p-X/plugins/`` con la ruta del arnés puesta; el código de la foto es el del arnés
(``hsdd_proyectos.foto_encargado``), no una copia. Hermes congela la sección al empezar cada sesión.
"""
import logging
import sys
from pathlib import Path

ARNES = Path("{{ARNES}}")   # lo pone encargado.sh
log = logging.getLogger("hermes_plugins.hermes_sdd_encargado")   # este prefijo llega a gateway.log


def _proyectos():
    """``hsdd_proyectos``: una copia por proceso, la misma que usa hermes-sdd si ya está cargado (hsdd_carga.hermano)."""
    d = ARNES / "plugin" / "hermes-sdd"
    if "hsdd_carga" not in sys.modules:
        import importlib.util
        spec = importlib.util.spec_from_file_location("hsdd_carga", d / "hsdd_carga.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); sys.modules["hsdd_carga"] = mod
    return sys.modules["hsdd_carga"].hermano("hsdd_proyectos", d)


def _foto(info) -> str:
    perfil = str((info or {}).get("profile_name") or "")
    if not perfil.startswith("sdd-p-"):
        return ""
    try:
        return _proyectos().foto_encargado(perfil)
    except Exception as e:   # nunca romper el prompt del perfil por un fallo de la foto
        log.warning("hermes-sdd: foto del encargado %s: %s", perfil, e)
        return ""


def register(ctx):
    ctx.register_system_prompt_section("hermes-sdd.encargado", _foto, max_chars=4000)
