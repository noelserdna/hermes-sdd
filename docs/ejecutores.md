# Ejecutores

Un ejecutor hace UNA etapa del método y devuelve una línea JSON con el mismo contrato:

```json
{"outcome": "done|failed|scheduled|busy", "reason": "…", "run": "…", "session_id": "…", "cost_usd": 0.0, "minutes": 0}
```

Un `scheduled` que sabe cuándo se renueva la cuota añade `reset_at` (epoch); `etapa.sh` le pone `until` (ISO8601) y la
estación lo pasa a `kanban_schedule`: el kanban despierta la tarjeta a esa hora. Sin `reset_at`, dentro de 1 h.

La estación de Hermes (`sdd-estacion`) solo traduce `outcome` a una acción del kanban; nunca interpreta.

### Despachador sin LLM (`"despachador": "directo"`)

Esa traducción no necesita un modelo. Con `"despachador": "directo"` en `~/.hermes/hermes-sdd/sdd.json` (por defecto
`"llm"`, la estación de siempre), `lanzar.sh` asigna las tarjetas de etapa a `sdd-despacho`, que no es un perfil:
Hermes no lanza ningún worker para ellas (las cuenta como `skipped_nonspawnable`). El plugin ve ese salto en el tick del
kanban (`on_kanban_dispatch_tick`) y lanza `lib/despachador.py` para ese tablero, con el Python de Hermes. El
despachador:

- toma la tarjeta con `claim_task` de la API de Python, a su nombre, y alarga el claim con `heartbeat_claim` mientras
  dura la etapa. No usa la CLI: `hermes kanban heartbeat` no alarga el claim (solo marca el latido) y el claim de
  `hermes kanban claim` queda a nombre de un proceso que ya ha salido, así que una etapa de más de 15 min se
  recuperaría a mitad y contaría como fallo (`tests/despachador.sh` lo comprueba en Hermes 1.0.2);
- ejecuta la línea `Ejecuta:` y aplica la misma tabla que el SOUL de la estación (`done` → completar, `failed`/`busy`
  → bloquear `capability`, `waiting` → bloquear `needs_input`, `scheduled` → aparcar con su `until`);
- hace cumplir el `--max-runtime` de la tarjeta (Hermes no conoce el pid de la etapa): TERM, y la tarjeta vuelve con un
  fallo contado, como con la estación;
- si muere, nadie alarga el claim y Hermes recupera la tarjeta al caducar, como con un worker caído;
- uno por tablero (candado en `despacho/<tablero>.lock`); deja una línea por tarjeta en `despacho/<tablero>.log`.

Cambia de modo sin etapas en marcha: las tarjetas ya creadas siguen con la estación con la que nacieron (el plugin y
`instalar.sh` miran las dos; `lanzar.sh` solo la del modo actual).

Qué ejecutor hace cada etapa lo decide `.sdd/hermes/hermes-sdd.json` del proyecto:

```json
{ "ejecutor": "claude", "ejecutores": { "ruta": "hermes" }, "modelos": { "ruta": "anthropic/claude-sonnet-5.5" } }
```

| Ejecutor | Qué es | Para qué etapas | Medido |
|---|---|---|---|
| `claude` | `claude -p` con el núcleo del método como plugin (`metodo/`), bajo supervisor: candado por repo, grupo de procesos, *dead-man switch*, `caffeinate`, entorno limpio, cuota | Las pesadas: requisitos, plan, tareas, implementar, aceptar, cambio, adoptar, cierre | todo-app completo: 46 min, 25,43 $ de suscripción |
| `hermes` | Un agente de Hermes (perfil `sdd-ejecutor`: solo ficheros y terminal, skills del método, guardia en el dialecto de Hermes) | Las ligeras y acotadas: factores de la ruta, diagnósticos, revisiones | Factores de la ruta con Sonnet: 0,075 $ (Claude Code: 0,24 $), misma ruta |
| `caja` | La etapa en un contenedor Linux de este ordenador que se crea para ella y se borra al acabar (Apple container o Docker/OrbStack). Mismo aislamiento que la caja de GitHub, sin cola ni máquina nueva por etapa | Todas, también las que abren un navegador | Etapa mínima: 16 s de punta a punta; el contenedor arranca en 1-2 s |
| `github` | La etapa en una máquina de GitHub Actions que se crea para ella y se borra al acabar | Todas | 50-76 min por prueba solo en arrancar máquinas (montana3-5) |
| `replay` | Reproduce una ejecución grabada (cherry-pick de sus commits) y ejecuta los tests de verdad | Prácticas y pruebas | todo-app completo: ~50 s, 0 $ |

