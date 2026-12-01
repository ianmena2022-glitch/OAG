import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronDown, Filter, ArrowDownAZ, ArrowUpZA, ArrowDown01, ArrowUp10, Search, X } from 'lucide-react'
import { cn } from '../../lib/utils'
import { FiltroCol, Orden, OPS_NUMERO, OPS_TEXTO, VACIAS, filtroActivo, textoCelda } from '../../lib/filtros'

type Props = {
  col: string
  label: string
  numerica: boolean
  /** filas que pasan los OTROS filtros: de acá sale la lista de valores (igual que
   *  Excel). Es función para calcularlo solo al abrir el menú. */
  filasParaLista: () => any[]
  filtro?: FiltroCol
  orden: Orden
  onFiltro: (f?: FiltroCol) => void
  onOrden: (o: Orden) => void
  formato?: (v: any) => string
  className?: string
}

const MAX_LISTA = 1000

/** Botón ▾ del encabezado + menú de autofiltro tipo Excel. */
export default function FiltroColumna({ col, label, numerica, filasParaLista, filtro, orden, onFiltro, onOrden, formato, className }: Props) {
  const [abierto, setAbierto] = useState(false)
  const btn = useRef<HTMLButtonElement>(null)
  const activo = filtroActivo(filtro)
  const ordenado = orden?.col === col

  return (
    <>
      <button ref={btn} type="button" title={`Filtrar / ordenar ${label}`}
        onClick={(e) => { e.stopPropagation(); setAbierto((a) => !a) }}
        onMouseDown={(e) => e.stopPropagation()}
        className={cn('inline-flex items-center justify-center w-4 h-4 rounded-sm border flex-shrink-0',
          activo || ordenado ? 'bg-oag-accent text-oag-dark border-oag-accent' : 'border-white/40 text-white/80 hover:bg-white/20',
          className)}>
        {activo ? <Filter size={9} /> : <ChevronDown size={10} />}
      </button>
      {abierto && createPortal(
        <Menu anchor={btn.current!} col={col} label={label} numerica={numerica} obtenerFilas={filasParaLista}
          filtro={filtro} orden={orden} formato={formato}
          onCerrar={() => setAbierto(false)}
          onAplicar={(f) => { onFiltro(f); setAbierto(false) }}
          onOrden={(o) => { onOrden(o); setAbierto(false) }} />,
        document.body)}
    </>
  )
}

