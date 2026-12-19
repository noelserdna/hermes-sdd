# Canales

Una puerta no es de Telegram ni del panel: es un fichero (`$HERMES_SDD_HOME/puertas/<id>.json`). Un **canal** solo
la presenta y convierte el gesto de una persona en una llamada al núcleo (`plugin/hermes-sdd/hsdd_nucleo.py`), que
valida y guarda la decisión normalizada. El notario (`firmar.sh`) no sabe de qué canal viene: comprueba que la
identidad de ese canal pertenece a la persona en `aprobadores.json` y firma.

```
canal ──gesto──▶ hsdd_nucleo.decidir(puerta, verbo, texto, persona, canal, id, prueba)
                   · puerta abierta · persona autorizada en ESE canal · demo vista antes del paso 2
                   · motivo obligatorio donde toca · respuestas del formulario Q1·A…
                 ──▶ <repo>/.sdd/hermes/decisiones/<puerta>.json  +  ventana de deshacer (180 s por defecto; SDD → Configuración)
gateway ─────────▶ firmar.sh (notario)  ──▶ registro, commit, tag, tarjeta, siguiente tramo
```

## Quién decide: persona, delegado o regla

Cada entrada de `aprobadores.json` dice qué es quien decide. No cambia lo que puede decidir, sino lo que queda firmado:

| `tipo` | Qué es | Qué dice el tag |
|---|---|---|
| `persona` (por defecto) | la persona | `Accepted-by: Ana` · `Actor-type: persona` |
| `delegado` | un agente que decide `por` una persona (obligatorio) | `Accepted-by: Claude, por delegación de Ana` · `Actor-type: delegado` |
| `regla` | una regla automática | `Accepted-by: Regla <nombre>` · `Actor-type: regla` |

```json
{"ana": {"tipo": "persona", "nombre": "Ana", "rol": "Cliente", "canales": {"telegram": "111", "local": "ana"}},
 "claude": {"tipo": "delegado", "por": "ana", "nombre": "Claude (supervisor)", "rol": "Agente", "canales": {"local": "ana"}}}
```

En el canal `local` el agente y la persona son el mismo usuario del sistema: el agente dice quién es con
`HERMES_SDD_ACTOR=claude bash decidir.sh <puerta> acepto`. Sin la variable decide la primera entrada que tenga esa
identidad. Es una declaración, no una prueba: si el agente no la pone, consta la persona. Las reglas que firman en
nombre de Jev ([docs/jev.md](jev.md)) salen también como `Regla <nombre>`, y lo que juzga el modelo, como `Jev (…)`
con `Actor-type: jev`.

## Canales disponibles

| Canal | Identidad | Fuerza | Dónde |
|---|---|---|---|
| `telegram` | `from.id` del update (el bot hace polling: Telegram lo firma) | alta | `plugin/hermes-sdd/canal_telegram.py` |
| `dashboard` | con login del panel: email o id de la cuenta; en modo local (127.0.0.1, sin login): el usuario del sistema que arrancó el panel | media / baja en local | `plugin/hermes-sdd/dashboard/` |
| `local` | `$USER` de quien ejecuta `decidir.sh` | baja (plan B) | `decidir.sh` |

Si una puerta se decide o se deshace en un canal, los demás se ponen al día solos (el mensaje de Telegram pasa a
«decidida desde dashboard» con su botón de deshacer).

### Panel web (pestaña «SDD»)

`bash instalar.sh` copia el plugin con su parte de panel; reinicia `hermes dashboard` para montar sus rutas
(`/api/plugins/hermes-sdd/…`). La pestaña enseña las puertas abiertas con su demo (capturas y vídeo), el formulario de
preguntas y los botones, la lista de proyectos con sus hitos y las últimas firmas. El instalador añade a
`aprobadores.json` el canal `dashboard` para el usuario local.

No expongas el panel con `--host 0.0.0.0` sin el login del panel: en modo local la identidad es «quien está sentado
en esta máquina», y el plugin rechaza (403) cualquier petición que no venga de 127.0.0.1.

### Hermes Desktop (pestaña «SDD»)

La misma pestaña, escrita con el SDK de la app (`plugin/hermes-sdd/desktop/plugin.js`), sobre el mismo backend que el
panel. Hermes copia esa parte a `~/.hermes/desktop-plugins/hermes-sdd/` y la deja **apagada**: se activa en
**Capabilities → Plugins** (pulsa **Rescan** si no aparece). Sale en la barra lateral y en ⌘K.

