"""Guardia de la ESTACIÓN (hook pre_tool_call de Hermes, fail-closed): de la terminal solo sale la orden de su tarjeta.

  python3 -I guardia-estacion.py <instalación> <repo del arnés>      (lee el evento de stdin)

La estación no programa ni decide: cada tarjeta lleva «Ejecuta: bash <arnés>/etapa.sh <repo> <etapa> [fase o puerta]»
(lanzar.sh, tarjeta()). Esa forma es lo único que se deja pasar, con el etapa.sh de la instalación (<instalación>/actual o
/<versión>) o del repo desde el que se instaló. Las reglas de approvals.deny (lib/deny.json) son texto: un comodín o un
alias las esquivan; esta es una lista de lo permitido.

Bloquear = imprimir {"decision":"block","reason":…} y salir con 2 (dialecto de Hermes). Permitir = salir con 0.
"""
import json
import re
import sys

INSTALADO, REPO = (re.escape(a.rstrip("/")) for a in sys.argv[1:3])
PALABRA = r"[^\s'\"\\$`;&|<>(){}\[\]*?~#!]+"   # una ruta o un id, sin nada que la shell interprete
# [ \t], no \s: un salto de línea separa órdenes
ORDEN = re.compile(rf"bash[ \t]+(?:{INSTALADO}/(?:actual|[0-9][\w.+-]*)|{REPO})/etapa\.sh[ \t]+/{PALABRA}[ \t]+[a-z][a-z-]*(?:[ \t]+[\w.-]+)?")


def main() -> None:
    try:
        ev = json.load(sys.stdin)
        if ev.get("tool_name") == "terminal" and ORDEN.fullmatch(str((ev.get("tool_input") or {}).get("command") or "").strip()):
            sys.exit(0)
    except (ValueError, AttributeError):
        pass
    print(json.dumps({"decision": "block", "reason": "hermes-sdd (estación): solo puedes ejecutar, tal cual, la orden de la línea "
                      "«Ejecuta:» de tu tarjeta (bash …/etapa.sh <repo> <etapa>). Si no puedes, bloquea la tarjeta con "
                      "kanban_block y di por qué."}, ensure_ascii=False))
    sys.exit(2)


if __name__ == "__main__":
    main()
