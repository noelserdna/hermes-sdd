# Los plazos del arnés, en un sitio (se carga con «source»). El de una tarjeta lo pone lanzar.sh (--max-runtime); la
# herramienta con la que la estación corre etapa.sh tiene que durar MÁS que la tarjeta más larga: si no, corta la etapa
# antes y sin outcome ni registro (EJ-5: tarjetas de 120 min con una herramienta de 90). Con margen, quien corta es el
# kanban: un TERM que etapa.sh atiende (consta como «interrumpida»). Lo usan instalar.sh (perfiles y SOUL de la
# estación); tests/plazos.sh comprueba que ninguna tarjeta de lanzar.sh lo supera.
PLAZO_TARJETA_MAX_S=7200     # el --max-runtime más largo de lanzar.sh (120 min)
PLAZO_MARGEN_S=300
PLAZO_HERRAMIENTA_S=$((PLAZO_TARJETA_MAX_S + PLAZO_MARGEN_S))
