import React, { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarDays, ChevronLeft, ChevronRight, Video, Trash2 } from 'lucide-react'
import { crmAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'
import { cn } from '../../lib/utils'

/** Agenda: reuniones con los DS (bajada y cierre). Se agendan solas al mandar el mail
 *  de programación, que además le lleva al DS la invitación de calendario. */
const DIAS = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']
const MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const hora = (s: string) => s.slice(11, 16)
const COLOR: Record<string, string> = { bajada: 'bg-sky-100 text-sky-900 border-sky-300', cierre: 'bg-pink-100 text-pink-900 border-pink-300' }

export default function AgendaPage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const hoy = new Date()
  const [mes, setMes] = useState(new Date(hoy.getFullYear(), hoy.getMonth(), 1))
  const [sel, setSel] = useState<any | null>(null)
  const desde = new Date(mes.getFullYear(), mes.getMonth(), 1)
  const hasta = new Date(mes.getFullYear(), mes.getMonth() + 1, 1)
  const { data: reuniones = [] } = useQuery<any[]>({
    queryKey: ['reuniones', iso(desde)],
    queryFn: () => crmAPI.reuniones(iso(desde), iso(hasta)).then((r) => r.data),
  })
  const { data: proximas = [] } = useQuery<any[]>({
    queryKey: ['reuniones-proximas'],
    queryFn: () => crmAPI.reuniones(iso(hoy)).then((r) => r.data.slice(0, 15)),
  })
  const porDia = useMemo(() => {
    const m: Record<string, any[]> = {}
    reuniones.forEach((r) => (m[r.inicio.slice(0, 10)] ||= []).push(r))
    return m
  }, [reuniones])
  const celdas = useMemo(() => {
    const out: (Date | null)[] = []
    const primero = (desde.getDay() + 6) % 7
    for (let i = 0; i < primero; i++) out.push(null)
    for (let d = 1; d <= new Date(mes.getFullYear(), mes.getMonth() + 1, 0).getDate(); d++) out.push(new Date(mes.getFullYear(), mes.getMonth(), d))
    while (out.length % 7) out.push(null)
    return out
  }, [mes])

  const borrar = async (r: any) => {
    if (!window.confirm('¿Sacar esta reunión de la Agenda? Al DS no se le avisa: si se canceló o cambió, mandale un mail.')) return
    try { await crmAPI.borrarReunion(r.id); setSel(null); qc.invalidateQueries({ queryKey: ['reuniones'] }); qc.invalidateQueries({ queryKey: ['reuniones-proximas'] }) }
    catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo sacar') }
  }
  const Item = ({ r, corto }: { r: any; corto?: boolean }) => (
    <button onClick={() => setSel(r)} className={cn('w-full text-left border rounded px-1.5 py-0.5 text-[11px] truncate', COLOR[r.tipo])}
      title={`${hora(r.inicio)} · ${r.tipo === 'cierre' ? 'Cierre' : 'Bajada'} · ${r.ds}`}>
      <b>{hora(r.inicio)}</b> {corto ? r.ds : `${r.tipo === 'cierre' ? 'Cierre' : 'Bajada'} · ${r.ds}`}
    </button>
  )

  return (
    <div className="p-6 space-y-4 max-w-6xl">
      <div className="flex items-center gap-3">
        <h1 className="text-lg font-semibold text-oag-text flex items-center gap-2 flex-1"><CalendarDays size={18} />Agenda</h1>
        <span className="text-xs flex items-center gap-2"><span className={cn('px-1.5 rounded border', COLOR.bajada)}>Bajada de información</span><span className={cn('px-1.5 rounded border', COLOR.cierre)}>Cierre</span></span>
      </div>
      <p className="text-xs text-oag-muted -mt-2">Las reuniones se agendan solas al mandar el mail de programación (con fecha y hora), que le lleva al DS la invitación para su calendario.</p>
      <div className="grid lg:grid-cols-[1fr_300px] gap-4">
        <div className="card p-3">
          <div className="flex items-center justify-between mb-2">
            <button className="btn-secondary !px-2" onClick={() => setMes(new Date(mes.getFullYear(), mes.getMonth() - 1, 1))}><ChevronLeft size={14} /></button>
            <span className="font-semibold text-sm uppercase">{MESES[mes.getMonth()]} {mes.getFullYear()}</span>
            <button className="btn-secondary !px-2" onClick={() => setMes(new Date(mes.getFullYear(), mes.getMonth() + 1, 1))}><ChevronRight size={14} /></button>
          </div>
          <div className="grid grid-cols-7 gap-px bg-oag-border border border-oag-border">
            {DIAS.map((d) => <div key={d} className="bg-slate-100 text-[11px] font-semibold text-center py-1 uppercase">{d}</div>)}
            {celdas.map((d, i) => (
              <div key={i} className={cn('bg-white min-h-[84px] p-1 space-y-0.5', !d && 'bg-slate-50', d && iso(d) === iso(hoy) && 'ring-2 ring-inset ring-oag-blue')}>
                {d && <div className="text-[11px] text-oag-muted">{d.getDate()}</div>}
                {d && (porDia[iso(d)] || []).map((r) => <Item key={r.id} r={r} corto />)}
              </div>
            ))}
          </div>
        </div>
        <div className="space-y-3">
          {sel && (
            <div className="card p-3 space-y-1.5 text-sm">
              <p className="text-[11px] font-semibold uppercase text-oag-muted">{sel.tipo === 'cierre' ? 'Reunión de cierre' : 'Reunión de bajada de información'}</p>
              <p className="font-semibold">{sel.ds} <span className="text-oag-muted font-normal">{sel.anio}</span></p>
              <p>{new Date(sel.inicio).toLocaleDateString('es-AR', { weekday: 'long', day: 'numeric', month: 'long' })} · {hora(sel.inicio)} hs · {sel.duracion_min} min</p>
              {sel.link && <a href={sel.link} target="_blank" rel="noreferrer" className="text-oag-blue text-xs flex items-center gap-1 break-all"><Video size={12} />{sel.link}</a>}
              <p className="text-xs text-oag-muted">Estado del DS: {sel.estado}{sel.creado_por ? ` · agendó ${sel.creado_por}` : ''}</p>
              <div className="flex gap-2 pt-1">
                <button className="btn-secondary !text-xs" onClick={() => navigate(`/expediente/${sel.expediente_id}`)}>Abrir distribuidor</button>
                <button className="btn-secondary !text-xs ml-auto text-red-700 flex items-center gap-1" onClick={() => borrar(sel)}><Trash2 size={12} />Sacar</button>
              </div>
            </div>
          )}
          <div className="card p-3">
            <p className="text-xs font-semibold uppercase mb-2">Próximas reuniones</p>
            {proximas.length === 0 && <p className="text-xs text-oag-muted">No hay reuniones agendadas.</p>}
            <div className="space-y-1">
              {proximas.map((r) => (
                <div key={r.id}>
                  <p className="text-[10px] text-oag-muted uppercase">{new Date(r.inicio).toLocaleDateString('es-AR', { weekday: 'short', day: 'numeric', month: 'short' })}</p>
                  <Item r={r} />
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
