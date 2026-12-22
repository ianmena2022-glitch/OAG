/** Línea de tiempo con todos los estados del DS en orden: los ya pasados, el actual y el siguiente. */
import React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import { useEtapas } from '../pages/CRM'
import { crmAPI } from '../lib/api'
import { cn } from '../lib/utils'
import { ETAPAS_FRONT } from '../lib/frontOffice'

// Desvíos del recorrido: solo se tildan si el DS pasó por ahí, y nunca son "el siguiente" por defecto
const esDesvio = (codigo: string) => codigo.includes('INFO_FALTANTE')

export default function EstadosProgreso({ expId, etapa }: { expId: number; etapa: string | null }) {
  const etapas = useEtapas()
  const { data: hist = [] } = useQuery<any[]>({
    queryKey: ['crm-historial', expId], queryFn: () => crmAPI.historial(expId).then((r) => r.data),
  })
  const { data: acciones = [] } = useQuery<any[]>({
    queryKey: ['flujo-acciones', expId], queryFn: () => crmAPI.acciones(expId).then((r) => r.data),
  })
  const actual = etapas.findIndex((e) => e.codigo === etapa)
  if (!etapas.length) return null
  const visitados = new Set(hist.map((h) => h.etapa_nueva))
  // El siguiente: a donde lleva el botón del flujo; si no hay, el próximo estado del recorrido normal
  // Solo cuenta un botón que lleve hacia adelante (los de devolver o corregir vuelven a un estado anterior)
  const idxAccion = acciones
    .filter((a) => a.destino && !a.bloqueada && !esDesvio(a.destino))
    .map((a) => etapas.findIndex((e) => e.codigo === a.destino))
    .filter((k) => k > actual)
    .sort((x, y) => x - y)[0]
  const idxSig = idxAccion ?? etapas.findIndex((e, k) => k > actual && !esDesvio(e.codigo))
  return (
    <>
    <ol className="space-y-0">
      {etapas.map((e, k) => {
        const pasado = actual >= 0 && k < actual && (!esDesvio(e.codigo) || visitados.has(e.codigo))
        const esActual = k === actual
        const siguiente = k === idxSig && k !== actual
        const ultimo = k === etapas.length - 1
        const nombre = e.nombre.replace(/^\d+\.\s*/, '')
        return (
          <li key={e.codigo} className="flex gap-2">
            {/* Punto y línea */}
            <div className="flex flex-col items-center w-4 flex-shrink-0">
              <span className={cn('flex items-center justify-center rounded-full mt-[3px] flex-shrink-0',
                pasado && 'w-3.5 h-3.5 bg-green-600 text-white',
                esActual && 'w-3.5 h-3.5 bg-oag-blue ring-4 ring-blue-100',
                siguiente && 'w-3.5 h-3.5 border-2 border-dashed border-oag-blue bg-white',
                !pasado && !esActual && !siguiente && 'w-2.5 h-2.5 my-[2px] border border-gray-300 bg-white')}>
                {pasado && <Check size={9} strokeWidth={3} />}
              </span>
              {!ultimo && <span className={cn('w-px flex-1 min-h-[8px]', actual >= 0 && k < actual ? 'bg-green-600' : 'bg-gray-200')} />}
            </div>
            {/* Nombre */}
            <div className={cn('pb-1.5 text-[11px] leading-tight min-w-0', ultimo && 'pb-0')}>
              <span className={cn(
                pasado && 'text-oag-muted',
                esActual && 'font-semibold text-oag-blue',
                siguiente && 'font-medium text-oag-text',
                !pasado && !esActual && !siguiente && 'text-gray-400')}>
                {nombre}
              </span>
              {esActual && <span className="ml-1 text-[9px] uppercase font-bold tracking-wide bg-oag-blue text-white rounded px-1 py-px align-middle">Actual</span>}
              {siguiente && <span className="ml-1 text-[9px] uppercase font-bold tracking-wide text-oag-blue border border-oag-blue rounded px-1 align-middle">Siguiente</span>}
              {ETAPAS_FRONT[e.codigo] && (
                <span title={`Front office: ${ETAPAS_FRONT[e.codigo]}`}
                  className={cn('ml-1 text-[9px] font-bold rounded px-1 align-middle cursor-help',
                    esActual || siguiente ? 'bg-sky-100 text-sky-800' : 'bg-sky-50 text-sky-600')}>FO</span>
              )}
            </div>
          </li>
        )
      })}
    </ol>
    <p className="mt-2 text-[10px] text-oag-muted flex items-center gap-1">
      <span className="text-[9px] font-bold rounded px-1 bg-sky-100 text-sky-800">FO</span> le toca al front office (pasá el mouse para ver qué)
    </p>
    </>
  )
}
