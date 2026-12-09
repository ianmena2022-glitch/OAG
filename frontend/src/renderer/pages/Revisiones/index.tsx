import React from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Loader, ClipboardCheck, ExternalLink, Clock } from 'lucide-react'
import { crmAPI } from '../../lib/api'
import FlujoAcciones from '../../components/FlujoAcciones'
import { BotonVistaPrevia } from '../../components/VistaPreviaInforme'
import { cn } from '../../lib/utils'

const que = (e: any) =>
  e.etapa === 'PENDIENTE_VALIDACION' ? 'El DS tiene que validar el informe: cuando lo valide, publicá el informe final en el dashboard de Syngenta (pasa a Reportado)'
    : e.revision1_aprobada ? 'Revisión final antes del informe (Cruce CRM y Análisis de Compras)'
      : 'Revisar primera etapa (Cruce de Base de Datos y Análisis Producto Ventas): al aprobarla se envía la tabla de apertura a SYN'

/** Bandeja del revisor: lo que espera revisión o el envío final a SYN. */
export default function RevisionesPage() {
  const navigate = useNavigate()
  const { data = [], isLoading } = useQuery<any[]>({ queryKey: ['revisiones'], queryFn: () => crmAPI.revisiones().then((r) => r.data) })
  return (
    <div className="p-6">
      <h1 className="text-lg font-semibold text-oag-text flex items-center gap-2"><ClipboardCheck size={18} />Revisiones</h1>
      <p className="text-xs text-oag-muted mt-0.5 mb-4">
        Abrí el expediente para revisarlo (podés editar las tablas). Después aprobalo o devolvelo con observaciones.
      </p>
      {isLoading ? <Loader className="animate-spin text-oag-muted" /> : !data.length ? (
        <div className="card p-10 text-center text-sm text-oag-muted">No hay nada pendiente de revisión.</div>
      ) : (
        <div className="grid gap-3">
          {data.map((e) => (
            <div key={e.id} className="card p-4 flex items-center gap-4">
              <div className="flex-1 min-w-0">
                <div className="font-medium text-sm">{e.nombre_distribuidor} <span className="text-oag-muted font-normal">{e.anio_analisis}</span></div>
                <div className="text-xs text-oag-muted">{que(e)} · auditor: {e.auditor ?? '—'}</div>
                {e.dias_en_etapa != null && (
                  <div className={cn('text-xs flex items-center gap-1 mt-0.5', e.dias_en_etapa > 3 ? 'text-red-600' : 'text-oag-muted')}>
                    <Clock size={11} /> esperando hace {e.dias_en_etapa} día(s)
                  </div>
                )}
              </div>
              <button className="btn-secondary !text-xs flex items-center gap-1" onClick={() => navigate(`/expediente/${e.id}`)}>
                Abrir expediente <ExternalLink size={12} />
              </button>
              <div className="w-64 space-y-1.5">
                {(e.pasos_completados || []).includes(4) && <BotonVistaPrevia expId={e.id} className="w-full" />}
                <FlujoAcciones expId={e.id} solo={['aprobar', 'devolver']} />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
