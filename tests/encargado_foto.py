"""Las secciones del plugin que entran en el prompt de una sesión del perfil $HERMES_HOME, con el PluginManager de Hermes de
verdad (lo corre tests/encargado.sh con el Python de Hermes): una línea «<id>» y, debajo, su texto."""
import os
from pathlib import Path

from hermes_cli.plugins import discover_plugins, render_system_prompt_sections

discover_plugins()
nombre = Path(os.environ["HERMES_HOME"]).name
for s in render_system_prompt_sections({"profile_name": nombre if nombre.startswith("sdd-") else "default"}):
    print(s.id)
    print(s.content)
