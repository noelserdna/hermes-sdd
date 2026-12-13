#!/usr/bin/env node
// Las pruebas del proyecto, ejecutadas por el ARNÉS (no por el agente) sobre una copia limpia de HEAD. Lo lanza
// plugin/hermes-sdd/hsdd_reejecucion.py dentro de la caja, sin token, o en este ordenador si no hay caja.
//
//   node pruebas.mjs <copia> <arnés> <salida>
//
// 1. npm ci (npm install sin lockfile) y, si hay script, npm run build.
// 2. El comando `test` del Stack Profile, con su informe JUnit (Vitest; con otro runner, `test_report`).
// 3. El comando `acceptance`, si es Playwright, contra el build de producción: la configuración del proyecto tal cual,
//    salvo que en la orden de su webServer el servidor de desarrollo pasa a ser `npm start` (mismo puerto y entorno; lo
//    que la orden prepare antes, se queda: material-montana3, 4 y 5 siembran ahí sus datos) y el informe va a <salida>.
//    Sin `start`, sin build o si la app construida no arranca, contra el servidor del proyecto, y se dice («servidor»).
//    Todas las FASEs: los ficheros fase-N que no corren sin SDD_FASE (plantillas hasta material-montana9), con la suya.
// 4. Lo que falla se repite UNA vez (solo sus ficheros): un arranque en frío no es un test roto. Lo que falla las dos
//    veces contra el build, una tercera contra el servidor del proyecto: así se sabe si solo falla en producción.
//
// Escribe en <salida>: unit-1.xml, unit-2.xml, e2e-1.xml, e2e-2.xml, e2e-3.xml (los que haya; e2e-1-fN.xml: los de la
// FASE N), *.log y resultado.json, que se va guardando tras cada paso (si se corta por tiempo, lo hecho queda). No decide
// nada: lo lee hsdd_reejecucion.py.
import { spawnSync } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [copia, arnes, salida] = process.argv.slice(2).map((p) => path.resolve(p));
const lib = (f) => import(pathToFileURL(path.join(arnes, 'metodo/scripts/lib', f)).href);
const { parseJUnit, readJUnit } = await lib('junit.mjs');
const { stackProfile } = await lib('git-log.mjs');
mkdirSync(salida, { recursive: true });

const res = { terminado: false, servidor: null, segundos: {}, suites: {} };
const guardar = () => writeFileSync(path.join(salida, 'resultado.json'), JSON.stringify(res, null, 1));
guardar();