El panel y Desktop pintan la misma pestaña: `plugin/hermes-sdd/ui/sdd.js` es el único código, y
`python3 plugin/hermes-sdd/ui/construir.py` genera `dashboard/dist/index.js` y `desktop/plugin.js` con el adaptador
de cada uno (no se editan a mano; `tests/ui.sh` falla si no están al día).

La identidad es la del canal `dashboard` y siempre se busca en `aprobadores.json`; la decisión anota de dónde salió
(`modo: desktop` y `fuerza`):

- Contra el backend local sin login: Hermes verifica que la petición viene de la app del mismo usuario (credencial
  nativa de Desktop) y el plugin decide como el usuario del sistema.
- Con login activo (Hermes 1.0), Desktop entra con su credencial nativa sin sesión de panel: si el grant es del mismo
  uid, decide el usuario del sistema (`fuerza: usuario-de-la-maquina`); si trae una sesión de login reenviada
  (`auth:v1:[…]`), la cuenta de ese login (`fuerza: login`). Un token de servicio verificado por Hermes cuenta por su
  `principal` (`modo: token`). Cualquier otra credencial sin identidad reconocible: 403.
- Contra un backend remoto con login en el navegador, la cuenta de esa sesión, como en el panel.

**Perfil principal.** La pestaña habla con el plugin del perfil que arrancó Hermes. Con otro perfil seleccionado (por
ejemplo el de un encargado, `sdd-p-<proyecto>`), Hermes 1.0 responde 404 a las rutas del plugin y la pestaña lo
explica: vuelve al perfil principal. **💬 Hablar con el encargado** abre un chat nuevo en su perfil (`host.newChat`)
sin cambiar el de la pestaña. La configuración del SDD sale también en **Ajustes → Plugins → SDD**.

Las capturas de la demo llegan como imágenes dentro de la pestaña. Un vídeo de más de 25 MB se pide por trozos de
8 MB y se reproduce en la pestaña (**🎬 Cargar el vídeo aquí**); abrirlo en el Finder solo sirve si el backend está en
este Mac.

**Desktop en el Mac contra hermes-win.** El backend (el gateway con la Webapp) corre en hermes-win y Desktop se conecta
en **Settings → Machines → Remote machine** (ver la guía de Desktop de Hermes, «Connecting to a remote backend»; en una
red de confianza basta usuario y contraseña con `hermes webapp password`, nunca expuesto a internet). La mitad de
escritorio del plugin no viaja con el backend: Hermes la copia a `~/.hermes/desktop-plugins/hermes-sdd/` de la máquina
donde se instaló, y en el Mac aparece como «unavailable (remote backend)». Para tenerla en el Mac, **Plugins → Install
from Git** con el destino Desktop marcado, o a mano: copia `plugin/hermes-sdd/desktop/plugin.js` del mismo commit que
corre en hermes-win a `$HERMES_HOME/desktop-plugins/hermes-sdd/plugin.js` del Mac y actívala en **Capabilities →
Plugins**. Tiene que ser del mismo commit: la pestaña y `plugin_api.py` cambian juntos.

## Añadir un canal (Slack, email…)

1. Presentar: leer `hsdd_nucleo.puertas()` y enseñar `titulo`, `texto`, `opciones` (respetando `paso`: primero
   `ver`), `preguntas` y, en FASEs, `hsdd_nucleo.evidencias()`.
2. Identificar: sacar la identidad **del canal**, nunca de un texto que escriba alguien (Slack: `user.id` de una
   interacción firmada por Slack; email: enlace de un solo uso con caducidad o respuesta con DKIM verificado).
3. Decidir: `persona = hsdd_nucleo.persona_de("<canal>", id)` y `hsdd_nucleo.decidir(...)`; `marcar(ver_at=…)` al
   enseñar la demo; `marcar(respuesta=(n, letra))` en el formulario; `deshacer(id, persona)`.
4. Ponerse al día: comparar `hsdd_nucleo.clave_vista(puerta)` con la última que enseñó el canal.
5. Dar de alta la identidad en `aprobadores.json` (`"canales": {"slack": "U0…"}`) y añadir una prueba como
   `tests/plugin_dashboard.py`.

Hermes ya trae las piezas para Slack (`ctx.register_slack_action_handler`) y un adaptador de email; no se incluyen
aún porque no se han podido probar con una cuenta real.
