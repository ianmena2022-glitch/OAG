import React, { useEffect, useMemo, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useEnCurso, useEstoyMirando, useReloj } from '../../lib/ejecuciones'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  FlaskConical, Plus, Trash2, Upload, Loader, Sparkles, CheckCircle, AlertTriangle, ExternalLink,
  ChevronDown, ChevronRight, Bug, MessageSquare,
} from 'lucide-react'
import { testingAPI } from '../../lib/api'
import { useAuthStore, useNotificationStore, isAdminRole } from '../../store'
import { cn, formatDate, formatUSD, mascaraCUIT, PASO_LABELS } from '../../lib/utils'

/**
 * Testing con casos resueltos: los auditores cargan un DS del año pasado (caso de prueba),
 * le suben los archivos de entrada y ejecutan los pasos en el distribuidor, y acá suben los
 * archivos que resolvieron a mano en cada paso. La IA (Opus) entiende el archivo resuelto,
 * lo compara con lo que hizo el sistema y guarda los problemas en una base para corregirlos.
 */
const PASOS = [1, 2, 3, 4, 5]
const CLASIF: Record<string, [string, string]> = {
  sistema: ['Error del sistema', 'bg-red-100 text-red-800 border-red-300'],
  criterio: ['Criterio a definir', 'bg-amber-100 text-amber-900 border-amber-300'],
  archivo_resuelto: ['Error en el archivo resuelto', 'bg-slate-100 text-slate-700 border-slate-300'],
  informacion: ['Datos de entrada', 'bg-blue-100 text-blue-800 border-blue-300'],
}
const ESTADOS: Record<string, string> = { abierto: 'Abierto', en_analisis: 'En análisis', resuelto: 'Resuelto', descartado: 'Descartado' }
const err = (e: any, def: string) => e?.response?.data?.detail || def

export default function TestingPage() {
  const [vista, setVista] = useState<'casos' | 'problemas'>('casos')
  const { data: abiertos = [] } = useQuery<any[]>({
    queryKey: ['testing-problemas', 'abierto', ''],
    queryFn: () => testingAPI.problemas({ estado: 'abierto' }).then((r) => r.data),
  })
  return (
    <div className="p-6 space-y-4 max-w-7xl">
      <div>
        <h1 className="text-lg font-semibold text-oag-text flex items-center gap-2"><FlaskConical size={18} />Testing con casos resueltos</h1>
        <p className="text-xs text-oag-muted mt-1">
          Cargá un distribuidor del año pasado, ejecutá los pasos con sus archivos de entrada y subí acá lo que resolviste a mano en cada
          paso. La IA lo compara con el sistema, explica cada diferencia y guarda los problemas para corregirlos.
        </p>
      </div>
      <div className="flex gap-1 border-b border-oag-border">
        {[['casos', 'Casos de prueba'], ['problemas', `Problemas${abiertos.length ? ` (${abiertos.length} abiertos)` : ''}`]].map(([k, l]) => (
          <button key={k} onClick={() => setVista(k as any)}
            className={cn('px-3 py-2 text-sm -mb-px border-b-2', vista === k ? 'border-oag-blue text-oag-text font-medium' : 'border-transparent text-oag-muted')}>{l}</button>
        ))}
      </div>
      {vista === 'casos' ? <Casos /> : <Problemas />}
    </div>
  )
}

// ── Casos ─────────────────────────────────────────────────────────────────────

