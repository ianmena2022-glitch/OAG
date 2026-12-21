import React, { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Send, Undo2, CheckCircle, Loader, X, Paperclip, Lock, CheckSquare } from 'lucide-react'
import { crmAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn } from '../lib/utils'
import CamposMail, { camposDe, completar, reunionDe, faltanCampos } from './CamposMail'

const TEXTO: Record<string, { label: string; icon: any; clase: string }> = {
  enviar_revision: { label: 'Enviar a supervisión', icon: Send, clase: 'btn-primary' },
  devolver: { label: 'Devolver al auditor', icon: Undo2, clase: 'btn-secondary' },
  aprobar: { label: 'Aprobar revisión', icon: CheckCircle, clase: 'btn-primary' },
  mail_liquido: { label: 'Mail de líquido producto al DS', icon: Send, clase: 'btn-secondary' },
  pedir_cierre: { label: 'Proponer reunión de cierre al DS', icon: Send, clase: 'btn-primary' },
  programar_cierre: { label: 'Confirmar reunión de cierre al DS', icon: Send, clase: 'btn-primary' },
  enviar_informe_ds: { label: 'Enviar informe y certificación al DS', icon: Send, clase: 'btn-primary' },
  iniciar_muestreo: { label: 'Enviar mail de muestreo al DS', icon: Send, clase: 'btn-primary' },
  finalizar_muestreo: { label: '☐ Documentos de muestreo recibidos', icon: CheckSquare, clase: 'btn-secondary' },
  validar_muestreo: { label: 'Validar muestreo y finalizar el proceso', icon: CheckCircle, clase: 'btn-primary' },
}

/** Botones del flujo que mueven la etapa del CRM (y mandan su mail si corresponde). */
export default function FlujoAcciones({ expId, solo, className }: { expId: number; solo?: string[]; className?: string }) {
  const { data = [] } = useQuery<any[]>({
    queryKey: ['flujo-acciones', expId],
    queryFn: () => crmAPI.acciones(expId).then((r) => r.data),
  })
  const [abierta, setAbierta] = useState<string | null>(null)
  const lista = data.filter((a) => !solo || solo.includes(a.accion))
  if (!lista.length) return null
  return (
    <div className={cn('space-y-1.5', className)}>
      {lista.map((a) => {
        const base = TEXTO[a.accion]
        if (!base) return null
        const t = a.accion === 'aprobar'
          ? { ...base, label: a.primera_revision ? 'Aprobar y publicar IPSS para Syngenta' : 'Aprobar informe final' }
          : a.accion === 'enviar_revision'
            ? { ...base, label: a.primera_revision ? 'Enviar IPSS a supervisión' : 'Enviar informe final a supervisión' }
            : base
        const Icon = t.icon
        if (a.bloqueada) {
          return (
            <div key={a.accion} className="text-[11px] text-oag-muted flex items-start gap-1" title={a.bloqueada}>
              <Lock size={11} className="mt-0.5 flex-shrink-0" /><span><b>{t.label}:</b> {a.bloqueada}</span>
            </div>
          )
        }
        return (
          <button key={a.accion} onClick={() => setAbierta(a.accion)}
            className={cn(t.clase, '!text-xs w-full flex items-center justify-center gap-1.5')}
            title={a.accion === 'mail_liquido' ? 'Envía la consulta de líquido producto (no cambia el estado)' : `Pasa el distribuidor a "${a.destino_nombre}"${a.manda_mail ? ' y envía el mail' : ''}`}>
            <Icon size={12} /> {t.label}
          </button>
        )
      })}
      {abierta && <Confirmar expId={expId} accion={abierta} cerrar={() => setAbierta(null)} />}
    </div>
  )
}

