import { api } from './api'
import { aplicarCambios, canal, refrescarCompleto, refrescarLiviano } from './queryClient'

/** Canal en vivo: deja un pedido abierto que el servidor responde apenas cambia algo (GET /api/en-vivo).
 *  Si se corta, reintenta solo y al volver pide todo de nuevo. */
type Aviso = () => void
const oyentes = new Set<Aviso>()
const alEstado = new Set<(c: boolean) => void>()

/** Se cumple cuando cambia alguna ejecución, o a los `ms` como respaldo. */
export const proximoAvance = (ms: number) => new Promise<void>((ok) => {
  const listo = () => { clearTimeout(t); oyentes.delete(listo); ok() }
  const t = setTimeout(listo, ms)
  oyentes.add(listo)
})

export const alCambiarConexion = (f: (c: boolean) => void) => { alEstado.add(f); return () => { alEstado.delete(f) } }
function estado(c: boolean) {
  if (canal.conectado === c) return
  canal.conectado = c
  alEstado.forEach((f) => f(c))
}

export function iniciarEnVivo(): () => void {
  const corte = new AbortController()
  let desde = -1, arranque = '', fallas = 0
  const pausa = (ms: number) => new Promise((ok) => setTimeout(ok, ms))
  ;(async () => {
    while (!corte.signal.aborted) {
      const t0 = Date.now()
      try {
        const { data } = await api.get('/api/en-vivo', {
          headers: desde >= 0 ? { 'X-Desde': String(desde), 'X-Arranque': arranque } : {}, timeout: 40_000, signal: corte.signal,
        })
        const volvio = fallas > 0 || !data.completo
        desde = data.n; arranque = data.arranque; fallas = 0
        estado(true)
        if (volvio) { refrescarCompleto(); oyentes.forEach((f) => f()) }
        else if (data.cambios.length) {
          aplicarCambios(data.cambios)
          if (data.cambios.some((c: any) => c[0] === 'ejecuciones')) [...oyentes].forEach((f) => f())
        }
        if (Date.now() - t0 < 100) await pausa(100)
      } catch (e: any) {
        if (corte.signal.aborted || e.response?.status === 401) break
        fallas++
        if (fallas > 1) estado(false)
        // Sin canal: mientras tanto se refresca cada tanto, como antes
        if (fallas > 1 && fallas % 4 === 0) refrescarLiviano()
        await pausa(Math.min(1000 * fallas, 8000))
      }
    }
    estado(false)
  })()
  return () => corte.abort()
}
