import React, { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Loader, WifiOff } from 'lucide-react'
import { alCambiarConexion, iniciarEnVivo } from '../../lib/enVivo'
import { iniciarSala } from '../../lib/sala'
import { BarraPersonas } from '../Colaboracion/Personas'
import { esperadas, useEjecuciones, useReloj, type Ejecucion } from '../../lib/ejecuciones'
import { esSyngenta, useAuthStore, useNotificationStore } from '../../store'

/** Barra superior: lo que se está ejecutando ahora, en cualquier distribuidor, y el estado de la conexión en vivo. */
export default function EnVivo() {
  const { user, token } = useAuthStore()
  const { push } = useNotificationStore()
  const { pathname } = useLocation()
  const [cortado, setCortado] = useState(false)
  const equipo = !esSyngenta(user?.role)
  const { data } = useEjecuciones(equipo)

  useEffect(() => (token ? iniciarEnVivo() : undefined), [token])
  useEffect(() => (token && equipo ? iniciarSala() : undefined), [token, equipo])
  useEffect(() => {
    let huboConexion = false
    return alCambiarConexion((c) => { huboConexion = huboConexion || c; setCortado(huboConexion && !c) })
  }, [])

  // Avisar el final de lo que lancé (desde otra pantalla) o de lo que estoy mirando
  const antes = useRef<Set<number>>(new Set())
  useEffect(() => {
    if (!data) return
    for (const e of data) {
      if (e.estado === 'corriendo' || !antes.current.has(e.id) || esperadas.has(e.id)) continue
      if (e.user_id !== user?.id && pathname !== `/expediente/${e.expediente_id}`) continue
      if (e.estado === 'ok') push('success', `${e.titulo} de ${e.ds}: listo`)
      else push('error', `${e.titulo} de ${e.ds}: ${e.error || 'no terminó'}`)
    }
    antes.current = new Set(data.filter((e) => e.estado === 'corriendo').map((e) => e.id))
  }, [data])

  const corriendo = (data || []).filter((e) => e.estado === 'corriendo')
  return (
    <div className="ml-auto flex items-center gap-2 min-w-0">
      {corriendo.slice(0, 3).map((e) => <EnCurso key={e.id} e={e} />)}
      {corriendo.length > 3 && <span className="text-[11px] text-oag-muted">+{corriendo.length - 3}</span>}
      {cortado && (
        <span className="flex items-center gap-1 text-[11px] text-amber-700" title="Se reintenta solo. Al volver, se actualiza todo.">
          <WifiOff size={12} /> Reconectando…
        </span>
      )}
      {equipo && <BarraPersonas />}
    </div>
  )
}

function EnCurso({ e }: { e: Ejecucion }) {
  const navigate = useNavigate()
  const reloj = useReloj(e)
  return (
    <button onClick={() => navigate(e.tipo === 'comparacion' ? '/testing' : `/expediente/${e.expediente_id}`)}
      title={`${e.titulo} · ${e.ds}\n${e.etapa || ''}${e.usuario ? `\nLo inició ${e.usuario}` : ''}`}
      className="flex items-center gap-1.5 text-[11px] px-2 py-1 rounded-full bg-oag-bg border border-oag-border text-oag-text hover:border-oag-blue min-w-0 max-w-[280px]">
      <Loader size={11} className="animate-spin flex-shrink-0" />
      <span className="truncate">{e.titulo} · {e.ds}</span>
      <span className="tabular-nums text-oag-muted flex-shrink-0">{reloj}</span>
    </button>
  )
}
