/** Vista del distribuidor para el front office: lo que le toca, mails, contactos, reuniones y archivos del DS. */
import React, { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { Mail, CalendarDays, Users, FolderOpen, ArrowRight, Hourglass, Plus, Trash2, Download, Loader, Video } from 'lucide-react'
import { crmAPI, mailAPI, driveAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn, formatDate, downloadBlob } from '../lib/utils'
import FlujoAcciones from './FlujoAcciones'
import { ACCIONES_FRONT } from '../lib/frontOffice'
import { ComunicacionMail } from '../pages/CRM'

function Bloque({ titulo, icon, accion, children }: { titulo: string; icon: React.ReactNode; accion?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="card p-4">
      <div className="flex items-center gap-2 mb-3">
        <span className="text-oag-muted">{icon}</span>
        <h3 className="text-xs font-semibold uppercase tracking-wider text-oag-text flex-1">{titulo}</h3>
        {accion}
      </div>
      {children}
    </div>
  )
}

const ESTADO_MAIL: Record<string, string> = { pendiente: 'Para aprobar', enviado: 'Enviado', error: 'Error', descartado: 'Descartado', recibido: 'Recibido' }
const fechaHora = (iso: string) => new Date(iso).toLocaleString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })

export default function VistaFrontOffice({ expediente }: { expediente: any }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const expId = expediente.id
  const dsId = expediente.distribuidor_id

  const { data: mis = [] } = useQuery<any[]>({ queryKey: ['mis-distribuidores'], queryFn: () => crmAPI.misDistribuidores().then((r) => r.data) })
  const yo = mis.find((d) => d.id === expId)
  const { data: acciones = [] } = useQuery<any[]>({ queryKey: ['flujo-acciones', expId], queryFn: () => crmAPI.acciones(expId).then((r) => r.data) })
  const teToca = acciones.some((a) => !a.bloqueada && ACCIONES_FRONT.includes(a.accion) && a.accion !== 'mail_liquido')

  const { data: mails = [] } = useQuery<any[]>({ queryKey: ['mails-exp', expId], queryFn: () => mailAPI.mensajes({ carpeta: 'todos', expediente_id: expId }).then((r) => r.data) })
  const { data: reuniones = [] } = useQuery<any[]>({ queryKey: ['reuniones-exp', expId], queryFn: () => crmAPI.reuniones(undefined, undefined, expId).then((r) => r.data) })
  const { data: archivos = [] } = useQuery<any[]>({ queryKey: ['drive-exp', expId], queryFn: () => driveAPI.listar({ expediente_id: expId }).then((r) => r.data) })
  const { data: ficha } = useQuery<any>({ queryKey: ['crm-ficha', dsId], queryFn: () => crmAPI.ficha(dsId).then((r) => r.data), enabled: !!dsId })

  const [nuevo, setNuevo] = useState({ nombre: '', rol: '', email: '', telefono: '' })
  const refrescarFicha = () => { qc.invalidateQueries({ queryKey: ['crm-ficha', dsId] }) }
  const agregar = useMutation({
    mutationFn: () => crmAPI.agregarContacto(dsId, nuevo),
    onSuccess: () => { setNuevo({ nombre: '', rol: '', email: '', telefono: '' }); refrescarFicha() },
    onError: (e: any) => push('error', e.response?.data?.detail || 'No se pudo agregar el contacto'),
  })
  const borrar = useMutation({ mutationFn: (cid: number) => crmAPI.borrarContacto(cid), onSuccess: refrescarFicha })

  const pendientes = mails.filter((m) => m.estado === 'pendiente')
  const ahora = Date.now()
  const proximas = reuniones.filter((r) => new Date(r.inicio).getTime() >= ahora - 3600_000)
  const pasadas = reuniones.filter((r) => new Date(r.inicio).getTime() < ahora - 3600_000).reverse()
  const delDS = archivos.filter((a) => !a.subido_por)
  const otros = archivos.filter((a) => a.subido_por)

  const descargar = async (a: any) => {
    try { const r = await driveAPI.descargar(a.id); downloadBlob(r.data, a.nombre) } catch { push('error', 'No se pudo descargar') }
  }

  return (
    <div className="space-y-4">
      {/* Lo que te toca */}
      <div className={cn('card p-5 border-l-4', teToca || pendientes.length ? 'border-l-oag-blue' : 'border-l-oag-border')}>
        <p className="text-[10px] font-semibold uppercase tracking-wider text-oag-muted">Lo que te toca</p>
        {teToca || pendientes.length > 0 ? (
          <div className="mt-2 space-y-3">
            {teToca && <FlujoAcciones expId={expId} solo={ACCIONES_FRONT.filter((a) => a !== 'mail_liquido')} />}
            {pendientes.length > 0 && (
              <button className="btn-primary flex items-center gap-1.5" onClick={() => navigate(`/mails?exp=${expId}&carpeta=pendientes`)}>
                <Mail size={14} /> Revisar y mandar {pendientes.length} mail{pendientes.length === 1 ? '' : 's'} al DS
              </button>
            )}
          </div>
        ) : (
          <p className="mt-2 text-sm text-oag-text flex items-center gap-2"><Hourglass size={14} className="text-oag-muted" />
            {yo?.en_que_esta || 'Por ahora no hay nada para hacer con el DS.'}</p>
        )}
        <div className="mt-3 pt-3 border-t border-oag-border flex items-center gap-2 flex-wrap">
          <span className="text-xs text-oag-muted">Cuando haga falta:</span>
          <FlujoAcciones expId={expId} solo={['mail_liquido']} />
        </div>
        <div className="mt-3"><ComunicacionMail expId={expId} /></div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {/* Mails */}
        <Bloque titulo="Mails con el DS" icon={<Mail size={14} />}
          accion={<button className="text-xs text-oag-blue hover:underline" onClick={() => navigate(`/mails?exp=${expId}`)}>Ver todos</button>}>
          {mails.length === 0 ? <p className="text-xs text-oag-muted">Todavía no hay mails con este distribuidor.</p> : (
            <div className="divide-y divide-oag-border">
              {mails.slice(0, 8).map((m) => (
                <button key={m.id} onClick={() => navigate(`/mails?exp=${expId}&carpeta=${m.direccion === 'in' ? 'entrada' : m.estado === 'pendiente' ? 'pendientes' : 'enviados'}`)}
                  className="w-full text-left py-2 hover:bg-oag-light px-1 rounded">
                  <div className="flex items-center gap-2 text-xs">
                    <span className={cn('px-1.5 rounded text-[10px] font-medium',
                      m.direccion === 'in' ? 'bg-violet-100 text-violet-800' : m.estado === 'pendiente' ? 'bg-amber-100 text-amber-800'
                        : m.estado === 'error' ? 'bg-red-100 text-red-700' : 'bg-green-100 text-green-800')}>
                      {m.direccion === 'in' ? 'Recibido' : ESTADO_MAIL[m.estado] ?? m.estado}
                    </span>
                    <span className="text-oag-muted ml-auto flex-shrink-0">{m.fecha ? formatDate(m.fecha) : ''}</span>
                  </div>
                  <div className="text-sm text-oag-text truncate mt-0.5">{m.asunto || '(sin asunto)'}</div>
                </button>
              ))}
            </div>
          )}
        </Bloque>

        {/* Contactos */}
        <Bloque titulo="Contactos del DS" icon={<Users size={14} />}>
          {!ficha ? <Loader size={14} className="animate-spin text-oag-muted" /> : (<>
            {ficha.contactos.length === 0 && <p className="text-xs text-amber-700 mb-2">Sin contactos cargados: los mails necesitan al menos uno.</p>}
            <div className="space-y-1.5">
              {ficha.contactos.map((c: any) => (
                <div key={c.id} className="flex items-center justify-between text-sm border-b border-oag-border pb-1.5">
                  <div className="min-w-0">
                    <div className="font-medium truncate">{c.nombre} <span className="text-oag-muted font-normal text-xs">{c.rol}</span></div>
                    <div className="text-xs text-oag-muted truncate">{[c.email, c.telefono].filter(Boolean).join(' · ')}</div>
                  </div>
                  <button title="Quitar" onClick={() => borrar.mutate(c.id)}><Trash2 size={13} className="text-oag-muted hover:text-red-600" /></button>
                </div>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-1 mt-3">
              {(['nombre', 'rol', 'email', 'telefono'] as const).map((k) => (
                <input key={k} className="input-field !text-xs" placeholder={k === 'telefono' ? 'teléfono' : k}
                  value={nuevo[k]} onChange={(e) => setNuevo({ ...nuevo, [k]: e.target.value })} />
              ))}
            </div>
            <button className="btn-secondary flex items-center gap-1 !text-xs mt-1.5" disabled={!nuevo.nombre || agregar.isPending}
              onClick={() => agregar.mutate()}><Plus size={12} />Agregar contacto</button>
          </>)}
        </Bloque>

        {/* Reuniones */}
        <Bloque titulo="Reuniones" icon={<CalendarDays size={14} />}
          accion={<button className="text-xs text-oag-blue hover:underline" onClick={() => navigate('/agenda')}>Agenda</button>}>
          {reuniones.length === 0 ? <p className="text-xs text-oag-muted">Sin reuniones agendadas. Se agendan solas al mandar el mail de programación.</p> : (
            <div className="space-y-1.5">
              {[...proximas, ...pasadas].map((r) => {
                const futura = proximas.includes(r)
                return (
                  <div key={r.id} className={cn('flex items-center gap-2 text-sm', !futura && 'opacity-60')}>
                    <span className={cn('w-2 h-2 rounded-full flex-shrink-0', r.tipo === 'cierre' ? 'bg-pink-400' : 'bg-sky-400')} />
                    <span className="flex-1">Reunión de {r.tipo} · <b className="font-medium">{fechaHora(r.inicio)}</b>{!futura && ' (pasada)'}</span>
                    {futura && r.link && (
                      <a href={r.link} target="_blank" rel="noreferrer" className="text-xs text-oag-blue hover:underline flex items-center gap-1"><Video size={12} />Meet</a>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </Bloque>

        {/* Archivos */}
        <Bloque titulo="Archivos del DS" icon={<FolderOpen size={14} />}
          accion={<button className="text-xs text-oag-blue hover:underline" onClick={() => navigate('/drive')}>Drive</button>}>
          {archivos.length === 0 ? <p className="text-xs text-oag-muted">El DS todavía no mandó archivos.</p> : (
            <div className="space-y-1">
              {[...delDS, ...otros].slice(0, 12).map((a) => (
                <div key={a.id} className="flex items-center gap-2 text-sm">
                  <span className="truncate flex-1" title={a.carpeta}>{a.nombre}</span>
                  <span className="text-[11px] text-oag-muted flex-shrink-0">{a.subido_por ? a.subido_por : 'DS'} · {formatDate(a.updated_at)}</span>
                  <button title="Descargar" onClick={() => descargar(a)}><Download size={13} className="text-oag-muted hover:text-oag-text" /></button>
                </div>
              ))}
              {archivos.length > 12 && <p className="text-[11px] text-oag-muted pt-1">y {archivos.length - 12} más en el Drive</p>}
            </div>
          )}
        </Bloque>
      </div>
    </div>
  )
}
