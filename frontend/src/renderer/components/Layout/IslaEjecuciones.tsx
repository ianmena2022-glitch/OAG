import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, ChevronDown, ChevronUp, Loader, X } from 'lucide-react'
import {
  enPantalla, irAEjecucion, marcarVista, mmss, useEjecuciones, useMirando, useSegundos, type Ejecucion,
} from '../../lib/ejecuciones'
import { esSyngenta, useAuthStore } from '../../store'
import { cn } from '../../lib/utils'

const LUGAR = 'oag_isla_lugar'
const BORDE = 6

/** Isla flotante: lo que ejecuté yo y no tengo a la vista. Sigue ahí al cambiar de pantalla, se puede
 *  arrastrar, y al terminar queda con el tilde verde hasta que se entra a ese paso. */
export default function IslaEjecuciones() {
  const { user } = useAuthStore()
  const { data } = useEjecuciones(!!user && !esSyngenta(user.role))
  const mirando = useMirando()
  const qc = useQueryClient()
  const [abierta, setAbierta] = useState(false)
  const [visible, setVisible] = useState(!document.hidden)
  useEffect(() => {
    const f = () => setVisible(!document.hidden)
    document.addEventListener('visibilitychange', f)
    return () => document.removeEventListener('visibilitychange', f)
  }, [])

  const mias = (data || []).filter((e) => e.user_id === user?.id && (e.estado === 'corriendo' || e.visto === false))
  const vista = (e: Ejecucion) => {
    qc.setQueryData<Ejecucion[]>(['ejecuciones'], (d) => d?.map((x) => (x.id === e.id ? { ...x, visto: true } : x)))
    marcarVista(e).catch(() => qc.invalidateQueries({ queryKey: ['ejecuciones'] }))
  }
  // Terminó y lo tengo en pantalla (o acabo de entrar): ya está visto
  const porMarcar = visible ? mias.filter((e) => e.estado !== 'corriendo' && enPantalla(e, mirando)) : []
  const clave = porMarcar.map((e) => e.id).join()
  useEffect(() => { porMarcar.forEach(vista) }, [clave])

  const lista = mias.filter((e) => !enPantalla(e, mirando))
    .sort((a, b) => Number(b.estado === 'corriendo') - Number(a.estado === 'corriendo') || b.id - a.id)
  if (!lista.length) return null
  return <Isla lista={lista} abierta={abierta} setAbierta={setAbierta} descartar={vista} />
}

function Isla({ lista, abierta, setAbierta, descartar }: {
  lista: Ejecucion[]; abierta: boolean; setAbierta: (a: boolean) => void; descartar: (e: Ejecucion) => void
}) {
  const navigate = useNavigate()
  const { ref, estilo, agarrar, arrastro } = useArrastre()
  const ir = (e: Ejecucion) => { if (!arrastro()) { setAbierta(false); navigate(...irAEjecucion(e)) } }
  const corriendo = lista.filter((e) => e.estado === 'corriendo')
  // Cerrada muestra una sola: la que falló, la que ya está lista o la que está corriendo
  const principal = lista.find((e) => e.estado === 'error' || e.estado === 'interrumpida') || lista.find((e) => e.estado === 'ok') || lista[0]
  return (
    <div ref={ref} style={estilo} onPointerDown={agarrar} data-isla role="status" aria-label="Ejecuciones"
      className={cn('fixed z-[60] select-none touch-none cursor-grab active:cursor-grabbing bg-oag-dark text-white shadow-lg ring-1 ring-white/10 overflow-hidden',
        abierta ? 'w-[320px] rounded-2xl' : 'max-w-[360px] rounded-full')}>
      {abierta ? (
        <>
          <div className="flex items-center justify-between pl-4 pr-2 pt-2 pb-1">
            <span className="text-[11px] text-white/70">
              {corriendo.length ? `${corriendo.length} en curso` : 'Terminado'}
              {corriendo.length > 0 && lista.length > corriendo.length ? ` · ${lista.length - corriendo.length} para ver` : ''}
            </span>
            <BotonIsla titulo="Achicar" onClick={() => !arrastro() && setAbierta(false)}><ChevronUp size={14} /></BotonIsla>
          </div>
          <div className="max-h-[50vh] overflow-y-auto pb-2">
            {lista.map((e) => <Fila key={e.id} e={e} ir={() => ir(e)} descartar={() => !arrastro() && descartar(e)} />)}
          </div>
        </>
      ) : (
        <Compacta e={principal} otras={lista.length - 1} ir={() => ir(principal)} abrir={() => !arrastro() && setAbierta(true)} />
      )}
    </div>
  )
}

