import React, { useEffect, useMemo, useState } from 'react'
import { marcar } from '../../lib/sala'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Loader, Building2, X, Plus, Trash2, Search, ExternalLink, Clock, Mail, Sparkles } from 'lucide-react'
import { crmAPI, mailAPI } from '../../lib/api'
import { useNotificationStore, useAuthStore, esSoloLectura, esSyngenta, ETAPAS_MANUALES_AUDITOR, useAnioStore } from '../../store'
import { cn, formatDate, PASOS_ACTIVOS, formatCUIT, nombreEstado } from '../../lib/utils'
import { pedirTexto } from '../../components/DialogoTexto'

type Etapa = { codigo: string; nombre: string; color?: string; comentario_obligatorio?: boolean }
type ExpItem = {
  id: number; distribuidor_id: number | null; nombre_distribuidor: string; cuit_distribuidor: string
  anio_analisis: number; estado: string; etapa: string | null; dias_en_etapa: number | null
  paso_actual: number; pasos_completados: number[]; auditor: string | null
  etapa_desde?: string | null; etapa_comentario?: string | null; atrasado?: boolean; observaciones?: string | null
}

export function useEtapas() {
  const { data = [] } = useQuery<Etapa[]>({
    queryKey: ['crm-etapas'], queryFn: () => crmAPI.etapas().then(r => r.data), staleTime: Infinity,
  })
  return data
}

export function EtapaSelect({ expId, etapa, className }: { expId: number; etapa: string | null; className?: string }) {
  const etapas = useEtapas()
  const { user } = useAuthStore()
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const mut = useMutation({
    mutationFn: ({ e, nota }: { e: string; nota?: string }) => crmAPI.moverEtapa(expId, e, nota),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['crm-tablero'] })
      qc.invalidateQueries({ queryKey: ['crm-ficha'] })
      qc.invalidateQueries({ queryKey: ['crm-ds'] })
      qc.invalidateQueries({ queryKey: ['expediente', String(expId)] })
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'No se pudo cambiar el estado'),
  })
  const cambiar = async (codigo: string) => {
    const et = etapas.find((x) => x.codigo === codigo)
    const nota = await pedirTexto({ titulo: `Comentario para "${et?.nombre ?? codigo}"${et?.comentario_obligatorio ? '' : ' (opcional)'}`,
      obligatorio: !!et?.comentario_obligatorio, aceptar: 'Cambiar estado' })
    if (nota === null) return
    if (et?.comentario_obligatorio && !nota.trim()) { push('error', 'En este estado el comentario es obligatorio'); return }
    mut.mutate({ e: codigo, nota: nota.trim() || undefined })
  }
  return (
    <select
      className={cn('input-field !py-1 !text-xs', className)}
      value={etapa ?? ''}
      disabled={mut.isPending || esSoloLectura(user?.role)}
      onClick={e => e.stopPropagation()}
      onChange={e => cambiar(e.target.value)}
      title={user?.role === 'AUDITOR' ? 'Podés marcar las etapas manuales; el resto las mueven los botones del flujo' : undefined}
    >
      {etapas.map(et => (
        <option key={et.codigo} value={et.codigo}
          disabled={user?.role === 'AUDITOR' && et.codigo !== etapa && (!ETAPAS_MANUALES_AUDITOR.includes(et.codigo) || !ETAPAS_MANUALES_AUDITOR.includes(etapa || 'NO_INICIADO'))}>
          {et.nombre}
        </option>
      ))}
    </select>
  )
}

function Pasos({ completados }: { completados: number[] }) {
  const avance = Math.round(100 * (completados || []).filter((p) => PASOS_ACTIVOS.includes(p)).length / PASOS_ACTIVOS.length)
  return (
    <div className="flex items-center gap-1.5" title={`Pasos completos: ${(completados || []).join(', ') || 'ninguno'}`}>
      <div className="flex-1 h-1.5 rounded bg-oag-border overflow-hidden"><div className="h-full bg-oag-accent" style={{ width: `${avance}%` }} /></div>
      <span className="text-[10px] text-oag-muted w-8 text-right">{avance}%</span>
    </div>
  )
}

