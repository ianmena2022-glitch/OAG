import { PASO_LABELS } from '../../lib/utils'
import React, { useDeferredValue, useMemo, useState } from 'react'
import { ChevronLeft, ChevronRight, Search, FileSpreadsheet, Maximize2, Loader } from 'lucide-react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { cn, formatUSD, formatNumber, downloadBlob } from '../../lib/utils'
import { tablasAPI } from '../../lib/api'
import { clavesFilas, TITULOS_TABLA } from '../../lib/tablas'
import { useNotificationStore } from '../../store'
import GrillaEditable from './GrillaEditable'
import { useSoloLectura } from '../../lib/soloLectura'
import FiltroColumna from './FiltroColumna'
import { filtroActivo, indicesFiltrados, ordenar } from '../../lib/filtros'
import { useVista } from '../../lib/sala'
import { anclaCelda } from '../../lib/anclas'

export interface Column<T> {
  key: keyof T | string
  label: string
  type?: 'text' | 'usd' | 'number' | 'date' | 'badge' | 'percent'
  align?: 'left' | 'right' | 'center'
  width?: string
  render?: (value: any, row: T) => React.ReactNode
}

interface DataTableProps<T> {
  columns: Column<T>[]
  data: T[]
  searchable?: boolean
  searchKeys?: string[]
  maxHeight?: string
  emptyMessage?: string
  rowClassName?: (row: T, index: number) => string
  /** Filas por página. Dibujar decenas de miles de filas congela la app (LUJAN: 111k). */
  pageSize?: number
  /** Tabla de resultados del expediente: habilita "Abrir en Excel" y la
   *  edición en pantalla completa (con registro de cambios). */
  editable?: { expId: number; tabla: string; ds: string }
  /** Nombre de la tabla dentro del distribuidor si no es editable: comparte la vista con los demás. */
  vista?: string
}

