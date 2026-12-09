/** Claves de fila de las tablas editables. DEBE calcular exactamente lo mismo
 *  que backend/app/services/tablas_service.py::claves_filas. */
export const CLAVES_TABLA: Record<string, string[]> = {
  p1_conciliacion: ['key'],
  p2_ranking_clientes: ['cliente'],
  p2_ranking_productos: ['articulo'],
  p2_muestreo: ['tipo_comprobante', 'numero_comprobante'],
  p2_clasificacion: ['articulo'],
  p2_excluidos: ['articulo', 'motivo'],
  p2_tabla_apertura: ['articulo'],
  p3_conciliacion: ['tipo_comprobante', 'numero_comprobante', 'producto'],
  p4_resumen: ['cuit_proveedor', 'nombre_proveedor'],
}

/** Igual que txt() de claves_filas en el backend. */
function pyStr(v: any): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'boolean') return v ? 'True' : 'False'
  return String(v)
}

export function clavesFilas(filas: any[], tabla: string): string[] {
  const campos = CLAVES_TABLA[tabla] || []
  const vistos: Record<string, number> = {}
  return filas.map((f) => {
    const base = campos.map((c) => pyStr(f[c])).join('|')
    const n = vistos[base] || 0
    vistos[base] = n + 1
    return n === 0 ? base : `${base}#${n}`
  })
}

/** Columnas que se recalculan solas al guardar: no se editan a mano. */
export const SOLO_LECTURA: Record<string, string[]> = {
  p1_conciliacion: ['diferencia_usd'],
  p2_clasificacion: ['criterio_match'],
  p3_conciliacion: ['diferencia_cantidad', 'diferencia_monto'],
  p2_tabla_apertura: ['Total'],
  p4_resumen: ['Total'],
}

/** Justificaciones estándar del Cruce CRM: igual que backend/app/core/justificaciones.py. */
export const JUSTIFICACIONES_P3 = [
  'DIFERENCIA DE CAMBIO',
  'DIFIERE CUIT REPORTADO',
  'REPORTADO EN CRM NO CORRESPONDE CON PRODUCTO/CLIENTE FACTURADO',
  'NO REPORTADO EN CRM',
  'REPORTADO EN CRM QUE NO SE ENCUENTRA EN FACTURACIÓN',
  'ERROR DE REPORTE',
  'ERROR DE REPORTE EN PRESENTACIÓN DE PRODUCTO',
  'ERROR DE REPORTE EN MONTO',
  'DIFERENCIA UM',
  'ERROR NÚMERO FC EN CRM',
  'ERROR NÚMERO FC EN CRM / ERROR DE REPORTE',
  'PENDIENTE DE ANÁLISIS',
]

/** Una diferencia puede tener varias justificaciones: "A + B: detalle". */
export const SEPARADOR_OPCIONES = ' + '

export function partirOpciones(txt: string, opciones: string[]): { elegidas: string[]; detalle: string } {
  const t = String(txt ?? '')
  const i = t.indexOf(':')
  const cabeza = (i >= 0 ? t.slice(0, i) : t).split('+').map((s) => s.trim()).filter(Boolean)
  if (cabeza.length && cabeza.every((c) => opciones.includes(c))) return { elegidas: cabeza, detalle: i >= 0 ? t.slice(i + 1).trim() : '' }
  return { elegidas: [], detalle: t.trim() }
}

export function unirOpciones(elegidas: string[], detalle: string): string {
  const cab = elegidas.join(SEPARADOR_OPCIONES)
  return cab && detalle ? `${cab}: ${detalle}` : cab || detalle
}

/** Opciones que se tildan al editar una celda (una o varias; se puede igual escribir detalle). */
export const OPCIONES_COLUMNA: Record<string, Record<string, string[]>> = {
  p3_conciliacion: { justificacion: JUSTIFICACIONES_P3 },
}

export const TITULOS_TABLA: Record<string, string> = {
  p1_conciliacion: 'Cruce de Base de Datos - Conciliación por comprobante',
  p2_ranking_clientes: 'Análisis Producto Ventas - Ranking clientes',
  p2_ranking_productos: 'Análisis Producto Ventas - Ranking productos',
  p2_muestreo: 'Análisis Producto Ventas - Muestreo',
  p2_clasificacion: 'Análisis Producto Ventas - Clasificación',
  p2_excluidos: 'Análisis Producto Ventas - No productos',
  p2_tabla_apertura: 'Análisis Producto Ventas - Tabla de apertura',
  p3_conciliacion: 'Cruce CRM - Conciliación CRM',
  p4_resumen: 'Análisis de Compras - Resumen compras',
}

export const esColumnaEditable = (tabla: string, col: string) =>
  !(CLAVES_TABLA[tabla] || []).includes(col) && !(SOLO_LECTURA[tabla] || []).includes(col)

/** "US$ 1.234,56" / "1234.56" / "1,5" → número. Vacío → null. */
export function parsearNumero(txt: string): number | null {
  let t = String(txt ?? '').replace(/US\$|USD|\$|%|\s/gi, '')
  if (!t) return null
  if (t.includes(',') && t.includes('.')) {
    t = t.lastIndexOf(',') > t.lastIndexOf('.') ? t.replace(/\./g, '').replace(',', '.') : t.replace(/,/g, '')
  } else if (t.includes(',')) {
    t = t.replace(',', '.')
  } else if (/^-?\d{1,3}(\.\d{3})+$/.test(t)) {
    t = t.replace(/\./g, '')   // "1.234.567" = miles con punto (formato argentino)
  }
  const n = Number(t)
  return Number.isFinite(n) ? n : NaN
}
