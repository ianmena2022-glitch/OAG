import { QueryClient, type Query } from '@tanstack/react-query'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      // Con las novedades en vivo (lib/enVivo.ts) lo que está guardado en pantalla se renueva apenas
      // cambia en el servidor: volver a una pantalla ya vista es instantáneo y no hace falta re-pedir.
      staleTime: 5 * 60_000,
    },
  },
})

/** Resultados de los pasos: pueden pesar varios MB. Solo se vuelven a pedir si cambió ese resultado. */
const PESADAS = new Set(['paso1', 'paso2', 'paso3', 'paso4', 'paso5', 'ipss', 'vista-previa-informe', 'vista-previa-lectura'])
/** Datos de un solo distribuidor: la clave trae su id en el segundo lugar. */
const DE_UN_DS = new Set([...PESADAS, 'expediente', 'flujo-acciones', 'flujo-preview', 'portal-pubs', 'crm-historial', 'reuniones-exp',
  'mails-exp', 'logs', 'tablas-estado', 'chat-paso1', 'colaboradores', 'drive-exp', 'tabla-ediciones', 'historial-ediciones', 'snapshot'])
/** Tablas del servidor que cambian el resultado de un paso. */
const TABLAS_RESULTADO = new Set(['resultados_pasos', 'anotaciones_conciliacion', 'ediciones_tabla', 'snapshots_tabla', 'aprendizajes_ia'])

/** Datos que dependen solo de estas tablas del servidor. Lo que no está acá se renueva con cualquier cambio. */
const MAIL = ['email_mensajes', 'casillas_mail', 'resumen_comunicacion', 'expedientes', 'expediente_equipo']
const DEPENDE: Record<string, string[]> = {
  ejecuciones: ['ejecuciones'], avisos: ['notificaciones'], 'chat-paso1': ['chat_mensajes'],
  'crm-etapas': [], 'anios-disponibles': ['expedientes'],
  'admin-usuarios': ['users', 'expediente_equipo'], usuarios: ['users'], supervisores: ['users'],
  'mail-casillas': ['casillas_mail'], 'mi-casilla': ['casillas_mail', 'users'], 'mail-plantillas': ['plantillas_mail'],
  'mail-estado': MAIL, 'mail-resumenes': MAIL, 'mail-lista': MAIL, 'mail-conversaciones': MAIL, 'mail-conversacion': MAIL, 'mail-msg': MAIL,
  'drive-estado': ['drive_archivos'], 'maestro-syngenta': ['maestro_syngenta'], 'tipos-cambio': ['tipos_cambio_maestro'],
  competidores: ['competidores'], 'stock-terceros': ['stock_terceros'],
}
/** Tablas que no cambian nada fuera de lo que figura arriba (se guardan seguido: cada ingreso, cada lectura de casillas). */
const PUNTUALES = new Set(['ejecuciones', 'users', 'casillas_mail', 'notificaciones', 'chat_mensajes'])

type Cambio = [tabla: string, expedienteId: number | null]

/** Si el canal en vivo está conectado, los resultados pesados los renueva él (y solo si cambiaron). */
export const canal = { conectado: false }

let pendiente: ReturnType<typeof setTimeout> | null = null
let porAplicar: Array<(q: Query) => boolean> = []
/** Junta los cambios seguidos en una sola recarga de lo que está en pantalla. */
function programar(filtro: (q: Query) => boolean) {
  porAplicar.push(filtro)
  if (pendiente) return
  pendiente = setTimeout(() => {
    const filtros = porAplicar
    pendiente = null; porAplicar = []
    queryClient.invalidateQueries({ predicate: (q) => filtros.some((f) => f(q)) })
  }, 80)
}

const esPesada = (q: Query) => PESADAS.has(String(q.queryKey[0]))

/** Después de cualquier cambio propio (POST/PUT/DELETE) se vuelve a pedir lo que está en pantalla. */
export function refrescarTodo() {
  programar((q) => !canal.conectado || (!esPesada(q) && !DEPENDE[String(q.queryKey[0])]))
}

/** Todo, también los resultados: al reconectarse, por si algo cambió mientras tanto. */
export function refrescarCompleto() {
  programar(() => true)
}

/** Respaldo cuando no hay canal en vivo. */
export function refrescarLiviano() {
  programar((q) => !esPesada(q))
}

/** Cambios avisados por el servidor (hechos por cualquier persona o por el sistema). */
export function aplicarCambios(cambios: Cambio[]) {
  const tablas = new Set(cambios.map(([t]) => t))
  const deDs = (lista: Cambio[]) => {
    const todos = lista.some(([, e]) => e == null), ids = new Set(lista.map(([, e]) => String(e)))
    return (id: unknown) => lista.length > 0 && (todos || id == null || ids.has(String(id)))
  }
  const enGeneral = cambios.filter(([t]) => !PUNTUALES.has(t))
  const cambioEn = deDs(enGeneral), resultadoEn = deDs(cambios.filter(([t]) => TABLAS_RESULTADO.has(t)))
  programar((q) => {
    const clave = String(q.queryKey[0]), id = q.queryKey[1]
    if (esPesada(q)) return resultadoEn(id)
    if (DEPENDE[clave]) return DEPENDE[clave].some((t) => tablas.has(t))
    return DE_UN_DS.has(clave) ? cambioEn(id) : enGeneral.length > 0
  })
}
