import axios from 'axios'
import { refrescarTodo } from './queryClient'
import { lanzar } from './ejecuciones'
import { useAnioStore } from '../store'

// URL del backend
// Prioridad: URL guardada en la app > VITE_BACKEND_URL (entorno local) > producción
const BACKEND_URL =
  localStorage.getItem('oag_backend_url') ||
  import.meta.env.VITE_BACKEND_URL ||
  'https://ogsa.up.railway.app'

export const api = axios.create({
  baseURL: BACKEND_URL,
  // 10 min: Análisis Producto Ventas (clasificación IA) y Cruce CRM (justificaciones IA) pueden
  // tardar varios minutos cuando hay muchos productos/diferencias. Si el
  // frontend mata la request, el backend igual la termina pero queda perdida.
  timeout: 600000,
})

// Interceptor para auth token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('oag_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  // Año elegido en el selector (vacío = todos): el servidor filtra los listados
  const anio = useAnioStore.getState().anio
  if (anio) config.headers['X-Anio'] = anio
  return config
})

// Interceptor para errores
api.interceptors.response.use(
  (response) => {
    const m = (response.config.method || 'get').toLowerCase()
    if (m !== 'get' && !(response.config.url || '').includes('/api/auth/')) refrescarTodo()
    return response
  },
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('oag_token')
      localStorage.removeItem('oag_user')
      window.location.hash = '#/login'
    }
    return Promise.reject(error)
  }
)

export const setBackendUrl = (url: string) => {
  localStorage.setItem('oag_backend_url', url)
  api.defaults.baseURL = url
}

// ── Auth ──────────────────────────────────────────────────────────────────────

export const authAPI = {
  login: (email: string, password: string) =>
    api.post('/api/auth/login', { email, password }),
  me: () => api.get('/api/auth/me'),
  changePassword: (current: string, newPwd: string) =>
    api.post('/api/auth/change-password', { current_password: current, new_password: newPwd }),
}

// ── Expedientes ───────────────────────────────────────────────────────────────

