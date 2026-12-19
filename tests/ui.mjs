// Pestaña SDD (ui/sdd.js) renderizada con React en Node, con componentes y API falsos: cada sección pinta lo que debe.
// Lo lanza tests/ui.sh con REACT_DIR apuntando a un node_modules que tenga react y react-dom.
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'

const require = createRequire(path.join(process.env.REACT_DIR, 'x.js'))
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const src = readFileSync(new URL('../plugin/hermes-sdd/ui/sdd.js', import.meta.url), 'utf8')
const crearSDD = new Function(`${src}; return crearSDD`)()

let fallos = 0
const ok = (c, t) => { console.log((c ? 'ok   ' : 'FAIL ') + t); if (!c) fallos++ }
const h = React.createElement
const sinTono = ({ tono, ...p }) => p
const Pagina = crearSDD({
  h, useState: React.useState, useEffect: React.useEffect, useCallback: React.useCallback,
  api: { get: () => new Promise(() => {}), post: () => new Promise(() => {}) },
  C: { Boton: p => h('button', sinTono(p)), Etiqueta: p => h('span', sinTono(p)), Campo: p => h('input', p) },
  tema: { borde: 'gray', acento: 'blue', peligro: 'red' }, avisar: () => {}, abrirRuta: () => {}, intervalo: () => () => {}
})
const { Decisiones, Proyectos, Nuevo, Configuracion } = Pagina.partes
const pinta = (c, props) => renderToStaticMarkup(h(c, props))

let html = pinta(Pagina, {})
ok(['Decisiones', 'Proyectos', '＋ Nuevo', 'Configuración'].every(s => html.includes(s)) && html.includes('SDD'), 'la pestaña SDD tiene sus cuatro secciones')

const opc = [{ verbo: 'conforme', etiqueta: '✅ Conforme' }, { verbo: 'cambios', etiqueta: '✏️ Cambiar', texto: true }]
html = pinta(Decisiones, { recargar: () => {}, datos: {
  persona: 'yo', identidad: 'andres', canal_vivo: '2026-11-10T10:00:00Z', recientes: [{ id: 'r1', estado: 'firmada', tablero: 'demo', titulo: 'Plan', resultado: 'conforme' }],
  puertas: [
    { id: 'g1', estado: 'abierta', tablero: 'recetas', titulo: 'Plan', texto: '3 FASEs', opciones: opc, paso: 1, respuestas: {}, jev_linea: '🤖 Jev recomienda: ✅ Conforme (p 0.91, modo consejo)' },
    { id: 'g2', estado: 'decidida', tablero: 'demo', titulo: 'Ruta', texto: 'x', opciones: [{ verbo: 'acepto', etiqueta: '✅ Aprobar ruta' }], puedo_deshacer: true, firmar_en: 1e9,
      decision: { verbo: 'acepto', canal: 'jev', persona: 'jev', prueba: { modo: 'auto', p: '0.950' } } }] } })
ok(html.includes('Jev recomienda') && html.includes('✅ Conforme') && html.includes('Motivo'), 'Decisiones: puerta abierta con el consejo de Jev y sus botones')
ok(html.includes('Ha decidido Jev (modo auto, p 0.950)') && html.includes('Deshacer'), 'Decisiones: decisión de Jev con Deshacer')
ok(html.includes('Últimas firmadas'), 'Decisiones: últimas firmadas')

html = pinta(Proyectos, { cargar: () => {}, irANuevo: () => {}, proys: [{ tablero: 'recetas', repo: '/u/recetas', hitos: ['requirements-v1.0'], jev: 'consejo', pausado: false }] })
ok(html.includes('recetas') && html.includes('requirements-v1.0') && html.includes('Consejo') && html.includes('Abrir carpeta') && html.includes('Nuevo proyecto'),
  'Proyectos: lista con hitos, modo de Jev, abrir carpeta y botón de nuevo')
ok(pinta(Proyectos, { cargar: () => {}, irANuevo: () => {}, proys: [] }).includes('Todavía no hay proyectos'), 'Proyectos: vacío, invita a crear el primero')

