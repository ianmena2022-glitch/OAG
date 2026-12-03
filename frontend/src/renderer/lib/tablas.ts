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

export const TITULOS_TABLA: Record<string, string> = {
  p1_conciliacion: 'Paso 1 - Conciliación por comprobante',
  p2_ranking_clientes: 'Paso 2 - Ranking clientes',
  p2_ranking_productos: 'Paso 2 - Ranking productos',
  p2_muestreo: 'Paso 2 - Muestreo',
  p2_clasificacion: 'Paso 2 - Clasificación',
  p2_excluidos: 'Paso 2 - No productos',
  p2_tabla_apertura: 'Paso 2 - Tabla de apertura',
  p3_conciliacion: 'Paso 3 - Conciliación CRM',
  p4_resumen: 'Paso 4 - Resumen compras',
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
