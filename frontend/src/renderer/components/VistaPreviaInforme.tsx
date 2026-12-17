import React, { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Eye, X, Loader, Download, Lock } from 'lucide-react'
import { pasosAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn, downloadBlob } from '../lib/utils'

/** El Análisis Producto Ventas, el Cruce CRM y el Informe Ejecutivo son del informe final:
 *  se hacen después de publicar el IPSS (Cruce de Base de Datos + Tabla de Apertura). */
export const bloqueadoPorRevision = (exp: { ipss_publicado?: boolean }) => !exp?.ipss_publicado

export function AvisoRevision({ expediente }: { expediente: { ipss_publicado?: boolean; revision1_aprobada?: boolean; etapa?: string } }) {
  if (!bloqueadoPorRevision(expediente)) return null
  const texto = expediente.etapa === 'IPSS_EN_SUPERVISION'
    ? <>El IPSS (Cruce de Base de Datos y Tabla de Apertura) <b>está en supervisión</b>. Cuando el supervisor lo apruebe (y con eso lo publique para Syngenta) vas a poder seguir con este paso.</>
    : <>Este paso es del informe final. Primero va el IPSS: con el Cruce de Base de Datos y la Tabla de Apertura hechos, el back office lo manda
      a supervisión con "Enviar IPSS a supervisión" y, al aprobarlo, el supervisor lo publica para Syngenta.</>
  return (
    <div className="card p-3 border-amber-300 bg-amber-50 flex items-start gap-2">
      <Lock size={14} className="text-amber-700 flex-shrink-0 mt-0.5" />
      <p className="text-xs text-amber-900">{texto}</p>
    </div>
  )
}

/** Botón + visor del informe final tal como saldría ahora (para el supervisor). */
export function BotonVistaPrevia({ expId, className }: { expId: number; className?: string }) {
  const [abierto, setAbierto] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setAbierto(true)}
        className={cn('btn-secondary !text-xs flex items-center justify-center gap-1.5', className)}>
        <Eye size={12} /> Vista previa del informe final
      </button>
      {abierto && <Visor expId={expId} cerrar={() => setAbierto(false)} />}
    </>
  )
}

function Visor({ expId, cerrar }: { expId: number; cerrar: () => void }) {
  const { push } = useNotificationStore()
  const [hoja, setHoja] = useState(0)
  const [bajando, setBajando] = useState(false)
  const { data, isLoading, error } = useQuery<any>({
    queryKey: ['vista-previa-informe', expId],
    queryFn: () => pasosAPI.vistaPreviaInforme(expId).then((r) => r.data),
    staleTime: 0,
  })
  const h = data?.hojas?.[hoja]
  const bajar = async () => {
    setBajando(true)
    try {
      const r = await pasosAPI.descargarVistaPrevia(expId)
      downloadBlob(r.data, 'Vista previa informe final.xlsx')
    } catch { push('error', 'No se pudo descargar') } finally { setBajando(false) }
  }
  const esNum = (v: any) => typeof v === 'number'

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[94vw] h-[90vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 px-5 py-3 border-b border-oag-border">
          <Eye size={16} className="text-oag-blue" />
          <div className="flex-1">
            <h3 className="font-semibold text-sm">Vista previa del informe final</h3>
            <p className="text-xs text-oag-muted">Así saldría el informe con los datos actuales (incluye las ediciones). No reemplaza el informe del Informe Ejecutivo.</p>
          </div>
          <button className="btn-secondary !text-xs flex items-center gap-1" onClick={bajar} disabled={bajando || !data}>
            {bajando ? <Loader size={12} className="animate-spin" /> : <Download size={12} />} Descargar Excel
          </button>
          <button onClick={cerrar}><X size={18} className="text-oag-muted" /></button>
        </div>
        {isLoading && <div className="flex-1 flex items-center justify-center gap-2 text-sm text-oag-muted"><Loader className="animate-spin" /> Armando el informe…</div>}
        {error && <p className="p-6 text-sm text-red-700">{(error as any).response?.data?.detail || 'No se pudo armar la vista previa'}</p>}
        {data && (
          <>
            <div className="flex gap-1 px-5 pt-2 border-b border-oag-border">
              {data.hojas.map((x: any, i: number) => (
                <button key={i} onClick={() => setHoja(i)}
                  className={cn('px-3 py-1.5 text-xs -mb-px border-b-2', hoja === i ? 'border-oag-accent font-medium' : 'border-transparent text-oag-muted')}>
                  {x.nombre}
                </button>
              ))}
            </div>
            <div className="flex-1 overflow-auto">
              {h && (
                <table className="text-xs border-collapse">
                  <tbody>
                    {h.filas.map((f: any[], r: number) => (
                      <tr key={r} className={r % 2 ? 'bg-oag-zebra' : ''}>
                        <td className="sticky left-0 bg-slate-100 text-oag-muted text-center px-2 border border-oag-border w-10">{r + 1}</td>
                        {f.map((v, c) => (
                          <td key={c} className={cn('px-2 py-1 border border-oag-border whitespace-nowrap max-w-[360px] truncate', esNum(v) && 'text-right font-mono')} title={String(v)}>
                            {esNum(v) ? Number(v).toLocaleString('es-AR', { maximumFractionDigits: 2 }) : v}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {h && h.total_filas > h.filas.length && (
                <p className="text-xs text-oag-muted p-3">Se muestran {h.filas.length.toLocaleString('es-AR')} filas de {h.total_filas.toLocaleString('es-AR')}: descargá el Excel para ver todo.</p>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