function Casos() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { data: casos = [], isLoading } = useQuery<any[]>({ queryKey: ['testing-casos'], queryFn: () => testingAPI.casos().then((r) => r.data) })
  const [sel, setSel] = useState<number | null>(null)
  const [nuevo, setNuevo] = useState({ nombre_distribuidor: '', cuit_distribuidor: '', anio_analisis: new Date().getFullYear() - 1 })
  const [creando, setCreando] = useState(false)
  const caso = casos.find((c) => c.id === sel) || casos[0]
  useEstoyMirando(caso?.id, null, true)
  // Desde la isla de ejecuciones: abrir ese caso
  const location = useLocation()
  useEffect(() => { const c = (location.state as any)?.caso; if (c) setSel(c) }, [location.key])
  const { data: existentes = [] } = useQuery<any[]>({ queryKey: ['testing-existentes'], queryFn: () => testingAPI.existentes().then((r) => r.data) })
  const [existente, setExistente] = useState('')

  const agregar = async () => {
    setCreando(true)
    try {
      const r = await testingAPI.agregarExistente(Number(existente))
      setExistente('')
      await qc.invalidateQueries({ queryKey: ['testing-casos'] })
      qc.invalidateQueries({ queryKey: ['testing-existentes'] })
      setSel(r.data.id)
      push('success', 'Distribuidor agregado a Testing')
    } catch (e) { push('error', err(e, 'No se pudo agregar')) } finally { setCreando(false) }
  }

  const crear = async () => {
    setCreando(true)
    try {
      const r = await testingAPI.crearCaso(nuevo)
      setNuevo({ ...nuevo, nombre_distribuidor: '', cuit_distribuidor: '' })
      await qc.invalidateQueries({ queryKey: ['testing-casos'] })
      setSel(r.data.id)
      push('success', 'Caso de prueba creado')
    } catch (e) { push('error', err(e, 'No se pudo crear')) } finally { setCreando(false) }
  }

  return (
    <div className="grid lg:grid-cols-[280px_1fr] gap-4">
      <div className="space-y-3">
        <div className="card p-3 space-y-2">
          <p className="text-xs font-semibold uppercase">Nuevo caso</p>
          <input className="input-field" placeholder="Razón social del DS" value={nuevo.nombre_distribuidor}
            onChange={(e) => setNuevo({ ...nuevo, nombre_distribuidor: e.target.value })} />
          <input className="input-field" placeholder="CUIT (XX-XXXXXXXX-X)" inputMode="numeric" value={nuevo.cuit_distribuidor}
            onChange={(e) => setNuevo({ ...nuevo, cuit_distribuidor: mascaraCUIT(e.target.value) })} />
          <input className="input-field" type="number" value={nuevo.anio_analisis}
            onChange={(e) => setNuevo({ ...nuevo, anio_analisis: Number(e.target.value) })} />
          <button className="btn-primary w-full flex items-center justify-center gap-1" disabled={!nuevo.nombre_distribuidor.trim() || creando} onClick={crear}>
            {creando ? <Loader size={13} className="animate-spin" /> : <Plus size={13} />} Crear caso
          </button>
        </div>
        <div className="card p-3 space-y-2">
          <p className="text-xs font-semibold uppercase">Agregar un distribuidor existente</p>
          <p className="text-[11px] text-oag-muted">Para comparar un DS que ya se trabaja en Distribuidores. Sigue siendo un distribuidor normal.</p>
          <select className="input-field" value={existente} onChange={(e) => setExistente(e.target.value)}>
            <option value="">Elegí un distribuidor…</option>
            {existentes.map((d) => <option key={d.id} value={d.id}>{d.ds} · {d.anio}</option>)}
          </select>
          <button className="btn-secondary w-full flex items-center justify-center gap-1" disabled={!existente || creando} onClick={agregar}>
            <Plus size={13} /> Agregar a Testing
          </button>
        </div>
        <div className="card p-2 space-y-1">
          {isLoading && <p className="text-xs text-oag-muted p-2">Cargando…</p>}
          {!isLoading && !casos.length && <p className="text-xs text-oag-muted p-2">Todavía no hay casos de prueba.</p>}
          {casos.map((c) => (
            <button key={c.id} onClick={() => setSel(c.id)}
              className={cn('w-full text-left rounded px-2 py-1.5 text-sm hover:bg-oag-zebra', caso?.id === c.id && 'bg-oag-zebra ring-1 ring-oag-blue')}>
              <div className="font-medium truncate">{c.ds} <span className="text-oag-muted font-normal">{c.anio}</span>
                {c.existente && <span className="ml-1 text-[10px] uppercase text-oag-blue">real</span>}</div>
              <div className="text-[11px] text-oag-muted flex gap-2">
                <span>{c.pasos_completados.length}/5 pasos</span>
                <span>{Object.keys(c.comparaciones).length} comparados</span>
                {c.problemas_abiertos > 0 && <span className="text-red-700">{c.problemas_abiertos} problemas</span>}
              </div>
            </button>
          ))}
        </div>
      </div>
      {caso ? <DetalleCaso caso={caso} /> : <div className="card p-6 text-sm text-oag-muted">Creá un caso para empezar.</div>}
    </div>
  )
}