function corre(nombre, orden, env = {}) {
  const t = Date.now();
  const r = spawnSync('bash', ['-c', orden], { cwd: copia, env: { ...process.env, ...env }, encoding: 'utf8', maxBuffer: 1 << 28 });
  const log = `${r.stdout || ''}${r.stderr || ''}`;
  appendFileSync(path.join(salida, `${nombre}.log`), `$ ${orden}\n${log}\n[sale ${r.status}]\n`);
  res.segundos[nombre] = Math.round(((res.segundos[nombre] || 0) + (Date.now() - t) / 1000) * 10) / 10;
  return { ok: r.status === 0, cola: log.trim().slice(-300), sinNavegador: /playwright install/.test(log) };
}
const comillas = (s) => `'${String(s).replace(/'/g, `'\\''`)}'`;
// los casos de un intento: <suite>-<n>.xml y, si hay, los de cada FASE (<suite>-<n>-fN.xml)
const casos = (x) => readdirSync(salida).filter((f) => f === path.basename(x) || (f.startsWith(`${path.basename(x, '.xml')}-f`) && f.endsWith('.xml')))
  .flatMap((f) => parseJUnit(readFileSync(path.join(salida, f), 'utf8'), f));
const malo = (c) => c.status === 'fail' || c.status === 'error';

/** Ejecuta una suite y, si algo falla, una segunda vez solo sus ficheros. `lanza(destino, ficheros)` → {ok, cola}. */
function suite(nombre, lanza, otra) {
  const s = (res.suites[nombre] = { estado: 'no_se_pudo', casos: 0, fallan: 0, repetida: false });
  const x1 = path.join(salida, `${nombre}-1.xml`), x2 = path.join(salida, `${nombre}-2.xml`);
  let r = lanza(x1, []);
  let cs = casos(x1);
  if (!cs.length) {   // ni un caso: no arrancó (dependencias, servidor…); una vez más y, si no, no se pudo
    s.repetida = true;
    r = lanza(x1, []);
    cs = casos(x1);
  }
  if (!cs.length) { s.error = r.cola; guardar(); return s; }
  s.estado = 'hecha'; s.casos = cs.length; s.fallan = cs.filter(malo).length;
  guardar();
  if (s.fallan) {
    s.repetida = true;
    const de = (xs) => [...new Set(xs.filter(malo).map((c) => c.file || c.classname).filter(Boolean))];
    lanza(x2, de(cs));
    const siguen = casos(x2).filter(malo);
    if (siguen.length && otra) otra(path.join(salida, `${nombre}-3.xml`), de(siguen));
  }
  guardar();
  return s;
}

const perfil = stackProfile(copia);
const orden = (k) => { const v = String(perfil[k] || '').trim(); return v && !v.startsWith('<') ? v : ''; };   // «<comando…>»: la plantilla sin rellenar
const pj = JSON.parse(readFileSync(path.join(copia, 'package.json'), 'utf8'));
const scripts = pj.scripts || {};
const script = (o) => { const m = o.match(/^npm (?:run(?:-script)? )?([\w:.-]+)$/); return m ? scripts[m[1]] || '' : null; };

// 1. Dependencias: como en un despliegue, desde el lockfile. Una vez más si falla (la red)
const instalar = `${existsSync(path.join(copia, 'package-lock.json')) ? 'npm ci' : 'npm install'} --include=dev --no-audit --no-fund`;
let i = corre('instalar', instalar);
if (!i.ok) i = corre('instalar', instalar);
if (!i.ok) {
  res.error = `«${instalar}» falla: ${i.cola}`;
  res.terminado = true; guardar(); process.exit(0);
}

// 2. `test`
const test = orden('test');
if (test) {
  const s = script(test), cuerpo = s ?? test;
  if (/\bvitest\b/.test(cuerpo)) {
    // los argumentos de más llegan a Vitest solo si la orden es una sola; si encadena otras, Vitest directo
    const base = /[;&|]/.test(cuerpo) ? 'npx vitest run' : s === null ? test : `${test} --`;
    // (VITEST_MIN_*: «--maxWorkers=2» sin mínimo no arranca en un ordenador con muchos núcleos: «minThreads and maxThreads must not conflict»)
    const unit = (xml, fs) => corre('unit', `${base} --reporter=default --reporter=junit --outputFile.junit=${comillas(xml)} ${fs.map(comillas).join(' ')}`,
      { VITEST_MIN_THREADS: '1', VITEST_MIN_FORKS: '1' });
    suite('unit', (xml, fs) => {
      const r = unit(xml, fs);   // la suite unitaria que abre un navegador (la práctica todo-app): se instala y se repite
      return r.ok || !r.sinNavegador || !corre('navegador', 'npx playwright install chromium').ok ? r : unit(xml, fs);
    });
  } else if (orden('test_report')) {
    suite('unit', (xml) => {
      const r = corre('unit', orden('test_report'));
      const de = (perfil.test_report_path || '.sdd/junit').split(',').map((x) => x.trim()).filter((x) => existsSync(path.join(copia, x)));
      // un solo informe: los casos de todos los que escribió
      const esc = (x) => String(x ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
      const cs = de.length ? readJUnit(copia, de).cases : [];
      if (cs.length) writeFileSync(xml, `<testsuites><testsuite name="test_report">${cs.map((c) => `<testcase name="${esc(c.name)}" classname="${esc(c.classname)}"${c.file ? ` file="${esc(c.file)}"` : ''}>${
        malo(c) ? `<failure message="${esc(c.message)}"/>` : c.status === 'skip' ? '<skipped/>' : ''}</testcase>`).join('')}</testsuite></testsuites>`);
      return r;
    });
  } else {
    const r = corre('unit', test);
    res.suites.unit = { estado: 'sin_informe', casos: 0, fallan: 0, repetida: false, ok: r.ok, error: `«${test}» ${r.ok ? 'pasa' : 'falla'}, pero no deja un informe JUnit (falta test_report en el Stack Profile)` };
  }
  guardar();
}

// 3. `acceptance`
const acc = orden('acceptance');
if (acc) {
  const s = script(acc), cuerpo = s ?? acc;
  if (/\bplaywright test\b/.test(cuerpo) && !/[;&|]/.test(cuerpo)) {
    const nav = corre('navegador', 'npx playwright install chromium');
    const dada = cuerpo.match(/(?:^|\s)(?:-c|--config)[ =](\S+)/)?.[1];
    const conf = dada || ['js', 'ts', 'mjs', 'mts', 'cjs'].map((e) => `playwright.config.${e}`).find((f) => existsSync(path.join(copia, f)));
    let prod = false;
    if (scripts.start) prod = !scripts.build || corre('build', 'npm run build', { NODE_ENV: 'production' }).ok;
    if (conf) {
      const propia = path.join(path.dirname(conf), `playwright.arnes.config${path.extname(conf)}`);
      writeFileSync(path.join(copia, propia), `import base from './${path.basename(conf)}';