const cfg = {
  carpeta: '~/proyectos-sdd', carpeta_resuelta: '/Users/x/proyectos-sdd', carpeta_por_defecto: '~/proyectos-sdd', stack_defecto: 'web-astro',
  stacks: [{ id: 'web-vite', nombre: 'Web con Vite', descripcion: 'd1', stack: 'JS + Vite', test: 'npm test' },
           { id: 'web-astro', nombre: 'Web con Astro', descripcion: 'Web de contenido', stack: 'Astro + TS', test: 'npm test', server: 'npx astro dev' }],
  deshacer_s: 90, deshacer_rango: [10, 86400], deshacer_por_defecto: 180, deshacer_jev_s: 45, deshacer_jev_por_defecto: 60,
  perfil_modelos: 'equilibrado', modelos_cambiados: { implementar: 'haiku' },
  modelos: { requisitos: 'opus', implementar: 'haiku' }, perfiles: { calidad: { requisitos: 'opus', implementar: 'opus' }, equilibrado: { requisitos: 'opus', implementar: 'sonnet' }, rapido: { requisitos: 'sonnet', implementar: 'sonnet' } },
  nombres_perfil: { calidad: 'Calidad: Opus en todo', equilibrado: 'Equilibrado: Opus planifica, Sonnet programa', rapido: 'Rápido: Sonnet en todo' },
  etapas_modelo: [['requisitos', 'Requisitos'], ['implementar', 'Implementar']],
  modelos_disponibles: [{ id: 'opus', nombre: 'Opus', tipo: 'alias' }, { id: 'sonnet', nombre: 'Sonnet', tipo: 'alias' }, { id: 'haiku', nombre: 'Haiku (no para juicios)', tipo: 'alias' }, { id: 'anthropic/claude-opus-5.5', nombre: 'claude-opus-5.5', tipo: 'completo' }],
  rutas: [{ id: 'adaptativa', nombre: 'Adaptativa', descripcion: 'El método elige', etapas: 'auto' },
          { id: 'con-diseno', nombre: 'Con diseño', descripcion: 'Con pantallas cuidadas', etapas: ['ux-designer'] }],
  ruta_defecto: 'adaptativa', rutas_por_defecto: [], etapas_ruta: [['ux-designer', 'diseño visual y de uso'], ['spec-auditor', 'auditoría de especificaciones']],
  jev: { defecto: 'humano', umbral: 0.9, umbral_auto: 0.8, piloto: ['ruta', 'plan'] }, tipos_puerta: ['requisitos', 'ruta', 'plan', 'fase', 'entrega', 'mantenimiento'] }
html = pinta(Nuevo, { cfg, alCrear: () => {} })
ok(html.includes('¿Qué quieres construir?') && html.includes('Web con Astro') && html.includes('Web de contenido') && html.includes('Lanzar'),
  'Nuevo: formulario con el stack por defecto y su descripción')
ok(html.includes('Por defecto (humano)') && html.includes('Vacía: ~/proyectos-sdd') && html.includes('AGENTS.md → stack: Astro + TS'),
  'Nuevo: Jev por defecto, carpeta por defecto y vista previa del AGENTS.md')

html = pinta(Configuracion, { cfg, setCfg: () => {} })
ok(html.includes('Carpeta por defecto') && html.includes('/Users/x/proyectos-sdd'), 'Configuración: carpeta por defecto')
ok(html.includes('Stacks') && html.includes('por defecto') && html.includes('Usar por defecto') && html.includes('Añadir stack'), 'Configuración: stacks editables')
ok(html.includes('Modo por defecto') && html.includes('umbral') && html.includes('mantenimiento'), 'Configuración: ajustes de Jev')
ok(html.includes('Modelos por etapa') && html.includes('Equilibrado') && html.includes('Implementar ✎') && html.includes('El perfil dice sonnet') && html.includes('Volver al perfil') && html.includes('claude-opus-5.5 (versión fija)'),
  'Configuración: perfil de modelos y modelo por etapa, con lo cambiado marcado')
