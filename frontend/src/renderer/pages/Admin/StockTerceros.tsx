import React, { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Loader, Upload } from 'lucide-react'
import { adminAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'

/** Stock de productos de la competencia en los DS: archivo consolidado que pasa
 *  Syngenta. Se ve en el Análisis Producto Ventas de cada DS que figura (tabla de apertura). */
export default function StockTerceros() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { data = [], isLoading } = useQuery<any[]>({ queryKey: ['stock-terceros'], queryFn: () => adminAPI.stockTerceros().then((r) => r.data) })
  const [anio, setAnio] = useState(new Date().getFullYear() - 1)
  const [subiendo, setSubiendo] = useState(false)
  const porAnio = useMemo(() => {
    const m = new Map<number, any[]>()
    data.forEach((r) => m.set(r.anio, [...(m.get(r.anio) || []), r]))
    return [...m.entries()].sort((a, b) => b[0] - a[0])
  }, [data])
  const subir = async (f?: File) => {
    if (!f) return
    setSubiendo(true)
    try {
      const r = await adminAPI.cargarStockTerceros(anio, f)
      push('success', `Stock ${anio} cargado: ${r.data.filas} filas de ${r.data.distribuidores} distribuidores`)
      qc.invalidateQueries({ queryKey: ['stock-terceros'] })
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo leer el archivo') } finally { setSubiendo(false) }
  }
  return (
    <div className="space-y-4 max-w-3xl">
      <div className="card p-5 space-y-3">
        <h3 className="section-title">Stock de terceros (competencia)</h3>
        <p className="text-xs text-oag-muted">
          Archivo consolidado que pasa Syngenta, con el stock de productos de la competencia en cada distribuidor
          (CUIT, empresa, producto, activo, volumen, presentación y fecha). Cada DS que figura lo ve en el Análisis Producto Ventas, junto a la tabla de
          apertura, y se incluye en el Excel de apertura que se envía a Syngenta. No aplica a los DS que no figuran.
          Subir un archivo reemplaza el stock de ese año.
        </p>
        <div className="flex items-end gap-3">
          <div><label className="label">Año analizado</label>
            <input type="number" className="input-field w-28" value={anio} onChange={(e) => setAnio(Number(e.target.value))} /></div>
          <label className="btn-primary flex items-center gap-1.5 cursor-pointer">
            {subiendo ? <Loader size={13} className="animate-spin" /> : <Upload size={13} />} Subir archivo
            <input type="file" accept=".xlsx,.xls" className="hidden" disabled={subiendo} onChange={(e) => { subir(e.target.files?.[0]); e.target.value = '' }} />
          </label>
        </div>
      </div>
      {isLoading ? <Loader className="animate-spin text-oag-muted" /> : porAnio.map(([a, filas]) => (
        <div key={a} className="card p-4">
          <p className="text-sm font-semibold mb-2">{a} · {filas.length} distribuidores · archivo: {filas[0]?.archivo}</p>
          <div className="max-h-64 overflow-y-auto">
            <table className="w-full text-xs">
              <thead className="text-oag-muted text-left"><tr><th className="py-1">Distribuidor</th><th>CUIT</th><th className="text-right">Productos</th></tr></thead>
              <tbody>{filas.map((r) => (
                <tr key={r.cuit} className="border-t border-oag-border"><td className="py-1">{r.nombre_ds}</td><td className="text-oag-muted">{r.cuit}</td><td className="text-right">{r.filas}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  )
}
