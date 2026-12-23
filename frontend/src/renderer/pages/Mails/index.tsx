import React, { useEffect, useMemo, useState } from 'react'
import CamposMail, { camposDe, completar, reunionDe, faltanCampos } from '../../components/CamposMail'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Inbox, Send, Clock, HelpCircle, FileText, Plus, RefreshCw, Loader, Paperclip, Sparkles, Reply,
  Trash2, ExternalLink, X, Search, Mail as MailIcon, AlertTriangle, MessagesSquare, ArrowDownLeft, ArrowUpRight,
} from 'lucide-react'
import { mailAPI, expedientesAPI, driveAPI } from '../../lib/api'
import { useAuthStore, isAdminRole, useNotificationStore, esRevisor, esSoloLectura } from '../../store'
import { cn, formatDate, downloadBlob } from '../../lib/utils'
import { useEtapas } from '../CRM'

type Carpeta = 'conversaciones' | 'entrada' | 'pendientes' | 'enviados' | 'sin_asignar' | 'plantillas'

const INTENCIONES: Record<string, string> = {
  confirma_fecha: 'Confirma fecha', propone_fecha: 'Propone fecha', envia_datos: 'Envía datos',
  pide_info: 'Pide información', consulta: 'Consulta', rechaza: 'Rechaza', demora: 'Demora', otro: 'Otro',
}

const hora = (f: string) => {
  const d = new Date(f + (f.endsWith('Z') ? '' : 'Z'))
  return `${formatDate(f)} ${d.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })}`
}

