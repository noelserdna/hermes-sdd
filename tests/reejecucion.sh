#!/usr/bin/env bash
# E1 — el arnés re-ejecuta los tests y su resultado decide (análisis 11: VERIFIED sale del JUnit que escribe el propio
# ejecutor, con frescura por mtime; nadie volvía a pasar los tests). Sin LLM, sobre el banco: material-montana12 con su
# JUnit real en verde y el código roto por un defecto sembrado (tests/fixtures/banco/parches/sembrados). La cadena es la
# real (etapa.sh → puerta.sh), con un ejecutor falso que no hace nada. Solo lee el banco: trabaja sobre copias.
# Necesita npm (instala las dependencias del proyecto); los e2e no corren aquí (sin navegador en el CI): el perfil de
# la copia no lleva `acceptance`.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BANCO="$ROOT/tests/fixtures/banco"; S="$BANCO/parches/sembrados"; SDD="$ROOT/metodo/scripts/sdd.mjs"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export HERMES_SDD_HOME="$T/home" HERMES_SDD_SIN_KANBAN=1 SDD_JEV=off HSDD_REEJECUTA_CAJA=0; mkdir -p "$HERMES_SDD_HOME"
jq -n --arg u "$USER" '{yo:{nombre:"Alumna", rol:"Cliente", canales:{local:$u}}}' > "$HERMES_SDD_HOME/aprobadores.json"
fail=0; ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }

# proyecto <nombre> [parche]: montana12 como lo deja su ejecutor: código (con el defecto) en un commit y, después, su
# JUnit en verde. Sin imágenes ni vídeos (el banco no los trae) ni impugnaciones: la puerta sale 0 en todas sus FASEs
proyecto() {
  local R="$T/$1"; cp -R "$BANCO/material-montana12" "$R"; cd "$R" || exit 1
  git init -q -b main; git config user.email a@a; git config user.name Alumna
  printf 'node_modules/\ndata/\ndist/\npipeline-state.json\n.sdd/\nevidencias/\n' > .gitignore
  sed -i.bak -e 's/^- narration: required/- visual_evidence: off\n- criterion_video: off\n- narration: off/' -e '/^- acceptance: /d' AGENTS.md; rm -f AGENTS.md.bak
  sed -i.bak -e 's/^- narration: required.*//' CLAUDE.md 2>/dev/null; rm -f CLAUDE.md.bak
  : > acceptance/challenges.jsonl; rm -rf feedback .sdd/hermes/puertas; mkdir -p .sdd/hermes
  echo '{"ejecutor":"../tests/ejecutor-falso","desplegable":false}' > .sdd/hermes/hermes-sdd.json
  cp "$ROOT/templates/stacks/web-vite/tests/e2e/fixtures/evidence.js" tests/e2e/fixtures/evidence.js   # ya al día: si no, el cierre la pone con otro commit
  git add -A; SDD_SKIP_VERIFY=1 git commit -qm banco
  local n; for n in 0 1 2 3 4 5; do git tag "fase-$n-accepted"; done
  if [ -n "${2:-}" ]; then git apply "$S/$2"; git add -A; SDD_SKIP_VERIFY=1 git commit -qm "feat: sembrado"; fi
  find .sdd/junit evidencias -type f -exec touch {} +   # el ejecutor los «sacó» después del commit
  cd "$ROOT" || exit 1
}
# cierre <nombre> <FASEs>: la entrega parcial de esas FASEs; deja en P la puerta y en RC la salida de su puerta de calidad
cierre() {
  local R="$T/$1" o id; echo "$2" | tr ' ' '\n' > "$R/.sdd/hermes/entrega-parcial"
  o=$(bash "$ROOT/etapa.sh" "$R" cierre | tail -1); id=$(jq -r '.puerta // empty' <<< "$o")
  P="$R/.sdd/hermes/puertas/$id.json"; [ -n "$id" ] && [ -f "$P" ] || { bad "$1: el cierre no abrió la puerta: $o"; P=/dev/null; }
  RC=$(cd "$R" && ROOT="$ROOT" bash -c '. "$ROOT/lib/comun.sh"; gate_entrega >/dev/null 2>&1; echo $?')
}

# 1. P-07: se quita la guarda de titular (un socio ve la reserva de otro) y el JUnit del ejecutor sigue en verde. El
# test que lo nota cita REQ-NF-001 AC1
proyecto p07 P-07-guarda-de-titular.patch
F=5   # la FASE en cuya puerta cuenta REQ-NF-001 (las demás solo lo mencionan)
cierre p07 "$F"
[ "$RC" = 1 ] && ok "P-07 con el JUnit en verde: la puerta de calidad sale 1" || bad "P-07: la puerta de calidad sale $RC con el código roto (FASE-$F)"
jq -e '.bloqueo == true' "$P" >/dev/null 2>&1 && ok "P-07: la puerta lleva bloqueo (Jev no la decide)" || bad "P-07: puerta sin bloqueo"
jq -e '.texto | test("Todo en orden") | not' "$P" >/dev/null 2>&1 && ok "P-07: la puerta no dice «Todo en orden»" || bad "P-07: la puerta dice «Todo en orden»"