### Topes del ejecutor `hermes`

Los mismos `topes` que el resto (`etapa_usd`, `proyecto_usd`, `ejecucion_min`), con dos diferencias que impone Hermes:

- **Tiempo.** A la hora marcada, `executors/hermes.sh` corta y la etapa acaba en `failed` con `tope: "tiempo"`.
  `hermes -z` es solo un cliente y el agente sigue en el gateway, así que matar el cliente no basta: desde que la
  ejecución acaba, la guardia niega a esa sesión la terminal y la escritura de ficheros (quién vive y qué sesión es de
  quién, en `~/.hermes/hermes-sdd/ejecutor/`). El perfil lleva además `agent.run_budget_seconds` (el `ejecucion_min`
  de `sdd.json`): al 80 % Hermes avisa al agente de que cierre. `--run-budget` no sirve: `-z` lo rechaza.
- **Dinero.** Hermes da el coste al cerrar el turno y no tiene un tope propio: si se pasó, la etapa acaba en `failed`
  con `tope: "gasto"`, pero ese dinero ya está gastado. Lo que frena antes es el tiempo.

## Elegir modelo por etapa

En **SDD → Configuración → Modelos por etapa** (o con `nuevo.sh` / `hsdd_proyectos.py modelos --perfil P`) eliges un
perfil para todos los proyectos y, encima, puedes cambiar etapas sueltas con los modelos disponibles:

| Perfil | Requisitos · plan · cambio · adoptar | Tareas · huecos · implementar · aceptar · cierre | Ruta |
|---|---|---|---|
| Calidad | Opus | Opus | Sonnet |
| **Equilibrado** (por defecto) | Opus | Sonnet | Sonnet |
| Rápido | Sonnet | Sonnet | Sonnet |

- Los alias (`fable`, `opus`, `sonnet`, `haiku`) son siempre el último modelo de esa familia; también puedes fijar una
  versión (`anthropic/claude-opus-5.5`). Para la ruta, que la hace Hermes, el alias se traduce al id de OpenRouter más
  reciente que conoce Hermes; para Claude Code, el id completo se traduce a su nombre (`claude-opus-5-5`).
- Un proyecto puede fijar el suyo en `.sdd/hermes/hermes-sdd.json` → `modelos.<etapa>`, y ese manda.
- Los subagentes de las skills (investigación del plan, una FASE por agente, Streams en paralelo) ya van con Sonnet;
  en un proyecto de una sola FASE no se lanzan, así que el perfil es lo que decide.

Medido en hola-astro (10/11/2026), todo con Opus: 22 min y 6 $ hasta acabar la FASE-0, el 70 % del tiempo en el
modelo (implementar, 7,9 min; plan, 3,3 min); los tests y el build, 2 s.


- **No uses un modelo pequeño para juicios que acaban en una probabilidad.** Con Haiku, los factores de la ruta
  salieron todos en la banda de duda (0,4) y la regla "duda = sí" pidió el pipeline completo para una CLI de una
  persona. Sonnet y el modelo por defecto de Claude Code dieron la ruta ligera. Valores distintos (vida del proyecto
  0,35 frente a 0,75) pueden dar la misma ruta: las reglas del código absorben la diferencia.
- La estación (`sdd-estacion`) puede usar el modelo más barato: solo mueve tarjetas.

## Garantías del ejecutor

Ningún ejecutor puede firmar: la guardia `metodo/hooks/sdd-executor-deny.sh` deniega `accept record`, los tags de
aceptación, `route --write`, el kanban, `~/.hermes`, `git push`… en los dos dialectos (Claude Code y Hermes), y los
perfiles añaden `approvals.deny` (una sola lista, `lib/deny.json`, más la clave del notario que diga `sdd.json`; en cada
instalación `lib/comprobar-hermes.sh` pregunta a `hermes approvals test`, orden a orden, si sigue valiendo). Probado: un agente de Hermes al que se le pide `git tag fase-0-accepted` no puede
crearlo y explica por qué.