export default function MailsPage() {
  const [params, setParams] = useSearchParams()
  const expFiltro = params.get('exp') ? Number(params.get('exp')) : undefined
  const { user } = useAuthStore()
  const esAdmin = isAdminRole(user?.role)
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [carpeta, setCarpeta] = useState<Carpeta>((params.get('carpeta') as Carpeta) || 'entrada')
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<number | null>(null)
  const [redactar, setRedactar] = useState<{ expediente_id?: number; responde_a?: number } | null>(null)
  const [leyendo, setLeyendo] = useState(false)

  const { data: estado } = useQuery<any>({ queryKey: ['mail-estado'], queryFn: () => mailAPI.estado().then((r) => r.data) })
  const { data: lista = [], isLoading } = useQuery<any[]>({
    queryKey: ['mail-lista', carpeta, expFiltro, q],
    queryFn: () => mailAPI.mensajes({ carpeta, expediente_id: expFiltro, q: q || undefined }).then((r) => r.data),
    enabled: carpeta !== 'plantillas' && carpeta !== 'conversaciones',
  })
  useEffect(() => setSel(null), [carpeta, expFiltro])
  // Links internos (ej. "Ver toda la conversación") cambian la pestaña por la URL
  useEffect(() => { const c = params.get('carpeta') as Carpeta | null; if (c) setCarpeta(c) }, [params])

  const refrescar = () => qc.invalidateQueries({ predicate: (x) => String(x.queryKey[0]).startsWith('mail') })
  const leerAhora = async () => {
    setLeyendo(true)
    try {
      const r = await mailAPI.leerAhora()
      push('success', r.data.nuevos ? `${r.data.nuevos} mail(s) nuevo(s)` : 'No hay mails nuevos')
      refrescar()
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo leer la casilla') } finally { setLeyendo(false) }
  }

  const carpetas = [
    { k: 'conversaciones', label: 'Conversaciones por DS', icon: MessagesSquare },
    { k: 'entrada', label: 'Recibidos', icon: Inbox },
    { k: 'pendientes', label: `Para aprobar${estado?.pendientes ? ` (${estado.pendientes})` : ''}`, icon: Clock },
    { k: 'enviados', label: 'Enviados', icon: Send },
    ...(esRevisor(user?.role) || esSoloLectura(user?.role) ? [{ k: 'sin_asignar', label: 'Sin asignar', icon: HelpCircle }] : []),
    { k: 'plantillas', label: 'Plantillas', icon: FileText },
  ] as { k: Carpeta; label: string; icon: any }[]

  return (
    <div className="p-6 h-full flex flex-col">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h1 className="text-lg font-semibold text-oag-text">Mails</h1>
          <p className="text-xs text-oag-muted mt-0.5">
            Envío con aprobación, lectura de respuestas de los DS e interpretación con IA
            {expFiltro && (
              <> · filtrado por expediente #{expFiltro} <button className="text-oag-blue hover:underline ml-1" onClick={() => setParams({})}>ver todos</button></>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {esRevisor(user?.role) && <button className="btn-secondary !text-xs flex items-center gap-1" disabled={leyendo} onClick={leerAhora}>
            {leyendo ? <Loader size={12} className="animate-spin" /> : <RefreshCw size={12} />} Leer casillas ahora
          </button>}
          {!esSoloLectura(user?.role) && <button className="btn-primary !text-xs flex items-center gap-1" onClick={() => setRedactar({ expediente_id: expFiltro })}>
            <Plus size={12} /> Redactar
          </button>}
        </div>
      </div>

      {estado && estado.casillas === 0 && (
        <div className="card p-3 mb-4 border-amber-300 bg-amber-50 text-xs text-amber-900 flex items-center gap-2">
          <AlertTriangle size={14} /> Todavía no hay casillas configuradas. {esAdmin ? 'Cargalas en Administración → Casillas de mail.' : 'Pedile al administrador que las configure.'}
        </div>
      )}

      <div className="flex gap-1 mb-4 border-b border-oag-border">
        {carpetas.map(({ k, label, icon: Icon }) => (
          <button key={k} onClick={() => setCarpeta(k)}
            className={cn('px-3 py-2 text-sm -mb-px border-b-2 flex items-center gap-1.5', carpeta === k ? 'border-oag-accent text-oag-text font-medium' : 'border-transparent text-oag-muted')}>
            <Icon size={14} />{label}
          </button>
        ))}
      </div>

      {carpeta === 'conversaciones' ? <Conversaciones key={params.get('ds') || 'todas'} dsInicial={params.get('ds') ? Number(params.get('ds')) : undefined}
          onResponder={(m) => setRedactar({ expediente_id: m.expediente_id, responde_a: m.id })} />
        : carpeta === 'plantillas' ? <Plantillas esAdmin={esAdmin} /> : (
        <div className="flex gap-4 flex-1 min-h-0">
          <div className="w-96 card flex flex-col flex-shrink-0 min-h-0">
            <div className="p-2 border-b border-oag-border relative">
              <Search size={13} className="absolute left-4 top-4 text-oag-muted" />
              <input className="input-field !pl-7 !text-xs" placeholder="Buscar en asunto, remitente o texto" value={q} onChange={(e) => setQ(e.target.value)} />
            </div>
            <div className="overflow-y-auto flex-1">
              {isLoading && <Loader className="animate-spin text-oag-muted m-4" />}
              {!isLoading && !lista.length && <p className="text-xs text-oag-muted text-center py-10">No hay mails.</p>}
              {lista.map((m) => (
                <button key={m.id} onClick={() => setSel(m.id)}
                  className={cn('w-full text-left px-3 py-2 border-b border-oag-border hover:bg-oag-zebra', sel === m.id && 'bg-oag-accent/15')}>
                  <div className="flex items-center gap-2 text-xs">
                    <span className="font-medium truncate flex-1">{m.direccion === 'in' ? m.de : `Para: ${m.para || '—'}`}</span>
                    <span className="text-oag-muted whitespace-nowrap">{m.fecha ? formatDate(m.fecha) : ''}</span>
                  </div>
                  <div className="text-xs truncate">{m.asunto || '(sin asunto)'}</div>
                  <div className="flex items-center gap-1.5 mt-0.5">
                    {m.ds && <span className="text-[10px] px-1.5 rounded bg-oag-zebra text-oag-muted truncate max-w-[180px]">{m.ds} {m.anio}</span>}
                    {m.ia?.intencion && <span className="text-[10px] px-1.5 rounded bg-violet-100 text-violet-800">{INTENCIONES[m.ia.intencion] || m.ia.intencion}</span>}
                    {m.estado === 'error' && <span className="text-[10px] px-1.5 rounded bg-red-100 text-red-700">error</span>}
                    {m.adjuntos?.length > 0 && <Paperclip size={11} className="text-oag-muted" />}
                  </div>
                </button>
              ))}
            </div>
          </div>
          <div className="flex-1 card min-w-0 overflow-y-auto">
            {sel ? <Detalle id={sel} onResponder={(m) => setRedactar({ expediente_id: m.expediente_id, responde_a: m.id })} onCambio={refrescar} />
              : <p className="text-sm text-oag-muted text-center py-20">Elegí un mail</p>}
          </div>
        </div>
      )}

      {redactar && (
        <Redactar inicial={redactar} cerrar={() => setRedactar(null)}
          creado={(id) => { setRedactar(null); setCarpeta('pendientes'); refrescar(); setTimeout(() => setSel(id), 300) }} />
      )}
    </div>
  )
}

function Detalle({ id, onResponder, onCambio }: { id: number; onResponder: (m: any) => void; onCambio: () => void }) {
  const { data: m, isLoading } = useQuery<any>({ queryKey: ['mail-msg', id], queryFn: () => mailAPI.mensaje(id).then((r) => r.data) })
  const etapas = useEtapas()
  const navigate = useNavigate()
  const { push } = useNotificationStore()
  const [interpretando, setInterpretando] = useState(false)
  if (isLoading || !m) return <Loader className="animate-spin text-oag-muted m-6" />
  if (m.direccion === 'out' && (m.estado === 'pendiente' || m.estado === 'error')) return <Editor m={m} onCambio={onCambio} />
  const nombreEtapa = (c: string) => etapas.find((e) => e.codigo === c)?.nombre ?? c

  const bajar = async (a: any) => {
    try { const r = await driveAPI.descargar(a.drive_id); downloadBlob(r.data, a.nombre) } catch { push('error', 'No se pudo descargar') }
  }
  const reinterpretar = async () => {
    setInterpretando(true)
    try { await mailAPI.interpretar(m.id); onCambio() } catch (e: any) { push('error', e.response?.data?.detail || 'La IA no pudo interpretar el mail') } finally { setInterpretando(false) }
  }

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-semibold text-sm">{m.asunto || '(sin asunto)'}</h2>
          <p className="text-xs text-oag-muted mt-1">
            {m.direccion === 'in' ? <>De: <b>{m.de}</b></> : <>Para: <b>{m.para}</b>{m.cc && <> · CC: {m.cc}</>}</>}
            {' · '}{m.fecha && hora(m.fecha)}
          </p>
          {m.ds && (
            <div className="flex items-center gap-3 mt-1">
              <button className="text-xs text-oag-blue hover:underline inline-flex items-center gap-1" onClick={() => navigate(`/expediente/${m.expediente_id}`)}>
                {m.ds} {m.anio} <ExternalLink size={11} />
              </button>
              {m.distribuidor_id && (
                <button className="text-xs text-oag-blue hover:underline inline-flex items-center gap-1"
                  onClick={() => navigate(`/mails?carpeta=conversaciones&ds=${m.distribuidor_id}`)}>
                  <MessagesSquare size={11} /> Ver toda la conversación con el DS
                </button>
              )}
            </div>
          )}
        </div>
        {m.direccion === 'in' && m.expediente_id && (
          <button className="btn-secondary !text-xs flex items-center gap-1 flex-shrink-0" onClick={() => onResponder(m)}><Reply size={12} /> Responder</button>
        )}
      </div>

      {!m.expediente_id && <Asignar m={m} onCambio={onCambio} />}

      {m.direccion === 'in' && (
        <div className="rounded border border-violet-200 bg-violet-50/60 p-3 text-xs space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-violet-900 flex items-center gap-1"><Sparkles size={13} /> Lectura de la IA</span>
            <button className="text-violet-800 hover:underline" disabled={interpretando} onClick={reinterpretar}>
              {interpretando ? 'Interpretando…' : m.ia ? 'Volver a interpretar' : 'Interpretar'}
            </button>
          </div>
          {m.ia ? <>
            <p>{m.ia.resumen_mail}</p>
            {m.ia.intencion && <p><b>Intención:</b> {INTENCIONES[m.ia.intencion] || m.ia.intencion}</p>}
            {m.ia.fechas?.length > 0 && <p><b>Fechas:</b> {m.ia.fechas.map((f: any) => `${f.fecha} (${f.que})`).join(' · ')}</p>}
            {m.ia.adjuntos_relevantes && <p><b>Adjuntos:</b> {m.ia.adjuntos_relevantes}</p>}
            {m.ia.etapa_sugerida && <p><b>Etapa sugerida:</b> {nombreEtapa(m.ia.etapa_sugerida)} (aplicala desde el CRM)</p>}
          </> : <p className="text-oag-muted">Todavía no se interpretó.</p>}
        </div>
      )}
      {m.estado === 'error' && <p className="text-xs text-red-700">Error al enviar: {m.error}</p>}

      {m.adjuntos?.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {m.adjuntos.map((a: any, i: number) => (
            <button key={i} disabled={!a.drive_id} onClick={() => bajar(a)} title={a.drive_id ? 'Descargar (está en el Drive del distribuidor)' : 'No se guardó en el Drive'}
              className="text-xs border border-oag-border rounded px-2 py-1 flex items-center gap-1 hover:bg-oag-zebra">
              <Paperclip size={11} />{a.nombre}
            </button>
          ))}
        </div>
      )}
      <pre className="text-sm whitespace-pre-wrap font-sans text-oag-text border-t border-oag-border pt-4">{m.cuerpo}</pre>
    </div>
  )
}