function Menu({ anchor, col, label, numerica, obtenerFilas, filtro, orden, formato, onCerrar, onAplicar, onOrden }: {
  anchor: HTMLElement; col: string; label: string; numerica: boolean; obtenerFilas: () => any[]; filtro?: FiltroCol; orden: Orden
  formato?: (v: any) => string; onCerrar: () => void; onAplicar: (f?: FiltroCol) => void; onOrden: (o: Orden) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<{ top?: number; bottom?: number; left: number; alto: number }>({ top: 0, left: 0, alto: 400 })
  const [buscar, setBuscar] = useState('')
  const [cond, setCond] = useState(filtro?.cond ?? null)
  const [verCond, setVerCond] = useState(!!filtro?.cond)

  // Valores distintos de la columna (con conteo), ordenados como Excel
  const filas = useMemo(() => obtenerFilas(), [])   // eslint-disable-line react-hooks/exhaustive-deps
  const valores = useMemo(() => {
    const m = new Map<string, any>()
    filas.forEach((r) => { const t = textoCelda(r[col]); if (!m.has(t)) m.set(t, r[col]) })
    const lista = [...m.entries()].sort(([ta, a], [tb, b]) => {
      if (ta === VACIAS) return 1
      if (tb === VACIAS) return -1
      return numerica ? Number(a) - Number(b) : ta.localeCompare(tb, 'es', { numeric: true })
    })
    return lista.map(([t, v]) => ({ t, mostrar: t === VACIAS ? VACIAS : formato ? formato(v) : t }))
  }, [filas, col, numerica, formato])

  const [sel, setSel] = useState<Set<string>>(() => new Set(filtro?.valores ?? valores.map((v) => v.t)))
  const visibles = useMemo(() => {
    const q = buscar.trim().toLowerCase()
    return q ? valores.filter((v) => v.mostrar.toLowerCase().includes(q) || v.t.toLowerCase().includes(q)) : valores
  }, [valores, buscar])
  const todosVisiblesSel = visibles.every((v) => sel.has(v.t))

  useLayoutEffect(() => {
    // Que el menú nunca quede cortado: abre hacia donde haya más lugar y se
    // achica (la lista de valores hace scroll) si no entra entero.
    const r = anchor.getBoundingClientRect()
    const ancho = 280
    const left = Math.max(8, Math.min(r.left, window.innerWidth - ancho - 8))
    const abajo = window.innerHeight - r.bottom - 12
    const arriba = r.top - 12
    if (abajo >= 420 || abajo >= arriba) setPos({ top: r.bottom + 4, left, alto: abajo })
    else setPos({ bottom: window.innerHeight - r.top + 4, left, alto: arriba })
  }, [anchor])
  useEffect(() => {
    const fuera = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node) && !anchor.contains(e.target as Node)) onCerrar()
    }
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onCerrar()
    document.addEventListener('mousedown', fuera)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', fuera); document.removeEventListener('keydown', esc) }
  }, [anchor, onCerrar])

  const aceptar = () => {
    // Con búsqueda escrita, Excel deja solo lo tildado entre lo encontrado
    const elegidos = buscar.trim() ? new Set(visibles.filter((v) => sel.has(v.t)).map((v) => v.t)) : sel
    const todos = elegidos.size === valores.length
    const condValida = cond && (OPS_NUMERO.find((o) => o.op === cond.op)?.sinValor || (cond.a ?? '') !== '')
    const f: FiltroCol = { valores: todos ? undefined : elegidos, cond: condValida ? cond! : undefined }
    onAplicar(f.valores || f.cond ? f : undefined)
  }

  const ops = numerica ? OPS_NUMERO : OPS_TEXTO
  const opActual = ops.find((o) => o.op === cond?.op) as any
  const item = 'w-full flex items-center gap-2 px-3 py-1.5 text-left text-xs hover:bg-oag-zebra'

  return (
    <div ref={ref} style={{ top: pos.top, bottom: pos.bottom, left: pos.left, width: 280, maxHeight: pos.alto }}
      // El menú está en un portal pero React propaga los eventos al árbol: que no lleguen a la grilla
      onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}
      onPaste={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}
      className="fixed z-[70] bg-white border border-oag-border rounded shadow-xl text-oag-text font-normal normal-case tracking-normal flex flex-col">
      <div className="flex-shrink-0">
      <button className={item} onClick={() => onOrden({ col, dir: 'asc' })}>
        {numerica ? <ArrowDown01 size={13} /> : <ArrowDownAZ size={13} />}
        {numerica ? 'Ordenar de menor a mayor' : 'Ordenar de A a Z'}
        {orden?.col === col && orden.dir === 'asc' && <span className="ml-auto text-oag-accent">●</span>}
      </button>
      <button className={item} onClick={() => onOrden({ col, dir: 'desc' })}>
        {numerica ? <ArrowUp10 size={13} /> : <ArrowUpZA size={13} />}
        {numerica ? 'Ordenar de mayor a menor' : 'Ordenar de Z a A'}
        {orden?.col === col && orden.dir === 'desc' && <span className="ml-auto text-oag-accent">●</span>}
      </button>
      {orden?.col === col && <button className={item} onClick={() => onOrden(null)}>Quitar orden</button>}
      <div className="border-t border-oag-border my-1" />
      <button className={cn(item, !filtroActivo(filtro) && 'opacity-40 pointer-events-none')} onClick={() => onAplicar(undefined)}>
        <X size={13} /> Borrar filtro de "{label}"
      </button>
      <button className={item} onClick={() => setVerCond((v) => !v)}>
        <Filter size={13} /> {numerica ? 'Filtros de número' : 'Filtros de texto'}
        <ChevronDown size={12} className={cn('ml-auto transition-transform', verCond && 'rotate-180')} />
      </button>
      {verCond && (
        <div className="px-3 pb-2 space-y-1.5">
          <select className="input-field !py-1 !text-xs" value={cond?.op ?? ''}
            onChange={(e) => setCond(e.target.value ? { op: e.target.value as any, a: cond?.a, b: cond?.b } : null)}>
            <option value="">(ninguno)</option>
            {ops.map((o) => <option key={o.op} value={o.op}>{o.label}</option>)}
          </select>
          {cond && !opActual?.sinValor && (
            <div className="flex gap-1">
              <input autoFocus className="input-field !py-1 !text-xs" placeholder="valor" value={cond.a ?? ''}
                onChange={(e) => setCond({ ...cond, a: e.target.value })} onKeyDown={(e) => e.key === 'Enter' && aceptar()} />
              {opActual?.dos && (
                <input className="input-field !py-1 !text-xs" placeholder="y" value={cond.b ?? ''}
                  onChange={(e) => setCond({ ...cond, b: e.target.value })} onKeyDown={(e) => e.key === 'Enter' && aceptar()} />
              )}
            </div>
          )}
        </div>
      )}
      <div className="border-t border-oag-border my-1" />
      </div>
      <div className="px-3 pb-2 flex flex-col min-h-0 flex-1">
        <div className="relative mb-1.5 flex-shrink-0">
          <Search size={12} className="absolute left-2 top-2 text-oag-muted" />
          <input className="input-field !py-1 !pl-6 !text-xs" placeholder="Buscar" value={buscar}
            onChange={(e) => setBuscar(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && aceptar()} />
        </div>
        <div className="border border-oag-border rounded max-h-72 min-h-[72px] flex-1 overflow-y-auto py-1">
          <label className="flex items-center gap-2 px-2 py-0.5 text-xs cursor-pointer hover:bg-oag-zebra font-medium">
            <input type="checkbox" checked={todosVisiblesSel}
              onChange={() => setSel((s) => {
                const n = new Set(s)
                visibles.forEach((v) => (todosVisiblesSel ? n.delete(v.t) : n.add(v.t)))
                return n
              })} />
            {buscar ? '(Seleccionar todos los resultados)' : '(Seleccionar todo)'}
          </label>
          {visibles.slice(0, MAX_LISTA).map((v) => (
            <label key={v.t} className="flex items-center gap-2 px-2 py-0.5 text-xs cursor-pointer hover:bg-oag-zebra">
              <input type="checkbox" checked={sel.has(v.t)}
                onChange={() => setSel((s) => { const n = new Set(s); n.has(v.t) ? n.delete(v.t) : n.add(v.t); return n })} />
              <span className={cn('truncate', v.t === VACIAS && 'italic text-oag-muted')}>{v.mostrar}</span>
            </label>
          ))}
          {visibles.length > MAX_LISTA && (
            <p className="px-2 py-1 text-[11px] text-oag-muted">
              Se muestran {MAX_LISTA.toLocaleString('es-AR')} de {visibles.length.toLocaleString('es-AR')} valores: usá el buscador.
            </p>
          )}
        </div>
      </div>
      <div className="flex justify-end gap-2 px-3 py-2 border-t border-oag-border flex-shrink-0">
        <button className="btn-secondary !text-xs !py-1" onClick={onCerrar}>Cancelar</button>
        <button className="btn-primary !text-xs !py-1" onClick={aceptar}>Aceptar</button>
      </div>
    </div>
  )
}
