import React, { useEffect, useMemo, useRef, useState } from 'react'
import { X, Save, Loader, Search, RotateCcw } from 'lucide-react'
import { cn, formatUSD, formatNumber } from '../../lib/utils'
import { esColumnaEditable, parsearNumero, OPCIONES_COLUMNA, partirOpciones, unirOpciones } from '../../lib/tablas'
import type { Column } from './index'
import FiltroColumna from './FiltroColumna'
import { Filtros, Orden, filtroActivo, indicesFiltrados, ordenar } from '../../lib/filtros'
import { marcar, quienEdita, useVista } from '../../lib/sala'
import { anclaCelda } from '../../lib/anclas'
import { useNotificationStore } from '../../store'

const ALTO_FILA = 28
const ANCHO_NUM = 52

type Props = {
  titulo: string
  tabla: string
  columns: Column<any>[]
  data: any[]
  claves: string[]                                  // clave de cada fila de `data`
  editadasServidor: Map<string, any>                // "clave::col" → edición guardada
  onCerrar: (cambios: { fila_key: string; columna: string; valor: any }[]) => Promise<void>
  /** Solo mirar (rol de solo lectura o expediente en revisión) */
  soloLectura?: boolean
  /** Filtros y orden: los mismos de la tabla (compartidos con quienes están en el distribuidor) */
  filtros: Filtros
  orden: Orden
  onFiltros: (f: Filtros) => void
  onOrden: (o: Orden) => void
}

const esNumerica = (c: Column<any>) => c.type === 'usd' || c.type === 'number' || c.type === 'percent'

function mostrar(c: Column<any>, v: any): string {
  if (v === null || v === undefined || v === '') return ''
  if (c.type === 'usd') return formatUSD(v)
  if (c.type === 'number') return formatNumber(v)
  if (c.type === 'percent') return `${Number(v).toFixed(1)}%`
  return String(v)
}

const paraEditar = (c: Column<any>, v: any) =>
  v === null || v === undefined ? '' : esNumerica(c) ? String(v).replace('.', ',') : String(v)

/**
 * Tabla en pantalla completa con cuadrícula tipo Excel, totalmente editable.
 * Al cerrar se guardan todos los cambios (onCerrar).
 */