ok(html.includes('Ventana para deshacer') && html.includes('value="90"') && html.includes('1 min 30 s') && html.includes('Las de Jev') && html.includes('value="45"') && html.includes('45 s'), 'Configuración: ventanas para deshacer, la tuya y la de Jev')
ok(html.includes('🧭 Rutas') && html.includes('Con diseño') && html.includes('Con pantallas cuidadas → diseño visual y de uso') && html.includes('los pasos que proponga el método')
  && html.includes('Añadir ruta') && html.includes('Restaurar las de serie'), 'Configuración: rutas con sus pasos extra, la de por defecto y añadir')
ok(html.includes('Umbral en modo auto') && html.includes('value="0.8"'), 'Configuración: umbral de Jev en modo auto')
html = pinta(Nuevo, { cfg, alCrear: () => {} })
ok(html.includes('La decide la puerta (recomendada: Adaptativa)') && html.includes('Con diseño'), 'Nuevo: ruta (la decide la puerta o una fijada)')

// PL-3 (R11): con un perfil secundario seleccionado (un encargado sdd-p-*), Hermes 1.0 rechaza las rutas del plugin antes
// de llegar a él (web_server.py:440-455: 404 «Plugin not found»). La pestaña tiene que decir por qué y qué hacer, no
// mandar a activar un plugin que ya está activo.
const { SinPlugin } = Pagina.partes
const e404 = Object.assign(new Error('Plugin not found'), { status: 404 })
html = SinPlugin ? pinta(SinPlugin, { error: e404, perfil: 'sdd-p-recetas' }) : ''
ok(html.includes('perfil principal') && html.includes('sdd-p-recetas') && !html.includes('plugins enable'),
  'PL-3: con un perfil secundario, el 404 del plugin explica que hay que volver al perfil principal')
html = SinPlugin ? pinta(SinPlugin, { error: e404, perfil: '' }) : ''
ok(html.includes('perfil principal') && html.includes('selector de perfiles'), 'PL-3: también sin saber el perfil (panel web), el 404 lo explica')
html = SinPlugin ? pinta(SinPlugin, { error: new Error('sin sesión del panel no hay persona autorizada'), perfil: '' }) : ''
ok(html.includes('sin sesión del panel') && html.includes('plugins enable'), 'PL-3: otros errores siguen con su texto y la ayuda de siempre')

// PL-6: un vídeo grande (datos null) se puede cargar en la pestaña por trozos; no depende de abrir la ruta en el Finder
// (con Desktop contra hermes-win, la ruta es de WSL y en el Mac no existe)
{
  // otra instancia cuyo primer useState(null) (el de la evidencia ya recibida) arranca con `ev`
  let ev0
  const P2 = crearSDD({
    h, useState: v => (v === null && ev0 ? [ev0, () => {}] : React.useState(v)), useEffect: React.useEffect, useCallback: React.useCallback,
    api: { get: () => new Promise(() => {}), post: () => new Promise(() => {}) },
    C: { Boton: p => h('button', sinTono(p)), Etiqueta: p => h('span', sinTono(p)), Campo: p => h('input', p) },
    tema: { borde: 'gray', acento: 'blue', peligro: 'red' }, avisar: () => {}, abrirRuta: () => {}, intervalo: () => () => {}
  })
  const { Evidencia } = P2.partes
  const conEv = ev => { ev0 = ev; return Evidencia ? pinta(Evidencia, { gid: 'g1', nombre: 'demo.mp4' }) : '' }
  html = conEv({ nombre: 'demo.mp4', mime: 'video/mp4', ruta: '/home/andre/p/evidencias/demo.mp4', datos: null, tamano: 40 * 1024 * 1024 })
  ok(html.includes('Cargar el vídeo aquí') && html.includes('40 MB'), `PL-6: un vídeo grande ofrece cargarlo aquí por trozos (${html.slice(0, 120)})`)
}