function Asignar({ m, onCambio }: { m: any; onCambio: () => void }) {
  const { data: exps = [] } = useQuery<any[]>({ queryKey: ['expedientes'], queryFn: () => expedientesAPI.listar().then((r) => r.data) })
  const [exp, setExp] = useState('')
  const { push } = useNotificationStore()
  return (
    <div className="flex items-center gap-2 text-xs bg-amber-50 border border-amber-200 rounded p-2">
      <span>Este mail no se pudo asociar a un distribuidor:</span>
      <select className="input-field !py-1 !text-xs w-64" value={exp} onChange={(e) => setExp(e.target.value)}>
        <option value="">Elegí el distribuidor…</option>
        {exps.map((e) => <option key={e.id} value={e.id}>{e.nombre_distribuidor} {e.anio_analisis}</option>)}
      </select>
      <button className="btn-primary !text-xs !py-1" disabled={!exp}
        onClick={async () => { try { await mailAPI.asignar(m.id, Number(exp)); onCambio() } catch { push('error', 'No se pudo asignar') } }}>Asignar</button>
    </div>
  )
}

function Editor({ m, onCambio }: { m: any; onCambio: () => void }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [f, setF] = useState({ para: m.para || '', cc: m.cc || '', asunto: m.asunto || '', cuerpo: m.cuerpo || '' })
  const [adj, setAdj] = useState<number[]>((m.adjuntos || []).map((a: any) => a.drive_id).filter(Boolean))
  const [ocupado, setOcupado] = useState<string | null>(null)
  const [vals, setVals] = useState<Record<string, string>>({})
  const campos = camposDe(f.asunto, f.cuerpo)
  const faltaCampo = faltanCampos(campos, vals)
  const { data: archivos = [] } = useQuery<any[]>({
    queryKey: ['drive-archivos-exp', m.expediente_id],
    queryFn: () => driveAPI.listar({ expediente_id: m.expediente_id }).then((r) => r.data).catch(() => []),
  })
  useEffect(() => {
    setF({ para: m.para || '', cc: m.cc || '', asunto: m.asunto || '', cuerpo: m.cuerpo || '' })
    setAdj((m.adjuntos || []).map((a: any) => a.drive_id).filter(Boolean))
  }, [m.id])
  // Si se cargan los contactos del DS con el borrador abierto, se completa el destinatario
  useEffect(() => { if (m.para) setF((x) => (x.para.trim() ? x : { ...x, para: m.para })) }, [m.para])

  const guardar = () => mailAPI.editar(m.id, { ...f, asunto: completar(f.asunto, vals), cuerpo: completar(f.cuerpo, vals), adjuntos_drive: adj, ...(reunionDe(vals) ? { reunion: reunionDe(vals) } : {}) })
  const accion = async (tipo: 'guardar' | 'enviar' | 'descartar') => {
    setOcupado(tipo)
    try {
      if (tipo === 'descartar') {
        if (!window.confirm('¿Descartar este mail? No se va a enviar.')) return
        await mailAPI.descartar(m.id); push('success', 'Mail descartado')
      } else {
        await guardar()
        if (tipo === 'enviar') { await mailAPI.enviar(m.id); push('success', `Enviado a ${f.para}`) } else push('success', 'Borrador guardado')
      }
      qc.invalidateQueries({ queryKey: ['mail-msg', m.id] })
      onCambio()
    } catch (e: any) {
      push('error', e.response?.data?.detail || 'No se pudo completar')
      qc.invalidateQueries({ queryKey: ['mail-msg', m.id] })
    } finally { setOcupado(null) }
  }

  return (
    <div className="p-5 space-y-3">
      <div className="flex items-center gap-2">
        <span className="text-xs px-2 py-0.5 rounded bg-amber-100 text-amber-800 font-medium">{m.estado === 'error' ? 'No se pudo enviar' : 'Para aprobar'}</span>
        <span className="text-xs text-oag-muted">{m.ds} {m.anio} · desde {m.de || '(sin casilla)'}</span>
      </div>
      {m.estado === 'error' && <p className="text-xs text-red-700">{m.error}</p>}
      <CamposMail campos={campos} valores={vals} onChange={setVals} />
      {(['para', 'cc', 'asunto'] as const).map((k) => (
        <div key={k}>
          <label className="label">{k === 'para' ? 'Para' : k === 'cc' ? 'CC' : 'Asunto'}</label>
          <input className="input-field" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })}
            placeholder={k === 'para' ? 'mail@ds.com.ar, otro@ds.com.ar' : ''} />
        </div>
      ))}
      <div>
        <label className="label">Mensaje</label>
        <textarea className="input-field h-64 font-sans" value={f.cuerpo} onChange={(e) => setF({ ...f, cuerpo: e.target.value })} />
      </div>
      {archivos.length > 0 && (
        <div>
          <label className="label">Adjuntar del Drive del distribuidor</label>
          <div className="max-h-32 overflow-y-auto border border-oag-border rounded p-1">
            {archivos.map((a) => (
              <label key={a.id} className="flex items-center gap-2 text-xs px-1 py-0.5 hover:bg-oag-zebra cursor-pointer">
                <input type="checkbox" checked={adj.includes(a.id)} onChange={() => setAdj((x) => (x.includes(a.id) ? x.filter((i) => i !== a.id) : [...x, a.id]))} />
                <span className="truncate">{a.nombre}</span><span className="text-oag-muted ml-auto">{a.carpeta.split('/').pop()}</span>
              </label>
            ))}
          </div>
        </div>
      )}
      <div className="flex gap-2 pt-2">
        <button className="btn-primary flex items-center gap-1" disabled={!!ocupado || !f.para.trim() || faltaCampo} title={faltaCampo ? 'Completá los datos del mail' : undefined} onClick={() => accion('enviar')}>
          {ocupado === 'enviar' ? <Loader size={13} className="animate-spin" /> : <Send size={13} />} Aprobar y enviar
        </button>
        <button className="btn-secondary" disabled={!!ocupado} onClick={() => accion('guardar')}>Guardar</button>
        <button className="btn-secondary ml-auto flex items-center gap-1 text-red-700" disabled={!!ocupado} onClick={() => accion('descartar')}><Trash2 size={13} /> Descartar</button>
      </div>
    </div>
  )
}

