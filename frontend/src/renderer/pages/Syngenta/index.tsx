import React, { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Loader, Download, Search, FileCheck, ChevronDown, ChevronRight } from 'lucide-react'
import { portalAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'
import { downloadBlob, formatDate, cn, nombreEstado, formatCUIT } from '../../lib/utils'
import DataTable, { Column } from '../../components/DataTable'

/** CSV que abre Excel en castellano (separador ; y BOM para los acentos). */
function csv(filas: any[][]): Blob {
  const cel = (v: any) => `"${String(v ?? '').replace(/"/g, '""')}"`
  return new Blob(['\ufeff' + filas.map((f) => f.map(cel).join(';')).join('\r\n')], { type: 'text/csv;charset=utf-8' })
}

export function csvDistribuidores(ds: any[], estados: any[]): Blob {
  const nombre = (c: string) => nombreEstado(estados.find((e) => e.codigo === c)?.nombre ?? c)
  const filas: any[][] = [['DISTRIBUIDOR', 'CUIT', 'AÑO', 'ESTADO', 'FECHA DEL ESTADO', 'DÍAS EN EL ESTADO', 'COMENTARIO DEL ESTADO', 'OBSERVACIONES', 'PUBLICACIONES']]
  ds.forEach((d) => filas.push([d.ds, formatCUIT(d.cuit), d.anio, nombre(d.estado), d.estado_desde ? formatDate(d.estado_desde) : '', d.dias_en_estado ?? '',
    d.comentario_estado, d.observaciones, d.publicaciones.length]))
  return csv(filas)
}

/** Repositorio de informes publicados (IPSS o informe final): ordenable por distribuidor o fecha, y exportable. */
function Repositorio({ titulo, informes, bajar }: { titulo: string; informes: any[]; bajar: (a: any) => void }) {
  const filas = informes.map((p) => ({ ds: p.d.ds, anio: p.d.anio, fecha: p.fecha, archivos: p.archivos }))
  const cols: Column<any>[] = [
    { key: 'ds', label: 'Distribuidor', width: '260px' },
    { key: 'anio', label: 'Año', width: '70px', align: 'center' },
    { key: 'fecha', label: 'Fecha de informe', type: 'date', width: '130px', align: 'center' },
    { key: 'archivos', label: 'Archivos', render: (v: any[]) => (
      <div className="flex flex-wrap gap-3">{(v || []).map((a) => (
        <button key={a.url} className="text-oag-dark underline flex items-center gap-1" onClick={() => bajar(a)}><Download size={11} />{a.nombre}</button>))}</div>) },
  ]
  const exportar = () => downloadBlob(csv([['DISTRIBUIDOR', 'AÑO', 'FECHA DE INFORME', 'ARCHIVOS'],
    ...filas.map((f) => [f.ds, f.anio, formatDate(f.fecha), f.archivos.map((a: any) => a.nombre).join(', ')])]), `${titulo}.csv`)
  return (
    <div className="card p-4">
      <div className="flex items-center mb-2">
        <p className="text-sm font-semibold flex items-center gap-1.5 flex-1 justify-center uppercase"><FileCheck size={14} /> {titulo} ({filas.length})</p>
        <button className="btn-secondary !text-xs flex items-center gap-1" disabled={!filas.length} onClick={exportar}><Download size={12} /> DESCARGAR DETALLE</button>
      </div>
      <DataTable columns={cols} data={filas} maxHeight="320px" emptyMessage="Todavía no hay informes publicados." />
    </div>
  )
}

/** Dashboard de Syngenta: cuadros por estado (desplegables con sus DS), descarga
 *  a Excel e informes publicados. Es lo único que ve la cuenta de Syngenta; el
 *  equipo lo ve igual, para saber qué le llega. */
export default function SyngentaPage() {
  const { push } = useNotificationStore()
  const { data, isLoading, isError } = useQuery<any>({ queryKey: ['portal-syngenta'], queryFn: () => portalAPI.syngenta().then((r) => r.data), refetchInterval: 120_000 })
  const [q, setQ] = useState('')
  const [abierto, setAbierto] = useState<string | null>(null)
  const ds: any[] = data?.distribuidores || []
  const estados: any[] = data?.estados || []
  const coincide = (d: any) => !q || `${d.ds} ${d.cuit}`.toLowerCase().includes(q.toLowerCase())
  const informes = useMemo(() => ds.flatMap((d) => d.publicaciones.filter((p: any) => p.tipo === 'informe_final' || p.tipo === 'ipss').map((p: any) => ({ ...p, d })))
    .sort((a, b) => String(b.fecha).localeCompare(String(a.fecha))), [ds])
  const ipss = informes.filter((p: any) => p.tipo === 'ipss')
  const finales = informes.filter((p: any) => p.tipo === 'informe_final')

  const bajar = async (a: any) => {
    try { const r = await portalAPI.archivo(a.url); downloadBlob(r.data, a.nombre) } catch { push('error', 'No se pudo descargar el archivo') }
  }

  if (isLoading) return <Loader className="animate-spin text-oag-muted" />
  if (isError) return <p className="text-sm text-red-600">No se pudo cargar el dashboard. Probá de nuevo en un rato.</p>
  return (
    <div className="space-y-4 max-w-5xl">
      <div className="flex gap-2 items-center">
        <div className="relative flex-1"><Search size={13} className="absolute left-2.5 top-2.5 text-oag-muted" />
          <input className="input-field pl-8" placeholder="Buscar distribuidor o CUIT" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <button className="btn-secondary flex items-center gap-1.5" onClick={() => downloadBlob(csvDistribuidores(ds.filter(coincide), estados), 'Portal Syngenta.csv')}>
          <Download size={13} /> DESCARGAR STATUS
        </button>
      </div>

      {/* Un cuadro por estado; al tocarlo despliega sus distribuidores */}
      <div className="grid grid-cols-4 xl:grid-cols-6 gap-2">
        {estados.map((e) => (
          <button key={e.codigo} onClick={() => setAbierto(abierto === e.codigo ? null : e.codigo)}
            className={cn('card p-2.5 text-center border-t-4 hover:bg-oag-zebra flex flex-col justify-between', abierto === e.codigo && 'ring-2 ring-oag-blue')}
            style={{ borderTopColor: e.color }}>
            <p className="text-[10px] font-semibold text-oag-muted leading-tight uppercase">{nombreEstado(e.nombre)}</p>
            <p className="text-xl font-bold text-oag-text mt-1 text-center w-full">{ds.filter((d) => d.estado === e.codigo && coincide(d)).length}</p>
          </button>
        ))}
      </div>

      {estados.filter((e) => ds.some((d) => d.estado === e.codigo && coincide(d))).map((e) => {
        const lista = ds.filter((d) => d.estado === e.codigo && coincide(d))
        const open = abierto === e.codigo || (!!q && abierto === null)
        return (
          <div key={e.codigo} className="card">
            <button className="w-full flex items-center gap-2 p-3 text-sm font-semibold text-left" onClick={() => setAbierto(open ? '' : e.codigo)}>
              {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              <span className="w-2.5 h-2.5 rounded-full" style={{ background: e.color }} />{nombreEstado(e.nombre)}
              <span className="text-oag-muted font-normal">({lista.length})</span>
            </button>
            {open && lista.map((d) => (
              <div key={d.id} className="border-t border-oag-border px-4 py-3">
                <div className="flex items-center gap-3">
                  <h3 className="text-sm font-semibold flex-1">{d.ds} <span className="text-oag-muted font-normal">{d.anio}{d.dias_en_estado != null && <> · {d.dias_en_estado} {d.dias_en_estado === 1 ? 'día' : 'días'} en el estado (desde {formatDate(d.estado_desde)})</>}</span></h3>
                  <div className="flex items-center gap-2 w-40 text-xs text-oag-muted">
                    <div className="flex-1 h-1.5 bg-oag-border rounded overflow-hidden"><div className="h-full bg-oag-teal" style={{ width: `${d.avance}%` }} /></div>{d.avance}%
                  </div>
                </div>
                {d.comentario_estado && <p className="text-xs mt-1.5 border-l-2 border-oag-teal pl-2 whitespace-pre-wrap">{d.comentario_estado}</p>}
                {d.observaciones && <p className="text-xs mt-1 text-oag-muted whitespace-pre-wrap">{d.observaciones}</p>}
                {d.publicaciones.length > 0 && (
                  <div className="mt-2 space-y-1.5">
                    {d.publicaciones.map((p: any) => (
                      <div key={p.id} className="text-xs">
                        <b>{p.tipo === 'informe_final' && <span className="text-green-700 mr-1">INFORME FINAL ·</span>}{p.tipo === 'ipss' && <span className="text-amber-700 mr-1">IPSS ·</span>}{p.titulo}</b>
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
                )}
              </div>
            ))}
          </div>
        )
      })}

      <Repositorio titulo="Informe preliminar de shelf share" informes={ipss} bajar={bajar} />
      <Repositorio titulo="Informe final" informes={finales} bajar={bajar} />
    </div>
  )
}
