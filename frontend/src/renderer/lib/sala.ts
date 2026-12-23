/** Trabajo en conjunto: quién está en cada distribuidor, cursores, qué edita cada uno y la vista compartida
 *  de las tablas (filtros, orden, búsqueda y página). Servidor: backend/app/core/sala.py */
import { useCallback, useEffect, useState } from 'react'
import { create } from 'zustand'
import { api } from './api'
import type { Filtros, Orden } from './filtros'
import { useNotificationStore } from '../store'

export type Persona = { id: number; u: number; nombre: string; color: number; exp: number | null; paso: number | null; tab: string | null; solo: boolean; aus: boolean }
export type Vista = { filtros: Filtros; orden: Orden; buscar: string; pagina: number; buscarGrilla: string }
/** a = ancla (celda, campo o tarjeta) · e = escribiendo · p = celdas cambiadas sin guardar */
export type Marca = { a?: string; e?: boolean; p?: string[] } | null
export type Punto = [ancla: string, fx: number, fy: number] | null

const VACIA: Vista = { filtros: {}, orden: null, buscar: '', pagina: 0, buscarGrilla: '' }
export const COLORES = ['#D9480F', '#1971C2', '#2F9E44', '#9C36B5', '#C2255C', '#0C8599', '#E67700', '#5F3DC4', '#087F5B', '#A61E4D', '#5C940D', '#364FC7']
export const colorDe = (p: { color: number }) => COLORES[p.color % COLORES.length]
export const iniciales = (n: string) => {
  const w = n.trim().split(/\s+/).filter(Boolean)
  return ((w[0]?.[0] || '?') + (w.length > 1 ? w[w.length - 1][0] : w[0]?.[1] || '')).toUpperCase()
}

type Estado = {
  yo: number | null
  personas: Persona[]
  exp: number | null
  paso: number | null
  tab: string | null
  /** "Ver por mi cuenta": mis filtros no cambian los de los demás, ni al revés */
  solo: boolean
  compartidas: Record<string, Vista>
  propias: Record<string, Vista>
  /** pedido de ir a donde está alguien (lo toma la pantalla del distribuidor) */
  ir: { paso: number | null; tab: string | null; de: number } | null
}
export const useSala = create<Estado>()(() => ({
  yo: null, personas: [], exp: null, paso: null, tab: null, solo: false, compartidas: {}, propias: {}, ir: null,
}))

// Cursores y marcas van aparte del estado de React: cambian muchas veces por segundo (los dibuja Cursores.tsx)
export const cursores = new Map<number, { p: Punto; t: number }>()
export const marcas = new Map<number, Marca>()

// ── Vistas por la red: los conjuntos de valores viajan como listas ─────────────────────────────
const empaquetar = (c: Partial<Vista>) => (!c.filtros ? c : {
  ...c, filtros: Object.fromEntries(Object.entries(c.filtros).map(([k, f]) => [k, { ...f, valores: f.valores ? [...f.valores] : undefined }])),
})
const abrir = (v: any): Vista => ({
  ...VACIA, ...v, filtros: Object.fromEntries(Object.entries(v?.filtros || {}).map(([k, f]: any) => [k, { ...f, valores: f.valores ? new Set(f.valores) : undefined }])),
})
/** Un filtro con más valores tildados que esto pesa varios MB: no se comparte */
const MAX_VALORES = 60_000
const pesado = (c: Partial<Vista>) => Object.values(c.filtros || {}).reduce((n, f) => n + (f.valores?.size || 0), 0) > MAX_VALORES

// ── Conexión ───────────────────────────────────────────────────────────────────────────────────
let ws: WebSocket | null = null
let listo = false
const mandar = (m: any) => { if (ws && listo && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(m)) }

/** Cambios de vista míos que el servidor todavía no devolvió. Mientras haya, lo que llega de otros es
 *  anterior a lo mío y se saltea: el orden del servidor manda y todos terminan con la misma vista. */