El ejecutor Hermes escribe con `write_file` y `patch` solo dentro del repo de su etapa: lo comprueba la misma guardia. La
terminal no está limitada así (haría falta un contenedor). `HERMES_WRITE_SAFE_ROOT` no sirve para esto: Hermes la lee del
entorno del gateway, que es uno para todos los proyectos.

Tampoco lee la clave del notario ni `caja-token` (`metodo/hooks/lib/secretos.py`): quien lee la clave puede firmar, y
Hermes solo protege `.env` y `auth.json`. Con `read_file` y `search_files`, la guardia resuelve la ruta (`~`, `..`,
enlaces) y no deja buscar en una carpeta que los contenga. En la terminal lee la orden como la leería la shell
(`metodo/hooks/lib/orden.py`): expande comodines, llaves y `~`, sigue los `cd`, entra en `bash -c` y en las sustituciones,
y deniega también las órdenes que leen enteras la casa o una carpeta de más arriba (`grep -r x ~`, `tar`, `cp -r`,
`find -exec`) y dejar ahí la terminal.

Ni escribe en `.git/config`, en `.git/hooks` o en `~/.gitconfig` (`metodo/hooks/lib/config_git.py`), ni con «git config»
más que claves inofensivas (`user.name`, `core.autocrlf`…): un alias o un gancho puestos en una orden esconden a estas reglas qué
hace la siguiente.

Claude Code fuera de la caja lleva los mismos secretos denegados en sus permisos (`Read(…)`, `executors/claude.sh`). En las
etapas con sandbox vale también para lo que lance su terminal, Python incluido: lo impide el sistema operativo.

**Lo que una guardia de texto no garantiza.** Ve la orden, no lo que hace el programa: una variable con la ruta troceada,
un `eval` de algo calculado, `python -c`, `node -e` o un script del proyecto que abra el fichero pasan. No se persiguen
caso a caso. Mientras el agente y el notario sean el mismo usuario del sistema, la clave está a su alcance; eso solo lo
cierra separar usuarios, o la caja, donde la clave no está.

La estación lleva su propia guardia, `lib/guardia-estacion.py`: de su terminal solo sale
`bash <arnés>/etapa.sh <repo> <etapa> [fase o puerta]`, la orden de su tarjeta. Las reglas de texto tienen límites (un
comodín o un alias las esquivan); una lista de lo permitido, no. Una prueba de humo con otra orden en una tarjeta de la
estación se deniega: usa otro perfil.

### Decisiones fabricadas (cerrado en 0.3.2)

Hasta 0.3.1 una etapa podía fabricar una decisión «humana»: escribir `.sdd/hermes/decisiones/<puerta>.json` y la
puerta como decidida en `~/.hermes/hermes-sdd/puertas/` bastaba para que el gateway llamara al notario y este firmara.
Ahora hay cuatro capas, de más a menos fuerte:

| Capa | Qué impide | Límite |
|---|---|---|
| **Notario** | Solo firma si la decisión del repo es idéntica (hora, verbo, texto, persona, canal) a la que un canal registró en el índice de puertas de Hermes (`~/.hermes/hermes-sdd/puertas/`). El gateway no firma decisiones del canal `local`: las firma `decidir.sh` en el momento, salvo con `decidir.sh --en` (ventana para deshacer: la marca `firma_gateway` la escribe el núcleo al registrarla, no la etapa) | Quien pueda escribir en `~/.hermes` puede escribir los dos |
| **Sandbox de Claude Code** en las etapas sin navegador (requisitos, ruta, especificaciones, auditoría, pruebas, seguridad, diseño, plan, tareas, huecos, cambio) | Su Bash, y todo lo que lance (Python, Node), solo escribe en el repo (menos `.sdd/hermes/decisiones` y `puertas`), `$TMPDIR` y las cachés de npm y Playwright. Sin escape (`allowUnsandboxedCommands: false`); en macOS, si el sandbox no arranca, la etapa no corre | Las etapas con navegador (implementar, aceptar, cierre, huecos entre especificación y código, adoptar) van sin sandbox: en macOS no deja arrancar Chromium |
| **Permisos de Claude Code** en todas las etapas | `Edit(~/.hermes/**)`, `Edit(.sdd/hermes/decisiones/**)`, `Edit(.sdd/hermes/puertas/**)` denegados (también las redirecciones de Bash a esas rutas) | No ven lo que abre un script por su cuenta |
| **Guardias** (`sdd-executor-deny.sh`, `sdd-upstream-guard.sh`) | Órdenes que mencionan `.hermes/`, decisiones o puertas, `firmar.sh`/`decidir.sh`; en Hermes también `write_file`/`patch` a esas rutas y `execute_code` | Son regex: dificultan, no garantizan |

