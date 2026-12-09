import React, { useState } from 'react'
import { Lightbulb, Loader, RefreshCw, ChevronDown, ChevronRight, HelpCircle, Quote, AlertTriangle, Sparkles } from 'lucide-react'
import { cn, formatUSD } from '../lib/utils'
import ChatAnalisis, { Cita } from './ChatAnalisis'

/**
 * Análisis de diferencias del Cruce de Base de Datos, todo en una tarjeta:
 *  - conclusión y puente de conciliación,
 *  - hallazgos como TÍTULOS desplegables (alertas del cruce, hipótesis de la IA
 *    con su confianza, revisión del resultado): primero el pantallazo, después
 *    el detalle,
 *  - chat con la IA al pie, donde se puede citar cualquier hallazgo.
 */

export interface Hipotesis {
  titulo: string
  explicacion?: string
  fundamentos?: string
  evidencia?: string
  confianza?: 'alta' | 'media' | 'baja' | string
  comprobantes_afectados?: number
  monto_afectado_usd?: number
  como_verificar?: string
}

export interface AnalisisDatos {
  estado_general?: 'cierra' | 'cierra_con_observaciones' | 'no_cierra' | string
  conclusion?: string
  puente?: {
    diferencia_total_usd?: number
    causas?: { concepto: string; monto_usd?: number; comprobantes?: number }[]
    sin_explicar_usd?: number
  }
  hipotesis?: Hipotesis[]
  datos_faltantes?: string[]
  error?: string
}

export interface AlertaHallazgo {
  nivel?: 'info' | 'warning' | 'error' | string
  titulo?: string
  detalle?: string
  sugerencia?: string
}

const CONFIANZA: Record<string, string> = {
  alta: 'bg-green-100 text-green-800',
  media: 'bg-amber-100 text-amber-800',
  baja: 'bg-slate-100 text-slate-700',
}
const NIVEL: Record<string, { label: string; clase: string }> = {
  error: { label: 'crítico', clase: 'bg-red-100 text-red-800' },
  warning: { label: 'atención', clase: 'bg-orange-100 text-orange-800' },
  info: { label: 'info', clase: 'bg-blue-100 text-blue-800' },
}
const ESTADO: Record<string, { label: string; clase: string }> = {
  cierra: { label: 'Cierra', clase: 'bg-green-100 text-green-800' },
  cierra_con_observaciones: { label: 'Cierra con observaciones', clase: 'bg-amber-100 text-amber-800' },
  no_cierra: { label: 'No cierra', clase: 'bg-red-100 text-red-800' },
}

interface Props {
  expId: number
  datos?: AnalisisDatos | null
  hayDiferencias: boolean
  onGenerar: () => void
  generando: boolean
  /** Alertas estructurales del cruce (ej. comprobantes en gestión sin ARCA) */
  alertas?: AlertaHallazgo[]
  /** Revisión del resultado hecha por la IA validadora */
  revision?: AlertaHallazgo[]
}

type Item = {
  clave: string
  titulo: string
  badge?: { label: string; clase: string }
  monto?: number
  cuerpo: React.ReactNode
  textoCita: string
  extra?: React.ReactNode
}

