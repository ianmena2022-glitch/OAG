import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export type UserRole = 'ADMIN' | 'AUDITOR' | 'TECNICO' | 'REVISOR' | 'LECTOR' | 'SYNGENTA'
/** Roles que no modifican nada (ver backend/app/core/permisos.py) */
export const esSoloLectura = (role?: UserRole) => role === 'TECNICO' || role === 'LECTOR' || role === 'SYNGENTA'
/** Syngenta (el cliente): solo ve el CRM y el dashboard */
export const esSyngenta = (role?: UserRole) => role === 'SYNGENTA'
export const puedeCrearExpedientes = (role?: UserRole) => role === 'AUDITOR' || role === 'ADMIN'
/** Etapas del CRM que el auditor marca a mano (el resto las mueve el sistema o el revisor) */
export const ETAPAS_MANUALES_AUDITOR = ['NO_INICIADO', 'CONTACTADO', 'BAJADA_PENDIENTE', 'BAJADA_PROGRAMADA', 'EN_PROCESO', 'INFO_FALTANTE']
export const NOMBRE_ROL: Record<string, string> = {
  ADMIN: 'Administrador', AUDITOR: 'Auditor', TECNICO: 'Técnico', REVISOR: 'Revisor', LECTOR: 'Solo lectura', SYNGENTA: 'Syngenta',
}
export const esRevisor = (role?: UserRole) => role === 'REVISOR' || role === 'ADMIN'

interface User {
  id: number
  email: string
  nombre: string
  role: UserRole
}

// Roles con permisos de administración (incluye técnico, que tiene admin + logs)
export const ADMIN_ROLES: UserRole[] = ['ADMIN', 'TECNICO']
export const isAdminRole = (role?: UserRole) => !!role && ADMIN_ROLES.includes(role)
export const canSeeLogs = (role?: UserRole) => role === 'TECNICO' || role === 'ADMIN'

interface AuthState {
  user: User | null
  token: string | null
  login: (user: User, token: string) => void
  logout: () => void
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      token: null,
      login: (user, token) => {
        localStorage.setItem('oag_token', token)
        localStorage.setItem('oag_user', JSON.stringify(user))
        set({ user, token })
      },
      logout: () => {
        localStorage.removeItem('oag_token')
        localStorage.removeItem('oag_user')
        set({ user: null, token: null })
      },
    }),
    {
      name: 'oag-auth',
    }
  )
)

// Notificaciones
interface Notification {
  id: string
  type: 'success' | 'error' | 'info' | 'warning'
  message: string
}

interface NotificationState {
  notifications: Notification[]
  push: (type: Notification['type'], message: unknown) => void
  remove: (id: string) => void
}

/**
 * Convierte cualquier cosa a texto mostrable. FastAPI devuelve los errores de
 * validación (422) como lista de objetos {loc, msg, ...}; si eso llega a React
 * como hijo, la app entera queda en blanco.
 */
export function mensajeLegible(valor: unknown): string {
  if (valor == null) return ''
  if (typeof valor === 'string') return valor
  if (Array.isArray(valor)) {
    return valor.map((v) => mensajeLegible(v)).filter(Boolean).join(' · ')
  }
  if (typeof valor === 'object') {
    const o = valor as Record<string, unknown>
    if (typeof o.msg === 'string') {
      const campo = Array.isArray(o.loc) ? o.loc.filter((x) => x !== 'body').join('.') : ''
      return campo ? `${campo}: ${o.msg}` : o.msg
    }
    if (typeof o.message === 'string') return o.message
    if ('detail' in o) return mensajeLegible(o.detail)
    try { return JSON.stringify(valor) } catch { return String(valor) }
  }
  return String(valor)
}

export const useNotificationStore = create<NotificationState>((set) => ({
  notifications: [],
  push: (type, raw) => {
    const id = Math.random().toString(36).slice(2)
    const message = mensajeLegible(raw) || 'Error inesperado'
    set((s) => ({ notifications: [...s.notifications, { id, type, message }] }))
    setTimeout(() => {
      set((s) => ({ notifications: s.notifications.filter((n) => n.id !== id) }))
    }, 5000)
  },
  remove: (id) => set((s) => ({ notifications: s.notifications.filter((n) => n.id !== id) })),
}))
