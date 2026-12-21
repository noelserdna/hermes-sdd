# Actualizar Hermes

El arnés usa piezas de Hermes que no son API pública (el kanban por dentro, los hooks, el multiplex de Telegram, las
rutas del panel) y Hermes publica a menudo. Por eso Hermes no se actualiza «porque hay versión nueva»: se prueba antes
con la batería, se actualiza en producción (hermes-win) con todo parado y se comprueba con una prueba de humo. Si algo
falla, se vuelve a la versión anterior.

La versión con la que está probado el arnés la dice `bash lib/comprobar-hermes.sh --probada` (versión y commit). Es la
que instala la CI (`.github/scripts/instalar-hermes.sh`) y la que corre en hermes-win
(`tests/fixtures/banco/produccion/hermes-win.txt`). `tests/hermes-interno.sh` falla si no coinciden.

## 1. Probar la candidata en un temporal (sin tocar tu Hermes)

En el Mac o en cualquier máquina con el repo del arnés:

```bash
TMP=$(mktemp -d)
# (a) elige la candidata: su tag y su commit
git ls-remote --tags https://github.com/NousResearch/hermes-agent 'v1.*' | tail -3
# (b) apunta lib/comprobar-hermes.sh a ella en una rama (HERMES_PROBADA y HERMES_PROBADA_COMMIT)
git switch -c hermes-<versión>
# (c) instálala aparte: la misma receta que la CI, con el HOME temporal
HOME=$TMP bash .github/scripts/instalar-hermes.sh
# (d) lo que usa el plugin sigue ahí, y la batería entera
HOME=$TMP PATH=$TMP/.local/bin:$PATH HERMES_DISABLE_LAZY_INSTALLS=1 bash lib/comprobar-hermes.sh
HOME=$TMP PATH=$TMP/.local/bin:$PATH HERMES_DISABLE_LAZY_INSTALLS=1 bash tests/todo.sh
```

- `comprobar-hermes.sh` no debe dar ninguna línea `FALTA`. Las `AVISO` se leen una a una.
- `tests/todo.sh` en verde. Si algo se rompe, se arregla en el arnés antes de seguir (rojo y arreglo, como siempre), o se
  deja la versión para más adelante.
- Mira las notas de la versión de Hermes por si cambian el kanban, los plugins, el gateway, Telegram o las aprobaciones.
- Sube la rama y espera a la CI de Linux y macOS: instala la candidata por su commit.

## 2. Actualizar hermes-win

Con la CI en verde y **sin trabajo en marcha** (ninguna tarjeta en `running` ni `ready`, ninguna puerta decidida sin
firmar: `bash instalar.sh` lo comprueba igual):

```bash
ssh hermes-win
export PATH=$HOME/.local/bin:$PATH
# (a) apunta lo que hay ahora: sirve para volver atrás
hermes --version; git -C ~/.hermes/hermes-agent rev-parse HEAD
# (b) qué va a hacer el update (solo mira): tipo de instalación, servicios y cómo se reiniciarán
hermes update --plan
# (c) copia de seguridad rápida del estado (config, state.db, .env, cron) y actualizar a la versión probada
hermes backup --quick --label antes-de-<versión>
hermes update --channel stable --yes
# (d) el arnés, a la rama o al commit que trae la versión probada nueva, y reinstalado
cd ~/hermes-sdd && git pull && bash instalar.sh
readlink ~/.hermes/hermes-sdd/actual
```

- `hermes update` espera a que acabe el trabajo en curso y reinicia los gateways él mismo. No uses `--force` (cortaría
  una etapa).
- `bash instalar.sh` vuelve a blindar los perfiles (un update mete plugins por defecto en todos), repone las guardias y
  corre `comprobar-hermes.sh`. Si dice «no es la probada», la versión instalada no es la que probaste: para aquí.
- Si el gateway no se ha reiniciado (o `instalar.sh` lo pide), `hermes gateway restart`. Con trabajo en marcha la 1.0 se
  niega; entonces `kill -USR1 $(jq .pid ~/.hermes/gateway.pid)` (**SIGUSR1**): se reinicia en cuanto queda libre.
- Actualiza `tests/fixtures/banco/produccion/hermes-win.txt` con `hermes --version` y el commit de
  `~/.hermes/hermes-agent`, y `lib/comprobar-hermes.sh --probada` con lo mismo, en el mismo commit del arnés.

## 3. Prueba de humo

En hermes-win, y luego desde Telegram:

1. `bash ~/hermes-sdd/lib/comprobar-hermes.sh`: sin `FALTA`; el gateway atiende a varios perfiles (multiplex) y cada
   perfil de trabajo tiene su guardia y no puede firmar.
2. `hermes gateway status`: en marcha, con los perfiles servidos.
3. Telegram: `/estado` responde y el menú lleva las órdenes del arnés delante (`/nuevo`, `/preparar`, `/estado`…).
4. Si hay una puerta abierta, que se vea con sus botones (no decidas solo para probar).
5. Hermes Desktop: la pestaña SDD abre y lista los proyectos.
6. Si hay encargados, escribe en su tema y que conteste.

Anota el resultado (versión, commit y qué se probó) en la wiki.

## Volver atrás

Si la prueba de humo falla y no se arregla en el momento:

```bash
ssh hermes-win
export PATH=$HOME/.local/bin:$PATH
cd ~/.hermes/hermes-agent
git checkout <commit apuntado en 2a>       # la versión anterior, por su commit
uv sync --frozen --no-dev                  # sus dependencias, las de su uv.lock (si Hermes usa otro venv, el suyo)
hermes --version                           # debe decir la anterior
kill -USR1 $(jq .pid ~/.hermes/gateway.pid)   # o hermes gateway restart sin trabajo en marcha
cd ~/hermes-sdd && git checkout <commit del arnés anterior> && bash instalar.sh
```

- Si el update tocó el estado (configuración, cron, sesiones) y algo no cuadra, la copia rápida de 2c está en
  `~/.hermes/state-snapshots/` (y la del propio update, si hizo una, en `~/.hermes/backups/`; ver `hermes backup --help`).
  Recupérala solo con el gateway parado.
- Deja `lib/comprobar-hermes.sh --probada` y `hermes-win.txt` como estaban (no subas la rama de la candidata).
- Anota en la wiki qué falló: es lo que hay que arreglar en el arnés antes de intentarlo otra vez.