const sinMandar = new Map<string, Partial<Vista>>()
const esperando = new Map<string, number>()
let numero = 0
let reloj: ReturnType<typeof setTimeout> | null = null
function vaciar() {
  reloj = null
  if (!listo || useSala.getState().exp == null) return
  sinMandar.forEach((cambio, tabla) => { esperando.set(tabla, ++numero); mandar({ t: 'vista', tabla, cambio: empaquetar(cambio), n: numero }) })
  sinMandar.clear()
}

function contarDonde(conVistas = false) {
  const { exp, paso, tab, solo, compartidas } = useSala.getState()
  mandar({
    t: 'estoy', exp, paso, tab, solo, aus: document.hidden,
    vistas: conVistas ? Object.fromEntries(Object.entries(compartidas).map(([k, v]) => [k, empaquetar(v)])) : undefined,
  })
}

let conectoAntes = false
function llego(m: any) {
  const s = useSala.getState()
  switch (m.t) {
    case 'hola':
      listo = true
      useSala.setState({ yo: m.yo })
      contarDonde(conectoAntes)     // al volver de un corte, si no quedó nadie en la sala, repone los filtros
      conectoAntes = true
      if (miMarca) mandar({ t: 'marca', m: miMarca })
      break
    case 'personas': {
      const vivos = new Set(m.p.map((p: Persona) => p.id))
      cursores.forEach((_, id) => { if (!vivos.has(id)) cursores.delete(id) })
      marcas.forEach((_, id) => { if (!vivos.has(id)) marcas.delete(id) })
      useSala.setState({ personas: m.p })
      break
    }
    case 'sala':
      if (m.exp !== s.exp) break
      marcas.clear(); cursores.clear(); esperando.clear()
      m.marcas.forEach(([id, x]: [number, Marca]) => marcas.set(id, x))
      useSala.setState({ compartidas: Object.fromEntries(Object.entries(m.vistas).map(([k, v]) => [k, abrir(v)])) })
      vaciar()
      break
    case 'curs':
      m.c.forEach(([id, p]: [number, Punto]) => (p ? cursores.set(id, { p, t: Date.now() }) : cursores.delete(id)))
      break
    case 'marca':
      if (m.m) marcas.set(m.de, m.m); else marcas.delete(m.de)
      break
    case 'vista':
      if (sinMandar.has(m.tabla)) break
      if (esperando.has(m.tabla)) {
        if (m.de !== s.yo || m.n !== esperando.get(m.tabla)) break
        esperando.delete(m.tabla)
      }
      useSala.setState({ compartidas: { ...s.compartidas, [m.tabla]: abrir(m.v) } })
      break
  }
}

export function iniciarSala(): () => void {
  let cerrado = false, fallas = 0, espera: ReturnType<typeof setTimeout>
  const conectar = () => {
    const base = String(api.defaults.baseURL || location.origin).replace(/^http/, 'ws').replace(/\/$/, '')
    const w = new WebSocket(`${base}/api/en-vivo/sala`)
    ws = w
    w.onopen = () => w.send(JSON.stringify({ t: 'hola', token: localStorage.getItem('oag_token') }))
    w.onmessage = (e) => { fallas = 0; (JSON.parse(e.data) as any[]).forEach(llego) }
    w.onclose = (e) => {
      if (ws !== w) return
      listo = false; esperando.clear(); cursores.clear(); marcas.clear()
      useSala.setState({ yo: null, personas: [] })
      if (cerrado || e.code === 4401) return          // sin sesión: se vuelve a abrir al ingresar
      fallas++
      espera = setTimeout(conectar, Math.min(1000 * fallas, 10_000) + Math.random() * 500)
    }
  }
  const visible = () => contarDonde()
  document.addEventListener('visibilitychange', visible)
  conectar()
  return () => { cerrado = true; clearTimeout(espera); document.removeEventListener('visibilitychange', visible); ws?.close(); ws = null; listo = false }
}