function DetalleCaso({ caso }: { caso: any }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { user } = useAuthStore()
  const { data: comps = [] } = useQuery<any[]>({
    queryKey: ['testing-comparaciones', caso.id],
    queryFn: () => testingAPI.comparaciones(caso.id).then((r) => r.data),
  })
  const { data: controles = {} } = useQuery<Record<string, any>>({
    queryKey: ['testing-controles', caso.id],
    queryFn: () => testingAPI.controles(caso.id).then((r) => r.data),
  })
  const ultima = useMemo(() => {
    const m: Record<number, any> = {}
    comps.forEach((c) => { if (!m[c.paso]) m[c.paso] = c })
    return m
  }, [comps])

  const borrar = async () => {
    const msg = caso.existente
      ? `¿Sacar ${caso.ds} ${caso.anio} de Testing? El distribuidor no se toca, y sus archivos resueltos y comparaciones se conservan.`
      : `¿Borrar el caso de prueba ${caso.ds} ${caso.anio}? Se borran sus archivos y comparaciones (los problemas guardados quedan).`
    if (!window.confirm(msg)) return
    try { await testingAPI.borrarCaso(caso.id); qc.invalidateQueries({ queryKey: ['testing-casos'] }); qc.invalidateQueries({ queryKey: ['testing-existentes'] }) }
    catch (e) { push('error', err(e, 'No se pudo borrar')) }
  }

  return (
    <div className="space-y-3 min-w-0">
      <div className="card p-4 flex items-center gap-3 flex-wrap">
        <div className="flex-1 min-w-[220px]">
          <p className="font-semibold">{caso.ds} <span className="text-oag-muted font-normal">{caso.anio}{caso.cuit ? ` · CUIT ${caso.cuit}` : ''}</span></p>
          <p className="text-xs text-oag-muted">Creado por {caso.creado_por}{caso.created_at ? ` el ${formatDate(caso.created_at)}` : ''}</p>
        </div>
        <button className="btn-primary !text-xs flex items-center gap-1" onClick={() => navigate(`/expediente/${caso.id}`)}>
          <ExternalLink size={12} /> Abrir distribuidor
        </button>
        {caso.existente
          ? <button className="btn-secondary !text-xs flex items-center gap-1" onClick={borrar}><Trash2 size={12} />Sacar de Testing</button>
          : (isAdminRole(user?.role) || caso.creado_por === user?.nombre) &&
            <button className="btn-secondary !text-xs text-red-700 flex items-center gap-1" onClick={borrar}><Trash2 size={12} />Borrar</button>}
      </div>
      <div className="text-xs rounded bg-blue-50 text-blue-900 px-3 py-2">
        <b>Cómo se usa:</b> 1) abrí el distribuidor, subí los archivos de entrada (ERP, ARCA, CRM…) y ejecutá los pasos;
        2) acá, en cada paso, subí el archivo que resolviste a mano; 3) tocá <b>Comparar con IA</b>.
      </div>
      {PASOS.map((p) => <PasoCaso key={p} caso={caso} paso={p} comp={ultima[p]} control={controles[p]} />)}
    </div>
  )
}