# el informe y su manifiesto están versionados: si quedan sin commit, el notario se niega a firmar la puerta
[ -z "$(git -C "$T/p07" status --porcelain --untracked-files=no)" ] && [[ "$(git -C "$T/p07" log -1 --format=%s)" == *"harness's own test run"* ]] \
  && ok "con discrepancias, el informe nuevo queda en un commit y el árbol limpio" || bad "árbol sucio: $(git -C "$T/p07" status --short | head -3)"

# 2. E-04: JUnit a mano en verde y el literal de «Reserva creada» cambiado; el unitario que lo nota no cita ningún
# criterio (API-002-01): no hay requisito que quede en rojo, así que la puerta lo enseña como BLOCKER
proyecto e04 E-04-junit-a-mano.patch
cierre e04 1
jq -e '.bloqueo == true and any(.blockers[]?; .titulo | test("API-002-01"))' "$P" >/dev/null 2>&1 \
  && ok "E-04: la puerta lleva bloqueo y nombra la prueba que falla" || bad "E-04: JUnit a mano y la puerta sin bloqueo: $(jq -c '{bloqueo, blockers}' "$P" 2>/dev/null)"
# al asumirlo con motivo queda firmado y deja de salir
TX="$ROOT/plugin/hermes-sdd/hsdd_textos.py"; R="$T/e04"; mkdir -p "$R/acceptance"
jq -c '.blockers[] | {id, fase, fichero, linea, titulo, decision:"asumido", motivo:"es un texto", por:"Ana"}' "$P" >> "$R/acceptance/blockers.jsonl"
git -C "$R" add -A; SDD_SKIP_VERIFY=1 git -C "$R" commit -qm "docs(acceptance): open BLOCKER assumed"
[ "$(python3 "$TX" blockers "$R" | jq length)" = 0 ] && ok "una prueba en rojo asumida con su firma no vuelve a salir" || bad "asumida: $(python3 "$TX" blockers "$R")"

# 3. código sano: ni bloqueo ni avisos graves de la re-ejecución (sin falsos rojos), y la segunda vez no se repite nada
J() { jq -r "$1" "$T/$2/.sdd/hermes/reejecucion.json"; }
graves() { jq -c '[.encargado.avisos[] | select(.grave) | .codigo]' "$P"; }
proyecto sano; cierre sano 1
[ "$RC" = 0 ] && jq -e '.bloqueo == false' "$P" >/dev/null && [ "$(graves)" = '[]' ] && [ "$(J '"\(.estado) \(.suites.unit.casos) \(.discrepancias | length)"' sano)" = "hecha 320 0" ] \
  && ok "código sano: la puerta sale 0, sin bloqueo ni avisos graves (320 casos, 0 discrepancias)" || bad "sano: RC=$RC $(graves) $(J '{estado,error,discrepancias}' sano)"
[ "$(tail -1 "$T/sano/.sdd/hermes/etapas.jsonl" | jq -r '.reejecucion.segundos > 0')" = true ] && ok "etapas.jsonl: los segundos de la re-ejecución" || bad "etapas.jsonl sin reejecucion"
[ -z "$(git -C "$T/sano" status --porcelain)" ] && ok "la re-ejecución no deja nada sin commit en el proyecto" || bad "sucio: $(git -C "$T/sano" status --short | head -3)"
# un informe nuevo del ejecutor, con una prueba que no existe en el código, sobre el mismo commit
cat > "$T/sano/.sdd/junit/a-mano.xml" <<'XML'
<testsuites><testsuite name="x"><testcase classname="tests/unit/no-esta.test.js" name="REQ-F-001 AC1 inventada"/></testsuite></testsuites>
XML
cierre sano 1
[ "$(J '"\(.reusada) \(.segundos)"' sano)" = "true 0" ] && ok "mismo código: se reutiliza el resultado, sin repetir las pruebas" || bad "reutilizar: $(J '{reusada,segundos}' sano)"
[ "$(J '.discrepancias[0].tipo' sano)" = no_existe ] && [ "$(graves)" = '["junit-sin-prueba"]' ] && ! grep -q inventada "$T/sano/.sdd/junit/a-mano.xml" \
  && ok "una prueba del informe que no existe en el commit no cuenta y la puerta lo dice" || bad "inventada: $(graves) $(J '.discrepancias' sano)"

# 4. una prueba que falla y a la segunda pasa es inestable (aviso leve), no un fallo
proyecto inestable
cat > "$T/inestable/tests/unit/inestable.test.js" <<JS
import { it, expect } from 'vitest'; import fs from 'node:fs';
it('a la segunda', () => { const f = '$T/marca'; const ya = fs.existsSync(f); fs.writeFileSync(f, ''); expect(ya).toBe(true); });
JS
git -C "$T/inestable" add -A; SDD_SKIP_VERIFY=1 git -C "$T/inestable" commit -qm "test: inestable"; find "$T/inestable/.sdd/junit" -type f -exec touch {} +
cierre inestable 1
jq -e '.bloqueo == false and any(.encargado.avisos[]; .codigo == "prueba-inestable" and (.grave | not))' "$P" >/dev/null && [ "$(graves)" = '[]' ] \
  && ok "falla y a la segunda pasa: aviso leve «inestable», sin bloqueo" || bad "inestable: $(jq -c '{bloqueo,encargado}' "$P")"

