import { parsearNumero } from './tablas'

/** Autofiltro tipo Excel: lista de valores + filtros de texto/número + orden. */

export const VACIAS = '(Vacías)'

export type OpTexto = 'contiene' | 'no_contiene' | 'igual' | 'distinto' | 'empieza' | 'termina'
export type OpNumero = 'igual' | 'distinto' | 'mayor' | 'mayor_igual' | 'menor' | 'menor_igual' | 'entre' | 'top10' | 'sobre_promedio' | 'bajo_promedio'

export type FiltroCol = {
  /** valores (como texto) que se dejan ver; undefined = todos */
  valores?: Set<string>
  /** condición de texto o número */
  cond?: { op: OpTexto | OpNumero; a?: string; b?: string }
}
export type Filtros = Record<string, FiltroCol>
export type Orden = { col: string; dir: 'asc' | 'desc' } | null

export const OPS_TEXTO: { op: OpTexto; label: string }[] = [
  { op: 'contiene', label: 'Contiene…' },
  { op: 'no_contiene', label: 'No contiene…' },
  { op: 'igual', label: 'Es igual a…' },
  { op: 'distinto', label: 'No es igual a…' },
  { op: 'empieza', label: 'Comienza por…' },
  { op: 'termina', label: 'Termina con…' },
]
export const OPS_NUMERO: { op: OpNumero; label: string; sinValor?: boolean; dos?: boolean }[] = [
  { op: 'igual', label: 'Es igual a…' },
  { op: 'distinto', label: 'No es igual a…' },
  { op: 'mayor', label: 'Mayor que…' },
  { op: 'mayor_igual', label: 'Mayor o igual que…' },
  { op: 'menor', label: 'Menor que…' },
  { op: 'menor_igual', label: 'Menor o igual que…' },
  { op: 'entre', label: 'Entre…', dos: true },
  { op: 'top10', label: '10 mejores', sinValor: true },
  { op: 'sobre_promedio', label: 'Por encima del promedio', sinValor: true },
  { op: 'bajo_promedio', label: 'Por debajo del promedio', sinValor: true },
]

export const textoCelda = (v: any): string =>
  v === null || v === undefined || v === '' ? VACIAS : typeof v === 'object' ? JSON.stringify(v) : String(v)

// Mismo criterio que la grilla: "10.000" = diez mil, "1,5" = uno y medio
const aNumero = (s?: string) => {
  const n = parsearNumero(s ?? '')
  return n === null ? NaN : n
}

export const filtroActivo = (f?: FiltroCol) => !!f && (!!f.valores || !!f.cond)

/** Prepara lo que depende de toda la columna (promedio, top 10). */
function contexto(rows: any[], col: string) {
  const nums = rows.map((r) => Number(r[col])).filter((n) => Number.isFinite(n))
  const prom = nums.length ? nums.reduce((a, b) => a + b, 0) / nums.length : 0
  const top = [...nums].sort((a, b) => b - a).slice(0, 10)
  return { prom, corte: top.length ? top[top.length - 1] : Infinity }
}

function cumpleCond(v: any, cond: NonNullable<FiltroCol['cond']>, numerica: boolean, ctx: { prom: number; corte: number }) {
  if (numerica) {
    const n = Number(v)
    if (!Number.isFinite(n)) return false
    const a = aNumero(cond.a), b = aNumero(cond.b)
    switch (cond.op as OpNumero) {
      case 'igual': return n === a
      case 'distinto': return n !== a
      case 'mayor': return n > a
      case 'mayor_igual': return n >= a
      case 'menor': return n < a
      case 'menor_igual': return n <= a
      case 'entre': return n >= Math.min(a, b) && n <= Math.max(a, b)
      case 'top10': return n >= ctx.corte
      case 'sobre_promedio': return n > ctx.prom
      case 'bajo_promedio': return n < ctx.prom
    }
    return true
  }
  const t = (v === null || v === undefined ? '' : String(v)).toLowerCase()
  const q = (cond.a || '').toLowerCase()
  switch (cond.op as OpTexto) {
    case 'contiene': return t.includes(q)
    case 'no_contiene': return !t.includes(q)
    case 'igual': return t === q
    case 'distinto': return t !== q
    case 'empieza': return t.startsWith(q)
    case 'termina': return t.endsWith(q)
  }
  return true
}

/** Índices de `rows` que pasan todos los filtros (salvo `excepto`, para armar la lista de valores). */
export function indicesFiltrados(rows: any[], filtros: Filtros, numericas: Set<string>, excepto?: string): number[] {
  const activos = Object.entries(filtros).filter(([k, f]) => k !== excepto && filtroActivo(f))
  if (!activos.length) return rows.map((_, i) => i)
  const ctxs: Record<string, { prom: number; corte: number }> = {}
  activos.forEach(([k]) => { ctxs[k] = contexto(rows, k) })
  const out: number[] = []
  rows.forEach((r, i) => {
    const ok = activos.every(([k, f]) =>
      (!f.valores || f.valores.has(textoCelda(r[k]))) &&
      (!f.cond || cumpleCond(r[k], f.cond, numericas.has(k), ctxs[k])))
    if (ok) out.push(i)
  })
  return out
}

export function ordenar(idx: number[], rows: any[], orden: Orden): number[] {
  if (!orden) return idx
  const { col, dir } = orden
  const s = dir === 'asc' ? 1 : -1
  return [...idx].sort((i, j) => {
    const a = rows[i][col], b = rows[j][col]
    const va = a === null || a === undefined || a === '', vb = b === null || b === undefined || b === ''
    if (va || vb) return va === vb ? 0 : va ? 1 : -1   // vacías siempre al final, como Excel
    if (typeof a === 'number' && typeof b === 'number') return (a - b) * s
    return String(a).localeCompare(String(b), 'es', { numeric: true }) * s
  })
}
