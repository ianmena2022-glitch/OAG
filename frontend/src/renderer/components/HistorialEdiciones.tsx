import React, { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { X, Loader, History, Camera, Undo2 } from 'lucide-react'
import { tablasAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn, formatDate } from '../lib/utils'
import { clavesFilas } from '../lib/tablas'
import DataTable from './DataTable'

const fmt = (v: any) => (v === null || v === undefined || v === '' ? '(vacío)' : typeof v === 'number' ? v.toLocaleString('es-AR') : String(v))

function Snapshot({ expId, edicion, cerrar }: { expId: number; edicion: any; cerrar: () => void }) {
  const { data, isLoading } = useQuery<any>({
    queryKey: ['snapshot', expId, edicion.snapshot_id],
    queryFn: () => tablasAPI.snapshot(expId, edicion.snapshot_id).then((r) => r.data),
  })
  // La fila editada va primera y resaltada
  const filas = useMemo(() => {
    if (!data) return []
    const claves = clavesFilas(data.filas, data.tabla)
    const i = claves.indexOf(edicion.fila_key)
    const marcadas = data.filas.map((f: any, n: number) => ({ ...f, __editada: n === i }))
    return i >= 0 ? [marcadas[i], ...marcadas.filter((_: any, n: number) => n !== i)] : marcadas
  }, [data, edicion.fila_key])
  const cols = useMemo(() => (data?.filas?.[0] ? Object.keys(data.filas[0]) : []).map((k) => ({
    key: k, label: k,
    render: (v: any, row: any) => {
      const txt = v === null || v === undefined ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v)
      if (row.__editada && k === edicion.columna) {
        return (
          <span className="whitespace-nowrap">
            <span className="line-through text-red-700">{txt}</span>
            <span className="mx-1 text-oag-muted">→</span>
            <span className="font-bold text-green-700">{fmt(edicion.valor_nuevo)}</span>
          </span>
        )
      }
      return <span>{txt}</span>
    },
  })), [data, edicion.columna])

  return (
    <div className="fixed inset-0 bg-black/40 z-[60] flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[92vw] h-[85vh] flex flex-col p-5" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between mb-3">
          <div>
            <h3 className="font-semibold text-sm flex items-center gap-2"><Camera size={15} />Así estaba la tabla antes del cambio</h3>
            <p className="text-xs text-oag-muted mt-0.5">
              {edicion.tabla_titulo} · {formatDate(edicion.created_at)} · {edicion.usuario} · fila resaltada arriba:
              <b> {edicion.columna}</b> pasó de <b>{fmt(edicion.valor_anterior)}</b> a <b>{fmt(edicion.valor_nuevo)}</b>
            </p>
          </div>
          <button onClick={cerrar}><X size={18} className="text-oag-muted" /></button>
        </div>
        {isLoading ? <Loader className="animate-spin text-oag-muted" /> : (
          <DataTable columns={cols} data={filas} searchable searchKeys={cols.map((c) => c.key)} maxHeight="calc(85vh - 160px)"
            rowClassName={(r: any) => (r.__editada ? '!bg-yellow-100' : '')} />
        )}
      </div>
    </div>
  )
}

export default function HistorialEdiciones({ expId, cerrar }: { expId: number; cerrar: () => void }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [snap, setSnap] = useState<any>(null)
  const [revirtiendo, setRevirtiendo] = useState<number | null>(null)
  const { data = [], isLoading } = useQuery<any[]>({
    queryKey: ['historial-ediciones', expId], queryFn: () => tablasAPI.log(expId).then((r) => r.data),
  })

  const revertir = async (e: any) => {
    if (!window.confirm(`¿Volver "${e.columna}" de ${e.fila_desc} a su valor original (${fmt(e.valor_original)})?`)) return
    setRevirtiendo(e.id)
    try {
      await tablasAPI.revertir(expId, e.id)
      push('success', 'Valor original restaurado')
      await qc.invalidateQueries()
    } catch (err: any) {
      push('error', err.response?.data?.detail || 'No se pudo revertir')
    } finally {
      setRevirtiendo(null)
    }
  }

  const estado = (e: any) =>
    e.revertida ? <span className="text-xs text-oag-muted">revertida</span>
      : e.activa ? <span className="text-xs text-green-700 font-medium">vigente</span>
        : <span className="text-xs text-oag-muted">reemplazada</span>

  return (
    <div className="fixed inset-0 bg-black/30 z-50 flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[1000px] max-w-[95vw] max-h-[85vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-oag-border">
          <h3 className="font-semibold text-sm flex items-center gap-2"><History size={15} />Historial de ediciones manuales</h3>
          <button onClick={cerrar}><X size={16} className="text-oag-muted" /></button>
        </div>
        <div className="overflow-y-auto flex-1">
          {isLoading ? <Loader className="animate-spin text-oag-muted m-6" /> : !data.length ? (
            <p className="text-sm text-oag-muted text-center py-12">Todavía no se editó ninguna tabla de este distribuidor.</p>
          ) : (
            <table className="w-full text-xs">
              <thead className="bg-oag-zebra text-oag-muted text-left sticky top-0">
                <tr>
                  <th className="px-3 py-2">Fecha</th><th className="px-3 py-2">Usuario</th><th className="px-3 py-2">Paso / tabla</th>
                  <th className="px-3 py-2">Fila</th><th className="px-3 py-2">Columna</th><th className="px-3 py-2">Cambio</th>
                  <th className="px-3 py-2">Estado</th><th />
                </tr>
              </thead>
              <tbody>
                {data.map((e) => (
                  <tr key={e.id} className="border-t border-oag-border align-top">
                    <td className="px-3 py-2 whitespace-nowrap">{formatDate(e.created_at)}<br />
                      <span className="text-oag-muted">{new Date(e.created_at + 'Z').toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })}</span></td>
                    <td className="px-3 py-2">{e.usuario ?? '—'}</td>
                    <td className="px-3 py-2">{e.tabla_titulo}</td>
                    <td className="px-3 py-2 max-w-[220px]">{e.fila_desc}</td>
                    <td className="px-3 py-2 font-medium">{e.columna}</td>
                    <td className="px-3 py-2">
                      <span className="line-through text-oag-muted">{fmt(e.valor_anterior)}</span> → <b>{fmt(e.valor_nuevo)}</b>
                      {e.valor_original !== e.valor_anterior && <div className="text-oag-muted">original: {fmt(e.valor_original)}</div>}
                    </td>
                    <td className="px-3 py-2">{estado(e)}</td>
                    <td className="px-3 py-2 whitespace-nowrap text-right">
                      {e.snapshot_id && (
                        <button title="Ver la tabla como estaba antes" onClick={() => setSnap(e)} className="mr-2 text-oag-blue hover:underline inline-flex items-center gap-1">
                          <Camera size={12} />Ver tabla
                        </button>
                      )}
                      {e.activa && (
                        <button title="Volver al valor original" disabled={revirtiendo === e.id} onClick={() => revertir(e)}
                          className="text-red-700 hover:underline inline-flex items-center gap-1">
                          {revirtiendo === e.id ? <Loader size={12} className="animate-spin" /> : <Undo2 size={12} />}Revertir
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
      {snap && <Snapshot expId={expId} edicion={snap} cerrar={() => setSnap(null)} />}
    </div>
  )
}