export const expedientesAPI = {
  listar: () => api.get('/api/expedientes'),
  anios: () => api.get<number[]>('/api/expedientes/anios'),
  crear: (data: { nombre_distribuidor: string; cuit_distribuidor: string; anio_analisis: number }) =>
    api.post('/api/expedientes', data),
  obtener: (id: number) => api.get(`/api/expedientes/${id}`),
  actualizar: (id: number, data: any) => api.put(`/api/expedientes/${id}`, data),
  eliminar: (id: number) => api.delete(`/api/expedientes/${id}`),
  listarArchivos: (id: number) => api.get(`/api/expedientes/${id}/archivos`),
  vistaPreviaArchivo: (expId: number, archivoId: number, headerRow?: number, reinterpretar = false, filas?: number, hoja?: string) =>
    api.get(`/api/expedientes/${expId}/archivos/${archivoId}/vista-previa`,
      { params: { header_row: headerRow, reinterpretar: reinterpretar || undefined, filas, hoja }, timeout: 300000 }),
  valoresColumna: (expId: number, archivoId: number, columna: string, headerRow: number, hoja?: string) =>
    api.get(`/api/expedientes/${expId}/archivos/${archivoId}/valores`, { params: { columna, header_row: headerRow, hoja } }),
  confirmarLectura: (expId: number, archivoId: number, data: any) =>
    api.put(`/api/expedientes/${expId}/archivos/${archivoId}/lectura`, data),
  importar: (file: File, anio: number, confirmar: boolean, mail_contacto: boolean) => {
    const fd = new FormData()
    fd.append('file', file); fd.append('anio', String(anio)); fd.append('confirmar', String(confirmar)); fd.append('mail_contacto', String(mail_contacto))
    return api.post('/api/expedientes/importar', fd, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 })
  },
  subirArchivo: (id: number, tipo: string, file: File) => {
    const form = new FormData()
    form.append('tipo', tipo)
    form.append('file', file)
    return api.post(`/api/expedientes/${id}/archivos`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  eliminarArchivo: (expId: number, archivoId: number) =>
    api.delete(`/api/expedientes/${expId}/archivos/${archivoId}`),
  // Colaboradores
  listarColaboradores: (id: number) =>
    api.get(`/api/expedientes/${id}/colaboradores`),
  invitarColaborador: (id: number, email: string) =>
    api.post(`/api/expedientes/${id}/colaboradores`, { email }),
  removerColaborador: (id: number, userId: number) =>
    api.delete(`/api/expedientes/${id}/colaboradores/${userId}`),
}

// ── Logs (TECNICO / ADMIN) ────────────────────────────────────────────────────

export const logsAPI = {
  listar: (expId: number, limit = 500) =>
    api.get(`/api/expedientes/${expId}/logs`, { params: { limit } }),
  descargar: (expId: number) =>
    api.get(`/api/expedientes/${expId}/logs/descargar`, { responseType: 'blob' }),
}

// ── Pasos ─────────────────────────────────────────────────────────────────────

export const pasosAPI = {
  ejecutarPaso: (expId: number, paso: number) =>
    lanzar(`/api/expedientes/${expId}/pasos/${paso}/ejecutar`),
  resultadoPaso: (expId: number, paso: number) =>
    api.get(`/api/expedientes/${expId}/pasos/${paso}/resultado`),
  // "Posibles causas de las diferencias" (IA) del Cruce de Base de Datos
  regenerarHipotesis: (expId: number) =>
    lanzar(`/api/expedientes/${expId}/pasos/1/hipotesis`),
  // Chat del auditor con la IA sobre el análisis del Cruce de Base de Datos
  chatPaso1: (expId: number) => api.get(`/api/expedientes/${expId}/pasos/1/chat`),
  enviarChatPaso1: (expId: number, mensaje: string) =>
    api.post(`/api/expedientes/${expId}/pasos/1/chat`, { mensaje }),
  borrarChatPaso1: (expId: number) => api.delete(`/api/expedientes/${expId}/pasos/1/chat`),
  descargarPaso: (expId: number, paso: number) =>
    api.get(`/api/expedientes/${expId}/pasos/${paso}/descargar`, { responseType: 'blob' }),
  exportarPaso: (expId: number, paso: number) =>
    api.get(`/api/expedientes/${expId}/pasos/${paso}/exportar`, { responseType: 'blob' }),
  vistaPreviaInforme: (expId: number) => api.get(`/api/expedientes/${expId}/pasos/5/vista-previa`),
  descargarVistaPrevia: (expId: number) =>
    api.get(`/api/expedientes/${expId}/pasos/5/vista-previa/descargar`, { responseType: 'blob' }),
  exportarCompleto: (expId: number) =>
    api.get(`/api/expedientes/${expId}/pasos/exportar-completo`, { responseType: 'blob' }),
}

// ── Anotaciones de Conciliación ───────────────────────────────────────────────

export const anotacionesAPI = {
  guardar: (expId: number, key: string, data: {
    tipo?: string; numero?: string; fecha?: string
    cliente?: string; monto_gestion_usd?: number
    es_agroquimico?: boolean; producto?: string
    cantidad?: number; unidad?: string
  }) => api.put(`/api/expedientes/${expId}/pasos/1/anotaciones/${encodeURIComponent(key)}`, data),
  listar: (expId: number) =>
    api.get(`/api/expedientes/${expId}/pasos/1/anotaciones`),
}

// ── Admin ─────────────────────────────────────────────────────────────────────

export const adminAPI = {
  listarUsuarios: () => api.get('/api/admin/usuarios'),
  supervisorUsuario: (id: number, supervisor_id: number | null) => api.put(`/api/admin/usuarios/${id}/supervisor`, { supervisor_id }),
  competidores: () => api.get('/api/admin/competidores'),
  stockTerceros: () => api.get('/api/admin/stock-terceros'),
  cargarStockTerceros: (anio: number, file: File) => {
    const form = new FormData()
    form.append('anio', String(anio))
    form.append('file', file)
    return api.post('/api/admin/stock-terceros', form, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  guardarCompetidores: (nombres: string[]) => api.put('/api/admin/competidores', { nombres }),
  crearUsuario: (data: any) => api.post('/api/admin/usuarios', data),
  toggleUsuario: (id: number) => api.put(`/api/admin/usuarios/${id}/estado`),
  eliminarUsuario: (id: number) => api.delete(`/api/admin/usuarios/${id}`),
  editarUsuario: (id: number, data: any) => api.put(`/api/admin/usuarios/${id}`, data),
  cargarMaestro: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.post('/api/admin/maestro-syngenta', form)
  },
  obtenerMaestro: () => api.get('/api/admin/maestro-syngenta'),
  cargarTiposCambio: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.post('/api/admin/tipos-cambio', form)
  },
  obtenerTiposCambio: () => api.get('/api/admin/tipos-cambio'),
}


// ── Revisión con IA (Opus) ───────────────────────────────────────────────────

export const revisionAPI = {
  revisar: (expId: number | string, paso: number, archivo?: File | null) => {
    const form = new FormData()
    if (archivo) form.append('archivo_referencia', archivo)
    // 5 minutos: Opus con thinking puede tardar
    return api.post(`/api/expedientes/${expId}/pasos/${paso}/revisar`, form, {
      timeout: 300_000,
    })
  },
  aplicarFix: (expId: number | string, paso: number, payload: any) =>
    api.post(`/api/expedientes/${expId}/pasos/${paso}/aplicar-fix`, payload),
  listarAprendizajes: () => api.get('/api/expedientes/aprendizajes'),
  toggleAprendizaje: (id: number) => api.put(`/api/expedientes/aprendizajes/${id}/toggle`),
}

export const notifAPI = {
  mias: () => api.get('/api/notificaciones'),
  leidas: () => api.post('/api/notificaciones/leidas'),
}

export const dashboardAPI = { get: () => api.get('/api/dashboard') }

// ── Dashboard de Syngenta (publicaciones) ─────────────────────────────────────
export const portalAPI = {
  syngenta: () => api.get('/api/portal/syngenta'),
  publicaciones: (expId: number) => api.get('/api/portal/publicaciones', { params: { expediente_id: expId } }),
  publicar: (expId: number, d: { tipo: string; titulo: string; texto: string; adjuntar_informe: boolean; avisar_mail: boolean; archivos: File[] }) => {
    const form = new FormData()
    form.append('expediente_id', String(expId))
    form.append('tipo', d.tipo)
    form.append('titulo', d.titulo)
    form.append('texto', d.texto)
    form.append('adjuntar_informe', String(d.adjuntar_informe))
    form.append('avisar_mail', String(d.avisar_mail))
    d.archivos.forEach((f) => form.append('files', f))
    return api.post('/api/portal/publicaciones', form, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  borrar: (id: number) => api.delete(`/api/portal/publicaciones/${id}`),
  archivo: (url: string) => api.get(url, { responseType: 'blob' }),
}

// ── CRM ───────────────────────────────────────────────────────────────────────

export const testingAPI = {
  casos: () => api.get('/api/testing/casos'),
  crearCaso: (data: { nombre_distribuidor: string; cuit_distribuidor: string; anio_analisis: number }) => api.post('/api/testing/casos', data),
  borrarCaso: (id: number) => api.delete(`/api/testing/casos/${id}`),
  existentes: () => api.get('/api/testing/existentes'),
  agregarExistente: (expediente_id: number) => api.post('/api/testing/casos/existente', { expediente_id }),
  subirResuelto: (id: number, paso: number, file: File) => {
    const fd = new FormData(); fd.append('paso', String(paso)); fd.append('file', file)
    return api.post(`/api/testing/casos/${id}/resueltos`, fd, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  borrarResuelto: (rid: number) => api.delete(`/api/testing/resueltos/${rid}`),
  comparar: (id: number, paso: number) => lanzar(`/api/testing/casos/${id}/comparar/${paso}`),
  comparaciones: (id: number) => api.get(`/api/testing/casos/${id}/comparaciones`),
  controles: (id: number) => api.get(`/api/testing/casos/${id}/controles`),
  problemas: (params: any) => api.get('/api/testing/problemas', { params }),
  guardarProblema: (comparacion_id: number, indice: number) => api.post('/api/testing/problemas', { comparacion_id, indice }),
  actualizarProblema: (id: number, data: { estado?: string; comentario?: string }) => api.put(`/api/testing/problemas/${id}`, data),
}

export const crmAPI = {
  reuniones: (desde?: string, hasta?: string, expediente_id?: number) => api.get('/api/crm/reuniones', { params: { desde, hasta, expediente_id } }),
  misDistribuidores: () => api.get('/api/crm/mis-distribuidores'),
  misFunciones: () => api.get('/api/crm/mis-funciones'),
  borrarReunion: (id: number) => api.delete(`/api/crm/reuniones/${id}`),
  etapas: () => api.get('/api/crm/etapas'),
  tablero: () => api.get('/api/crm/expedientes'),
  moverEtapa: (expId: number, etapa: string, nota?: string) =>
    api.put(`/api/crm/expedientes/${expId}/etapa`, { etapa, nota }),
  historial: (expId: number) => api.get(`/api/crm/expedientes/${expId}/historial`),
  supervisores: () => api.get('/api/crm/supervisores'),
  equipo: (expId: number, data: { front_office_ids: number[]; back_office_ids: number[]; supervisor_ids: number[] }) =>
    api.put(`/api/crm/expedientes/${expId}/equipo`, data),
  comentarioEstado: (expId: number, comentario: string) => api.put(`/api/crm/expedientes/${expId}/comentario-estado`, { comentario }),
  distribuidores: () => api.get('/api/crm/distribuidores'),
  ficha: (dsId: number) => api.get(`/api/crm/distribuidores/${dsId}`),
  editarDS: (dsId: number, data: any) => api.put(`/api/crm/distribuidores/${dsId}`, data),
  agregarContacto: (dsId: number, data: any) => api.post(`/api/crm/distribuidores/${dsId}/contactos`, data),
  editarContacto: (id: number, data: any) => api.put(`/api/crm/contactos/${id}`, data),
  borrarContacto: (id: number) => api.delete(`/api/crm/contactos/${id}`),
  acciones: (expId: number) => api.get(`/api/crm/expedientes/${expId}/acciones`),
  ipss: (expId: number, paso: number) => api.get(`/api/crm/expedientes/${expId}/ipss/${paso}`),
  previsualizarAccion: (expId: number, accion: string) => api.get(`/api/crm/expedientes/${expId}/acciones/${accion}`),
  ejecutarAccion: (expId: number, accion: string, data: { nota?: string; mail?: any }) =>
    api.post(`/api/crm/expedientes/${expId}/acciones/${accion}`, data),
  revisiones: () => api.get('/api/crm/revisiones'),
  observaciones: (expId: number, observaciones: string) => api.put(`/api/crm/expedientes/${expId}/observaciones`, { observaciones }),
}

// ── Drive ─────────────────────────────────────────────────────────────────────

export const driveAPI = {
  estado: () => api.get('/api/drive/estado'),
  arbol: () => api.get('/api/drive/arbol'),
  listar: (params: { expediente_id?: number; carpeta?: string; q?: string }) =>
    api.get('/api/drive/archivos', { params }),
  subir: (expedienteId: number, file: File, opts: { paso?: number | null; subcarpeta?: string }) => {
    const form = new FormData()
    form.append('expediente_id', String(expedienteId))
    if (opts.paso) form.append('paso', String(opts.paso))
    if (opts.subcarpeta) form.append('subcarpeta', opts.subcarpeta)
    form.append('file', file)
    return api.post('/api/drive/archivos', form, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  descargar: (id: number) => api.get(`/api/drive/archivos/${id}/descargar`, { responseType: 'blob' }),
  eliminar: (id: number) => api.delete(`/api/drive/archivos/${id}`),
  migrar: () => api.post('/api/drive/migrar'),
  /** Baja un archivo del Drive y lo devuelve como File, para usarlo como insumo. */
  comoFile: async (id: number, nombre: string) => {
    const r = await api.get(`/api/drive/archivos/${id}/descargar`, { responseType: 'blob' })
    return new File([r.data], nombre, { type: r.data.type })
  },
}

// ── Tablas editables (ediciones, log, Excel) ─────────────────────────────────

export const tablasAPI = {
  estado: (expId: number) => api.get(`/api/expedientes/${expId}/tablas/estado`),
  log: (expId: number) => api.get(`/api/expedientes/${expId}/tablas/ediciones`),
  snapshot: (expId: number, snapId: number) => api.get(`/api/expedientes/${expId}/tablas/snapshots/${snapId}`),
  revertir: (expId: number, edicionId: number) =>
    api.post(`/api/expedientes/${expId}/tablas/ediciones/${edicionId}/revertir`),
  ediciones: (expId: number, tabla: string) => api.get(`/api/expedientes/${expId}/tablas/${tabla}/ediciones`),
  guardar: (expId: number, tabla: string, cambios: { fila_key: string; columna: string; valor: any }[]) =>
    api.post(`/api/expedientes/${expId}/tablas/${tabla}/guardar`, { cambios }),
  excel: (expId: number, tabla: string, columnas: { key: string; label: string; type?: string }[]) =>
    api.get(`/api/expedientes/${expId}/tablas/${tabla}/excel`, {
      params: { columnas: JSON.stringify(columnas) }, responseType: 'arraybuffer',
    }),
}

// ── Mails (casillas del hosting por SMTP/IMAP) ───────────────────────────────

export const mailAPI = {
  estado: () => api.get('/api/mail/estado'),
  miCasilla: () => api.get('/api/mail/mi-casilla'),
  conectarMiCasilla: (d: { password: string }) => api.post('/api/mail/mi-casilla', d),
  casillas: () => api.get('/api/mail/casillas'),
  crearCasilla: (d: any) => api.post('/api/mail/casillas', d),
  editarCasilla: (id: number, d: any) => api.put(`/api/mail/casillas/${id}`, d),
  borrarCasilla: (id: number) => api.delete(`/api/mail/casillas/${id}`),
  probarCasilla: (id: number) => api.post(`/api/mail/casillas/${id}/probar`),
  plantillas: () => api.get('/api/mail/plantillas'),
  crearPlantilla: (d: any) => api.post('/api/mail/plantillas', d),
  editarPlantilla: (id: number, d: any) => api.put(`/api/mail/plantillas/${id}`, d),
  borrarPlantilla: (id: number) => api.delete(`/api/mail/plantillas/${id}`),
  mensajes: (params: { carpeta?: string; expediente_id?: number; q?: string }) => api.get('/api/mail/mensajes', { params }),
  mensaje: (id: number) => api.get(`/api/mail/mensajes/${id}`),
  redactar: (d: any) => api.post('/api/mail/mensajes', d),
  editar: (id: number, d: any) => api.put(`/api/mail/mensajes/${id}`, d),
  enviar: (id: number) => api.post(`/api/mail/mensajes/${id}/enviar`),
  descartar: (id: number) => api.post(`/api/mail/mensajes/${id}/descartar`),
  asignar: (id: number, expediente_id: number) => api.post(`/api/mail/mensajes/${id}/asignar`, { expediente_id }),
  interpretar: (id: number) => api.post(`/api/mail/mensajes/${id}/interpretar`),
  leerAhora: () => api.post('/api/mail/leer-ahora'),
  conversaciones: () => api.get('/api/mail/conversaciones'),
  conversacion: (dsId: number) => api.get(`/api/mail/conversaciones/${dsId}`),
  resumenes: () => api.get('/api/mail/resumenes'),
  aplicarEtapa: (expId: number) => api.post(`/api/mail/resumenes/${expId}/aplicar-etapa`),
  descartarSugerencia: (expId: number) => api.post(`/api/mail/resumenes/${expId}/descartar-sugerencia`),
}