const w = [].concat(base.webServer ?? []);
const url = w.length === 1 ? new URL(w[0].url ?? \`http://127.0.0.1:\${w[0].port}\`) : null;
// la app construida, en el puerto y con el entorno que ya espera la suite. NODE_ENV=test: lo que se prueba es el build;
// los ganchos de las pruebas (reloj fijo, datos) que el proyecto apaga en producción siguen valiendo
const dev = /(?:npx\\s+)?\\bvite(?:\\s+(?:dev|serve))?(?=\\s+-|\\s*$|['"])[^&|;'"]*|\\bnpm\\s+run\\s+dev\\b[^&|;'"]*/;
const prod = process.env.ARNES_PROD === '1' && url && dev.test(w[0].command);
export default {
  ...base,
  forbidOnly: true, retries: 0,
  reporter: [['list'], ['junit', { outputFile: process.env.ARNES_JUNIT }]],
  ...(w.length ? { webServer: w.map((x) => ({ ...x, reuseExistingServer: false,
    ...(prod ? { command: x.command.replace(dev, 'npm start '), env: { NODE_ENV: 'test', ...x.env, PORT: url.port || '80', HOST: url.hostname } } : {}) })) } : {}),
};
`);
      const uno = (xml, fs, fase, build) => corre('e2e', `npx playwright test -c ${comillas(propia)} ${fs.map((f) => comillas(path.basename(f).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))).join(' ')}`,
        { ARNES_JUNIT: xml, ARNES_PROD: build ? '1' : '', SDD_FASE: fase });
      const deFase = new Map();   // fichero → la FASE con la que corre (undefined: sin SDD_FASE)
      const lanzar = (xml, fs, build) => {
        const xf = (n) => (n === undefined ? xml : xml.replace(/\.xml$/, `-f${n}.xml`));
        if (fs.length) {
          let r; for (const n of new Set(fs.map((f) => deFase.get(path.basename(f))))) r = uno(xf(n), fs.filter((f) => deFase.get(path.basename(f)) === n), n, build);
          return r;
        }
        let r = uno(xml, [], undefined, build);
        const corridos = new Set(casos(xml).map((c) => path.basename(c.file || c.classname || '')));
        if (!corridos.size) return r;
        const git = spawnSync('git', ['ls-files', '-z'], { cwd: copia, encoding: 'utf8' }).stdout.split('\0');
        for (const f of git.map((x) => path.basename(x))) {
          const n = f.match(/^fase-(\d+)\b.*\.(?:spec|test)\.[cm]?[jt]sx?$/)?.[1];
          if (n !== undefined && !corridos.has(f)) deFase.set(f, n);
        }
        for (const n of [...new Set(deFase.values())].sort((a, b) => a - b)) r = uno(xf(n), [], n, build);
        return r;
      };
      // ¿la orden del servidor lleva uno de desarrollo que cambiar? Si ya arranca lo construido (`npm start`, preview), vale
      const orden = readFileSync(path.join(copia, conf), 'utf8');
      const propio = /\bnpm (?:run )?(?:start|preview)\b|\bvite preview\b/.test(orden) ? 'build' : 'desarrollo';
      if (!/\bvite\b(?! preview)|\bnpm run dev\b/.test(orden)) prod = false;
      res.servidor = prod ? 'build' : propio;
      suite('e2e', (xml, fs) => {
        const r = lanzar(xml, fs, prod);
        if (prod && !fs.length && !casos(xml).length) { prod = false; res.servidor = propio; }   // la app construida no arranca: el segundo intento, con el servidor del proyecto
        return r;
      }, (xml, fs) => { if (prod) lanzar(xml, fs, false); });
      if (!nav.ok && res.suites.e2e.estado !== 'hecha') res.suites.e2e.error = `no se pudo instalar el navegador: ${nav.cola}`;
    } else res.suites.e2e = { estado: 'no_se_pudo', casos: 0, fallan: 0, repetida: false, error: 'no hay playwright.config' };
  } else res.suites.e2e = { estado: 'sin_informe', casos: 0, fallan: 0, repetida: false, error: `no sé sacar el informe JUnit de «${acc}» (solo Playwright)` };
}
res.terminado = true;
guardar();