/** Equipo del distribuidor: front office, back office y supervisores (sin límite por función). Lo asigna el admin. */
type Equipo = { front_office_ids: number[]; back_office_ids: number[]; supervisor_ids: number[] }
/** Equipo del distribuidor. Se edita solo desde Administración → Asignaciones (editable, admin). */
export function EquipoDS({ exp, editable = false }: { exp: { id: number } & Partial<Equipo>; editable?: boolean }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { user } = useAuthStore()
  const { data: gente = [] } = useQuery<any[]>({ queryKey: ['supervisores'], queryFn: () => crmAPI.supervisores().then((r) => r.data), staleTime: 300_000 })
  const puede = editable && user?.role === 'ADMIN'
  const valores: Equipo = { front_office_ids: exp.front_office_ids || [], back_office_ids: exp.back_office_ids || [], supervisor_ids: exp.supervisor_ids || [] }
  const nombre = (id: number) => gente.find((g) => g.id === id)?.nombre ?? `#${id}`
  const guardar = async (campo: keyof Equipo, ids: number[]) => {
    try {
      await crmAPI.equipo(exp.id, { ...valores, [campo]: ids })
      qc.invalidateQueries({ queryKey: ['expediente', String(exp.id)] }); qc.invalidateQueries({ queryKey: ['crm-tablero'] })
      qc.invalidateQueries({ queryKey: ['revisiones'] }); qc.invalidateQueries({ queryKey: ['flujo-acciones', exp.id] })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
    } catch (err: any) { push('error', err.response?.data?.detail || 'No se pudo cambiar el equipo') }
  }
  const filas: [keyof Equipo, string, string][] = [
    ['front_office_ids', 'Front office', 'Contacta al DS, le manda los mails y publica el informe final'],
    ['back_office_ids', 'Back office', 'Ejecuta los pasos y manda a supervisión'],
    ['supervisor_ids', 'Supervisión', 'Aprueba o devuelve; al aprobar el IPSS lo publica para Syngenta'],
  ]
  return (
    <div className="space-y-1.5" onClick={(e) => e.stopPropagation()}>
      {filas.map(([campo, label, ayuda]) => {
        const ids = valores[campo]
        const libres = gente.filter((g) => !ids.includes(g.id))
        return (
          <div key={campo} title={ayuda}>
            <label className="block text-[11px] text-oag-muted">{label}</label>
            <div className="flex flex-wrap gap-1 items-center">
              {ids.length === 0 && <span className="text-[11px] text-amber-700">Sin asignar</span>}
              {ids.map((id) => (
                <span key={id} className="inline-flex items-center gap-1 bg-oag-zebra border border-oag-border rounded px-1.5 py-0.5 text-[11px]">
                  {nombre(id)}
                  {puede && <button className="text-oag-muted hover:text-red-600" title="Quitar" onClick={() => guardar(campo, ids.filter((x) => x !== id))}>×</button>}
                </span>
              ))}
              {puede && libres.length > 0 && (
                <select className="input-field !py-0 !px-1 !text-[11px] !w-auto" value="" onChange={(e) => e.target.value && guardar(campo, [...ids, Number(e.target.value)])}>
                  <option value="">+ agregar</option>
                  {libres.map((g) => <option key={g.id} value={g.id}>{g.nombre}</option>)}
                </select>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}

/** Fecha y comentario del estado actual; el comentario se puede cargar o cambiar en cualquier estado. */
export function ComentarioEstado({ exp }: { exp: { id: number; etapa?: string | null; etapa_desde?: string | null; etapa_comentario?: string | null; atrasado?: boolean } }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { user } = useAuthStore()
  const [verHist, setVerHist] = useState(false)
  const editar = async (ev: React.MouseEvent) => {
    ev.stopPropagation()
    const zona = (ev.currentTarget as Element).closest('[data-colab]')?.getAttribute('data-colab')
    if (zona) marcar({ a: `${zona}>comentario-estado`, e: true })     // la ventana está fuera del panel: se marca a mano
    const t = await pedirTexto({ titulo: 'Comentario del estado actual', valor: exp.etapa_comentario || '', aceptar: 'Guardar' })
    marcar(null)
    if (t === null) return
    try {
      await crmAPI.comentarioEstado(exp.id, t)
      qc.invalidateQueries({ queryKey: ['crm-tablero'] }); qc.invalidateQueries({ queryKey: ['crm-ficha'] })
      qc.invalidateQueries({ queryKey: ['expediente', String(exp.id)] }); qc.invalidateQueries({ queryKey: ['dashboard'] })
      qc.invalidateQueries({ queryKey: ['crm-historial', exp.id] })
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo guardar') }
  }
  return (
    <div className="text-xs">
      <span className={cn('text-oag-muted', exp.atrasado && 'text-red-600 font-medium')}>
        Desde {exp.etapa_desde ? formatDate(exp.etapa_desde) : '—'}
      </span>
      {(exp.etapa_comentario || !esSoloLectura(user?.role)) && (
        <button type="button" data-ancla="comentario-estado" disabled={esSoloLectura(user?.role)} onClick={editar}
          className={cn('block w-full text-left mt-0.5 rounded px-1.5 py-0.5 border-l-2 border-oag-accent bg-oag-zebra',
            !exp.etapa_comentario && 'text-oag-muted')}>
          {exp.etapa_comentario || 'Comentario del estado…'}
        </button>
      )}
      <button type="button" onClick={(ev) => { ev.stopPropagation(); setVerHist(!verHist) }} className="text-[11px] text-oag-blue hover:underline mt-0.5">
        {verHist ? 'Ocultar historial' : 'Ver historial de estados y comentarios'}
      </button>
      {verHist && <HistorialEstados expId={exp.id} />}
    </div>
  )
}

/** Historial del DS: cada cambio de estado (con su comentario) y cada cambio de comentario. */
function HistorialEstados({ expId }: { expId: number }) {
  const { data: hist = [], isLoading } = useQuery<any[]>({
    queryKey: ['crm-historial', expId], queryFn: () => crmAPI.historial(expId).then((r) => r.data),
  })
  const { data: etapas = [] } = useQuery<any[]>({ queryKey: ['crm-etapas'], queryFn: () => crmAPI.etapas().then((r) => r.data), staleTime: 300_000 })
  const nombre = (c: string) => (etapas.find((e: any) => e.codigo === c)?.nombre ?? c ?? '').replace(/^\d+\.\s*/, '')
  if (isLoading) return <p className="text-[11px] text-oag-muted">Cargando…</p>
  if (!hist.length) return <p className="text-[11px] text-oag-muted">Sin movimientos todavía.</p>
  return (
    <div className="mt-1 max-h-64 overflow-y-auto space-y-1 border border-oag-border rounded p-1.5 bg-white" onClick={(e) => e.stopPropagation()}>
      {hist.map((h) => (
        <div key={h.id} className="text-[11px] border-b border-oag-border last:border-0 pb-1">
          <p className="text-oag-muted">{formatDate(h.created_at)} · {h.usuario || 'Sistema'}</p>
          <p className="font-medium">{h.etapa_anterior === h.etapa_nueva ? nombre(h.etapa_nueva) : `${nombre(h.etapa_anterior)} → ${nombre(h.etapa_nueva)}`}</p>
          {h.nota && <p className="whitespace-pre-wrap">{h.nota}</p>}
        </div>
      ))}
    </div>
  )
}

/** Campo libre de observaciones del distribuidor (CRM). */
export function Observaciones({ expId, valor, compacto }: { expId: number; valor?: string | null; compacto?: boolean }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { user } = useAuthStore()
  const [texto, setTexto] = useState(valor || '')
  const [editando, setEditando] = useState(false)
  // Si otra persona las cambia mientras escribo, no pisa lo que estoy escribiendo
  useEffect(() => { if (!editando) setTexto(valor || '') }, [valor, editando])
  const guardar = async () => {
    try {
      await crmAPI.observaciones(expId, texto)
      qc.invalidateQueries({ queryKey: ['crm-tablero'] }); qc.invalidateQueries({ queryKey: ['crm-ficha'] })
      qc.invalidateQueries({ queryKey: ['expediente', String(expId)] })
      setEditando(false)
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo guardar') }
  }
  if (!editando && esSoloLectura(user?.role)) {
    return valor ? <p className={cn('text-xs text-oag-text bg-oag-zebra rounded px-2 py-1', compacto && 'line-clamp-2')} title={valor}>{valor}</p> : null
  }
  if (!editando) {
    return (
      <button type="button" data-ancla="observaciones" disabled={esSoloLectura(user?.role)} onClick={(e) => { e.stopPropagation(); setEditando(true) }}
        className={cn('w-full text-left text-xs rounded px-2 py-1 border border-dashed border-oag-border hover:bg-oag-zebra',
          !valor && 'text-oag-muted', compacto && 'line-clamp-2')} title={valor || undefined}>
        {valor || 'Agregar observaciones…'}
      </button>
    )
  }
  return (
    <div className="space-y-1" onClick={(e) => e.stopPropagation()} data-ancla="observaciones">
      <textarea autoFocus className="input-field !text-xs h-16" value={texto} onChange={(e) => setTexto(e.target.value)} />
      <div className="flex gap-1 justify-end">
        <button className="btn-secondary !text-xs !py-0.5" onClick={() => { setTexto(valor || ''); setEditando(false) }}>Cancelar</button>
        <button className="btn-primary !text-xs !py-0.5" onClick={guardar}>Guardar</button>
      </div>
    </div>
  )
}

export function useResumenesMail() {
  const { user } = useAuthStore()
  const { data } = useQuery<any>({ queryKey: ['mail-resumenes'], queryFn: () => mailAPI.resumenes().then((r) => r.data), refetchInterval: 120_000,
    enabled: !esSyngenta(user?.role) })
  return data || { resumenes: {}, recibidos: {} }
}

/** Estado de la comunicación con el DS (resumido por la IA a partir de los mails) */
export function ComunicacionMail({ expId, compacto }: { expId: number; compacto?: boolean }) {
  const { user: usuario } = useAuthStore()
  const { resumenes, recibidos } = useResumenesMail()
  const etapas = useEtapas()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { push } = useNotificationStore()
  const r = resumenes[expId]
  const n = recibidos[expId] || 0
  if (esSyngenta(usuario?.role) || (!r && !n)) return null
  const nombreEtapa = (c: string) => etapas.find((e) => e.codigo === c)?.nombre ?? c
  const accion = async (aplicar: boolean) => {
    try {
      if (aplicar) await mailAPI.aplicarEtapa(expId); else await mailAPI.descartarSugerencia(expId)
      qc.invalidateQueries()
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo aplicar') }
  }
  return (
    <div className="rounded border border-violet-200 bg-violet-50/60 p-2 text-xs space-y-1" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-center gap-1 text-violet-900 font-medium">
        <Mail size={11} /> {n} mail(s) del DS
        <button className="ml-auto text-violet-800 hover:underline font-normal" onClick={() => navigate(`/mails?exp=${expId}`)}>ver</button>
      </div>
      {r?.resumen && <p className={cn('text-oag-text', compacto && 'line-clamp-3')} title={r.resumen}>{r.resumen}</p>}
      {!compacto && r?.pendientes?.length > 0 && (
        <ul className="list-disc ml-4 text-oag-muted">{r.pendientes.map((p: string, i: number) => <li key={i}>{p}</li>)}</ul>
      )}
      {r?.etapa_sugerida && (
        <div className="flex items-center gap-1 flex-wrap pt-0.5" title={r.motivo_etapa || ''}>
          <Sparkles size={11} className="text-violet-700" />
          <span>Sugiere: <b>{nombreEtapa(r.etapa_sugerida)}</b></span>
          <button className="text-green-700 font-medium hover:underline ml-1" onClick={() => accion(true)}>Aplicar</button>
          <button className="text-oag-muted hover:underline" onClick={() => accion(false)}>Ignorar</button>
        </div>
      )}
    </div>
  )
}

function Tablero({ filtro, anio, abrirDS }: { filtro: string; anio: string; abrirDS: (id: number) => void }) {
  const etapas = useEtapas()
  const navigate = useNavigate()
  const { data = [], isLoading } = useQuery<ExpItem[]>({
    queryKey: ['crm-tablero'], queryFn: () => crmAPI.tablero().then(r => r.data),
  })
  const lista = data.filter(e =>
    (!anio || String(e.anio_analisis) === anio) &&
    (!filtro || `${e.nombre_distribuidor} ${e.cuit_distribuidor} ${e.auditor ?? ''}`.toLowerCase().includes(filtro.toLowerCase())))
  if (isLoading) return <Loader size={22} className="animate-spin text-oag-muted mx-auto mt-16" />
  return (
    <div className="flex gap-3 overflow-x-auto pb-4">
      {etapas.map(et => {
        const items = lista.filter(e => (e.etapa ?? 'NO_INICIADO') === et.codigo)
        return (
          <div key={et.codigo} className="w-64 flex-shrink-0 bg-oag-zebra rounded-lg p-2">
            <div className="flex items-center justify-between px-1 mb-2">
              <span className="text-xs font-semibold text-oag-text flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: et.color }} />{nombreEstado(et.nombre)}</span>
              <span className="text-xs text-oag-muted">{items.length}</span>
            </div>
            <div className="space-y-2">
              {items.map(e => (
                <div key={e.id} className="card p-3 space-y-2 hover:border-oag-blue cursor-pointer"
                  onClick={() => !esSyngenta(useAuthStore.getState().user?.role) && navigate(`/expediente/${e.id}`)}>
                  <div className="flex items-start justify-between gap-2">
                    <button className="text-sm font-medium text-oag-text text-left hover:underline"
                      onClick={ev => { ev.stopPropagation(); e.distribuidor_id && abrirDS(e.distribuidor_id) }}>
                      {e.nombre_distribuidor}
                    </button>
                    <span className="text-xs text-oag-muted">{e.anio_analisis}</span>
                  </div>
                  <Pasos completados={e.pasos_completados} />
                  <div className="flex items-center justify-between text-xs text-oag-muted">
                    <span className="truncate">{e.auditor ?? '—'}</span>
                    {e.dias_en_etapa != null && (
                      <span className={cn('flex items-center gap-1', e.atrasado && 'text-red-600')}>
                        <Clock size={11} />{e.dias_en_etapa}d
                      </span>
                    )}
                  </div>
                  <ComentarioEstado exp={e} />
                  <Observaciones expId={e.id} valor={e.observaciones} compacto />
                  <ComunicacionMail expId={e.id} compacto />
                  <EtapaSelect expId={e.id} etapa={e.etapa} className="w-full" />
                </div>
              ))}
            </div>
          </div>
        )
      })}
    </div>
  )
}

function Distribuidores({ filtro, anio, abrirDS }: { filtro: string; anio: string; abrirDS: (id: number) => void }) {
  const etapas = useEtapas()
  const nombreEtapa = (c?: string | null) => etapas.find(e => e.codigo === c)?.nombre ?? '—'
  const { data = [], isLoading } = useQuery<any[]>({
    queryKey: ['crm-ds'], queryFn: () => crmAPI.distribuidores().then(r => r.data),
  })
  const lista = data.filter(d =>
    (!anio || d.anios.includes(Number(anio))) &&
    (!filtro || `${d.nombre} ${d.cuit} ${d.auditores.join(' ')}`.toLowerCase().includes(filtro.toLowerCase())))
  if (isLoading) return <Loader size={22} className="animate-spin text-oag-muted mx-auto mt-16" />
  return (
    <div className="card overflow-hidden">
      <table className="w-full text-sm">
        <thead className="bg-oag-zebra text-xs text-oag-muted text-left">
          <tr>
            <th className="px-4 py-2">Distribuidor</th><th className="px-4 py-2">CUIT</th>
            <th className="px-4 py-2">Años</th><th className="px-4 py-2">Último año</th>
            <th className="px-4 py-2">Auditores</th>
          </tr>
        </thead>
        <tbody>
          {lista.map(d => (
            <tr key={d.id} className="border-t border-oag-border hover:bg-oag-zebra cursor-pointer" onClick={() => abrirDS(d.id)}>
              <td className="px-4 py-2 font-medium">{d.nombre}</td>
              <td className="px-4 py-2 text-oag-muted">{formatCUIT(d.cuit)}</td>
              <td className="px-4 py-2">{d.anios.join(', ')}</td>
              <td className="px-4 py-2">
                {d.ultimo_expediente
                  ? <span>{d.ultimo_expediente.anio_analisis} · {nombreEtapa(d.ultimo_expediente.etapa)}</span>
                  : '—'}
              </td>
              <td className="px-4 py-2 text-oag-muted">{d.auditores.join(', ')}</td>
            </tr>
          ))}
          {!lista.length && <tr><td colSpan={5} className="px-4 py-8 text-center text-oag-muted">Sin distribuidores</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

function FichaDS({ id, cerrar }: { id: number; cerrar: () => void }) {
  const etapas = useEtapas()
  const nombreEtapa = (c?: string | null) => etapas.find(e => e.codigo === c)?.nombre ?? c ?? '—'
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { data, isLoading } = useQuery<any>({
    queryKey: ['crm-ficha', id], queryFn: () => crmAPI.ficha(id).then(r => r.data),
  })
  const [datos, setDatos] = useState<any>(null)
  const [nuevo, setNuevo] = useState({ nombre: '', rol: '', email: '', telefono: '' })
  const refrescar = () => { qc.invalidateQueries({ queryKey: ['crm-ficha', id] }); qc.invalidateQueries({ queryKey: ['crm-ds'] }) }
  const guardar = useMutation({ mutationFn: () => crmAPI.editarDS(id, datos), onSuccess: () => { setDatos(null); refrescar() } })
  const agregar = useMutation({
    mutationFn: () => crmAPI.agregarContacto(id, nuevo),
    onSuccess: () => { setNuevo({ nombre: '', rol: '', email: '', telefono: '' }); refrescar() },
  })
  const borrar = useMutation({ mutationFn: (cid: number) => crmAPI.borrarContacto(cid), onSuccess: refrescar })
  const d = datos ?? data

  return (
    <div className="fixed inset-0 bg-black/30 z-40 flex justify-end" onClick={cerrar}>
      <div className="w-[560px] h-full bg-white overflow-y-auto p-6 space-y-6" onClick={e => e.stopPropagation()}>
        {isLoading || !d ? <Loader className="animate-spin text-oag-muted" /> : <>
          <div className="flex items-start justify-between">
            <div>
              <h2 className="text-lg font-semibold text-oag-text flex items-center gap-2"><Building2 size={18} />{data.nombre}</h2>
              <p className="text-xs text-oag-muted">CUIT {formatCUIT(data.cuit)}</p>
            </div>
            <button onClick={cerrar}><X size={18} className="text-oag-muted" /></button>
          </div>

          <section className="space-y-2">
            <h3 className="section-title">Datos</h3>
            <div className="grid grid-cols-2 gap-2">
              {[['nombre', 'Nombre'], ['email', 'Email'], ['telefono', 'Teléfono'], ['localidad', 'Localidad']].map(([k, l]) => (
                <div key={k}>
                  <label className="label">{l}</label>
                  <input className="input-field" value={d[k] ?? ''} onChange={e => setDatos({ ...d, [k]: e.target.value })} />
                </div>
              ))}
            </div>
            <label className="label">Notas</label>
            <textarea className="input-field h-20" value={d.notas ?? ''} onChange={e => setDatos({ ...d, notas: e.target.value })} />
            {datos && (
              <button className="btn-primary" disabled={guardar.isPending}
                onClick={() => guardar.mutate()}>Guardar</button>
            )}
          </section>

          <section className="space-y-2">
            <h3 className="section-title">Contactos</h3>
            {data.contactos.map((c: any) => (
              <div key={c.id} className="flex items-center justify-between text-sm border-b border-oag-border pb-1">
                <div>
                  <div className="font-medium">{c.nombre} <span className="text-oag-muted font-normal">{c.rol}</span></div>
                  <div className="text-xs text-oag-muted">{[c.email, c.telefono].filter(Boolean).join(' · ')}</div>
                </div>
                <button onClick={() => borrar.mutate(c.id)}><Trash2 size={14} className="text-oag-muted hover:text-red-600" /></button>
              </div>
            ))}
            <div className="grid grid-cols-4 gap-1">
              {(['nombre', 'rol', 'email', 'telefono'] as const).map(k => (
                <input key={k} className="input-field !text-xs" placeholder={k === 'telefono' ? 'teléfono' : k}
                  value={nuevo[k]} onChange={e => setNuevo({ ...nuevo, [k]: e.target.value })} />
              ))}
            </div>
            <button className="btn-secondary flex items-center gap-1 !text-xs" disabled={!nuevo.nombre || agregar.isPending}
              onClick={() => agregar.mutate()}><Plus size={12} />Agregar contacto</button>
          </section>

          <section className="space-y-2">
            <h3 className="section-title">Distribuidores</h3>
            {data.expedientes.map((e: any) => (
              <div key={e.id} className="flex items-center gap-3 text-sm">
                <span className="w-12 font-medium">{e.anio_analisis}</span>
                <Pasos completados={e.pasos_completados} />
                <EtapaSelect expId={e.id} etapa={e.etapa} className="flex-1" />
                <span className="text-xs text-oag-muted w-24 truncate">{e.auditor}</span>
                <button onClick={() => navigate(`/expediente/${e.id}`)}><ExternalLink size={14} className="text-oag-muted" /></button>
              </div>
            ))}
            {data.expedientes.map((e: any) => <div key={`m${e.id}`}><ComunicacionMail expId={e.id} /></div>)}
          </section>

          <section className="space-y-1">
            <h3 className="section-title">Historial</h3>
            {!data.historial.length && <p className="text-xs text-oag-muted">Sin movimientos todavía.</p>}
            {data.historial.map((h: any, i: number) => (
              <div key={i} className="text-xs border-l-2 border-oag-accent pl-2 py-0.5">
                <span className="text-oag-muted">{formatDate(h.created_at)} · {h.anio} · {h.usuario}</span>
                <div>{nombreEtapa(h.etapa_anterior)} → <b>{nombreEtapa(h.etapa_nueva)}</b></div>
                {h.nota && <div className="text-oag-muted">{h.nota}</div>}
              </div>
            ))}
          </section>
        </>}
      </div>
    </div>
  )
}

export default function CRMPage({ embebido = false }: { embebido?: boolean }) {
  const [tab, setTab] = useState<'tablero' | 'ds'>('tablero')
  const [filtro, setFiltro] = useState('')
  const [anio, setAnio] = useState('')
  const [dsAbierto, setDsAbiertoReal] = useState<number | null>(null)
  const { user } = useAuthStore()
  const anioGlobal = useAnioStore((st) => st.anio)
  // Syngenta ve el estado de cada DS, no las fichas internas
  const setDsAbierto = (id: number | null) => { if (!esSyngenta(user?.role)) setDsAbiertoReal(id) }
  const { data = [] } = useQuery<ExpItem[]>({ queryKey: ['crm-tablero'], queryFn: () => crmAPI.tablero().then(r => r.data) })
  const anios = useMemo(() => [...new Set(data.map(e => e.anio_analisis))].sort((a, b) => b - a), [data])

  return (
    <div className={embebido ? 'card p-4' : 'p-6'}>
      <div className="flex items-center justify-between mb-4">
        <div>
          {embebido ? <p className="text-xs font-semibold text-oag-text uppercase">CRM</p>
            : <h1 className="text-lg font-semibold text-oag-text">CRM</h1>}
          <p className="text-xs text-oag-muted mt-0.5">Estado de cada distribuidor</p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search size={14} className="absolute left-2 top-2.5 text-oag-muted" />
            <input className="input-field !pl-7 w-56" placeholder="Buscar DS, CUIT o auditor"
              value={filtro} onChange={e => setFiltro(e.target.value)} />
          </div>
          {!anioGlobal && <select className="input-field w-28" value={anio} onChange={e => setAnio(e.target.value)}>
            <option value="">Todos</option>
            {anios.map(a => <option key={a} value={a}>{a}</option>)}
          </select>}
        </div>
      </div>
      <div className="flex gap-1 mb-4 border-b border-oag-border">
        {([['tablero', 'Tablero por etapa'], ['ds', 'Distribuidores']] as const).map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)}
            className={cn('px-3 py-2 text-sm -mb-px border-b-2', tab === k ? 'border-oag-accent text-oag-text font-medium' : 'border-transparent text-oag-muted')}>
            {l}
          </button>
        ))}
      </div>
      {tab === 'tablero'
        ? <Tablero filtro={filtro} anio={anio} abrirDS={setDsAbierto} />
        : <Distribuidores filtro={filtro} anio={anio} abrirDS={setDsAbierto} />}
      {dsAbierto && <FichaDS id={dsAbierto} cerrar={() => setDsAbierto(null)} />}
    </div>
  )
}