function PasoCaso({ caso, paso, comp, control }: { caso: any; paso: number; comp?: any; control?: any }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [subiendo, setSubiendo] = useState(false)
  const [enviando, setComparando] = useState(false)
  const enCurso = useEnCurso(caso.id).del('comparacion', paso)
  const reloj = useReloj(enCurso)
  const comparando = enviando || !!enCurso
  const ejecutado = caso.pasos_completados.includes(paso)
  const resueltos: any[] = caso.resueltos[String(paso)] || caso.resueltos[paso] || []
  const refrescar = () => { qc.invalidateQueries({ queryKey: ['testing-casos'] }); qc.invalidateQueries({ queryKey: ['testing-comparaciones', caso.id] }); qc.invalidateQueries({ queryKey: ['testing-controles', caso.id] }); qc.invalidateQueries({ queryKey: ['testing-problemas'] }) }

  const subir = async (files: FileList | null) => {
    if (!files?.length) return
    setSubiendo(true)
    try { for (const f of Array.from(files)) await testingAPI.subirResuelto(caso.id, paso, f); refrescar() }
    catch (e) { push('error', err(e, 'No se pudo subir')) } finally { setSubiendo(false) }
  }
  const comparar = async () => {
    setComparando(true)
    try {
      const r = await testingAPI.comparar(caso.id, paso)
      const d = r.data.resultado?.diferencias || []
      push('success', r.data.resultado?.coincide ? 'Coincide con el archivo resuelto' : `${d.length} diferencias encontradas`)
      refrescar()
    } catch (e) { push('error', err(e, 'No se pudo comparar')) } finally { setComparando(false) }
  }

  return (
    <div className="card p-3 space-y-2">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="font-semibold text-sm uppercase flex-1">{PASO_LABELS[paso] || `Paso ${paso}`}</span>
        <span className={cn('text-[11px] px-1.5 rounded', ejecutado ? 'bg-green-100 text-green-800' : 'bg-slate-100 text-oag-muted')}>
          {ejecutado ? 'Ejecutado en el sistema' : 'Sin ejecutar en el sistema'}</span>
        {comp && <span className={cn('text-[11px] px-1.5 rounded', comp.resultado?.coincide ? 'bg-green-100 text-green-800' : 'bg-amber-100 text-amber-900')}>
          {comp.resultado?.coincide ? 'Coincide' : `${(comp.resultado?.diferencias || []).length} diferencias`}</span>}
      </div>
      <div className="flex items-center gap-2 flex-wrap text-xs">
        {resueltos.map((a) => (
          <span key={a.id} className="inline-flex items-center gap-1 border border-oag-border rounded px-1.5 py-0.5">
            {a.nombre}
            <button title="Sacar" onClick={async () => { await testingAPI.borrarResuelto(a.id); refrescar() }}><Trash2 size={11} className="text-oag-muted" /></button>
          </span>
        ))}
        <label className="btn-secondary !text-xs flex items-center gap-1 cursor-pointer">
          {subiendo ? <Loader size={12} className="animate-spin" /> : <Upload size={12} />} Subir archivo resuelto
          <input type="file" multiple className="hidden" accept=".xlsx,.xls,.csv" onChange={(e) => { subir(e.target.files); e.target.value = '' }} />
        </label>
        <button className="btn-primary !text-xs flex items-center gap-1 ml-auto" disabled={!ejecutado || !resueltos.length || comparando || !!control?.reglas_nuevas} onClick={comparar}
          title={control?.reglas_nuevas ? 'Primero volvé a ejecutar los pasos que se indican abajo' : !ejecutado ? 'Primero ejecutá el paso en el distribuidor' : !resueltos.length ? 'Subí el archivo resuelto' : ''}>
          {comparando ? <Loader size={12} className="animate-spin" /> : <Sparkles size={12} />}
          {comparando ? `Comparando… ${reloj}` : comp ? 'Volver a comparar' : 'Comparar con IA'}
        </button>
      </div>
      {control && ejecutado && <ControlEntrePasos control={control} comparado={!!comp} />}
      {comp && <Resultado comp={comp} onCambio={refrescar} />}
    </div>
  )
}

