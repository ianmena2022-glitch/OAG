/** Inicio del front office: sus distribuidores, ordenados por lo que le toca hacer. */
import React from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { Loader, Mail, CalendarDays, Clock, ArrowRight, Hourglass } from 'lucide-react'
import { crmAPI } from '../lib/api'
import { cn, formatCUIT } from '../lib/utils'
import { NOMBRE_ACCION } from '../lib/frontOffice'

const fechaHora = (iso: string) => new Date(iso).toLocaleString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })

export function useMisDistribuidores() {
  return useQuery<any[]>({ queryKey: ['mis-distribuidores'], queryFn: () => crmAPI.misDistribuidores().then((r) => r.data), refetchInterval: 60_000 })
}

export default function MisDistribuidores() {
  const navigate = useNavigate()
  const { data = [], isLoading } = useMisDistribuidores()
  const urgentes = data.filter((d) => d.urgencia === 0).length

  return (
    <div className="max-w-5xl">
      <div className="mb-5">
        <h1 className="text-lg font-semibold text-oag-text">Mis distribuidores</h1>
        <p className="text-sm text-oag-muted mt-0.5">
          Los distribuidores donde sos front office, primero los que te esperan.
          {urgentes > 0 && <> Tenés <b className="text-oag-text">{urgentes}</b> con algo para hacer.</>}
        </p>
      </div>

      {isLoading ? <Loader className="animate-spin text-oag-muted" /> : data.length === 0 ? (
        <div className="card p-8 text-center text-sm text-oag-muted">No sos front office de ningún distribuidor en este período.</div>
      ) : (
        <div className="space-y-2.5">
          {data.map((d) => {
            const teToca = d.acciones.length > 0 || d.mails_para_aprobar > 0
            return (
              <button key={d.id} onClick={() => navigate(`/expediente/${d.id}`)}
                className={cn('card w-full text-left p-4 hover:shadow-md transition-shadow border-l-4',
                  teToca ? 'border-l-oag-blue' : d.urgencia === 1 ? 'border-l-pink-400' : d.urgencia === 2 ? 'border-l-amber-400' : 'border-l-oag-border')}>
                <div className="flex items-start gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold text-sm text-oag-text">{d.nombre_distribuidor}</span>
                      <span className="text-xs text-oag-muted">CUIT {formatCUIT(d.cuit_distribuidor)} · {d.anio_analisis}</span>
                    </div>
                    <div className="flex items-center gap-2 mt-1 text-xs">
                      <span className="px-1.5 py-0.5 rounded bg-oag-zebra border border-oag-border text-oag-text">{d.etapa_nombre}</span>
                      {d.dias_en_etapa != null && (
                        <span className={cn('flex items-center gap-1', d.atrasado ? 'text-red-600 font-medium' : 'text-oag-muted')}>
                          <Clock size={11} /> {d.dias_en_etapa} día{d.dias_en_etapa === 1 ? '' : 's'} en este estado
                        </span>
                      )}
                    </div>

                    <div className="mt-2.5 space-y-1">
                      {d.acciones.map((a: string) => (
                        <div key={a} className="flex items-center gap-1.5 text-sm font-medium text-oag-blue">
                          <ArrowRight size={14} /> Te toca: {NOMBRE_ACCION[a] ?? a}
                        </div>
                      ))}
                      {d.mails_para_aprobar > 0 && (
                        <div className="flex items-center gap-1.5 text-sm font-medium text-oag-blue">
                          <Mail size={14} /> {d.mails_para_aprobar} mail{d.mails_para_aprobar === 1 ? '' : 's'} para aprobar y mandar
                        </div>
                      )}
                      {!teToca && d.en_que_esta && (
                        <div className="flex items-center gap-1.5 text-xs text-oag-muted"><Hourglass size={12} /> {d.en_que_esta}</div>
                      )}
                      {d.esperando_respuesta && d.dias_sin_respuesta >= 3 && (
                        <div className="text-xs text-amber-700">El DS no responde hace {d.dias_sin_respuesta} días</div>
                      )}
                      {d.etapa_comentario && <div className="text-xs text-oag-muted italic truncate">“{d.etapa_comentario}”</div>}
                    </div>
                  </div>

                  {d.proxima_reunion && (
                    <div className="text-right text-xs flex-shrink-0">
                      <div className="flex items-center justify-end gap-1 text-oag-muted"><CalendarDays size={12} /> Reunión de {d.proxima_reunion.tipo}</div>
                      <div className="font-medium text-oag-text mt-0.5">{fechaHora(d.proxima_reunion.inicio)}</div>
                    </div>
                  )}
                </div>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}
