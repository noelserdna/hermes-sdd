# Jev en las puertas

Por defecto, cada puerta la decides tú. Si tienes una clave de [TypeSafe](https://typesafe.ai)
(`TYPESAFE_API_KEY`), puedes dejar que **Jev**, su modelo de juicio rápido, te ayude o decida por ti. Cuánto le
dejas hacer lo eliges tú, proyecto a proyecto.

| Modo | Qué hace Jev | Quién decide |
|---|---|---|
| `humano` (por defecto) | nada | tú |
| `consejo` | recomienda una opción en cada puerta, con su seguridad | tú |
| `piloto` | recomienda en todas, y decide él las puertas de **ruta** y **plan** | Jev en ruta y plan; tú en el resto |
| `auto` | decide cualquier puerta: requisitos, FASEs, entrega y mantenimiento | Jev, salvo en los casos de abajo |


## Reglas antes del modelo (desde noviembre de 2026)

No todas las puertas necesitan juicio. Antes de preguntar al modelo, el gateway mira la puerta
(`hsdd_nucleo.puede_jev` y `regla_jev`):

1. **Va a una persona, sin llamar al modelo:** bloqueo de calidad, tests que ya existían tocados, una recomendada que
   autoriza editar tests, algo que solo se comprueba a mano (inspección), un aviso grave del encargado (en la entrega
   no cuentan los de capturas de FASEs ya aceptadas), una etapa que vuelve a fallar, y **la entrega con demo**: la
   acepta una persona que haya visto el vídeo (Jev no puede verlo).
2. **La firma una regla, en nombre de Jev y con la misma ventana para deshacer:** la ruta que fijó el cliente, un
   cambio de requisitos que sale de respuestas que la persona ya eligió, unas dudas (con sus recomendadas), un plan sin
   avisos graves, una FASE (o una entrega sin demo) sin nada de lo del punto 1, y el primer reintento de una etapa que falló. El
   canal lo dice: «🤖 Jev lo aprueba por regla (…): <la regla>».
   Una FASE con vídeo, además, solo si Jev ha leído su **texto en off** y ninguno contradice su criterio: Jev no ve el
   vídeo, pero lee lo que se narra en cada uno y lo compara con el GIVEN/WHEN/THEN (`hsdd_textos.jev_narracion`,
   pregunta en `metodo/scripts/jev/narracion.json`). Si contradice (otros datos, otro resultado) o no se pudo revisar,
   la decide una persona; si solo se deja parte del THEN, la puerta lo avisa. Calibrado con los 23 vídeos de
   gastos-cena2: contradicción 0, incompleto ≈1, completo ≥1,5.
3. **Lo juzga el modelo, con su umbral:** los requisitos iniciales, una ruta no fijada y el mantenimiento.

Por qué: en las pruebas de noviembre Jev firmaba 21 de 113 puertas y no detectó ninguna de las decisiones negativas
de la persona (todas las paraba ya un veto). Con p entre 0,5 y 0,8 pedía persona en puertas que la persona aceptaba
tal cual; en FASE y entrega leía el informe de aceptación con impugnaciones ya cerradas y pedía persona en 18 de 20.
Sobre esas mismas 113 puertas, estas reglas firman 59 sin firmar ninguna que la persona rechazara; en 8 la persona
había añadido observaciones o elegido otra respuesta (para eso está la ventana de deshacer).

## Cómo se elige

```bash
bash jev.sh                      # modos actuales
bash jev.sh recetas consejo      # modo de un proyecto (el nombre de su tablero)
bash jev.sh piloto               # modo por defecto para todos los proyectos
bash jev.sh umbral 0.9           # seguridad mínima para que Jev decida él (por defecto 0.9)
bash jev.sh umbral-auto 0.8      # la de los proyectos en modo auto, donde delegaste la decisión (por defecto 0.8)
bash jev.sh piloto ruta,plan     # qué puertas decide en modo piloto
bash jev.sh probar <puerta>      # pregunta a Jev por una puerta abierta y enseña su respuesta, sin decidir
```

También desde Telegram (`/jev`, `/jev recetas auto`) y desde la pestaña **SDD** del panel y de Hermes Desktop:
cada proyecto tiene sus cuatro botones de modo en **Proyectos**, y los ajustes generales están en **Configuración**.

La configuración vive en `~/.hermes/hermes-sdd/jev.json`, nunca en el repo del proyecto, y el ejecutor tiene
prohibido tocarla: un agente no puede darse a sí mismo más permisos.

## Cómo juzga en cada modo

- **consejo y piloto:** Jev es prudente. Ante cualquier duda, o si hay preguntas abiertas, recomienda que decida una
  persona.
- **auto:** el cliente le delegó la decisión. Aprueba cuando el trabajo responde fielmente a lo que se pidió, aunque se
  puedan pulir detalles. Solo devuelve la puerta ante un problema concreto que pueda señalar: una necesidad sin cubrir,
  algo inventado, una contradicción, un requisito que falla o sin verificar, o avisos y exenciones en la puerta. Con
  preguntas abiertas, juzga si las opciones recomendadas son aceptables, porque aprobar las acepta.

Calibrado el 10/11/2026 con Jev real sobre puertas que una persona aprobó y sobre copias con un defecto:

| Puerta | auto |
|---|---|
| recetas: aceptar FASE-1 · entrega | aprueba (0,94 · 0,97): decide él |
| hola-astro: ruta · requisitos · plan | se inclina por aprobar (0,73 · 0,59 · 0,52): por debajo del umbral, te la devuelve |
| requisitos con una necesidad sin cubrir | persona (0,91) |
| entrega con un Must en FAILING | persona (0,97) |

## Lo que Jev nunca hace, en ningún modo

- **Rechazar o pedir cambios.** Jev elige entre las opciones que no piden un motivo escrito (aprobar, conforme,
  aceptar, una de las rutas configuradas, lanzar cambio) y «que lo decida una persona». Si se inclina por algo que necesita un
  motivo, la puerta queda para ti con su consejo.
- **Decidir sin estar seguro.** Por debajo del umbral, la puerta queda para ti. En modo `auto` el umbral es
  `umbral_auto` (0.8 de serie): delegaste la decisión y Jev puede decidir con algo menos de seguridad.
- **Decidir una puerta con un bloqueo.** Si la puerta muestra ⛔ (la puerta de calidad no se cumple), o si se
  modificaron tests que ya existían (artículo 12), decides tú. Solo cuenta lo que cambia lo que un test comprueba:
  añadir tests nuevos, ampliar un `import`, líneas en blanco, comentarios o líneas que solo se movieron no cuentan
  (en coches, ampliar un `import` dejó una FASE 7 horas esperando a una persona).
- **Contestar preguntas abiertas en modo piloto.** Las preguntas de clase C tocan el contrato. En modo `auto`, al
  aprobar se aceptan las opciones recomendadas, y queda anotado que las aceptó Jev.
- **Ver la demo.** Jev no ve imágenes ni vídeo. En una FASE juzga el informe de aceptación (veredicto por
  requisito); la decisión queda marcada con `demo: no vista`.

## Lo que ves cuando decide Jev

La puerta te llega igual, por Telegram y al panel, pero ya decidida: «🤖 Ha decidido Jev (modo auto, p 0.94)», con
el botón **↩ Deshacer**. Las decisiones de Jev tienen su propia ventana, más corta para no frenar el proyecto: 60 s por defecto (las tuyas,
180 s), configurable en **SDD → Configuración** o con `nuevo.sh config --deshacer-jev SEGUNDOS` y puede deshacerla cualquier
persona autorizada. Una puerta en la que deshaces a Jev ya solo la decide una persona.

Cuando Jev no decide, la puerta llega con tus botones de siempre y una línea de consejo:
`🤖 Jev recomienda: ✅ Conforme (p 0.91, modo consejo)`.

## Qué queda registrado

El notario firma la decisión de Jev como de Jev, nunca como tuya:

- el commit y el diario dicen `Jev (jev-latest)`, con rol `Agente automático (modo auto)`;
- el tag (`requirements-v*`, `fase-N-accepted`, `entrega-N`) lleva `Accepted-by: Jev (…)` y
  `Channel: jev:… p:0.94 modo:auto`;
- `REQUIREMENTS.md` queda con `Approved by: Jev (…)`;
- si no juzgó el modelo sino una regla, el tag dice cuál: `Accepted-by: Regla puerta-limpia` y `Actor-type: regla`
  (los nombres, en `REGLAS_JEV` de `hsdd_nucleo.py`).

Así, mirando un tag sabes si lo aceptó una persona o un modelo. El notario vuelve a comprobar el modo al firmar: si
pasas un proyecto de `auto` a `consejo` mientras una decisión de Jev espera su firma, no se firma.

## Qué ve Jev

Una pregunta de elección (`plugin/hermes-sdd/jev_puertas.json`) con el texto de la puerta y los documentos que
hay detrás:

| Puerta | Documentos |
|---|---|
| requisitos | `CUSTOMER-NEEDS.md` y `REQUIREMENTS.md` |
| ruta | `.sdd/hermes/ruta.json` |
| plan | `plan/fases/FASE-*.md` |
| FASE y entrega | `acceptance/ACCEPTANCE-REPORT.md` |
| mantenimiento | los hallazgos de la revisión |

Esos textos salen de tu máquina hacia `api.typesafe.ai`. No actives Jev en proyectos cuyo código o documentación
no pueda salir.

## Si algo falla

- **«Jev no respondió» o «Jev apagado».** El gateway no tiene `TYPESAFE_API_KEY`. Ponla en `~/.hermes/.env` (o en
  el entorno del servicio) y reinicia el gateway. Mientras tanto decides tú: nada se queda parado.
- **Quiero ver qué diría Jev antes de activarlo.** `bash jev.sh probar <puerta>` con una puerta abierta
  (`ls ~/.hermes/hermes-sdd/puertas`).
- **Jev aprobó algo que no debía.** Deshazlo en la ventana. Si ya se firmó, es como cualquier otra aceptación: para
  una FASE, `/anular <proyecto> <fase> <motivo>`; para requisitos, un `/cambio`.

## La puerta de ruta

Cada ruta configurada (**SDD → Configuración → Rutas**) es un botón, con su descripción como criterio para Jev; la
recomendada va primero (la que fijaste al crear el proyecto o, si no, la de por defecto). Jev elige la ruta que mejor
encaja con los requisitos: ligera para algo pequeño, con diseño o especificaciones cuando hay pantallas, varios tipos
de usuario, datos delicados, integraciones o un cliente externo. Si fijaste una al crear el proyecto, la mantiene
salvo que los requisitos pidan claramente más rigor.