function Redactar({ inicial, cerrar, creado }: { inicial: { expediente_id?: number; responde_a?: number }; cerrar: () => void; creado: (id: number) => void }) {
  const { data: exps = [] } = useQuery<any[]>({ queryKey: ['expedientes'], queryFn: () => expedientesAPI.listar().then((r) => r.data) })
  const { data: pls = [] } = useQuery<any[]>({ queryKey: ['mail-plantillas'], queryFn: () => mailAPI.plantillas().then((r) => r.data) })
  const [exp, setExp] = useState<string>(inicial.expediente_id ? String(inicial.expediente_id) : '')
  const [pl, setPl] = useState('')
  const [creando, setCreando] = useState(false)
  const { push } = useNotificationStore()
  const crear = async () => {
    setCreando(true)
    try {
      const r = await mailAPI.redactar({ expediente_id: Number(exp), plantilla_id: pl ? Number(pl) : undefined, responde_a: inicial.responde_a })
      creado(r.data.id)
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo crear el mail') } finally { setCreando(false) }
  }
  return (
    <div className="fixed inset-0 bg-black/30 z-50 flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[480px] p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-sm flex items-center gap-2"><MailIcon size={15} />{inicial.responde_a ? 'Responder' : 'Nuevo mail'}</h3>
          <button onClick={cerrar}><X size={16} className="text-oag-muted" /></button>
        </div>
        <div>
          <label className="label">Distribuidor</label>
          <select className="input-field" value={exp} disabled={!!inicial.responde_a} onChange={(e) => setExp(e.target.value)}>
            <option value="">Elegí el distribuidor…</option>
            {exps.map((e) => <option key={e.id} value={e.id}>{e.nombre_distribuidor} {e.anio_analisis}</option>)}
          </select>
        </div>
        <div>
          <label className="label">Plantilla (opcional)</label>
          <select className="input-field" value={pl} onChange={(e) => setPl(e.target.value)}>
            <option value="">Sin plantilla</option>
            {pls.filter((p) => p.activa).map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
          </select>
        </div>
        <p className="text-xs text-oag-muted">Se crea como borrador en "Para aprobar": lo revisás, lo editás y lo enviás.</p>
        <div className="flex justify-end gap-2">
          <button className="btn-secondary" onClick={cerrar}>Cancelar</button>
          <button className="btn-primary" disabled={!exp || creando} onClick={crear}>{creando ? 'Creando…' : 'Continuar'}</button>
        </div>
      </div>
    </div>
  )
}

const MAILS_FLUJO: [string, string][] = [
  ['MAIL_APERTURA_SYN', 'Botón: tabla de apertura a SYN (al aprobar la supervisión del IPSS)'],
  ['MAIL_CIERRE', 'Botón: pedido de reunión de cierre al DS'],
  ['MAIL_INFORME_DS', 'Botón: informe final y certificación al DS'],
  ['MAIL_INFORME_SYN', 'Aviso a Syngenta al publicar en su dashboard'],
]

const VARIABLES = ['ds', 'cuit', 'anio', 'contacto', 'auditor', 'auditor_email', 'etapa', 'fecha_hoy', 'expediente']

function Plantillas({ esAdmin }: { esAdmin: boolean }) {
  const qc = useQueryClient()
  const etapas = useEtapas()
  const { push } = useNotificationStore()
  const { data: pls = [] } = useQuery<any[]>({ queryKey: ['mail-plantillas'], queryFn: () => mailAPI.plantillas().then((r) => r.data) })
  const vacia = { nombre: '', etapa: '', destinatario: 'ds', para_fijo: '', cc: '', asunto: '', cuerpo: '', activa: true }
  const [f, setF] = useState<any | null>(null)
  const porEtapa = useMemo(() => new Map(etapas.map((e) => [e.codigo, e.nombre])), [etapas])

  const guardar = async () => {
    try {
      const d = { ...f, etapa: f.etapa || null }
      if (f.id) await mailAPI.editarPlantilla(f.id, d); else await mailAPI.crearPlantilla(d)
      push('success', 'Plantilla guardada'); setF(null)
      qc.invalidateQueries({ queryKey: ['mail-plantillas'] })
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo guardar') }
  }

  return (
    <div className="flex gap-4 flex-1 min-h-0">
      <div className="w-96 card overflow-y-auto flex-shrink-0">
        {esAdmin && (
          <button className="w-full text-left px-3 py-2 text-xs text-oag-blue border-b border-oag-border flex items-center gap-1 hover:bg-oag-zebra" onClick={() => setF(vacia)}>
            <Plus size={12} /> Nueva plantilla
          </button>
        )}
        {!pls.length && <p className="text-xs text-oag-muted text-center py-10">Todavía no hay plantillas.</p>}
        {pls.map((p) => (
          <button key={p.id} onClick={() => setF({ ...p, etapa: p.etapa || '' })}
            className={cn('w-full text-left px-3 py-2 border-b border-oag-border hover:bg-oag-zebra', !p.activa && 'opacity-50', f?.id === p.id && 'bg-oag-accent/15')}>
            <div className="text-sm font-medium">{p.nombre}</div>
            <div className="text-xs text-oag-muted">{p.etapa ? (MAILS_FLUJO.find(([c]) => c === p.etapa)?.[1] ?? `Al entrar a: ${porEtapa.get(p.etapa) ?? p.etapa}`) : 'Manual'}{!p.activa && ' · desactivada'}</div>
          </button>
        ))}
      </div>
      <div className="flex-1 card p-5 overflow-y-auto">
        {!f ? <p className="text-sm text-oag-muted text-center py-20">Elegí una plantilla{esAdmin ? ' o creá una nueva' : ''}</p> : (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div><label className="label">Nombre</label><input className="input-field" disabled={!esAdmin} value={f.nombre} onChange={(e) => setF({ ...f, nombre: e.target.value })} /></div>
              <div>
                <label className="label">Se arma al entrar a la etapa</label>
                <select className="input-field" disabled={!esAdmin} value={f.etapa} onChange={(e) => setF({ ...f, etapa: e.target.value })}>
                  <option value="">Ninguna (uso manual)</option>
                  <optgroup label="Estado del CRM (contacto y programación de bajada: al enviarse pasa a ese estado; el resto: se arma al entrar)">
                    {etapas.map((e) => <option key={e.codigo} value={e.codigo}>{e.nombre}</option>)}
                  </optgroup>
                  <optgroup label="Mails de los botones del flujo">
                    {MAILS_FLUJO.map(([c, n]) => <option key={c} value={c}>{n}</option>)}
                  </optgroup>
                </select>
              </div>
              <div>
                <label className="label">Destinatario</label>
                <select className="input-field" disabled={!esAdmin} value={f.destinatario} onChange={(e) => setF({ ...f, destinatario: e.target.value })}>
                  <option value="ds">El DS (sus mails y contactos)</option>
                  <option value="fijo">Direcciones fijas (Syngenta, supervisor…)</option>
                  <option value="manual">Lo completa el auditor</option>
                </select>
              </div>
              {f.destinatario === 'fijo' && (
                <div><label className="label">Para (fijo)</label><input className="input-field" disabled={!esAdmin} value={f.para_fijo || ''} onChange={(e) => setF({ ...f, para_fijo: e.target.value })} /></div>
              )}
              <div><label className="label">CC</label><input className="input-field" disabled={!esAdmin} value={f.cc || ''} onChange={(e) => setF({ ...f, cc: e.target.value })} /></div>
            </div>
            <div><label className="label">Asunto</label><input className="input-field" disabled={!esAdmin} value={f.asunto} onChange={(e) => setF({ ...f, asunto: e.target.value })} /></div>
            <div><label className="label">Mensaje</label><textarea className="input-field h-64 font-sans" disabled={!esAdmin} value={f.cuerpo} onChange={(e) => setF({ ...f, cuerpo: e.target.value })} /></div>
            <p className="text-xs text-oag-muted">Variables: {VARIABLES.map((v) => <code key={v} className="mr-1.5 bg-oag-zebra px-1 rounded">{`{{${v}}}`}</code>)}
              <br />La referencia del distribuidor ([OGSA-n]) se agrega sola al asunto: así se reconocen las respuestas.</p>
            {esAdmin && (
              <div className="flex gap-2">
                <label className="text-xs flex items-center gap-1 mr-auto"><input type="checkbox" checked={f.activa} onChange={(e) => setF({ ...f, activa: e.target.checked })} /> Activa</label>
                <button className="btn-secondary" onClick={() => setF(null)}>Cancelar</button>
                <button className="btn-primary" disabled={!f.nombre || !f.asunto || !f.cuerpo} onClick={guardar}>Guardar</button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}


/** Hilo completo con cada DS: todo lo enviado y recibido, en orden, para tener el contexto entero. */
function Conversaciones({ dsInicial, onResponder }: { dsInicial?: number; onResponder: (m: any) => void }) {
  const [ds, setDs] = useState<number | undefined>(dsInicial)
  const [buscar, setBuscar] = useState('')
  const [abiertos, setAbiertos] = useState<Record<number, boolean>>({})
  const navigate = useNavigate()
  const { data: lista = [], isLoading } = useQuery<any[]>({ queryKey: ['mail-conversaciones'], queryFn: () => mailAPI.conversaciones().then((r) => r.data) })
  const { data: hilo, isLoading: cargando } = useQuery<any>({
    queryKey: ['mail-conversacion', ds], queryFn: () => mailAPI.conversacion(ds!).then((r) => r.data), enabled: !!ds,
  })
  useEffect(() => { if (!ds && lista.length) setDs(lista[0].distribuidor_id) }, [lista, ds])
  const filtrada = lista.filter((c) => !buscar || `${c.nombre} ${c.cuit}`.toLowerCase().includes(buscar.toLowerCase()))
  const mensajes: any[] = hilo?.mensajes || []
  // Los últimos 3 mensajes se ven abiertos; el resto se abre con un clic
  const abierto = (m: any, i: number) => abiertos[m.id] ?? (i >= mensajes.length - 3)
  const actual = lista.find((c) => c.distribuidor_id === ds)

  return (
    <div className="flex gap-4 flex-1 min-h-0">
      <div className="w-80 card flex flex-col flex-shrink-0 min-h-0">
        <div className="p-2 border-b border-oag-border relative">
          <Search size={13} className="absolute left-4 top-4 text-oag-muted" />
          <input className="input-field !pl-7 !text-xs" placeholder="Buscar DS" value={buscar} onChange={(e) => setBuscar(e.target.value)} />
        </div>
        <div className="overflow-y-auto flex-1">
          {isLoading && <Loader className="animate-spin text-oag-muted m-4" />}
          {!isLoading && !filtrada.length && <p className="text-xs text-oag-muted text-center py-10">Todavía no hay conversaciones.</p>}
          {filtrada.map((c) => (
            <button key={c.distribuidor_id} onClick={() => { setDs(c.distribuidor_id); setAbiertos({}) }}
              className={cn('w-full text-left px-3 py-2 border-b border-oag-border hover:bg-oag-zebra', ds === c.distribuidor_id && 'bg-oag-accent/15')}>
              <div className="flex items-center gap-2 text-xs">
                <span className="font-medium truncate flex-1">{c.nombre}</span>
                <span className="text-oag-muted whitespace-nowrap">{c.ultimo ? formatDate(c.ultimo) : ''}</span>
              </div>
              <div className="text-xs text-oag-muted truncate">{c.ultimo_asunto}</div>
              <div className="text-[10px] text-oag-muted mt-0.5">{c.mensajes} mails · {c.recibidos} recibidos · {c.enviados} enviados</div>
            </button>
          ))}
        </div>
      </div>
      <div className="flex-1 card min-w-0 flex flex-col min-h-0">
        {!ds ? <p className="text-sm text-oag-muted text-center py-20">Elegí un DS</p> : cargando || !hilo ? <Loader className="animate-spin text-oag-muted m-6" /> : (
          <>
            <div className="px-5 py-3 border-b border-oag-border flex items-center gap-3">
              <div className="flex-1 min-w-0">
                <h2 className="font-semibold text-sm">{actual?.nombre}</h2>
                <p className="text-xs text-oag-muted">{mensajes.length} mails en total, de todos los expedientes del DS</p>
              </div>
              <button className="text-xs text-oag-blue hover:underline" onClick={() => setAbiertos(Object.fromEntries(mensajes.map((m) => [m.id, true])))}>Abrir todos</button>
              <button className="text-xs text-oag-blue hover:underline" onClick={() => setAbiertos(Object.fromEntries(mensajes.map((m) => [m.id, false])))}>Cerrar todos</button>
            </div>
            {Object.keys(hilo.resumenes || {}).length > 0 && (
              <div className="mx-5 mt-3 rounded border border-violet-200 bg-violet-50/60 p-2 text-xs space-y-1">
                <div className="font-semibold text-violet-900 flex items-center gap-1"><Sparkles size={12} /> Resumen de la IA</div>
                {Object.entries(hilo.resumenes).map(([exp, res]: any) => (
                  <p key={exp}><b>Exp. #{exp}:</b> {res}</p>
                ))}
              </div>
            )}
            <div className="overflow-y-auto flex-1 p-5 space-y-3">
              {mensajes.map((m, i) => {
                const entra = m.direccion === 'in'
                const ab = abierto(m, i)
                return (
                  <div key={m.id} className={cn('rounded-lg border max-w-[85%]', entra ? 'border-oag-border bg-white mr-auto' : 'border-oag-accent/40 bg-oag-zebra ml-auto')}>
                    <button className="w-full text-left px-3 py-2 flex items-center gap-2" onClick={() => setAbiertos((a) => ({ ...a, [m.id]: !ab }))}>
                      {entra ? <ArrowDownLeft size={13} className="text-blue-600 flex-shrink-0" /> : <ArrowUpRight size={13} className="text-green-700 flex-shrink-0" />}
                      <span className="text-xs font-medium truncate">{entra ? m.de : `O&G → ${m.para}`}</span>
                      {m.estado === 'pendiente' && <span className="text-[10px] px-1.5 rounded bg-amber-100 text-amber-800">sin enviar</span>}
                      {m.estado === 'error' && <span className="text-[10px] px-1.5 rounded bg-red-100 text-red-700">error</span>}
                      <span className="text-[10px] text-oag-muted ml-auto whitespace-nowrap">{m.fecha && hora(m.fecha)}</span>
                    </button>
                    <div className="px-3 pb-2 -mt-1 text-xs text-oag-muted truncate">{m.asunto}{m.anio ? ` · exp. ${m.anio}` : ''}</div>
                    {ab && (
                      <div className="px-3 pb-3 space-y-2">
                        {entra && m.ia?.resumen_mail && (
                          <p className="text-xs bg-violet-50 border border-violet-200 rounded px-2 py-1"><Sparkles size={11} className="inline mr-1 text-violet-700" />{m.ia.resumen_mail}</p>
                        )}
                        <pre className="text-sm whitespace-pre-wrap font-sans text-oag-text">{m.cuerpo}</pre>
                        {m.adjuntos?.length > 0 && (
                          <div className="flex flex-wrap gap-1">{m.adjuntos.map((a: any, j: number) => (
                            <span key={j} className="text-[11px] border border-oag-border rounded px-1.5 py-0.5 flex items-center gap-1"><Paperclip size={10} />{a.nombre}</span>
                          ))}</div>
                        )}
                        <div className="flex gap-3">
                          {entra && m.expediente_id && (
                            <button className="text-xs text-oag-blue hover:underline inline-flex items-center gap-1" onClick={() => onResponder(m)}><Reply size={11} />Responder</button>
                          )}
                          {m.expediente_id && (
                            <button className="text-xs text-oag-blue hover:underline inline-flex items-center gap-1" onClick={() => navigate(`/expediente/${m.expediente_id}`)}>Abrir distribuidor <ExternalLink size={11} /></button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
