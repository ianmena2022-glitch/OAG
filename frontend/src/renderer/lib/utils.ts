import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatUSD(value: number | null | undefined): string {
  if (value == null || isNaN(value)) return '—'
  return new Intl.NumberFormat('es-AR', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value)
}

export function formatNumber(value: number | null | undefined): string {
  if (value == null || isNaN(value)) return '—'
  return new Intl.NumberFormat('es-AR', {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(value)
}

export function formatPercent(value: number | null | undefined): string {
  if (value == null || isNaN(value)) return '—'
  return `${value.toFixed(1)}%`
}

export function formatDate(dateStr: string | null | undefined): string {
  if (!dateStr) return '—'
  try {
    // Si ya es ISO con hora ("2026-06-03T14:00:00"), parsear directo.
    // Si es solo fecha ("2026-06-03"), agregar T00:00:00 para evitar
    // que JS lo interprete como UTC y reste un día por timezone.
    const s = String(dateStr)
    const hasTime = s.includes('T')
    const d = new Date(hasTime ? s : s + 'T00:00:00')
    if (isNaN(d.getTime())) return s
    return d.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' })
  } catch {
    return String(dateStr)
  }
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

/** Pasos en orden. Los números son internos: el Análisis de Compras (ex 4) se dio de baja y la Tabla de Apertura (7) va entre el Cruce de Base de Datos y el Análisis Producto Ventas. */
export const PASOS_ACTIVOS = [1, 7, 2, 3, 5]

export const PASO_LABELS: Record<number, string> = {
  1: 'Cruce de Base de Datos',
  2: 'Análisis Producto Ventas',
  3: 'Cruce CRM',
  5: 'Informe Ejecutivo',
  7: 'Tabla de Apertura',
}

export const TIPO_ARCHIVO_LABELS: Record<string, string> = {
  BAJADA_GESTION: 'Bajada de Gestión',
  COMPROBANTES_EMITIDOS: 'Comprobantes Emitidos (ARCA)',
  COMPROBANTES_RECIBIDOS: 'Comprobantes Recibidos (ARCA)',
  TIPOS_CAMBIO: 'Tipos de Cambio',
  CRM: 'Reporte CRM Syngenta',
  MAESTRO_SYNGENTA: 'Maestro Syngenta',
  CLIENTES_ESPECIALES: 'Clientes Especiales (Muestreo)',
  PROVEEDORES_APERTURA: 'Proveedores con Apertura',
}
