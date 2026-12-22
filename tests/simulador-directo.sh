#!/usr/bin/env bash
# El simulador con el despachador sin LLM (EJ-2): sdd.json «despachador»: "directo" y lib/despachador.py como estación.
SIM_DESPACHADOR=directo exec bash "$(dirname "$0")/simulador.sh" "$@"