function Confirmar({ expId, accion, cerrar }: { expId: number; accion: string; cerrar: () => void }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [mail, setMail] = useState<any | null>(null)
  const [nota, setNota] = useState('')
  const [vals, setVals] = useState<Record<string, string>>({})
  const [enviando, setEnviando] = useState(false)
  const { data: pv, isLoading, error } = useQuery<any>({
    queryKey: ['flujo-preview', expId, accion],
    queryFn: () => crmAPI.previsualizarAccion(expId, accion).then((r) => r.data),
  })
  const m = mail ?? pv?.mail
  const t = TEXTO[accion]
  const campos = m ? camposDe(m.asunto || '', m.cuerpo || '') : []
  const faltaCampo = faltanCampos(campos, vals)

  const confirmar = async () => {
    setEnviando(true)
    try {
      const r = await crmAPI.ejecutarAccion(expId, accion, { nota: nota || undefined, mail: m ? { ...m, asunto: completar(m.asunto, vals), cuerpo: completar(m.cuerpo, vals), reunion: reunionDe(vals) } : undefined })
      push('success', (r.data.mail_enviado_a ? `Mail enviado a ${r.data.mail_enviado_a}. Etapa: ${r.data.etapa_nombre}` : `Etapa: ${r.data.etapa_nombre}`)
        + (r.data.aviso_mail ? `. ${r.data.aviso_mail}` : ''))
      qc.invalidateQueries()
      cerrar()
    } catch (e: any) {
      push('error', e.response?.data?.detail || 'No se pudo completar')
    } finally { setEnviando(false) }
  }

  return (
    <div className="fixed inset-0 bg-black/30 z-50 flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[640px] max-h-[90vh] overflow-y-auto p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-sm">{t.label}</h3>
          <button onClick={cerrar}><X size={16} className="text-oag-muted" /></button>
        </div>
        {isLoading && <Loader className="animate-spin text-oag-muted" />}
        {error && <p className="text-xs text-red-700">{(error as any).response?.data?.detail || 'No se puede hacer esta acción ahora'}</p>}
        {pv && (
          <>
            {accion === 'mail_liquido'
              ? <p className="text-xs text-oag-muted">Se envía la consulta de líquido producto. El estado no cambia.</p>
              : <p className="text-xs text-oag-muted">El distribuidor va a pasar a <b className="text-oag-text">{pv.destino_nombre}</b>.</p>}
            {accion === 'aprobar' && pv.primera_revision && (
              <p className="text-xs text-oag-text bg-amber-50 border border-amber-200 rounded px-3 py-2">
                Al aprobarlo se arma el Excel del IPSS (resumen del Cruce de Base de Datos, tabla de apertura y stock de competencia), se publica en el
                dashboard de Syngenta y se avisa por mail a Syngenta (plantilla "Aviso a Syngenta"). El Cruce de Base de Datos y la Tabla de
                Apertura quedan <b>congelados</b> como IPSS y se sigue trabajando el informe final desde el primer paso.
              </p>
            )}

            {accion === 'devolver' && (
              <div>
                <label className="label">Observaciones para el auditor (obligatorio)</label>
                <textarea className="input-field h-28" value={nota} onChange={(e) => setNota(e.target.value)}
                  placeholder="Qué hay que corregir o revisar" />
              </div>
            )}
            {accion !== 'devolver' && (!m || pv?.comentario_obligatorio) && (
              <div>
                <label className="label">{pv?.comentario_obligatorio ? `Comentario del estado "${pv.destino_nombre}" (obligatorio)` : 'Comentario (opcional, queda en el historial)'}</label>
                <input className="input-field" value={nota} onChange={(e) => setNota(e.target.value)} />
              </div>
            )}
            {m && (
              <div className="space-y-2 border-t border-oag-border pt-3">
                <p className="text-xs text-oag-muted">
                  Se envía este mail{m.de ? ` desde ${m.de}` : ''}{m.plantilla ? ` (plantilla "${m.plantilla}")` : ' (texto base: podés cargar una plantilla para esta etapa en Mails → Plantillas)'}.
                  Revisalo y editalo si hace falta: confirmar es la aprobación.
                </p>
                {!m.de && <p className="text-xs text-red-700">No hay casillas de mail configuradas.</p>}
                <CamposMail campos={campos} valores={vals} onChange={setVals} />
                {(['para', 'cc', 'asunto'] as const).map((k) => (
                  <div key={k}>
                    <label className="label">{k === 'para' ? 'Para' : k === 'cc' ? 'CC' : 'Asunto'}</label>
                    <input className="input-field" value={m[k] || ''} onChange={(e) => setMail({ ...m, [k]: e.target.value })}
                      placeholder={k === 'para' ? 'mail@empresa.com, otro@empresa.com' : ''} />
                  </div>
                ))}
                <div>
                  <label className="label">Mensaje</label>
                  <textarea className="input-field h-44 font-sans" value={m.cuerpo} onChange={(e) => setMail({ ...m, cuerpo: e.target.value })} />
                </div>
                {m.adjuntos?.length > 0 && (
                  <p className="text-xs flex items-center gap-1 flex-wrap"><Paperclip size={11} />Adjunta: {m.adjuntos.join(', ')}</p>
                )}
              </div>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button className="btn-secondary" onClick={cerrar}>Cancelar</button>
              <button className="btn-primary flex items-center gap-1.5" onClick={confirmar} title={faltaCampo ? 'Completá los datos del mail' : undefined}
                disabled={enviando || ((accion === 'devolver' || pv?.comentario_obligatorio) && !nota.trim()) || (m && !m.para?.trim()) || faltaCampo}>
                {enviando && <Loader size={13} className="animate-spin" />}
                {m ? 'Enviar y avanzar' : 'Confirmar'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