// PL-7: el adaptador de Desktop (desktop/plugin.js, generado) con un SDK falso. Hermes Desktop 1.0 tiene
// host.newChat(perfil) y ctx.registerSettingsPage (developer-guide/desktop-plugin-sdk.md:1497 y :1053 de la v1.0.2).
{
  const { writeFileSync, mkdtempSync } = await import('node:fs')
  const { tmpdir } = await import('node:os')
  const botones = [], chats = [], ajustes = [], registrados = []
  globalThis.__R = React
  globalThis.__SDK = {
    Badge: p => h('span', sinTono(p)), Input: p => h('input', p), PALETTE_AREA: 'palette', ROUTES_AREA: 'routes', SIDEBAR_NAV_AREA: 'nav',
    Button: p => { botones.push(p); return h('button', sinTono(p)) },
    host: { newChat: perfil => chats.push(perfil), notify: () => {}, navigate: () => {}, state: { profile: { get: () => 'default' } } }
  }
  const fuente = readFileSync(new URL('../plugin/hermes-sdd/desktop/plugin.js', import.meta.url), 'utf8')
    .replace(/^import \{([^}]*)\} from 'react'$/m, (_, n) => `const {${n.replace(/createElement as h/, 'createElement: h')}} = globalThis.__R`)
    .replace(/^import \{([^}]*)\} from '@hermes\/plugin-sdk'$/m, (_, n) => `const {${n}} = globalThis.__SDK`)
  const fichero = path.join(mkdtempSync(path.join(tmpdir(), 'sdd-desktop-')), 'plugin.mjs')
  writeFileSync(fichero, fuente)
  const plugin = (await import(fichero)).default
  const PUERTAS = { puertas: [{ id: 'g1', estado: 'abierta', tipo: 'fase', fase: '2', tablero: 'recetas', tarjeta: 't_abc' },
                                { id: 'g2', estado: 'decidida', tipo: 'plan', tablero: 'recetas', tarjeta: 't_def' }] }
  plugin.register({
    rest: ruta => (ruta === '/puertas' ? Promise.resolve(PUERTAS) : new Promise(() => {})), setInterval: () => () => {}, os: { revealPath: () => {} },
    registerMany: cs => registrados.push(...cs), register: c => registrados.push(c),
    registerSettingsPage: p => ajustes.push(p)
  })
  const pagina = registrados.find(c => c.area === 'routes').render()
  const Proy = pagina.type.partes.Proyectos
  html = pinta(Proy, { cargar: () => {}, irANuevo: () => {}, proys: [{ tablero: 'recetas', repo: '/u/recetas', hitos: [], jev: 'humano', pausado: false, encargado: 'sdd-p-recetas' }] })
  const hablar = botones.find(b => b.children === '💬 Hablar con el encargado')
  if (hablar) hablar.onClick()
  ok(hablar && chats[0] === 'sdd-p-recetas', `PL-7: en Desktop, «Hablar con el encargado» abre un chat nuevo en su perfil (host.newChat: ${JSON.stringify(chats)})`)
  // PL-8: distintivos en las tarjetas del kanban de Desktop (área kanban.card.badges de la 1.0,
  // developer-guide/desktop-plugin-sdk.md:908) para las puertas que esperan a una persona
  await new Promise(r => setTimeout(r, 20))
  const insignias = registrados.find(c => c.area === 'kanban.card.badges')
  const de = id => (insignias ? insignias.data.decorate(Object.freeze({ id, status: 'blocked', tenant: null, assignee: null }), { tenants: [] }) : null)
  const b1 = de('t_abc'), b2 = de('t_def')
  ok(b1 && /persona/i.test(b1.label) && b1.label.length <= 24 && b1.tone !== 'neutral' && /FASE-2/.test(b1.tooltip || ''),
    `PL-8: la tarjeta de una puerta abierta lleva un distintivo de que espera a una persona (${JSON.stringify(b1)})`)
  ok(b2 && /firma/i.test(b2.label) && de('t_otra') === null, `PL-8: la decidida dice que va a firma; las demás tarjetas, nada (${JSON.stringify(b2)})`)
  const pag = ajustes[0]
  const el = pag && pag.render()
  ok(pag && pag.title === 'SDD' && el && el.type === pagina.type && el.props.inicial === 'config',
    'PL-7: Desktop registra la configuración del SDD en Ajustes → Plugins (registerSettingsPage)')
}
process.exit(fallos ? 1 : 0)
