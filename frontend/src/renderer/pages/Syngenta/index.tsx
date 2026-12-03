import React, { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Loader, Download, Search } from 'lucide-react'
import { portalAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'
import { downloadBlob, formatDate } from '../../lib/utils'

const COLORES: Record<string, string> = {
  CONTACTADO: '#cbd5e1', BAJADA_PROGRAMADA: '#7dd3fc', BAJADA_PENDIENTE: '#0ea5e9', EN_PROCESO: '#17E8C4',
  EN_SUPERVISION: '#fbbf24', PENDIENTE_CIERRE: '#fb923c', PENDIENTE_VALIDACION: '#a78bfa', REPORTADO: '#16a34a',
}

/** Dashboard de Syngenta: estado de cada DS, observaciones y lo que el equipo le publicó.
 *  Es lo único que ve la cuenta de Syngenta; el equipo lo ve igual, para saber qué le llega. */
export default function SyngentaPage() {
  const { push } = useNotificationStore()
  const { data, isLoading, isError } =useQuery<any>({ queryKey: ['portal-syngenta'], queryFn: () => portalAPI.syngenta().then((r) => r.data), refetchInterval: 120_000 })
  const [q, setQ] = useState('')
  const [estado, setEstado] = useState('')
  const ds: any[] = data?.distribuidores || []
  const cuenta = (c: string) => ds.filter((d) => d.estado === c).length
  const lista = useMemo(() => ds.filter((d) => (!estado || d.estado === estado) &&
    (!q || `${d.ds} ${d.cuit}`.toLowerCase().includes(q.toLowerCase()))), [ds, q, estado])

  const bajar = async (a: any) => {
    try { const r = await portalAPI.archivo(a.url); downloadBlob(r.data, a.nombre) } catch { push('error', 'No se pudo descargar el archivo') }
  }

  if (isLoading) return <Loader className="animate-spin text-oag-muted" />
  if (isError) return <p className="text-sm text-red-600">No se pudo cargar el dashboard. Probá de nuevo en un rato.</p>
  return (
    <div className="space-y-4 max-w-5xl">
      <div className="grid grid-cols-4 gap-3">
        {[['Distribuidores', ds.length], ['En proceso', cuenta('EN_PROCESO') + cuenta('EN_SUPERVISION')],
          ['En cierre / validación', cuenta('PENDIENTE_CIERRE') + cuenta('PENDIENTE_VALIDACION')], ['Reportados', cuenta('REPORTADO')]].map(([l, v]) => (
          <div key={l as string} className="card p-3"><div className="text-xl font-bold text-oag-dark">{v}</div><div className="text-xs text-oag-muted">{l}</div></div>
        ))}
      </div>
      <div className="flex h-3 rounded overflow-hidden bg-oag-border">
        {(data?.estados || []).filter((e: any) => cuenta(e.codigo)).map((e: any) => (
          <span key={e.codigo} title={`${e.nombre}: ${cuenta(e.codigo)}`} style={{ width: `${100 * cuenta(e.codigo) / (ds.length || 1)}%`, background: COLORES[e.codigo] }} />
        ))}
      </div>
      <div className="flex gap-2">
        <div className="relative flex-1"><Search size={13} className="absolute left-2.5 top-2.5 text-oag-muted" />
          <input className="input-field pl-8" placeholder="Buscar distribuidor o CUIT" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <select className="input-field w-64" value={estado} onChange={(e) => setEstado(e.target.value)}>
          <option value="">Todos los estados</option>
          {(data?.estados || []).map((e: any) => <option key={e.codigo} value={e.codigo}>{e.nombre} ({cuenta(e.codigo)})</option>)}
        </select>
      </div>
      {!lista.length && <p className="text-xs text-oag-muted">No hay distribuidores con ese filtro.</p>}
      {lista.map((d) => (
        <div key={d.id} className="card p-4">
          <div className="flex items-center gap-3">
            <h3 className="text-sm font-semibold flex-1">{d.ds} <span className="text-oag-muted font-normal">{d.anio}</span></h3>
            <span className="text-xs px-2 py-0.5 rounded-full bg-oag-light font-medium" style={{ borderLeft: `4px solid ${COLORES[d.estado] || '#ccc'}` }}>{d.estado_nombre}</span>
            <div className="flex items-center gap-2 w-40 text-xs text-oag-muted">
              <div className="flex-1 h-1.5 bg-oag-border rounded overflow-hidden"><div className="h-full bg-oag-teal" style={{ width: `${d.avance}%` }} /></div>{d.avance}%
            </div>
          </div>
          {d.observaciones && <p className="text-xs mt-2 border-l-2 border-oag-teal pl-2 whitespace-pre-wrap">{d.observaciones}</p>}
          {d.publicaciones.length ? (
            <div className="mt-2 border-t border-oag-border pt-2 space-y-2">
              {d.publicaciones.map((p: any) => (
                <div key={p.id} className="text-xs">
                  <b>{p.tipo === 'informe_final' && <span className="text-green-700 mr-1">INFORME FINAL ·</span>}{p.titulo}</b>
                  <span className="text-oag-muted"> · {formatDate(p.fecha)}{p.autor ? ` · ${p.autor}` : ''}</span>
                  {p.texto && <div className="whitespace-pre-wrap mt-0.5">{p.texto}</div>}
                  <div className="flex flex-wrap gap-3 mt-0.5">
                    {p.archivos.map((a: any) => (
                      <button key={a.url} className="text-oag-dark underline flex items-center gap-1" onClick={() => bajar(a)}><Download size={11} />{a.nombre}</button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : <p className="text-xs text-oag-muted mt-2">Sin actualizaciones publicadas todavía.</p>}
        </div>
      ))}
    </div>
  )
}