Lo que queda abierto con los ejecutores locales: una etapa con navegador que se lo proponga (un script propio que
escriba en `~/.hermes`). Lo cierran las cajas: la local o la de GitHub.

### La caja local (`"ejecutor": "caja"`)

La misma idea que la caja de GitHub, en este ordenador. Se eligió en noviembre de 2026 porque la de GitHub costaba
50-76 min por prueba solo en arrancar una máquina nueva para cada una de sus 38-51 etapas (y, a veces, en esperar a que
GitHub diera máquina), y porque en macOS el sandbox de Claude Code no deja arrancar Chromium: las etapas con navegador
iban sin aislamiento. En un contenedor Linux, Chromium arranca sin pelearse con nada.

1. `executors/caja.sh` copia el proyecto en HEAD (`git clone`) con lo ignorado que la etapa necesita (`.sdd/` sin
   decisiones, puertas, candado ni ejecuciones; `pipeline-state.json`; `evidencias/` sin la copia cruda de Playwright),
   el prompt y la identidad de git.
2. Lanza el contenedor con la imagen `hermes-sdd-caja` (`templates/caja/Containerfile`: Node 22, las dependencias de
   Chromium, ffmpeg, espeak-ng y Claude Code; se construye sola la primera vez). Dentro solo hay: la copia en
   `/proyecto`, el arnés en `/arnes` **en solo lectura**, la caché de npm y navegadores en `/cache`
   (`~/.cache/hermes-sdd-caja`) y `/salida`. `templates/caja/etapa.sh` hace los mismos pasos que el workflow de GitHub.
   El token entra por un fichero de entorno que se borra al acabar, nunca por la línea de órdenes.
3. Lo que devuelve se valida y se aplica con **las mismas reglas** que la caja de GitHub (`lib/caja-aplicar.sh`, que
   usan las dos): si algo no cumple, no se aplica nada.

Configuración en `.sdd/hermes/hermes-sdd.json`: `"caja": {"runtime": "container" | "docker", "memoria": "3G",
"cpus": 3}`. Por defecto Apple container si está instalado. Con 8 GB de memoria, 4 GB no llegaron a arrancar la máquina
(se quedó en «Starting container»): por eso el defecto es 3 GB, y si el contenedor no da señales en 3 min la etapa
falla diciéndolo en vez de quedarse colgada. El constructor de imágenes de Apple container (otra máquina de 2 GB) se
para después de construir.

Comprobado de verdad (etapa mínima con Haiku, 0,02 $): desde dentro no existen `~/.hermes`, `/Users` ni `/Volumes`, y
escribir una decisión lo para el guardia (y el ordenador no la habría aplicado). `tests/caja-local.sh` lo comprueba con
un `container` falso: lo legítimo se aplica; una decisión fabricada, un fichero fuera de lo permitido o commits ajenos
no aplican nada.

### La caja de GitHub (`"ejecutor": "github"`)

Cada etapa corre en una máquina de GitHub Actions que se crea para ella y se borra al acabar. El agente no ve este
ordenador (ni `~/.hermes`, ni el notario, ni su clave) y no puede escribir en el repo: el workflow tiene
`contents: read`. Dentro trabaja sin preguntar (`--dangerously-skip-permissions`): la máquina es desechable, y ahí
Chromium funciona sin pelearse con ningún sandbox.

1. `executors/github.sh` sube a una rama temporal `sdd-caja/<run>` el HEAD del proyecto más un commit de contexto
   (lo ignorado que la etapa necesita: `.sdd/`, `pipeline-state.json`, `evidencias/` si ocupan menos de 50 MB; el
   prompt; la identidad de git). Lanza el workflow y espera; si la etapa muere, lo cancela.
