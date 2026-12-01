import React, { useEffect, useMemo, useState } from 'react'
import { ChevronUp, ChevronDown, ChevronsUpDown, ChevronLeft, ChevronRight, Search, FileSpreadsheet, Maximize2, Loader } from 'lucide-react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { cn, formatUSD, formatNumber, downloadBlob } from '../../lib/utils'
import { tablasAPI } from '../../lib/api'
import { clavesFilas, TITULOS_TABLA } from '../../lib/tablas'
import { useNotificationStore } from '../../store'
import GrillaEditable from './GrillaEditable'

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
}: DataTableProps<T>) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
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
          push('warning', `Volvé a correr ${r.data.afecta.map((p: number) => `Paso ${p}`).join(', ')} para que tomen estos cambios`)
        }
        await qc.invalidateQueries()
      } catch (e: any) {
        push('error', e.response?.data?.detail || 'No se pudieron guardar los cambios')
        return   // la grilla queda abierta para no perder lo editado
      }
    }
    setGrilla(false)
  }
  const [search, setSearch] = useState('')
  const [sortKey, setSortKey] = useState<string | null>(null)
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc')
  const [page, setPage] = useState(0)

  const handleSort = (key: string) => {
    if (sortKey === key) {
      setSortDir(sortDir === 'asc' ? 'desc' : 'asc')
    } else {
      setSortKey(key)
      setSortDir('asc')
    }
  }

  const filtered = useMemo(() => {
    let rows = data
    if (search && searchKeys.length > 0) {
      const q = search.toLowerCase()
      rows = data.filter((row) =>
        searchKeys.some((k) => String(row[k] ?? '').toLowerCase().includes(q))
      )
    }
    if (sortKey) {
      rows = [...rows].sort((a, b) => {
        const av = a[sortKey]
        const bv = b[sortKey]
        if (typeof av === 'number' && typeof bv === 'number') {
          return sortDir === 'asc' ? av - bv : bv - av
        }
        return sortDir === 'asc'
          ? String(av ?? '').localeCompare(String(bv ?? ''))
          : String(bv ?? '').localeCompare(String(av ?? ''))
      })
    }
    return rows
    // searchKeys suele venir como literal nuevo en cada render: se compara por contenido
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, search, sortKey, sortDir, searchKeys.join('|')])

  // Volver a la primera página cuando cambia el filtro, el orden o los datos
  useEffect(() => setPage(0), [data, search, sortKey, sortDir])

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize))
  const currentPage = Math.min(page, totalPages - 1)
  const offset = currentPage * pageSize
  const visibles = filtered.slice(offset, offset + pageSize)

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
          claves={claves} editadasServidor={editadas} onCerrar={guardarGrilla} />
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
            <Maximize2 size={12} /> Pantalla completa / editar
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
            onChange={(e) => setSearch(e.target.value)}
            className="input-field pl-8 py-1.5 text-xs"
          />
        </div>
      )}
      <div className="overflow-auto border border-oag-border rounded" style={{ maxHeight }}>
        <table className="w-full border-collapse text-xs">
          <thead className="sticky top-0 z-10">
            <tr>
              {columns.map((col) => (
                <th
                  key={String(col.key)}
                  className="table-header text-left whitespace-nowrap cursor-pointer select-none"
                  style={{ width: col.width }}
                  onClick={() => handleSort(String(col.key))}
                >
                  <div className={cn('flex items-center gap-1', col.align === 'right' && 'justify-end')}>
                    {col.label}
                    {sortKey === String(col.key) ? (
                      sortDir === 'asc' ? <ChevronUp size={10} /> : <ChevronDown size={10} />
                    ) : (
                      <ChevronsUpDown size={10} className="opacity-40" />
                    )}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="table-cell text-center text-oag-muted py-8">
                  {emptyMessage}
                </td>
              </tr>
            ) : (
              visibles.map((row, j) => {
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
              onClick={() => setPage(currentPage - 1)}
              disabled={currentPage === 0}
              title="Página anterior"
            >
              <ChevronLeft size={14} />
            </button>
            <span>
              Página {currentPage + 1} de {totalPages.toLocaleString('es-AR')}
              {' '}({(offset + 1).toLocaleString('es-AR')}–
              {Math.min(offset + pageSize, filtered.length).toLocaleString('es-AR')})
            </span>
            <button
              type="button"
              className="p-1 rounded hover:bg-oag-zebra disabled:opacity-30"
              onClick={() => setPage(currentPage + 1)}
              disabled={currentPage >= totalPages - 1}
              title="Página siguiente"
            >
              <ChevronRight size={14} />
            </button>
          </div>
        ) : <span />}
        <p>
          {filtered.length.toLocaleString('es-AR')} {filtered.length === 1 ? 'registro' : 'registros'}
          {search && data.length !== filtered.length && ` de ${data.length.toLocaleString('es-AR')}`}
        </p>
      </div>
    </div>
  )
}