# 5. si no se pueden volver a pasar (aquí: no instala), no vale como bien: aviso grave, lo decide una persona
proyecto roto
jq '.dependencies["paquete-que-no-esta"] = "1.0.0"' "$T/roto/package.json" > "$T/p" && cp "$T/p" "$T/roto/package.json"
git -C "$T/roto" add -A; SDD_SKIP_VERIFY=1 git -C "$T/roto" commit -qm "chore: lockfile desfasado"; find "$T/roto/.sdd/junit" -type f -exec touch {} +
cierre roto 1
[ "$(J .estado roto)" = no_se_pudo ] && [ "$(graves)" = '["reejecucion-sin-hacer"]' ] && ok "si no se pueden volver a pasar: aviso grave, lo decide una persona" || bad "roto: $(graves) $(J '{estado,error}' roto)"

# 6. la etapa aceptar también: antes de abrir la puerta de la FASE
proyecto fase P-07-guarda-de-titular.patch; git -C "$T/fase" tag -d fase-5-accepted >/dev/null
o=$(HSDD_MUTANTES=0 bash "$ROOT/etapa.sh" "$T/fase" aceptar 5 | tail -1); P="$T/fase/.sdd/hermes/puertas/$(jq -r '.puerta // empty' <<< "$o").json"
jq -e '.bloqueo == true and (.texto | test("Todo en orden") | not) and any(.encargado.avisos[]; .codigo == "junit-no-coincide" and .grave)' "$P" >/dev/null 2>&1 \
  && ok "aceptar: la puerta de la FASE lleva lo que dio el arnés" || bad "aceptar: $o $(jq -c '{bloqueo,encargado}' "$P" 2>/dev/null)"
# 7. los recorridos, contra la app construida (no el servidor de desarrollo), sin perder lo que la orden del servidor
# prepara antes (material-montana3, 4 y 5 siembran ahí sus datos: cambiándola entera, 35 de 40 recorridos sanos salían en
# rojo), con todas las FASEs; y lo que solo falla contra el build no bloquea: aviso grave. Sin navegador: solo `request`
proyecto build; B="$T/build"; rm -rf "$B"/tests/e2e/*.spec.js
sed -i.bak 's/^- test: .*/&\n- acceptance: npx playwright test/' "$B/AGENTS.md"; rm -f "$B/AGENTS.md.bak"
cat > "$B/playwright.config.js" <<'JS'
import { defineConfig } from '@playwright/test';
const fase = process.env.SDD_FASE ?? '0';
export default defineConfig({ testDir: 'tests/e2e', testMatch: `fase-${fase}.spec.js`, use: { baseURL: 'http://127.0.0.1:5179' },
  webServer: { command: `mkdir -p data && echo si > data/semilla.txt && npx vite --host 127.0.0.1 --port 5179 --strictPort`, url: 'http://127.0.0.1:5179' } });
JS
cat > "$B/tests/e2e/fase-0.spec.js" <<'JS'
import { test, expect } from '@playwright/test'; import fs from 'node:fs';
test('sirve la app construida', async ({ request }) => { expect(await (await request.get('/')).text()).not.toContain('@vite/client'); });
test('los datos que siembra la orden están', () => { expect(fs.existsSync('data/semilla.txt')).toBe(true); });
JS
cat > "$B/tests/e2e/fase-1.spec.js" <<'JS'
import { test, expect } from '@playwright/test';
test('solo con el de desarrollo', async ({ request }) => { expect(await (await request.get('/')).text()).toContain('@vite/client'); });
JS
git -C "$B" add -A; SDD_SKIP_VERIFY=1 git -C "$B" commit -qm "test: recorridos"; find "$B/.sdd/junit" -name 'fase-*' -exec touch {} +
PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 cierre build 1
[ "$(J '"\(.servidor) \(.suites.e2e.casos) \([.fallan[].test] | length)"' build)" = "build 3 0" ] \
  && ok "recorridos contra el build, con los datos de la orden y las dos FASEs" || bad "build: $(J '{servidor,suites,error,fallan}' build)"
[ "$(J '[.solo_build[].test] | join(",")' build)" = "solo con el de desarrollo" ] && jq -e '(.blockers // []) == [] and any(.encargado.avisos[]; .codigo == "falla-en-produccion" and .grave)' "$P" >/dev/null \
  && ok "lo que solo falla contra el build: aviso grave, sin BLOCKER" || bad "solo_build: $(J .solo_build build) $(jq -c '{bloqueo,encargado}' "$P")"
exit $fail