function Seccion({ titulo, icono, items, abiertos, toggle, citar }: {
  titulo: string; icono: React.ReactNode; items: Item[]
  abiertos: Record<string, boolean>; toggle: (k: string) => void; citar: (c: Cita) => void
}) {
  if (!items.length) return null
  return (
    <div className="mt-3">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-indigo-900/70 mb-1.5 flex items-center gap-1">{icono}{titulo} ({items.length})</p>
      <div className="space-y-1.5">
        {items.map((it) => {
          const abierto = !!abiertos[it.clave]
          return (
            <div key={it.clave} className="bg-white border border-indigo-100 rounded-lg">
              <div className="flex items-center">
                <button type="button" className="flex-1 flex items-center gap-2 px-3 py-2 text-left min-w-0" onClick={() => toggle(it.clave)}>
                  {abierto ? <ChevronDown size={14} className="text-indigo-500 flex-shrink-0" /> : <ChevronRight size={14} className="text-indigo-500 flex-shrink-0" />}
                  <span className="text-sm font-medium text-oag-text flex-1 truncate" title={it.titulo}>{it.titulo}</span>
                  {it.monto ? <span className="text-xs font-mono text-oag-muted whitespace-nowrap">{formatUSD(it.monto)}</span> : null}
                  {it.badge && (
                    <span className={cn('text-[10px] px-2 py-0.5 rounded font-semibold uppercase whitespace-nowrap', it.badge.clase)}>{it.badge.label}</span>
                  )}
                </button>
                <button type="button" title="Citar en el chat para preguntar sobre esto"
                  className="px-2.5 py-2 text-indigo-400 hover:text-indigo-700"
                  onClick={() => citar({ titulo: it.titulo, texto: it.textoCita })}>
                  <Quote size={13} />
                </button>
              </div>
              {abierto && (
                <div className="px-3 pb-3 pl-8 space-y-1.5 text-xs leading-relaxed text-oag-text">
                  {it.cuerpo}
                  <div className="flex gap-3 items-start flex-wrap">
                    <button type="button" className="text-[11px] text-indigo-600 hover:underline inline-flex items-center gap-1"
                      onClick={() => citar({ titulo: it.titulo, texto: it.textoCita })}>
                      <Quote size={11} /> Preguntar sobre esto
                    </button>
                    {it.extra}
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default function HipotesisPanel({ expId, datos, hayDiferencias, onGenerar, generando, alertas = [], revision = [] }: Props) {
  const [abiertos, setAbiertos] = useState<Record<string, boolean>>({})
  const [verRazon, setVerRazon] = useState<Record<number, boolean>>({})
  const [cita, setCita] = useState<Cita | null>(null)
  if (!hayDiferencias && !datos && !alertas.length && !revision.length) return null

  const toggle = (k: string) => setAbiertos((a) => ({ ...a, [k]: !a[k] }))
  const puente = datos?.puente
  const estado = datos?.estado_general ? ESTADO[datos.estado_general] : undefined
  const hayAnalisis = !!datos && !datos.error

  const alertaItem = (prefijo: string) => (a: AlertaHallazgo, i: number): Item => ({
    clave: `${prefijo}${i}`,
    titulo: a.titulo || 'Observación',
    badge: NIVEL[a.nivel || 'info'] || NIVEL.info,
    textoCita: [a.detalle, a.sugerencia].filter(Boolean).join(' '),
    cuerpo: (
      <>
        {a.detalle && <p>{a.detalle}</p>}
        {a.sugerencia && <p className="text-indigo-900"><strong>Qué hacer:</strong> {a.sugerencia}</p>}
      </>
    ),
  })

  const itemsAlertas = alertas.map(alertaItem('a'))
  const itemsRevision = revision.map(alertaItem('r'))
  const itemsHipotesis: Item[] = (datos?.hipotesis || []).map((h, i) => ({
    clave: `h${i}`,
    titulo: h.titulo,
    monto: h.monto_afectado_usd,
    badge: h.confianza ? { label: `confianza ${h.confianza}`, clase: CONFIANZA[h.confianza] || CONFIANZA.baja } : undefined,
    textoCita: [h.explicacion, h.evidencia && `Evidencia: ${h.evidencia}`].filter(Boolean).join(' '),
    cuerpo: (
      <>
        {h.explicacion && <p>{h.explicacion}</p>}
        {h.evidencia && <p className="text-oag-muted"><strong className="text-oag-text">Evidencia:</strong> {h.evidencia}</p>}
        {h.comprobantes_afectados ? (
          <p className="text-oag-muted"><strong className="text-oag-text">Afecta:</strong> {h.comprobantes_afectados.toLocaleString('es-AR')} comprobantes</p>
        ) : null}
        {h.como_verificar && <p className="text-indigo-900"><strong>Cómo verificarlo:</strong> {h.como_verificar}</p>}
      </>
    ),
    extra: h.fundamentos ? (
      <div className="w-full">
        <button type="button" className="text-[11px] text-indigo-600 hover:underline" onClick={() => setVerRazon({ ...verRazon, [i]: !verRazon[i] })}>
          {verRazon[i] ? 'Ocultar fundamentos' : 'Ver fundamentos'}
        </button>
        {verRazon[i] && <p className="mt-1 p-2 rounded bg-indigo-50 text-indigo-950 whitespace-pre-line">{h.fundamentos}</p>}
      </div>
    ) : undefined,
  }))
  const todos = [...itemsAlertas, ...itemsHipotesis, ...itemsRevision]
  const todosAbiertos = todos.length > 0 && todos.every((t) => abiertos[t.clave])

  return (
    <div className="card p-4 border-indigo-200 bg-indigo-50/40">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2">
          <Lightbulb size={16} className="text-indigo-600 mt-0.5 flex-shrink-0" />
          <div>
            <div className="flex items-center gap-2">
              <p className="text-sm font-semibold text-indigo-900">Análisis de las diferencias</p>
              {estado && <span className={cn('text-[10px] px-2 py-0.5 rounded font-semibold uppercase', estado.clase)}>{estado.label}</span>}
            </div>
            <p className="text-xs text-indigo-800/80">
              Alertas del cruce, hipótesis de la IA y revisión del resultado. Son pistas para orientar la revisión:
              verificá cada una antes de concluir.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-shrink-0">
          {todos.length > 0 && (
            <button type="button" className="text-xs text-indigo-700 hover:underline"
              onClick={() => setAbiertos(Object.fromEntries(todos.map((t) => [t.clave, !todosAbiertos])))}>
              {todosAbiertos ? 'Cerrar todo' : 'Abrir todo'}
            </button>
          )}
          <button type="button" onClick={onGenerar} disabled={generando}
            className="btn-secondary text-xs flex items-center gap-1.5 flex-shrink-0" title="Volver a analizar con el resultado actual">
            {generando ? <Loader size={12} className="animate-spin" /> : <RefreshCw size={12} />}
            {generando ? 'Analizando...' : hayAnalisis ? 'Regenerar' : 'Analizar'}
          </button>
        </div>
      </div>

      {datos?.error && <p className="text-xs text-amber-800 mt-3">{datos.error}</p>}
      {!datos && !generando && hayDiferencias && (
        <p className="text-xs text-indigo-800 mt-3">Todavía no hay análisis de la IA para este resultado. Tocá "Analizar".</p>
      )}
      {generando && <p className="text-xs text-indigo-800 mt-3">La IA está revisando todos los comprobantes (puede tardar unos minutos)...</p>}

      {datos?.conclusion && <p className="text-sm text-indigo-950 mt-3 leading-relaxed">{datos.conclusion}</p>}

      {/* Puente de conciliación */}
      {puente && (puente.causas?.length ?? 0) > 0 && (
        <div className="mt-3 bg-white border border-indigo-100 rounded-lg p-3">
          <p className="text-xs font-semibold text-oag-text mb-2">De dónde sale la diferencia (gestión − ARCA)</p>
          <table className="w-full text-xs">
            <tbody>
              {puente.causas!.map((c, i) => (
                <tr key={i} className="border-b border-oag-border/50 last:border-0">
                  <td className="py-1 pr-2 text-oag-text">{c.concepto}</td>
                  <td className="py-1 pr-2 text-right text-oag-muted whitespace-nowrap">{c.comprobantes ? `${c.comprobantes.toLocaleString('es-AR')} comp.` : ''}</td>
                  <td className="py-1 text-right font-mono whitespace-nowrap">{formatUSD(c.monto_usd ?? 0)}</td>
                </tr>
              ))}
              {(puente.sin_explicar_usd ?? 0) !== 0 && (
                <tr>
                  <td className="py-1 pr-2 text-amber-800 font-medium">Sin explicar</td>
                  <td />
                  <td className="py-1 text-right font-mono text-amber-800">{formatUSD(puente.sin_explicar_usd ?? 0)}</td>
                </tr>
              )}
              <tr className="border-t border-oag-border">
                <td className="pt-1.5 pr-2 font-semibold text-oag-text">Diferencia total</td>
                <td />
                <td className="pt-1.5 text-right font-mono font-semibold">{formatUSD(puente.diferencia_total_usd ?? 0)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}

      <Seccion titulo="Alertas del cruce" icono={<AlertTriangle size={11} />} items={itemsAlertas} abiertos={abiertos} toggle={toggle} citar={setCita} />
      <Seccion titulo="Hipótesis de la IA" icono={<Lightbulb size={11} />} items={itemsHipotesis} abiertos={abiertos} toggle={toggle} citar={setCita} />
      <Seccion titulo="Revisión del resultado" icono={<Sparkles size={11} />} items={itemsRevision} abiertos={abiertos} toggle={toggle} citar={setCita} />

      {/* Datos que faltan */}
      {(datos?.datos_faltantes?.length ?? 0) > 0 && (
        <div className="mt-3 flex items-start gap-2 text-xs text-indigo-950">
          <HelpCircle size={14} className="text-indigo-600 mt-0.5 flex-shrink-0" />
          <div>
            <p className="font-semibold">Para terminar de cerrar, falta:</p>
            <ul className="list-disc pl-4 mt-0.5 space-y-0.5">
              {datos!.datos_faltantes!.map((d, i) => (
                <li key={i} className="group">
                  {d}
                  <button type="button" title="Citar en el chat" className="ml-1 text-indigo-400 hover:text-indigo-700 align-middle opacity-60 group-hover:opacity-100"
                    onClick={() => setCita({ titulo: 'Dato que falta', texto: d })}>
                    <Quote size={11} />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Chat siempre visible al pie: con o sin análisis de la IA, tiene el contexto del cruce */}
      <ChatAnalisis expId={expId} cita={cita} onQuitarCita={() => setCita(null)} />
    </div>
  )
}
