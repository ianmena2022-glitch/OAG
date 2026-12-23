import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { create } from 'zustand'
import { api } from './api'
import { proximoAvance } from './enVivo'

export interface Ejecucion {
  id: number; expediente_id: number; ds: string; tipo: 'paso' | 'hipotesis' | 'comparacion'; paso: number; titulo: string
  estado: 'corriendo' | 'ok' | 'error' | 'interrumpida'; etapa: string | null; error: string | null
  user_id: number; usuario: string | null; segundos: number; codigo_error: number | null; resultado?: any
  /** false: terminó y quien la lanzó todavía no entró a verla */
  visto?: boolean
  /** Segundos que tardó la última vez en este distribuidor (solo mientras corre) */
  estimado?: number | null
  /** Cuándo llegó este dato (reloj de esta PC) */
  recibido?: number
}

/** Qué paso (o comparaciones de qué caso de Testing) tiene en pantalla esta persona. */
export const useMirando = create<{ exp: number | null; paso: number | null; testing: boolean }>()(() => ({ exp: null, paso: null, testing: false }))
const NADA = { exp: null, paso: null, testing: false }
export function useEstoyMirando(exp: number | undefined, paso: number | null, testing = false) {
  useEffect(() => {
    useMirando.setState(exp && (paso || testing) ? { exp, paso, testing } : NADA)
    return () => useMirando.setState(NADA)
  }, [exp, paso, testing])
}
export const enPantalla = (e: Ejecucion, m: { exp: number | null; paso: number | null; testing: boolean }) =>
  m.exp === e.expediente_id && (e.tipo === 'comparacion' ? m.testing : !m.testing && m.paso === e.paso)
export const marcarVista = (e: Ejecucion) =>
  api.post('/api/ejecuciones/vistas', { expediente_id: e.expediente_id, paso: e.paso, comparacion: e.tipo === 'comparacion' })

/** Las que lanzó esta pantalla y todavía espera: su final lo avisa ella misma. */
export const esperadas = new Set<number>()

/** Lanza algo largo. El servidor lo corre aparte; la promesa se cumple cuando termina (o falla). */
export async function lanzar(url: string) {
  const r = await api.post(url, null, { headers: { 'X-Segundo-Plano': '1' }, timeout: 900_000 })
  const id: number | undefined = r.status === 202 ? r.data?.ejecucion?.id : undefined
  if (!id) return r                       // terminó enseguida, o es un servidor anterior
  esperadas.add(id)
  try {
    for (;;) {
      await proximoAvance(8000)
      let e: Ejecucion
      try { e = (await api.get(`/api/ejecuciones/${id}`)).data }
      catch (err: any) {
        if (err.response && err.response.status < 500) throw err
        continue                          // se cortó la conexión: la ejecución sigue en el servidor
      }
      if (e.estado === 'ok') return { ...r, status: 200, data: e.resultado }
      if (e.estado !== 'corriendo') throw { response: { status: e.codigo_error || 500, data: { detail: e.error } } }
    }
  } finally { setTimeout(() => esperadas.delete(id), 10_000) }
}

export function useEjecuciones(activo = true) {
  return useQuery<Ejecucion[]>({
    queryKey: ['ejecuciones'], enabled: activo, refetchInterval: 60_000,
    queryFn: () => api.get('/api/ejecuciones').then((r) => r.data.map((e: Ejecucion) => ({ ...e, recibido: Date.now() }))),
  })
}

/** Lo que está corriendo ahora en un distribuidor. */
export function useEnCurso(expId: number) {
  const { data, isSuccess } = useEjecuciones()
  const corriendo = (data || []).filter((e) => e.expediente_id === expId && e.estado === 'corriendo')
  return {
    cargado: isSuccess,
    del: (tipo: Ejecucion['tipo'], paso: number) => corriendo.find((e) => e.tipo === tipo && e.paso === paso),
    /** Un paso o un análisis: no se lanza otro del mismo distribuidor hasta que termine */
    ocupado: corriendo.find((e) => e.tipo !== 'comparacion'),
  }
}

export const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

/** Segundos que lleva, contando en pantalla entre un aviso y otro del servidor. */
export function useReloj(e?: Ejecucion): string {
  const s = useSegundos(e)
  return e ? mmss(s) : ''
}
export function useSegundos(e?: Ejecucion): number {
  const [, tic] = useState(0)
  useEffect(() => {
    if (!e || e.estado !== 'corriendo') return
    const i = setInterval(() => tic((n) => n + 1), 1000)
    return () => clearInterval(i)
  }, [e?.id, e?.estado])
  if (!e) return 0
  if (e.estado !== 'corriendo') return e.segundos
  return e.segundos + Math.max(0, Math.floor((Date.now() - (e.recibido || Date.now())) / 1000))
}

/** Argumentos de navigate() para abrir justo ese paso (o ese caso de Testing). */
export const irAEjecucion = (e: Ejecucion): [string, { state: any }] => e.tipo === 'comparacion'
  ? ['/testing', { state: { caso: e.expediente_id } }]
  : [`/expediente/${e.expediente_id}`, { state: { paso: e.paso } }]
