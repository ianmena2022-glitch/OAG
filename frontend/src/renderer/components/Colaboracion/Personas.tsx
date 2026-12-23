import React, { useMemo } from 'react'
import { Eye, Users } from 'lucide-react'
import { colorDe, iniciales, useSala, verPorMiCuenta, type Persona } from '../../lib/sala'
import { useAuthStore } from '../../store'
import { cn, PASO_LABELS } from '../../lib/utils'

/** Los demás que están en un distribuidor (y paso); quien tiene dos ventanas abiertas aparece una vez. */
function useOtros(exp: number | null, paso?: number): Persona[] {
  const personas = useSala((s) => s.personas)
  const yo = useAuthStore((s) => s.user?.id)
  return useMemo(() => {
    const m = new Map<number, Persona>()
    personas.forEach((p) => {
      if (exp == null || p.exp !== exp || p.u === yo || (paso && p.paso !== paso)) return
      if (!m.has(p.u) || m.get(p.u)!.aus) m.set(p.u, p)       // de sus ventanas, la que está usando
    })
    return [...m.values()].sort((a, b) => a.nombre.localeCompare(b.nombre, 'es'))
  }, [personas, yo, exp, paso])
}

export function Circulo({ p, chico, onClick, detalle }: { p: Persona; chico?: boolean; onClick?: () => void; detalle?: string }) {
  const T = onClick ? 'button' : 'span'
  return (
    <T onClick={onClick} title={`${p.nombre}${detalle ? `\n${detalle}` : ''}${p.aus ? '\n(con la ventana en segundo plano)' : ''}`} style={{ background: colorDe(p) }}
      className={cn('inline-flex items-center justify-center rounded-full text-white font-semibold ring-2 ring-white flex-shrink-0 select-none',
        chico ? 'w-[18px] h-[18px] text-[8px]' : 'w-6 h-6 text-[10px]', p.aus && 'opacity-45', onClick && 'hover:brightness-110')}>
      {iniciales(p.nombre)}
    </T>
  )
}

/** Quién está en un distribuidor (lista de Distribuidores). */
export function EnEsteDS({ exp }: { exp: number }) {
  const unicas = useOtros(exp)
  if (!unicas.length) return null
  return (
    <span className="flex -space-x-1.5" data-personas={exp}>
      {unicas.slice(0, 5).map((p) => <Circulo key={p.u} p={p} detalle={p.paso ? PASO_LABELS[p.paso] : 'Está en este distribuidor'} />)}
      {unicas.length > 5 && <span className="pl-2.5 text-[11px] text-oag-muted self-center">+{unicas.length - 5}</span>}
    </span>
  )
}

/** Quién está mirando ese paso (lista de pasos del distribuidor). */
export function EnEstePaso({ paso }: { paso: number }) {
  const unicas = useOtros(useSala((s) => s.exp), paso)
  return unicas.length ? <span className="ml-auto flex -space-x-1">{unicas.slice(0, 4).map((p) => <Circulo key={p.u} p={p} chico />)}</span> : null
}

/** Barra superior del distribuidor: quién más está, en qué paso, y la vista compartida o propia. */
export function BarraPersonas() {
  const exp = useSala((s) => s.exp)
  const solo = useSala((s) => s.solo)
  const otros = useOtros(exp)
  if (exp == null) return null
  if (!otros.length && !solo) return null
  return (
    <div className="flex items-center gap-2 flex-shrink-0">
      <div className="flex -space-x-1">
        {otros.map((p) => (
          <Circulo key={p.u} p={p} onClick={() => useSala.setState({ ir: { paso: p.paso, tab: p.tab, de: p.id } })}
            detalle={`${p.paso ? PASO_LABELS[p.paso] : 'Vista de front office'}${p.solo ? ' · mirando por su cuenta' : ''}${p.paso ? '\nClic para ir a donde está' : ''}`} />
        ))}
      </div>
      <button onClick={() => verPorMiCuenta(!solo)}
        title={solo ? 'Tus filtros no afectan a los demás. Clic para volver a ver lo mismo que todos.' : 'Los filtros, el orden y la búsqueda de las tablas son los mismos para todos los que están acá. Clic para separarte.'}
        className={cn('flex items-center gap-1 text-[11px] px-2 py-1 rounded-full border',
          solo ? 'bg-amber-50 border-amber-300 text-amber-900' : 'bg-white border-oag-border text-oag-muted hover:text-oag-text hover:border-oag-blue')}>
        {solo ? <><Users size={11} /> Volver a la vista de todos</> : <><Eye size={11} /> Ver por mi cuenta</>}
      </button>
    </div>
  )
}