function BotonIsla({ titulo, onClick, children }: { titulo: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button title={titulo} aria-label={titulo} onClick={onClick}
      className="flex-shrink-0 rounded-full p-1 text-white/70 hover:text-white hover:bg-white/10">{children}</button>
  )
}

function Icono({ e }: { e: Ejecucion }) {
  if (e.estado === 'corriendo') return <Loader size={18} className="p-0.5 animate-spin text-oag-accent flex-shrink-0" />
  const ok = e.estado === 'ok'
  return (
    <span className={cn('flex items-center justify-center w-[18px] h-[18px] rounded-full flex-shrink-0', ok ? 'bg-green-500' : 'bg-red-500')}>
      {ok ? <Check size={12} strokeWidth={3} /> : <AlertTriangle size={11} />}
    </span>
  )
}

/** Avance estimado con lo que tardó la última vez en el mismo distribuidor. Sin ese dato, solo indica que sigue. */
function Avance({ e, className }: { e: Ejecucion; className?: string }) {
  const s = useSegundos(e)
  if (e.estado !== 'corriendo') return null
  return (
    <div className={cn('h-[3px] bg-white/15 overflow-hidden', className)}>
      {e.estimado
        ? <div className="h-full bg-oag-accent transition-[width] duration-1000 ease-linear" style={{ width: `${Math.min(95, (s / e.estimado) * 100)}%` }} />
        : <div className="h-full w-1/3 bg-oag-accent isla-sin-fin" />}
    </div>
  )
}

function Compacta({ e, otras, ir, abrir }: { e: Ejecucion; otras: number; ir: () => void; abrir: () => void }) {
  const s = useSegundos(e)
  return (
    <>
      <div className="flex items-center h-8 pl-3 pr-1.5 gap-2">
        <button onClick={ir} title={`Ir a ${e.titulo} de ${e.ds}`} className="flex items-center gap-2 min-w-0 text-xs cursor-[inherit]">
          <Icono e={e} />
          <span className="truncate"><b className="font-semibold">{e.titulo}</b> · {e.ds}</span>
          <span className="tabular-nums text-white/70 flex-shrink-0">
            {e.estado === 'corriendo' ? mmss(s) : e.estado === 'ok' ? 'Listo' : 'No terminó'}
          </span>
        </button>
        {otras > 0 && <span className="text-[11px] text-white/70 flex-shrink-0">+{otras}</span>}
        <BotonIsla titulo="Ver detalle" onClick={abrir}><ChevronDown size={14} /></BotonIsla>
      </div>
      <Avance e={e} className="-mt-[3px]" />
    </>
  )
}