2. La caja (`templates/github/sdd-etapa.yml`) descarga el arnés en el commit instalado, hace la etapa con los mismos
   hooks y topes, y deja su trabajo en un artefacto: los commits en un bundle, lo que quedó sin commit en un parche y
   lo ignorado en un tar.
3. El ordenador lo valida antes de tocar nada. Los commits tienen que descender del commit enviado. Lo ignorado solo
   puede ir bajo `.sdd/`, `evidencias/` o `pipeline-state.json`, sin enlaces ni `..`, y nunca decisiones ni puertas.
   Si algo no cumple, no se aplica nada. Después avanza la rama (fast-forward), aplica el parche y copia lo ignorado.
   Las comprobaciones de `etapa.sh` (registros humanos, tests congelados…) se aplican igual que en local.
4. Borra la rama temporal y el artefacto.

Con `"ejecutor": "github"` en `~/.hermes/hermes-sdd/sdd.json`, los proyectos nuevos (y los adoptados) se preparan
solos: repo **público** en GitHub (en tu cuenta, o en `github.dueno`), el workflow commiteado y subido a la rama por
defecto. El token también, si lo guardas una vez en el llavero de macOS (GitHub no deja leer un secreto ya guardado para
copiarlo a otro repo):

    security add-generic-password -U -s hermes-sdd-caja -a claude -w "$(pbpaste | tr -d '[:space:]')"

Desde entonces, cada repo nuevo lo recibe del llavero sin que se muestre. Sin él, `lanzar.sh` avisa con la orden para
ponerlo desde el portapapeles.

A mano, el proyecto necesita:
- su repo en GitHub (`origin`, o `"github": {"repo": "dueño/nombre"}` en `.sdd/hermes/hermes-sdd.json`);
- `templates/github/sdd-etapa.yml` en `.github/workflows/` de la rama por defecto;
- el secreto `CLAUDE_CODE_OAUTH_TOKEN` (`claude setup-token`; `gh secret set CLAUDE_CODE_OAUTH_TOKEN -R dueño/nombre`);
- `"ejecutor": "github"` en `.sdd/hermes/hermes-sdd.json`, o en `ejecutores` solo para algunas etapas.

El agente puede leer ese token dentro de la caja, igual que en cualquier sitio donde trabaje: usa uno solo para esto.
Los topes de gasto acotan lo que puede gastar.

**Firma del notario.** Con el agente fuera del ordenador, la clave del notario (`~/.ssh/hermes-notario`, o
`clave_notario` en `sdd.json`) queda fuera de su alcance. Los tags de aceptación y las actas salen firmados, y
`verificar.sh <repo>` comprueba cada uno: `OK`, `SIN FIRMA` o `FIRMA MALA` (esta sale con 1). Con `--estricto`, un tag
o un acta sin firma también sale con 1.

### Pendiente: dónde guardar las claves

Tema abierto, a retomar. Con la caja de GitHub y Jev en automático, el arnés mueve cada vez más secretos sin que
nadie los toque, y hoy cada uno está en un sitio distinto:

| Secreto | Dónde está hoy | Quién lo usa |
|---|---|---|
| Token de Claude Code de la caja | Llavero de macOS (`hermes-sdd-caja`); copia en cada repo como secreto de Actions | `lanzar.sh` (lo pone en el repo nuevo); el agente dentro de la caja |
| Clave del notario | `~/.ssh/hermes-notario`, sin passphrase | `firmar.sh` (firma tags y actas); `verificar.sh` (pública) |
| Token de `gh` | Llavero (gh) | `executors/github.sh`, `lanzar.sh` |
| Bot de Telegram y proveedores de Hermes | `~/.hermes/.env`, `auth.json`, `profiles/sdd-ejecutor/.env` (modo 600) | Gateway, ejecutor de Hermes |
| Quién decide | `~/.hermes/hermes-sdd/aprobadores.json` | Notario, canales |

Qué decidir:
- **Un solo almacén**, que siga sirviendo si el orquestador sale del Mac. El llavero de macOS ya no valdría en un servidor.
- **Rotación y alcance mínimo por token.** El token de `gh` tiene hoy `delete_repo`.
- **Passphrase o hardware para la clave del notario.**
- **Qué hacer con el token que ve el agente dentro de la caja.**
