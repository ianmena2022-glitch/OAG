import React from 'react'
import { Loader, Play } from 'lucide-react'
import { useEnCurso, useReloj } from '../lib/ejecuciones'
import { useAuthStore } from '../store'

/** Botón para correr un paso. Muestra en vivo en qué va, aunque lo haya lanzado otra persona o se
 *  haya salido y vuelto a entrar a la pantalla, y no deja lanzarlo dos veces. */
export default function BotonEjecutar({ expId, paso, texto, enviando, disabled, hayResultado, onClick }: {
  expId: number; paso: number; texto: string; enviando: boolean; disabled: boolean; hayResultado?: boolean; onClick: () => void
}) {
  const { user } = useAuthStore()
  const enCurso = useEnCurso(expId)
  const mia = enCurso.del('paso', paso)
  const otra = !mia ? enCurso.ocupado : undefined
  const reloj = useReloj(mia)
  const corriendo = enviando || !!mia
  const conIA = (mia?.etapa || '').startsWith('IA')
  return (
    <div className="flex flex-col items-end gap-1 flex-shrink-0">
      <button className="btn-primary flex items-center gap-2" onClick={onClick} disabled={disabled || corriendo || !!otra}
        title={otra ? `Esperá a que termine: ${otra.titulo}` : ''}>
        {corriendo ? <Loader size={14} className="animate-spin" /> : <Play size={14} />}
        {corriendo ? `Ejecutando… ${reloj}` : texto}
      </button>
      {mia && (
        <p className="text-[11px] text-oag-muted text-right max-w-[260px] leading-snug">
          {mia.etapa || 'Preparando'}
          {mia.user_id !== user?.id && mia.usuario ? ` · lo inició ${mia.usuario}` : ''}
          {hayResultado && !conIA ? '. Mientras tanto se ve el resultado anterior' : ''}
          <span className="block">Podés salir o cerrar la app: sigue en el servidor</span>
        </p>
      )}
      {otra && <p className="text-[11px] text-oag-muted text-right max-w-[260px] leading-snug">Corriendo: {otra.titulo}</p>}
    </div>
  )
}