function Fila({ e, ir, descartar }: { e: Ejecucion; ir: () => void; descartar: () => void }) {
  const s = useSegundos(e)
  const corre = e.estado === 'corriendo'
  return (
    <div className="flex items-start gap-1 pl-4 pr-2 py-1.5 hover:bg-white/5">
      <button onClick={ir} className="flex items-start gap-2 min-w-0 flex-1 text-left cursor-[inherit]" title={`Ir a ${e.titulo} de ${e.ds}`}>
        <span className="mt-0.5"><Icono e={e} /></span>
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2 text-xs">
            <b className="font-semibold truncate">{e.titulo}</b>
            <span className="ml-auto tabular-nums text-white/70 flex-shrink-0">{mmss(s)}</span>
          </span>
          <span className="block text-[11px] text-white/80 truncate">{e.ds}</span>
          <span className={cn('block text-[11px] leading-snug', e.estado === 'ok' ? 'text-green-300' : corre ? 'text-white/60' : 'text-red-300')}>
            {corre ? `${e.etapa || 'Preparando'}${e.estimado ? ` · la última vez tardó ${mmss(e.estimado)}` : ''}`
              : e.estado === 'ok' ? 'Listo: tocá para ver el resultado' : (e.error || 'No terminó')}
          </span>
          {corre && <Avance e={e} className="mt-1 rounded-full" />}
        </span>
      </button>
      {!corre && <BotonIsla titulo="Sacar de la lista" onClick={descartar}><X size={12} /></BotonIsla>}
    </div>
  )
}

/** Mover la isla: recuerda el lugar y nunca queda fuera de la ventana. Arranca arriba al centro, sobre la barra. */
function useArrastre() {
  const ref = useRef<HTMLDivElement>(null)
  const movio = useRef(false)
  // x: centro de la isla (así no salta al abrirse o cambiar el texto); y: borde de arriba
  const [lugar, setLugar] = useState<{ x: number; y: number }>(() => {
    try { const l = JSON.parse(localStorage.getItem(LUGAR) || ''); if (Number.isFinite(l.x) && Number.isFinite(l.y)) return l } catch { /* sin guardar */ }
    return { x: window.innerWidth / 2, y: BORDE }
  })
  const [medida, setMedida] = useState({ w: 0, h: 0, vw: window.innerWidth, vh: window.innerHeight })
  useLayoutEffect(() => {
    const medir = () => {
      const r = ref.current
      if (r) setMedida({ w: r.offsetWidth, h: r.offsetHeight, vw: window.innerWidth, vh: window.innerHeight })
    }
    medir()
    const o = new ResizeObserver(medir)
    if (ref.current) o.observe(ref.current)
    window.addEventListener('resize', medir)
    return () => { o.disconnect(); window.removeEventListener('resize', medir) }
  }, [])
  const entre = (v: number, min: number, max: number) => Math.max(min, Math.min(v, Math.max(min, max)))
  const izq = entre(lugar.x - medida.w / 2, BORDE, medida.vw - medida.w - BORDE)
  const arriba = entre(lugar.y, BORDE, medida.vh - medida.h - BORDE)

  const agarrar = (ev: React.PointerEvent) => {
    if (ev.button !== 0) return
    movio.current = false
    const x0 = ev.clientX, y0 = ev.clientY, desde = { x: izq + medida.w / 2, y: arriba }
    let ultimo = desde
    const mover = (e: PointerEvent) => {
      if (!movio.current && Math.hypot(e.clientX - x0, e.clientY - y0) < 5) return
      movio.current = true
      ultimo = {
        x: entre(desde.x + e.clientX - x0, medida.w / 2 + BORDE, medida.vw - medida.w / 2 - BORDE),
        y: entre(desde.y + e.clientY - y0, BORDE, medida.vh - medida.h - BORDE),
      }
      setLugar(ultimo)
    }
    const soltar = () => {
      window.removeEventListener('pointermove', mover)
      window.removeEventListener('pointerup', soltar)
      window.removeEventListener('pointercancel', soltar)
      if (movio.current) localStorage.setItem(LUGAR, JSON.stringify(ultimo))
      setTimeout(() => { movio.current = false }, 0)     // después del clic con el que termina el arrastre
    }
    window.addEventListener('pointermove', mover)
    window.addEventListener('pointerup', soltar)
    window.addEventListener('pointercancel', soltar)
  }
  return { ref, estilo: { left: izq, top: arriba } as React.CSSProperties, agarrar, arrastro: () => movio.current }
}