export default function DataTable<T extends Record<string, any>>({
  columns,
  data,
  searchable = false,
  searchKeys = [],
  maxHeight = '400px',
  emptyMessage = 'Sin datos para mostrar',
  rowClassName,
  pageSize = 200,
  editable,
  vista,
}: DataTableProps<T>) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const soloLectura = useSoloLectura()
  const [grilla, setGrilla] = useState(false)
  const [exportando, setExportando] = useState(false)
  const claves = useMemo(() => (editable ? clavesFilas(data, editable.tabla) : []), [data, editable?.tabla])
  const claveDe = useMemo(() => {
    const m = new Map<any, string>()
    data.forEach((r, i) => m.set(r, claves[i]))
    return m
  }, [data, claves])
  const { data: edicionesSrv = [] } = useQuery<any[]>({
    queryKey: ['tabla-ediciones', editable?.expId, editable?.tabla],
    queryFn: () => tablasAPI.ediciones(editable!.expId, editable!.tabla).then((r) => r.data),
    enabled: !!editable,
  })
  const editadas = useMemo(() => {
    const m = new Map<string, any>()
    edicionesSrv.forEach((e) => m.set(`${e.fila_key}::${e.columna}`, e))
    return m
  }, [edicionesSrv])
  const titulo = editable ? TITULOS_TABLA[editable.tabla] || editable.tabla : ''

  const abrirExcel = async () => {
    if (!editable) return
    setExportando(true)
    try {
      const cols = columns
        .filter((c) => data.some((r) => Object.prototype.hasOwnProperty.call(r, c.key as string)))
        .map((c) => ({ key: String(c.key), label: c.label, type: c.type }))
      const r = await tablasAPI.excel(editable.expId, editable.tabla, cols)
      const nombre = `${titulo}.xlsx`
      const el = (window as any).electron
      if (el?.abrirExcel) {
        const ruta = await el.abrirExcel(editable.ds, nombre, r.data)
        push('success', `Guardado en ${ruta}`)
      } else {
        downloadBlob(new Blob([r.data]), nombre)
      }
    } catch (e: any) {
      push('error', e?.message || 'No se pudo generar el Excel')
    } finally {
      setExportando(false)
    }
  }

  const guardarGrilla = async (cambios: { fila_key: string; columna: string; valor: any }[]) => {
    if (cambios.length && editable) {
      try {
        const r = await tablasAPI.guardar(editable.expId, editable.tabla, cambios)
        push('success', `${r.data.guardados} cambio(s) guardado(s)`)
        if (r.data.afecta?.length) {
          push('warning', `Volvé a correr ${r.data.afecta.map((p: number) => `${PASO_LABELS[p] ?? p}`).join(', ')} para que tomen estos cambios`)
        }
        await qc.invalidateQueries()
      } catch (e: any) {
        push('error', e.response?.data?.detail || 'No se pudieron guardar los cambios')
        return   // la grilla queda abierta para no perder lo editado
      }
    }
    setGrilla(false)
  }
  // Dentro de un distribuidor, los filtros, el orden, la búsqueda y la página son los mismos para todos (lib/sala.ts)
  const tabla = editable?.tabla ?? vista
  const [{ filtros, orden, buscar: search, pagina: page }, setVista] = useVista(tabla)
  const buscado = useDeferredValue(search)   // se puede seguir escribiendo mientras filtra
  const numericas = useMemo(
    () => new Set(columns.filter((c) => c.type === 'usd' || c.type === 'number' || c.type === 'percent').map((c) => String(c.key))),
    [columns])
  const conDatos = useMemo(
    () => new Set(columns.map((c) => String(c.key)).filter((k) => data.some((r) => Object.prototype.hasOwnProperty.call(r, k)))),
    [columns, data])
  const nFiltros = Object.values(filtros).filter(filtroActivo).length
  const setFiltroCol = (k: string, f?: any) => {
    const n = { ...filtros }
    if (f) n[k] = f; else delete n[k]
    setVista({ filtros: n, pagina: 0 })
  }
  const setOrden = (o: typeof orden) => setVista({ orden: o, pagina: 0 })

  // Posiciones dentro de `data` de las filas que pasan los filtros, ya ordenadas
  const filtradas = useMemo(() => {
    let idx = indicesFiltrados(data, filtros, numericas)
    if (buscado && searchKeys.length > 0) {
      const q = buscado.toLowerCase()
      idx = idx.filter((i) => searchKeys.some((k) => String(data[i][k] ?? '').toLowerCase().includes(q)))
    }
    return ordenar(idx, data, orden)
    // searchKeys suele venir como literal nuevo en cada render: se compara por contenido
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, buscado, filtros, orden, numericas, searchKeys.join('|')])

  const formatoCol = (c: Column<T>) =>
    c.type === 'usd' ? (v: any) => formatUSD(v) : c.type === 'number' ? (v: any) => formatNumber(v)
      : c.type === 'percent' ? (v: any) => `${Number(v).toFixed(1)}%` : undefined

  const totalPages = Math.max(1, Math.ceil(filtradas.length / pageSize))
  const currentPage = Math.min(page, totalPages - 1)
  const offset = currentPage * pageSize
  const visibles = filtradas.slice(offset, offset + pageSize)

  const renderCell = (col: Column<T>, row: T) => {
    const val = row[col.key as string]
    if (col.render) return col.render(val, row)
    switch (col.type) {
      case 'usd':
        return <span className="font-mono">{formatUSD(val)}</span>
      case 'number':
        return <span className="font-mono">{formatNumber(val)}</span>
      case 'percent':
        return <span className="font-mono">{val != null ? `${Number(val).toFixed(1)}%` : '—'}</span>
      case 'badge':
        if (val === 'SI' || val === 'OK') return <span className="badge-ok">{val}</span>
        if (val === 'NO' || val === 'DIFERENCIA') return <span className="badge-error">{val}</span>
        if (val === 'SOLO_ARCA' || val === 'SOLO_GESTION' || val === 'SOLO_CRM')
          return <span className="badge-warning">{val}</span>
        return <span className="badge-warning">{val}</span>
      default:
        return val != null ? String(val) : '—'
    }
  }

  return (
    <div className="flex flex-col gap-2">
      {grilla && editable && (
        <GrillaEditable titulo={titulo} tabla={editable.tabla} columns={columns as any} data={data}
          claves={claves} editadasServidor={editadas} filtros={filtros} orden={orden}
          onFiltros={(f) => setVista({ filtros: f, pagina: 0 })} onOrden={setOrden} onCerrar={guardarGrilla} soloLectura={!!soloLectura} />
      )}
      {editable && (
        <div className="flex items-center justify-end gap-2 -mb-1">
          {edicionesSrv.length > 0 && (
            <span className="text-xs text-amber-700 mr-auto">{edicionesSrv.length} celda(s) editada(s) a mano</span>
          )}
          <button type="button" onClick={abrirExcel} disabled={exportando}
            className="flex items-center gap-1 text-xs px-2 py-1 rounded border border-oag-border hover:bg-oag-zebra text-oag-text">
            {exportando ? <Loader size={12} className="animate-spin" /> : <FileSpreadsheet size={12} className="text-green-700" />}
            Abrir en Excel
          </button>
          <button type="button" onClick={() => setGrilla(true)} disabled={!data.length}
            className="flex items-center gap-1 text-xs px-2 py-1 rounded border border-oag-border hover:bg-oag-zebra text-oag-text">
            <Maximize2 size={12} /> {soloLectura ? 'Pantalla completa' : 'Pantalla completa / editar'}
          </button>
        </div>
      )}
      {searchable && (
        <div className="relative">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-oag-muted" />
          <input
            type="text"
            placeholder="Buscar..."
            value={search}
            onChange={(e) => setVista({ buscar: e.target.value, pagina: 0 })}
            className="input-field pl-8 py-1.5 text-xs"
          />
        </div>
      )}
      {(nFiltros > 0 || orden) && (
        <div className="flex items-center gap-3 text-xs text-oag-muted -mb-1">
          <span>
            {nFiltros > 0 && <>Mostrando {filtradas.length.toLocaleString('es-AR')} de {data.length.toLocaleString('es-AR')} filas · {nFiltros} filtro(s)</>}
          </span>
          <button type="button" className="text-oag-blue hover:underline" onClick={() => setVista({ filtros: {}, orden: null, pagina: 0 })}>
            Quitar todos los filtros
          </button>
        </div>
      )}
      <div className="overflow-auto border border-oag-border rounded" style={{ maxHeight }}>
        <table className="w-full border-collapse text-xs">
          <thead className="sticky top-0 z-10">
            <tr>
              {columns.map((col) => {
                const k = String(col.key)
                return (
                <th
                  key={k}
                  className={cn('table-header text-center select-none', String(col.label).length > 20 ? 'whitespace-normal leading-tight' : 'whitespace-nowrap')}
                  style={{ width: col.width, minWidth: String(col.label).length > 20 ? col.width : undefined }}
                >
                  <div className="flex items-center justify-center gap-1.5">
                    <span className={cn(conDatos.has(k) && 'cursor-pointer hover:underline')} title={conDatos.has(k) ? 'Tocá para ordenar' : undefined}
                      onClick={() => conDatos.has(k) && setOrden(orden?.col !== k ? { col: k, dir: 'asc' } : orden.dir === 'asc' ? { col: k, dir: 'desc' } : null)}>
                      {col.label}{orden?.col === k && <span className="ml-0.5">{orden.dir === 'asc' ? '▲' : '▼'}</span>}
                    </span>
                    {conDatos.has(k) && (
                      <FiltroColumna col={k} label={col.label} numerica={numericas.has(k)}
                        filasParaLista={() => indicesFiltrados(data, filtros, numericas, k).map((i) => data[i])}
                        filtro={filtros[k]} orden={orden} formato={formatoCol(col)}
                        onFiltro={(f) => setFiltroCol(k, f)} onOrden={setOrden} />
                    )}
                  </div>
                </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {filtradas.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="table-cell text-center text-oag-muted py-8">
                  {emptyMessage}
                </td>
              </tr>
            ) : (
              visibles.map((n, j) => {
                const row = data[n]
                const i = offset + j
                return (
                <tr
                  key={i}
                  className={cn(
                    'hover:bg-blue-50/40 transition-colors',
                    i % 2 === 0 ? 'bg-white' : 'bg-oag-zebra',
                    rowClassName?.(row, i)
                  )}
                >
                  {columns.map((col) => {
                    const ed = editable ? editadas.get(`${claveDe.get(row)}::${String(col.key)}`) : undefined
                    return (
                    <td
                      key={String(col.key)}
                      data-ancla={tabla && anclaCelda(tabla, n, String(col.key))}
                      title={ed ? `Editado por ${ed.usuario ?? '—'} · original: ${ed.valor_original ?? '(vacío)'}` : undefined}
                      className={cn(
                        'table-cell',
                        ed && '!bg-amber-100',
                        col.align === 'right' && 'text-right',
                        col.align === 'center' && 'text-center'
                      )}
                    >
                      {renderCell(col, row)}
                    </td>
                    )
                  })}
                </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between gap-2 text-xs text-oag-muted">
        {totalPages > 1 ? (
          <div className="flex items-center gap-1">
            <button
              type="button"
              className="p-1 rounded hover:bg-oag-zebra disabled:opacity-30"
              onClick={() => setVista({ pagina: currentPage - 1 })}
              disabled={currentPage === 0}
              title="Página anterior"
            >
              <ChevronLeft size={14} />
            </button>
            <span>
              Página {currentPage + 1} de {totalPages.toLocaleString('es-AR')}
              {' '}({(offset + 1).toLocaleString('es-AR')}–
              {Math.min(offset + pageSize, filtradas.length).toLocaleString('es-AR')})
            </span>
            <button
              type="button"
              className="p-1 rounded hover:bg-oag-zebra disabled:opacity-30"
              onClick={() => setVista({ pagina: currentPage + 1 })}
              disabled={currentPage >= totalPages - 1}
              title="Página siguiente"
            >
              <ChevronRight size={14} />
            </button>
          </div>
        ) : <span />}
        <p>
          {filtradas.length.toLocaleString('es-AR')} {filtradas.length === 1 ? 'registro' : 'registros'}
          {search && data.length !== filtradas.length && ` de ${data.length.toLocaleString('es-AR')}`}
        </p>
      </div>
    </div>
  )
}