// ── Dónde estoy ────────────────────────────────────────────────────────────────────────────────
export function entrarAlDS(exp: number | null) {
  if (useSala.getState().exp === exp) return
  sinMandar.clear(); esperando.clear(); cursores.clear(); marcas.clear()
  miMarca = null
  useSala.setState({ exp, paso: null, tab: null, solo: false, compartidas: {}, propias: {} })
  contarDonde()
}
export function estoyEn(paso: number | null, tab: string | null) {
  const s = useSala.getState()
  if (s.paso === paso && s.tab === tab) return
  useSala.setState({ paso, tab })
  contarDonde()
}
export function verPorMiCuenta(solo: boolean) {
  // Al separarse arranca con lo que estaba viendo; al volver, toma lo de todos
  useSala.setState((s) => ({ solo, propias: solo ? { ...s.compartidas } : {} }))
  contarDonde()
}

// ── Cursor y edición ───────────────────────────────────────────────────────────────────────────
export const moverCursor = (c: Punto) => mandar({ t: 'cur', c })
let miMarca: Marca = null
export function marcar(m: Marca) {
  if (JSON.stringify(m) === JSON.stringify(miMarca)) return
  miMarca = m
  mandar({ t: 'marca', m })
}
/** Quién más está escribiendo en esa celda o la cambió sin guardar todavía. */
export function quienEdita(ancla: string): string | null {
  for (const [id, m] of marcas) {
    if (!m || !((m.e && m.a === ancla) || m.p?.includes(ancla))) continue
    const s = useSala.getState(), p = s.personas.find((x) => x.id === id)
    if (p && p.u !== s.personas.find((x) => x.id === s.yo)?.u) return p.nombre
  }
  return null
}

// ── Vista de una tabla ─────────────────────────────────────────────────────────────────────────
/** Filtros, orden, búsqueda y página de una tabla. Con `tabla` y dentro de un distribuidor es la misma para
 *  todos los que están ahí; sin `tabla` (otras pantallas) queda solo en esta. */
export function useVista(tabla?: string): [Vista, (c: Partial<Vista>) => void] {
  const [local, setLocal] = useState<Vista>(VACIA)
  const enSala = useSala((s) => !!tabla && s.exp != null)
  const vista = useSala((s) => (tabla ? (s.solo ? s.propias : s.compartidas)[tabla] : undefined)) || VACIA
  const cambiar = useCallback((c: Partial<Vista>) => {
    const s = useSala.getState()
    if (!tabla || s.exp == null) return setLocal((v) => ({ ...v, ...c }))
    if (!s.solo && pesado(c)) {
      verPorMiCuenta(true)
      useNotificationStore.getState().push('info', 'Ese filtro tiene demasiados valores para compartirlo: pasaste a "Ver por mi cuenta".')
    }
    const { solo, propias, compartidas } = useSala.getState()
    const nueva = { ...((solo ? propias : compartidas)[tabla] || VACIA), ...c }
    if (solo) return useSala.setState({ propias: { ...propias, [tabla]: nueva } })
    useSala.setState({ compartidas: { ...compartidas, [tabla]: nueva } })
    sinMandar.set(tabla, { ...sinMandar.get(tabla), ...c })
    if (!reloj) reloj = setTimeout(vaciar, 90)
  }, [tabla])
  return [enSala ? vista : local, cambiar]
}

/** Pestaña de un paso: los demás ven en cuál estoy y al hacer clic en mi círculo van a la misma. */
export function useTabEnSala<T extends string>(paso: number, inicial: T): [T, (t: T) => void] {
  const [tab, setTab] = useState<T>(inicial)
  const ir = useSala((s) => s.ir)
  const exp = useSala((s) => s.exp)
  useEffect(() => { if (exp != null) estoyEn(paso, tab) }, [tab, exp])
  useEffect(() => { if (ir?.paso === paso && ir.tab) setTab(ir.tab as T) }, [ir])
  return [tab, setTab]
}