export default function GrillaEditable({ titulo, tabla, columns, data, claves, editadasServidor, onCerrar, soloLectura, filtros, orden, onFiltros, onOrden }: Props) {
  // Solo columnas que son datos (no columnas de acciones con render propio sin campo)
  const cols = useMemo(
    () => columns.filter((c) => data.some((r) => Object.prototype.hasOwnProperty.call(r, c.key as string))),
    [columns, data])
  const [cambios, setCambios] = useState<Map<string, any>>(new Map())
  // La búsqueda de la grilla mira todas las columnas (la de la tabla, solo algunas): por eso va aparte
  const [{ buscarGrilla: buscar }, setVista] = useVista(tabla)
  const setBuscar = (t: string) => setVista({ buscarGrilla: t })
  const { push } = useNotificationStore()
  const [sel, setSel] = useState<{ r: number; c: number }>({ r: 0, c: 0 })
  const [editando, setTexto] = useState<string | null>(null)   // texto en edición
  // Celda que se está escribiendo, por su clave: si otra persona cambia el filtro o el orden, las filas se
  // mueven pero el valor va igual a la fila donde se empezó a escribir
  const destino = useRef<{ i: number; clave: string; c: number } | null>(null)
  const [guardando, setGuardando] = useState(false)
  const [scroll, setScroll] = useState(0)
  const [alto, setAlto] = useState(600)
  const cuerpo = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)

  const numericas = useMemo(() => new Set(cols.filter(esNumerica).map((c) => String(c.key))), [cols])
  const nFiltros = Object.values(filtros).filter(filtroActivo).length
  const idxVisibles = useMemo(() => {
    const q = buscar.trim().toLowerCase()
    let idx = indicesFiltrados(data, filtros, numericas)
    if (q) idx = idx.filter((i) => cols.some((c) => String(data[i][c.key as string] ?? '').toLowerCase().includes(q)))
    return ordenar(idx, data, orden)
  }, [data, cols, buscar, filtros, orden, numericas])
  const formatoCol = (c: Column<any>) => (esNumerica(c) ? (v: any) => mostrar(c, v) : undefined)

  useEffect(() => {
    const medir = () => setAlto(cuerpo.current?.clientHeight || 600)
    medir()
    window.addEventListener('resize', medir)
    return () => window.removeEventListener('resize', medir)
  }, [])

  const ck = (r: number, c: number) => `${claves[idxVisibles[r]]}::${cols[c].key as string}`
  const setEditando = (t: string | null) => {
    if (t === null) destino.current = null
    else if (!destino.current) {
      const i = idxVisibles[sel.r]
      if (i === undefined) return
      destino.current = { i, clave: claves[i], c: sel.c }
      const otro = quienEdita(anclaDeCelda(i, sel.c))
      if (otro) push('warning', `${otro} también está cambiando esta celda: queda lo que se guarde último`)
    }
    setTexto(t)
  }
  // El filtro y el orden pueden cambiar mientras alguien edita: la selección sigue a su fila
  const filaSel = useRef<number | undefined>(undefined)
  const dibujado = useRef(idxVisibles), asentado = useRef(idxVisibles)
  dibujado.current = idxVisibles
  useEffect(() => {
    if (destino.current && claves[destino.current.i] !== destino.current.clave) {     // llegaron datos nuevos
      destino.current.i = claves.indexOf(destino.current.clave)
      if (destino.current.i < 0) {
        setEditando(null)
        push('warning', 'La fila que estabas editando ya no está en la tabla: ese cambio no se anotó.')
      }
    }
    const i = destino.current?.i ?? filaSel.current
    const r = i === undefined ? -1 : idxVisibles.indexOf(i)
    setSel((s) => ({ r: r >= 0 ? r : Math.max(0, Math.min(s.r, idxVisibles.length - 1)), c: destino.current?.c ?? s.c }))
    if (destino.current && r < 0) {        // la fila ya no se ve con el filtro nuevo: se guarda lo escrito
      fijarEn(destino.current.i, destino.current.c, editando ?? '')
      setEditando(null)
      push('info', 'Cambió el filtro y la fila que estabas editando ya no se ve: lo que escribiste quedó anotado en esa fila.')
    } else if (r >= 0 && destino.current && cuerpo.current) {
      const el = cuerpo.current, top = r * ALTO_FILA
      if (top < el.scrollTop || top + ALTO_FILA > el.scrollTop + el.clientHeight) el.scrollTop = Math.max(0, top - el.clientHeight / 2)
    }
    asentado.current = idxVisibles
  }, [idxVisibles])
  useEffect(() => { filaSel.current = idxVisibles[sel.r] }, [sel.r, idxVisibles])

  const valor = (r: number, c: number) => {
    if (idxVisibles[r] === undefined) return undefined     // el filtro se achicó y la selección todavía no se acomodó
    const k = ck(r, c)
    return cambios.has(k) ? cambios.get(k) : data[idxVisibles[r]][cols[c].key as string]
  }
  const editable = (c: number) => !soloLectura && esColumnaEditable(tabla, cols[c].key as string)

  const fijar = (r: number, c: number, texto: string) => { if (idxVisibles[r] !== undefined) fijarEn(idxVisibles[r], c, texto) }
  function fijarEn(i: number, c: number, texto: string) {
    if (!editable(c)) return
    const col = cols[c]
    let v: any = texto
    if (esNumerica(col)) {
      const n = parsearNumero(texto)
      if (Number.isNaN(n)) return            // texto inválido en columna numérica: se ignora
      v = n
    } else if (texto === '') v = null
    const k = `${claves[i]}::${col.key as string}`
    const original = data[i][col.key as string]
    setCambios((m) => {
      const n = new Map(m)
      if (v === original || (v === null && (original === '' || original === undefined))) n.delete(k)
      else n.set(k, v)
      return n
    })
  }

  const mover = (dr: number, dc: number) => {
    setSel(({ r, c }) => {
      const nr = Math.max(0, Math.min(idxVisibles.length - 1, r + dr))
      const nc = Math.max(0, Math.min(cols.length - 1, c + dc))
      const el = cuerpo.current
      if (el) {
        const top = nr * ALTO_FILA
        if (top < el.scrollTop) el.scrollTop = top
        else if (top + ALTO_FILA > el.scrollTop + el.clientHeight) el.scrollTop = top + ALTO_FILA - el.clientHeight
      }
      return { r: nr, c: nc }
    })
  }

  const confirmar = (dr = 0, dc = 0) => {
    if (editando !== null && destino.current) fijarEn(destino.current.i, destino.current.c, editando)
    setEditando(null)
    if (dr || dc) mover(dr, dc)
    cuerpo.current?.focus()
  }

  const cerrar = async () => {
    if (editando !== null && destino.current) fijarEn(destino.current.i, destino.current.c, editando)
    setGuardando(true)
    try {
      const lista = [...cambios.entries()].map(([k, valor]) => {
        const i = k.lastIndexOf('::')
        return { fila_key: k.slice(0, i), columna: k.slice(i + 2), valor }
      })
      await onCerrar(lista)
    } finally {
      setGuardando(false)
    }
  }

  const pegar = (texto: string) => {
    // Pegado de un bloque copiado de Excel (filas \n, columnas \t)
    const filas = texto.replace(/\r/g, '').replace(/\n$/, '').split('\n').map((l) => l.split('\t'))
    filas.forEach((f, dr) => f.forEach((v, dc) => {
      const r = sel.r + dr, c = sel.c + dc
      if (r < idxVisibles.length && c < cols.length) fijar(r, c, v)
    }))
  }

  const onKey = (e: React.KeyboardEvent) => {
    if (editando !== null) {
      if (e.key === 'Enter') { e.preventDefault(); confirmar(e.shiftKey ? -1 : 1, 0) }
      else if (e.key === 'Tab') { e.preventDefault(); confirmar(0, e.shiftKey ? -1 : 1) }
      else if (e.key === 'Escape') { e.preventDefault(); setEditando(null); cuerpo.current?.focus() }
      return
    }
    const nav: Record<string, [number, number]> = {
      ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1],
      Enter: [1, 0], Tab: [0, 1],
    }
    if (nav[e.key]) {
      e.preventDefault()
      const [dr, dc] = nav[e.key]
      mover(e.shiftKey && (e.key === 'Enter' || e.key === 'Tab') ? -dr : dr, e.shiftKey && e.key === 'Tab' ? -dc : dc)
    } else if (e.key === 'PageDown' || e.key === 'PageUp') {
      e.preventDefault()
      mover((e.key === 'PageDown' ? 1 : -1) * Math.floor(alto / ALTO_FILA), 0)
    } else if (e.key === 'F2' && editable(sel.c)) {
      e.preventDefault(); setEditando(paraEditar(cols[sel.c], valor(sel.r, sel.c)))
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && editable(sel.c)) {
      e.preventDefault(); fijar(sel.r, sel.c, '')
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'c') {
      navigator.clipboard?.writeText(paraEditar(cols[sel.c], valor(sel.r, sel.c)))
    } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && editable(sel.c)) {
      e.preventDefault(); setEditando(e.key)
    }
  }

  // En cada dibujo: si las filas se movieron, el campo puede haber perdido el foco
  useEffect(() => { if (editando !== null && document.activeElement !== input.current) input.current?.focus() })
  const opcionesCelda = OPCIONES_COLUMNA[tabla]?.[String(cols[sel.c]?.key)]
  useEffect(() => { cuerpo.current?.focus() }, [])

  // Lo que ven los demás: mi celda, si estoy escribiendo y las que cambié sin guardar
  function anclaDeCelda(i: number, c: number) { return `${cuerpo.current?.closest('[data-colab]')?.getAttribute('data-colab')}>${anclaCelda(tabla, i, String(cols[c].key))}` }
  useEffect(() => {
    if (idxVisibles[sel.r] === undefined || !cols[sel.c]) return marcar(null)
    const porClave = new Map<string, string[]>()
    ;[...cambios.keys()].slice(-60).forEach((k) => { const j = k.lastIndexOf('::'); porClave.set(k.slice(0, j), [...(porClave.get(k.slice(0, j)) || []), k.slice(j + 2)]) })
    const p: string[] = []
    if (porClave.size) claves.forEach((cl, i) => porClave.get(cl)?.forEach((col) => {
      const j = cols.findIndex((c) => String(c.key) === col)
      if (j >= 0) p.push(anclaDeCelda(i, j))
    }))
    marcar({ a: anclaDeCelda(idxVisibles[sel.r], sel.c), e: editando !== null, p })
  }, [sel, editando !== null, cambios, idxVisibles])
  useEffect(() => () => marcar(null), [])

  // Virtualización: solo se dibujan las filas visibles
  const desde = Math.max(0, Math.floor(scroll / ALTO_FILA) - 10)
  const hasta = Math.min(idxVisibles.length, Math.ceil((scroll + alto) / ALTO_FILA) + 10)
  const anchos = cols.map((c) => parseInt(String(c.width || '').replace('px', '')) || (esNumerica(c) ? 130 : 170))
  const anchoTotal = ANCHO_NUM + anchos.reduce((a, b) => a + b, 0)

  return (
    <div data-grilla className="fixed inset-0 z-50 bg-white flex flex-col">
      <div className="flex items-center gap-3 px-4 py-2 border-b border-oag-border bg-oag-dark text-white">
        <h2 className="font-semibold text-sm flex-1 truncate">{titulo}</h2>
        <div className="relative">
          <Search size={13} className="absolute left-2 top-2 text-oag-muted" />
          <input className="input-field !py-1 !pl-7 !text-xs w-60 text-oag-text" placeholder="Filtrar filas"
            value={buscar} onChange={(e) => setBuscar(e.target.value)} />
        </div>
        <span className="text-xs text-white/80 whitespace-nowrap">
          {cambios.size ? `${cambios.size} cambio${cambios.size > 1 ? 's' : ''} sin guardar` : 'Sin cambios'}
        </span>
        {cambios.size > 0 && (
          <button className="text-xs flex items-center gap-1 text-white/80 hover:text-white"
            onClick={() => window.confirm('¿Descartar los cambios sin guardar?') && setCambios(new Map())}>
            <RotateCcw size={12} /> Descartar
          </button>
        )}
        <button disabled={guardando} onClick={cerrar}
          className="flex items-center gap-1.5 bg-oag-accent text-oag-dark text-xs font-semibold px-3 py-1.5 rounded">
          {guardando ? <Loader size={13} className="animate-spin" /> : cambios.size ? <Save size={13} /> : <X size={13} />}
          {cambios.size ? 'Guardar y salir' : 'Salir'}
        </button>
      </div>

      {/* Barra de fórmula: muestra la celda activa */}
      <div className="flex items-center gap-2 px-4 py-1 border-b border-oag-border text-xs bg-oag-zebra">
        <span className="font-mono text-oag-muted w-40 truncate">
          {cols[sel.c]?.label} · fila {sel.r + 1}
        </span>
        <span className="flex-1 truncate">
          {idxVisibles.length ? paraEditar(cols[sel.c], valor(sel.r, sel.c)) : ''}
          {!editable(sel.c) && <span className="text-oag-muted ml-2">(no editable: es clave o se calcula sola)</span>}
        </span>
      </div>

      <div ref={cuerpo} tabIndex={0} onKeyDown={onKey}
        onPaste={(e) => { if (editando === null) { e.preventDefault(); pegar(e.clipboardData.getData('text')) } }}
        onScroll={(e) => setScroll((e.target as HTMLDivElement).scrollTop)}
        className="flex-1 overflow-auto outline-none relative text-xs">
        <div style={{ width: anchoTotal }} className="sticky top-0 z-20 flex bg-oag-dark text-white font-semibold">
          <div style={{ width: ANCHO_NUM }} className="px-1 py-1.5 border-r border-white/20 text-center">#</div>
          {cols.map((c, j) => {
            const k = String(c.key)
            return (
              <div key={k} style={{ width: anchos[j] }}
                className="px-2 py-1.5 border-r border-white/20 flex items-center gap-1.5">
                <span title={String(c.label)} className={cn('flex-1 min-w-0 whitespace-normal break-words leading-tight', !editable(j) && 'opacity-70')}>{c.label}</span>
                <FiltroColumna col={k} label={c.label} numerica={numericas.has(k)}
                  filasParaLista={() => indicesFiltrados(data, filtros, numericas, k).map((i) => data[i])}
                  filtro={filtros[k]} orden={orden} formato={formatoCol(c)}
                  onFiltro={(f) => { const n = { ...filtros }; if (f) n[k] = f; else delete n[k]; onFiltros(n) }}
                  onOrden={onOrden} />
              </div>
            )
          })}
        </div>
        <div style={{ height: idxVisibles.length * ALTO_FILA, width: anchoTotal, position: 'relative' }}>
          {Array.from({ length: hasta - desde }, (_, n) => {
            const r = desde + n
            return (
              <div key={idxVisibles[r]} className="flex absolute left-0" style={{ top: r * ALTO_FILA, height: ALTO_FILA }}>
                <div style={{ width: ANCHO_NUM }} className="px-1 border-r border-b border-oag-border bg-oag-zebra text-oag-muted text-center leading-7">{r + 1}</div>
                {cols.map((c, j) => {
                  const k = ck(r, j)
                  const activa = destino.current ? destino.current.i === idxVisibles[r] && destino.current.c === j : sel.r === r && sel.c === j
                  const pendiente = cambios.has(k)
                  const guardada = editadasServidor.get(k)
                  return (
                    <div key={j} style={{ width: anchos[j] }} data-ancla={anclaCelda(tabla, idxVisibles[r], String(c.key))}
                      title={guardada ? `Editado por ${guardada.usuario ?? '—'} · original: ${mostrar(c, guardada.valor_original) || '(vacío)'}` : undefined}
                      onMouseDown={() => { if (editando !== null) confirmar(); setSel({ r, c: j }) }}
                      onDoubleClick={() => editable(j) && setEditando(paraEditar(c, valor(r, j)))}
                      className={cn('px-2 border-r border-b border-oag-border truncate leading-7 cursor-cell',
                        esNumerica(c) && 'text-right font-mono',
                        !editable(j) && 'bg-slate-50 text-oag-muted',
                        guardada && 'bg-amber-100', pendiente && 'bg-yellow-200',
                        activa && 'outline outline-2 -outline-offset-2 outline-oag-blue')}>
                      {activa && editando !== null ? (
                        <input ref={input} value={editando} onChange={(e) => setEditando(e.target.value)}
                          onKeyDown={(e) => { e.stopPropagation(); onKey(e) }} onBlur={() => { if (dibujado.current === asentado.current) confirmar() }}
                          className={cn('w-full h-full outline-none bg-white', esNumerica(c) && 'text-right')} />
                      ) : mostrar(c, valor(r, j))}
                    </div>
                  )
                })}
              </div>
            )
          })}
        </div>
      </div>
      {editando !== null && opcionesCelda && (() => {
        const rect = input.current?.getBoundingClientRect()
        const { elegidas, detalle } = partirOpciones(editando, opcionesCelda)
        const tildar = (o: string) => setEditando(unirOpciones(
          elegidas.includes(o) ? elegidas.filter((x) => x !== o) : opcionesCelda.filter((x) => x === o || elegidas.includes(x)), detalle))
        return rect ? (
          <div className="fixed z-50 bg-white border border-oag-border rounded shadow-lg p-2 text-xs w-[420px] max-h-80 overflow-y-auto"
            style={{ top: Math.min(rect.bottom + 2, window.innerHeight - 330), left: Math.min(rect.left, window.innerWidth - 430) }}
            onMouseDown={(e) => e.preventDefault()}>
            <p className="text-oag-muted mb-1">Tildá una o más (pueden aplicar varias a la vez). Después de ":" va el detalle.</p>
            {opcionesCelda.map((o) => (
              <label key={o} className="flex items-center gap-2 py-0.5 cursor-pointer hover:bg-oag-light">
                <input type="checkbox" checked={elegidas.includes(o)} onChange={() => tildar(o)} />{o}
              </label>
            ))}
          </div>
        ) : null
      })()}
      <div className="px-4 py-1 text-xs text-oag-muted border-t border-oag-border flex gap-4">
        <span>
          {nFiltros > 0 ? `${idxVisibles.length.toLocaleString('es-AR')} de ${data.length.toLocaleString('es-AR')} filas · ${nFiltros} filtro(s)` : `${idxVisibles.length.toLocaleString('es-AR')} filas`}
          {(nFiltros > 0 || orden) && (
            <button className="ml-2 text-oag-blue hover:underline" onClick={() => { onFiltros({}); onOrden(null) }}>Quitar todos los filtros</button>
          )}
        </span>
        <span>Doble clic, F2 o escribir para editar · Enter/Tab para confirmar · Ctrl+V pega bloques desde Excel</span>
        <span className="ml-auto"><span className="inline-block w-3 h-3 bg-yellow-200 align-middle mr-1" />sin guardar
          <span className="inline-block w-3 h-3 bg-amber-100 align-middle ml-3 mr-1" />editado antes</span>
      </div>
    </div>
  )
}