const valor = (v: any, unidad = 'usd') => (v == null ? '—' : unidad === 'usd' ? formatUSD(v) : Number(v).toLocaleString('es-AR'))

/** Controles con los resultados de ahora, sin IA: los pasos cierran entre sí y qué cambió desde la última comparación. */
function ControlEntrePasos({ control, comparado }: { control: any; comparado: boolean }) {
  const [ver, setVer] = useState(false)
  const internos: any[] = control.internos || []
  const mal = internos.filter((c) => !c.ok)
  const cambios: any[] = control.cambios || []
  return (
    <div className="space-y-1.5 text-xs">
      {control.reglas_nuevas && (
        <div className="rounded bg-amber-50 text-amber-900 px-2 py-1.5">
          <p><b>Este resultado es anterior a un cambio del sistema.</b> Volvé a ejecutar, en este orden:{' '}
            {control.reglas_nuevas.pasos.map((p: number) => PASO_LABELS[p]).join(', ')}. Después compará.</p>
          {control.reglas_nuevas.cambios.map((c: any) => <p key={c.paso}>{PASO_LABELS[c.paso]}: {c.cambios.join('; ')}.</p>)}
        </div>
      )}
      {mal.map((c, i) => (
        <div key={i} className="rounded bg-red-50 text-red-900 px-2 py-1.5 flex gap-1.5">
          <AlertTriangle size={13} className="flex-shrink-0 mt-0.5" />
          <div>
            <b>No cierra: {c.control}.</b>{' '}
            {c.detalle || <>{c.donde}: {valor(c.valor)} · {c.contra}: {valor(c.esperado)} · diferencia {valor(c.diferencia)}.</>}{' '}
            {c.desactualizado ? `${c.contra} se ejecutó después: volvé a ejecutar este paso.` : 'Es un error del sistema.'}
          </div>
        </div>
      ))}
      {internos.length > 0 && !mal.length && (
        <button className="text-green-800 flex items-center gap-1" onClick={() => setVer(!ver)}>
          <CheckCircle size={12} />Los totales cierran con los otros pasos ({internos.length} controles)
          {ver ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        </button>
      )}
      {ver && !mal.length && (
        <ul className="pl-5 text-oag-muted list-disc">{internos.map((c, i) => <li key={i}>{c.control}: {valor(c.valor)}</li>)}</ul>
      )}
      {comparado && (control.ejecutado_despues || control.archivo_despues) && (
        <div className="rounded bg-amber-50 text-amber-900 px-2 py-1.5">
          <p><b>La comparación de abajo quedó vieja:</b>{' '}
            {control.ejecutado_despues ? 'el paso se volvió a ejecutar después.' : 'se subió otro archivo resuelto después.'} Volvé a comparar.</p>
          {cambios.map((c, i) => (
            <p key={i}>{c.nombre}: antes {valor(c.antes, c.unidad)}, ahora <b>{valor(c.ahora, c.unidad)}</b>
              {c.auditor != null && <> · auditor {valor(c.auditor, c.unidad)}</>}</p>
          ))}
        </div>
      )}
    </div>
  )
}

const ESTADO_CONTROL: Record<string, [string, string]> = {
  igual: ['Igual', 'text-green-800'], explicado: ['Explicado', 'text-green-800'],
  distinto: ['Sin explicar', 'text-red-700 font-semibold'], sin_dato: ['No está en el archivo', 'text-oag-muted'],
}

/** Totales del sistema contra los del archivo del auditor: cuenta exacta, con lo que explica cada diferencia. */
function ControlTotales({ control }: { control: any }) {
  const celda = 'border border-oag-border px-2 py-1 align-top'
  return (
    <div className="space-y-1">
      <p className="text-xs font-semibold uppercase">Control de totales <span className="font-normal normal-case text-oag-muted">(cuenta exacta, sin IA)</span></p>
      {control.error && <p className="text-xs text-red-800">{control.error}</p>}
      <table className="text-xs w-full border-collapse">
        <thead><tr className="bg-slate-100">{['Total', 'Sistema', 'Auditor', 'Diferencia', 'Resultado'].map((h, i) => (
          <th key={h} className={cn(celda, 'uppercase', i > 0 && i < 4 ? 'text-right' : 'text-left')}>{h}</th>))}</tr></thead>
        <tbody>{(control.totales || []).map((f: any) => {
          const [lab, cls] = ESTADO_CONTROL[f.estado] || [f.estado, '']
          return (
            <tr key={f.clave}>
              <td className={celda} title={f.fuente ? `Sale de: ${f.fuente}` : ''}>{f.nombre}</td>
              <td className={cn(celda, 'text-right whitespace-nowrap')}>{valor(f.sistema, f.unidad)}</td>
              <td className={cn(celda, 'text-right whitespace-nowrap')} title={f.fuente || ''}>{valor(f.auditor, f.unidad)}</td>
              <td className={cn(celda, 'text-right whitespace-nowrap')}>{valor(f.diferencia, f.unidad)}</td>
              <td className={celda}>
                <span className={cls}>{lab}{f.estado === 'distinto' && f.explicado.length > 0 ? `: ${valor(f.sin_explicar, f.unidad)}` : ''}</span>
                {f.explicado.map((x: any, i: number) => (
                  <p key={i} className="text-oag-muted">{valor(x.monto, f.unidad)}: {x.motivo}{x.ia ? ' (según la IA)' : ''}</p>))}
              </td>
            </tr>
          )
        })}</tbody>
      </table>
    </div>
  )
}

function Resultado({ comp, onCambio }: { comp: any; onCambio: () => void }) {
  const { push } = useNotificationStore()
  const [verEnt, setVerEnt] = useState(false)
  const r = comp.resultado || {}
  const guardar = async (i: number) => {
    try { await testingAPI.guardarProblema(comp.id, i); push('success', 'Guardado como problema'); onCambio() }
    catch (e) { push('error', err(e, 'No se pudo guardar')) }
  }
  return (
    <div className="border-t border-oag-border pt-2 space-y-2 text-sm">
      <p className="text-[11px] text-oag-muted">Comparado el {formatDate(comp.fecha)} por {comp.creado_por}{comp.costo_usd ? ` · costo IA USD ${Number(comp.costo_usd).toFixed(2)}` : ''}</p>
      {r.resumen && <p className="flex gap-1.5"><Sparkles size={13} className="text-oag-blue flex-shrink-0 mt-0.5" />{r.resumen}</p>}
      <button className="text-xs text-oag-blue flex items-center gap-1" onClick={() => setVerEnt(!verEnt)}>
        {verEnt ? <ChevronDown size={12} /> : <ChevronRight size={12} />} Cómo entendió la IA el archivo resuelto
      </button>
      {verEnt && <div className="text-xs whitespace-pre-wrap bg-slate-50 border border-oag-border rounded p-2 max-h-96 overflow-y-auto">{r.entendimiento}</div>}
      {r.control && ((r.control.totales || []).length > 0 || r.control.error) && <ControlTotales control={r.control} />}
      {r.control && r.totales?.length > 0 && <p className="text-xs font-semibold uppercase">Otros totales <span className="font-normal normal-case text-oag-muted">(según la IA)</span></p>}
      {r.totales?.length > 0 && (
        <table className="text-xs w-full border-collapse">
          <thead><tr className="bg-slate-100">{['Concepto', 'Sistema', 'Resuelto', 'Diferencia'].map((h) => <th key={h} className="border border-oag-border px-2 py-1 text-left uppercase">{h}</th>)}</tr></thead>
          <tbody>{r.totales.map((t: any, i: number) => (
            <tr key={i}><td className="border border-oag-border px-2 py-0.5">{t.concepto}</td><td className="border border-oag-border px-2 py-0.5">{t.sistema}</td>
              <td className="border border-oag-border px-2 py-0.5">{t.resuelto}</td><td className="border border-oag-border px-2 py-0.5">{t.diferencia}</td></tr>
          ))}</tbody>
        </table>
      )}
      {(r.diferencias || []).map((d: any, i: number) => {
        const [lab, cls] = CLASIF[d.clasificacion] || [d.clasificacion, 'bg-slate-100 text-slate-700 border-slate-300']
        return (
          <div key={i} className="border border-oag-border rounded p-2 space-y-1">
            <div className="flex items-start gap-2 flex-wrap">
              <span className={cn('text-[10px] px-1.5 rounded border uppercase font-semibold', cls)}>{lab}</span>
              <span className="font-medium flex-1">{d.titulo}</span>
              {d.problema_id
                ? <span className="text-[11px] text-red-700 flex items-center gap-1"><Bug size={11} />Problema #{d.problema_id}</span>
                : <button className="text-[11px] text-oag-blue hover:underline" onClick={() => guardar(i)}>Guardar como problema</button>}
            </div>
            {d.detalle && <p className="text-xs">{d.detalle}</p>}
            {d.causa_probable && <p className="text-xs"><b>Por qué:</b> {d.causa_probable}</p>}
            {d.evidencia && <p className="text-xs text-oag-muted"><b>Evidencia:</b> {d.evidencia}</p>}
            {d.impacto && <p className="text-xs text-oag-muted"><b>Impacto:</b> {d.impacto}</p>}
            {d.ejemplos?.length > 0 && <ul className="text-xs text-oag-muted list-disc pl-4">{d.ejemplos.slice(0, 8).map((x: string, j: number) => <li key={j}>{x}</li>)}</ul>}
            {d.sugerencia && <p className="text-xs"><b>Sugerencia:</b> {d.sugerencia}</p>}
          </div>
        )
      })}
      {r.observaciones?.length > 0 && (
        <div className="text-xs bg-slate-50 rounded p-2"><p className="font-semibold mb-0.5">Observaciones</p>
          <ul className="list-disc pl-4">{r.observaciones.map((o: string, i: number) => <li key={i}>{o}</li>)}</ul></div>
      )}
      {r.coincide && !(r.diferencias || []).length && <p className="text-xs text-green-800 flex items-center gap-1"><CheckCircle size={12} />Coincide con el archivo resuelto.</p>}
    </div>
  )
}

// ── Base de problemas ─────────────────────────────────────────────────────────

function Problemas() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { user } = useAuthStore()
  const [estado, setEstado] = useState('abierto')
  const [paso, setPaso] = useState('')
  const [abierto, setAbierto] = useState<number | null>(null)
  const [comentario, setComentario] = useState('')
  const { data: probs = [], isLoading } = useQuery<any[]>({
    queryKey: ['testing-problemas', estado, paso],
    queryFn: () => testingAPI.problemas({ estado: estado || undefined, paso: paso || undefined }).then((r) => r.data),
  })
  const actualizar = async (id: number, data: any) => {
    try { await testingAPI.actualizarProblema(id, data); setComentario(''); qc.invalidateQueries({ queryKey: ['testing-problemas'] }); qc.invalidateQueries({ queryKey: ['testing-casos'] }) }
    catch (e) { push('error', err(e, 'No se pudo guardar')) }
  }
  return (
    <div className="space-y-3">
      <div className="flex gap-2 items-center flex-wrap">
        <select className="input-field !w-auto" value={estado} onChange={(e) => setEstado(e.target.value)}>
          <option value="">Todos los estados</option>
          {Object.entries(ESTADOS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <select className="input-field !w-auto" value={paso} onChange={(e) => setPaso(e.target.value)}>
          <option value="">Todos los pasos</option>
          {PASOS.map((p) => <option key={p} value={p}>{PASO_LABELS[p]}</option>)}
        </select>
        <span className="text-xs text-oag-muted">{probs.length} problemas</span>
      </div>
      {isLoading && <p className="text-xs text-oag-muted">Cargando…</p>}
      {!isLoading && !probs.length && <div className="card p-6 text-sm text-oag-muted">No hay problemas con ese filtro.</div>}
      {probs.map((p) => {
        const [lab, cls] = CLASIF[p.clasificacion] || [p.clasificacion || '—', 'bg-slate-100 text-slate-700 border-slate-300']
        const open = abierto === p.id
        return (
          <div key={p.id} className="card p-3 space-y-2">
            <button className="w-full text-left flex items-start gap-2 flex-wrap" onClick={() => setAbierto(open ? null : p.id)}>
              {open ? <ChevronDown size={14} className="mt-0.5" /> : <ChevronRight size={14} className="mt-0.5" />}
              <span className="text-xs text-oag-muted">#{p.id}</span>
              <span className={cn('text-[10px] px-1.5 rounded border uppercase font-semibold', cls)}>{lab}</span>
              <span className="font-medium text-sm flex-1">{p.titulo}</span>
              <span className="text-xs text-oag-muted">{p.ds} {p.anio} · {p.paso_nombre}</span>
              <span className={cn('text-[11px] px-1.5 rounded', p.estado === 'resuelto' ? 'bg-green-100 text-green-800' : p.estado === 'descartado' ? 'bg-slate-100 text-oag-muted' : 'bg-red-100 text-red-800')}>{ESTADOS[p.estado]}</span>
            </button>
            {open && (
              <div className="pl-6 space-y-1.5 text-xs">
                {p.detalle && <p className="whitespace-pre-wrap">{p.detalle}</p>}
                {p.causa_probable && <p><b>Por qué:</b> {p.causa_probable}</p>}
                {p.evidencia && <p className="text-oag-muted"><b>Evidencia:</b> {p.evidencia}</p>}
                {p.sugerencia && <p><b>Sugerencia:</b> {p.sugerencia}</p>}
                <p className="text-oag-muted">{p.origen === 'ia' ? 'Detectado por la IA' : 'Guardado por un auditor'} · {p.creado_por} · {formatDate(p.created_at)}
                  {p.resuelto_en ? ` · resuelto por ${p.resuelto_por} el ${formatDate(p.resuelto_en)}` : ''}</p>
                {p.comentarios?.length > 0 && (
                  <div className="space-y-1 border-t border-oag-border pt-1.5">
                    {p.comentarios.map((c: any, i: number) => <p key={i}><MessageSquare size={11} className="inline mr-1 text-oag-muted" /><b>{c.user}</b> ({formatDate(c.fecha)}): {c.texto}</p>)}
                  </div>
                )}
                <div className="flex gap-2 items-center flex-wrap pt-1">
                  <input className="input-field flex-1 min-w-[200px] !text-xs" placeholder="Agregar un comentario" value={comentario}
                    onChange={(e) => setComentario(e.target.value)} />
                  <button className="btn-secondary !text-xs" disabled={!comentario.trim()} onClick={() => actualizar(p.id, { comentario })}>Comentar</button>
                  <select className="input-field !w-auto !text-xs" value={p.estado} onChange={(e) => actualizar(p.id, { estado: e.target.value })}>
                    {Object.entries(ESTADOS).filter(([k]) => k !== 'resuelto' || isAdminRole(user?.role) || p.estado === 'resuelto')
                      .map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                  </select>
                </div>
                {p.estado !== 'resuelto' && !isAdminRole(user?.role) && <p className="text-[11px] text-oag-muted"><AlertTriangle size={10} className="inline mr-0.5" />Lo marca como resuelto el admin.</p>}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
