import React from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Loader, ClipboardCheck, ExternalLink, Clock } from 'lucide-react'
import { crmAPI } from '../../lib/api'
import FlujoAcciones from '../../components/FlujoAcciones'
import { BotonVistaPrevia } from '../../components/VistaPreviaInforme'
import { cn } from '../../lib/utils'

const que = (e: any) =>
  e.etapa === 'PENDIENTE_VALIDACION' ? 'El DS tiene que validar el informe: cuando lo valide, el front office publica el informe final en el dashboard de Syngenta (pasa a IF - Reportado)'
    : e.etapa === 'IF_EN_SUPERVISION' ? 'Supervisión del informe final (todos los pasos hasta el Cruce CRM)'
      : 'Supervisión del IPSS (Cruce de Base de Datos y Tabla de Apertura): al aprobarlo, se publica para Syngenta'

const ETAPAS_BANDEJA: { titulo: string; ayuda: string; incluye: (e: any) => boolean }[] = [
  { titulo: '1. Etapa IPSS', ayuda: 'Informe preliminar: Cruce de Base de Datos y Tabla de Apertura', incluye: (e) => e.etapa === 'IPSS_EN_SUPERVISION' },
  { titulo: '2. Etapa IF', ayuda: 'Informe final: todos los pasos, y la validación del DS antes de publicarlo', incluye: (e) => e.etapa !== 'IPSS_EN_SUPERVISION' },
]

/** Bandeja de supervisiones, por etapa: primero IPSS, después IF. */
export default function RevisionesPage() {
  const navigate = useNavigate()
  const { data = [], isLoading } = useQuery<any[]>({ queryKey: ['revisiones'], queryFn: () => crmAPI.revisiones().then((r) => r.data) })
  const tarjeta = (e: any) => (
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
        Abrir distribuidor <ExternalLink size={12} />
      </button>
      <div className="w-64 space-y-1.5">
        {(e.pasos_completados || []).includes(4) && <BotonVistaPrevia expId={e.id} className="w-full" />}
        <FlujoAcciones expId={e.id} solo={['aprobar', 'devolver']} />
      </div>
    </div>
  )
  return (
    <div className="p-6">
      <h1 className="text-lg font-semibold text-oag-text flex items-center gap-2"><ClipboardCheck size={18} />En supervisión</h1>
      <p className="text-xs text-oag-muted mt-0.5 mb-4">
        Abrí el distribuidor para supervisarlo (podés editar las tablas). Después aprobalo o devolvelo con observaciones.
      </p>
      {isLoading ? <Loader className="animate-spin text-oag-muted" /> : (
        <div className="space-y-6">
          {ETAPAS_BANDEJA.map((et) => {
            const items = data.filter(et.incluye)
            return (
              <section key={et.titulo}>
                <h2 className="text-sm font-semibold text-oag-text">{et.titulo} <span className="text-oag-muted font-normal">({items.length})</span></h2>
                <p className="text-[11px] text-oag-muted mb-2">{et.ayuda}</p>
                {items.length ? <div className="grid gap-3">{items.map(tarjeta)}</div>
                  : <div className="card p-6 text-center text-xs text-oag-muted">Nada pendiente en esta etapa.</div>}
              </section>
            )
          })}
        </div>
      )}
    </div>
  )
}
