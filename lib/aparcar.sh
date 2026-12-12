# Aparcar una etapa con hora (se carga con «source»): la tarjeta queda «scheduled» y la despierta el propio kanban
# (Hermes ≥ 1.0: schedule --until; lo mira cada vuelta del despachador y cada «kanban list»), aunque el bucle del
# plugin esté caído. La estación pasa a kanban_schedule el `reason` y el `until` del JSON tal cual; el reason lleva
# además SCHEDULED_UNTIL=<hora>, que Hermes lee si el agente no rellenó el parámetro.
#
#   con_until <json> [s]   a un resultado «scheduled» le pone until (ISO8601 en UTC; jq todate vale igual en macOS y en
#                          Linux): la de su reset_at o, si no se sabe, dentro de <s> segundos (3600). Una pausa no lleva
#                          hora: la levanta una persona. Cualquier otro resultado sale igual.
con_until() {
  printf '%s' "$1" | jq -c --argjson s "${2:-3600}" '
    if .outcome != "scheduled" or .motivo == "pausa" or ((.until // "") != "") then .
    else ([.reset_at | (numbers, (strings | tonumber?))] | first // (now + $s)) as $e
      | ($e | floor | todate) as $u | .until = $u | .reason = "\(.reason // "aparcada") SCHEDULED_UNTIL=\($u)" end' 2>/dev/null || printf '%s\n' "$1"
}
