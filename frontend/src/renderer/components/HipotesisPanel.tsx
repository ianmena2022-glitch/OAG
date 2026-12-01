import React, { useState } from 'react'
import { Lightbulb, Loader, RefreshCw, ChevronDown, ChevronRight, HelpCircle, MessageSquare } from 'lucide-react'
import { cn, formatUSD } from '../lib/utils'
import ChatAnalisis from './ChatAnalisis'

/**
 * Análisis de diferencias con IA (una sola llamada en el Paso 1):
 * puente de conciliación + hipótesis razonadas + datos que faltan.
 * Son pistas para el auditor: cada hipótesis dice cómo verificarla.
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

const CONFIANZA: Record<string, string> = {
  alta: 'bg-green-100 text-green-800',
  media: 'bg-amber-100 text-amber-800',
  baja: 'bg-slate-100 text-slate-700',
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
}

export default function HipotesisPanel({ expId, datos, hayDiferencias, onGenerar, generando }: Props) {
  const [abiertas, setAbiertas] = useState<Record<number, boolean>>({ 0: true })
  const [verRazon, setVerRazon] = useState<Record<number, boolean>>({})
  const [chat, setChat] = useState<{ abierto: boolean; pregunta?: string }>({ abierto: false })
  if (!hayDiferencias && !datos) return null

  const lista = datos?.hipotesis || []
  const puente = datos?.puente
  const estado = datos?.estado_general ? ESTADO[datos.estado_general] : undefined

  return (
    <div className="card p-4 border-indigo-200 bg-indigo-50/40">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2">
          <Lightbulb size={16} className="text-indigo-600 mt-0.5 flex-shrink-0" />
          <div>
            <div className="flex items-center gap-2">
              <p className="text-sm font-semibold text-indigo-900">Análisis de las diferencias</p>
              {estado && (
                <span className={cn('text-[10px] px-2 py-0.5 rounded font-semibold uppercase', estado.clase)}>
                  {estado.label}
                </span>
              )}
            </div>
            <p className="text-xs text-indigo-800/80">
              Análisis con IA sobre todos los comprobantes. Son pistas para orientar la revisión:
              verificá cada una antes de concluir.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-shrink-0">
        {datos && !datos.error && (
          <button
            type="button"
            onClick={() => setChat({ abierto: true })}
            className="btn-primary text-xs flex items-center gap-1.5"
            title="Abrir un chat con la IA que hizo el análisis"
          >
            <MessageSquare size={12} /> Preguntarle a la IA
          </button>
        )}
        <button
          type="button"
          onClick={onGenerar}
          disabled={generando}
          className="btn-secondary text-xs flex items-center gap-1.5 flex-shrink-0"
          title="Volver a analizar con el resultado actual"
        >
          {generando ? <Loader size={12} className="animate-spin" /> : <RefreshCw size={12} />}
          {generando ? 'Analizando...' : datos && !datos.error ? 'Regenerar' : 'Analizar'}
        </button>
        </div>
      </div>

      {datos?.error && <p className="text-xs text-amber-800 mt-3">{datos.error}</p>}
      {!datos && !generando && (
        <p className="text-xs text-indigo-800 mt-3">Todavía no hay análisis para este resultado. Tocá "Analizar".</p>
      )}
      {generando && (
        <p className="text-xs text-indigo-800 mt-3">La IA está revisando todos los comprobantes (puede tardar unos minutos)...</p>
      )}

      {datos?.conclusion && (
        <p className="text-sm text-indigo-950 mt-3 leading-relaxed">{datos.conclusion}</p>
      )}

      {/* Puente de conciliación */}
      {puente && (puente.causas?.length ?? 0) > 0 && (
        <div className="mt-3 bg-white border border-indigo-100 rounded-lg p-3">
          <p className="text-xs font-semibold text-oag-text mb-2">De dónde sale la diferencia (gestión − ARCA)</p>
          <table className="w-full text-xs">
            <tbody>
              {puente.causas!.map((c, i) => (
                <tr key={i} className="border-b border-oag-border/50 last:border-0">
                  <td className="py-1 pr-2 text-oag-text">{c.concepto}</td>
                  <td className="py-1 pr-2 text-right text-oag-muted whitespace-nowrap">
                    {c.comprobantes ? `${c.comprobantes.toLocaleString('es-AR')} comp.` : ''}
                  </td>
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

      {/* Hipótesis */}
      {lista.length > 0 && (
        <div className="mt-3 space-y-2">
          {lista.map((h, i) => {
            const abierta = !!abiertas[i]
            return (
              <div key={i} className="bg-white border border-indigo-100 rounded-lg">
                <button
                  type="button"
                  className="w-full flex items-center gap-2 px-3 py-2 text-left"
                  onClick={() => setAbiertas({ ...abiertas, [i]: !abierta })}
                >
                  {abierta ? <ChevronDown size={14} className="text-indigo-500" />
                           : <ChevronRight size={14} className="text-indigo-500" />}
                  <span className="text-sm font-medium text-oag-text flex-1">{h.titulo}</span>
                  {h.monto_afectado_usd ? (
                    <span className="text-xs font-mono text-oag-muted">{formatUSD(h.monto_afectado_usd)}</span>
                  ) : null}
                  {h.confianza && (
                    <span className={cn('text-[10px] px-2 py-0.5 rounded font-semibold uppercase',
                      CONFIANZA[h.confianza] || CONFIANZA.baja)}>
                      confianza {h.confianza}
                    </span>
                  )}
                </button>
                {abierta && (
                  <div className="px-3 pb-3 pl-8 space-y-1.5 text-xs leading-relaxed text-oag-text">
                    {h.explicacion && <p>{h.explicacion}</p>}
                    {h.evidencia && (
                      <p className="text-oag-muted"><strong className="text-oag-text">Evidencia:</strong> {h.evidencia}</p>
                    )}
                    {h.comprobantes_afectados ? (
                      <p className="text-oag-muted">
                        <strong className="text-oag-text">Afecta:</strong>{' '}
                        {h.comprobantes_afectados.toLocaleString('es-AR')} comprobantes
                      </p>
                    ) : null}
                    {h.como_verificar && (
                      <p className="text-indigo-900"><strong>Cómo verificarlo:</strong> {h.como_verificar}</p>
                    )}
                    <button
                      type="button"
                      className="text-[11px] text-indigo-600 hover:underline mr-3"
                      onClick={() => setChat({
                        abierto: true,
                        pregunta: `Sobre la hipótesis "${h.titulo}": `,
                      })}
                    >
                      Preguntar sobre esto
                    </button>
                    {h.fundamentos && (
                      <div>
                        <button
                          type="button"
                          className="text-[11px] text-indigo-600 hover:underline"
                          onClick={() => setVerRazon({ ...verRazon, [i]: !verRazon[i] })}
                        >
                          {verRazon[i] ? 'Ocultar fundamentos' : 'Ver fundamentos'}
                        </button>
                        {verRazon[i] && (
                          <p className="mt-1 p-2 rounded bg-indigo-50 text-indigo-950 whitespace-pre-line">{h.fundamentos}</p>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {/* Datos que faltan */}
      {(datos?.datos_faltantes?.length ?? 0) > 0 && (
        <div className="mt-3 flex items-start gap-2 text-xs text-indigo-950">
          <HelpCircle size={14} className="text-indigo-600 mt-0.5 flex-shrink-0" />
          <div>
            <p className="font-semibold">Para terminar de cerrar, falta:</p>
            <ul className="list-disc pl-4 mt-0.5 space-y-0.5">
              {datos!.datos_faltantes!.map((d, i) => <li key={i}>{d}</li>)}
            </ul>
          </div>
        </div>
      )}

      <ChatAnalisis
        expId={expId}
        abierto={chat.abierto}
        preguntaInicial={chat.pregunta}
        onCerrar={() => setChat({ abierto: false })}
      />
    </div>
  )
}
