import React, { useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { X, Loader, CheckCircle, AlertTriangle, Columns3 } from 'lucide-react'
import { expedientesAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn } from '../lib/utils'

/**
 * Vista previa de la bajada de gestión: el auditor confirma qué columna es
 * cada dato clave y cómo viene la moneda del importe. Queda guardado para el
 * archivo y como perfil del DS (precarga los próximos archivos).
 */
export default function VistaPreviaLectura({ expId, archivoId, cerrar }: { expId: number; archivoId: number; cerrar: () => void }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [headerRow, setHeaderRow] = useState<number | undefined>(undefined)
  const { data, isLoading, error } = useQuery<any>({
    queryKey: ['vista-previa-lectura', expId, archivoId, headerRow],
    queryFn: () => expedientesAPI.vistaPreviaArchivo(expId, archivoId, headerRow).then((r) => r.data),
  })
  const [mapping, setMapping] = useState<Record<string, string | null>>({})
  const [modo, setModo] = useState('ARS')
  const [valoresUsd, setValoresUsd] = useState<string[]>([])
  const [valoresMoneda, setValoresMoneda] = useState<string[]>([])
  const [guardando, setGuardando] = useState(false)

  useEffect(() => {
    if (!data) return
    setMapping(data.mapping || {})
    setModo(data.moneda_modo || 'ARS')
    setValoresUsd(data.valores_usd || [])
    setValoresMoneda(data.valores_moneda || [])
  }, [data])

  // Al cambiar la columna de moneda, traer sus valores
  useEffect(() => {
    const col = mapping.moneda
    if (!data || !col) { setValoresMoneda([]); return }
    expedientesAPI.valoresColumna(expId, archivoId, col, data.header_row).then((r) => setValoresMoneda(r.data)).catch(() => {})
  }, [mapping.moneda, data?.header_row])

  const campoDeColumna = useMemo(() => {
    const m: Record<string, string> = {}
    ;(data?.campos || []).forEach((c: any) => { const col = mapping[c.clave]; if (col) m[col] = c.label.split(' (')[0] })
    return m
  }, [mapping, data])
  const faltan = (data?.campos || []).filter((c: any) => c.obligatorio && !mapping[c.clave]).map((c: any) => c.label)
  const usadas = Object.values(mapping).filter(Boolean) as string[]
  // Tipo, punto de venta y número pueden salir de la misma columna ("FC A 3-395")
  const COMPROBANTE = ['tipo_comprobante', 'numero_comprobante', 'punto_venta']
  const usadasSinComprobante = [
    ...Object.entries(mapping).filter(([k, v]) => v && !COMPROBANTE.includes(k)).map(([, v]) => v as string),
    ...new Set(Object.entries(mapping).filter(([k, v]) => v && COMPROBANTE.includes(k)).map(([, v]) => v as string)),
  ]
  const repetidas = usadasSinComprobante.filter((v, i) => usadasSinComprobante.indexOf(v) !== i)
  // Columna de cotización (todos números, alguno mayor a 1): 1 = pesos, mayor a 1 = dólares.
  // No se marcan valores a mano: aplica a todas las filas del archivo.
  const esCotizacion = valoresMoneda.length > 0
    && valoresMoneda.every((v) => v.trim() !== '' && !isNaN(Number(v.replace(',', '.'))))
    && valoresMoneda.some((v) => Number(v.replace(',', '.')) > 1)
  const errorModo = modo === 'COLUMNA' && (!mapping.moneda ? 'Elegí la columna de moneda' : !esCotizacion && !valoresUsd.length ? 'Marcá qué valores son dólares' : null)
  const puedeConfirmar = data && !faltan.length && !repetidas.length && !errorModo

  const confirmar = async () => {
    setGuardando(true)
    try {
      await expedientesAPI.confirmarLectura(expId, archivoId, {
        header_row: data.header_row, mapping, moneda_modo: modo, valores_usd: esCotizacion ? [] : valoresUsd
      })
      push('success', `Lectura de "${data.nombre}" confirmada`)
      qc.invalidateQueries({ queryKey: ['expediente', String(expId)] })
      cerrar()
    } catch (e: any) {
      push('error', e.response?.data?.detail || 'No se pudo guardar')
    } finally { setGuardando(false) }
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[96vw] h-[92vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 px-5 py-3 border-b border-oag-border">
          <Columns3 size={16} className="text-oag-blue" />
          <div className="flex-1 min-w-0">
            <h3 className="font-semibold text-sm truncate">Vista previa: {data?.nombre || '…'}</h3>
            <p className="text-xs text-oag-muted">Indicá qué columna es cada dato clave y cómo viene la moneda. Se guarda como perfil del DS para los próximos archivos.</p>
          </div>
          <button onClick={cerrar}><X size={18} className="text-oag-muted" /></button>
        </div>
        {isLoading && <div className="flex-1 flex items-center justify-center gap-2 text-sm text-oag-muted"><Loader className="animate-spin" /> Leyendo el archivo…</div>}
        {error && <p className="p-6 text-sm text-red-700">{(error as any).response?.data?.detail || 'No se pudo leer el archivo'}</p>}
        {data && (
          <div className="flex flex-1 min-h-0">
            {/* Selección de columnas */}
            <div className="w-[360px] border-r border-oag-border overflow-y-auto p-4 space-y-3 flex-shrink-0">
              <div className={cn('text-xs rounded px-2 py-1.5',
                data.origen === 'perfil_ds' ? 'bg-blue-50 text-blue-800' : data.origen === 'archivo' ? 'bg-green-50 text-green-800' : 'bg-amber-50 text-amber-800')}>
                {data.origen === 'perfil_ds' ? 'Precargado con el perfil de este DS (cómo se leyó la última vez).'
                  : data.origen === 'archivo' ? 'Lectura ya confirmada para este archivo.'
                  : 'Propuesta automática: revisala con cuidado.'}
                {data.columnas_que_faltan_del_perfil?.length > 0 && (
                  <div className="text-red-700 mt-1"><AlertTriangle size={11} className="inline mr-1" />
                    El formato cambió: este archivo no tiene {data.columnas_que_faltan_del_perfil.join(', ')}.</div>
                )}
              </div>
              <div>
                <label className="label">Fila de títulos</label>
                <div className="flex items-center gap-2">
                  <input type="number" min={0} className="input-field w-20" value={data.header_row}
                    onChange={(e) => setHeaderRow(Math.max(0, Number(e.target.value)))} />
                  <span className="text-xs text-oag-muted">0 = primera fila. Cambiala si los títulos no son los de la tabla.</span>
                </div>
              </div>
              {data.campos.map((c: any) => (
                c.clave === 'moneda' ? null : (
                  <div key={c.clave}>
                    <label className="label">{c.label}{c.obligatorio && <span className="text-red-600"> *</span>}</label>
                    <select className={cn('input-field !text-xs', c.obligatorio && !mapping[c.clave] && 'border-red-300',
                      mapping[c.clave] && repetidas.includes(mapping[c.clave]!) && 'border-red-400')}
                      value={mapping[c.clave] || ''} onChange={(e) => setMapping({ ...mapping, [c.clave]: e.target.value || null })}>
                      <option value="">{c.obligatorio ? 'Elegí la columna…' : '(no viene en el archivo)'}</option>
                      {data.columnas.map((col: string) => <option key={col} value={col}>{col}</option>)}
                    </select>
                  </div>
                )
              ))}

              <div className="border-t border-oag-border pt-3 space-y-2">
                <p className="text-xs font-semibold">¿En qué moneda está el importe neto gravado?</p>
                {[['ARS', 'Todo en pesos'], ['USD', 'Todo en dólares'], ['COLUMNA', 'Mezclado: lo indica una columna de moneda']].map(([v, l]) => (
                  <label key={v} className="flex items-center gap-2 text-xs"><input type="radio" checked={modo === v} onChange={() => setModo(v)} />{l}</label>
                ))}
                <p className="text-[11px] text-amber-800 bg-amber-50 rounded px-2 py-1">
                  Ojo: algunos ERP tienen una columna "Moneda" que solo dice en qué moneda se <b>pactó</b> la venta,
                  pero el importe está igual en <b>pesos</b>. En ese caso elegí "Todo en pesos". Mirá los importes de la tabla.
                </p>
                {modo === 'COLUMNA' && (
                  <div className="pl-5 space-y-2">
                    <select className="input-field !text-xs" value={mapping.moneda || ''} onChange={(e) => { setMapping({ ...mapping, moneda: e.target.value || null }); setValoresUsd([]) }}>
                      <option value="">Columna de moneda…</option>
                      {data.columnas.map((col: string) => <option key={col} value={col}>{col}</option>)}
                    </select>
                    {esCotizacion && (
                      <p className="text-xs text-oag-muted">Esta columna es una <b>cotización</b>: las filas con cotización 1 se toman en <b>pesos</b> y las de cotización mayor a 1, en <b>dólares</b> a esa cotización. Aplica a todas las filas del archivo.</p>
                    )}
                    {!esCotizacion && valoresMoneda.length > 0 && (
                      <div className="text-xs">
                        <p className="text-oag-muted mb-1">Marcá los valores que significan <b>dólares</b>:</p>
                        {valoresMoneda.map((v) => (
                          <label key={v} className="flex items-center gap-2"><input type="checkbox" checked={valoresUsd.includes(v)}
                            onChange={() => setValoresUsd((x) => (x.includes(v) ? x.filter((y) => y !== v) : [...x, v]))} /><code>{v}</code></label>
                        ))}
                      </div>
                    )}
                    {errorModo && <p className="text-xs text-red-700">{errorModo}</p>}
                  </div>
                )}
                <p className="text-[11px] text-oag-muted pt-1">
                  Todo se convierte con la cotización del BCRA del día (Administración → Tipos de Cambio), igual que ARCA.
                  Las filas en dólares se pasan primero a pesos con la cotización del comprobante, si el archivo la trae.
                </p>
              </div>
            </div>

            {/* Primeras filas del archivo */}
            <div className="flex-1 flex flex-col min-w-0">
              <div className="flex-1 overflow-auto">
                <table className="text-xs border-collapse">
                  <thead className="sticky top-0 z-10">
                    <tr>
                      <th className="bg-slate-100 border border-oag-border w-10" />
                      {data.columnas.map((col: string) => (
                        <th key={col} className={cn('border border-oag-border px-2 py-1 text-left whitespace-nowrap', campoDeColumna[col] ? 'bg-oag-accent/30' : 'bg-slate-100')}>
                          {campoDeColumna[col] && <div className="text-[10px] font-bold text-oag-dark uppercase">{campoDeColumna[col]}</div>}
                          <div className="font-medium">{col}</div>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.filas.map((f: string[], i: number) => (
                      <tr key={i} className={i % 2 ? 'bg-oag-zebra' : ''}>
                        <td className="border border-oag-border text-center text-oag-muted bg-slate-50">{i + 1}</td>
                        {f.map((v, j) => (
                          <td key={j} className={cn('border border-oag-border px-2 py-0.5 whitespace-nowrap max-w-[240px] truncate', campoDeColumna[data.columnas[j]] && 'bg-oag-accent/10')} title={v}>{v}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex items-center gap-3 px-4 py-3 border-t border-oag-border">
                <span className="text-xs text-oag-muted flex-1">
                  Primeras {data.filas.length} de {data.total_filas.toLocaleString('es-AR')} filas.
                  {faltan.length > 0 && <span className="text-red-700"> Falta: {faltan.join(', ')}.</span>}
                  {repetidas.length > 0 && <span className="text-red-700"> Columna repetida: {[...new Set(repetidas)].join(', ')}.</span>}
                </span>
                <button className="btn-secondary" onClick={cerrar}>Después</button>
                <button className="btn-primary flex items-center gap-1.5" disabled={!puedeConfirmar || guardando} onClick={confirmar}>
                  {guardando ? <Loader size={13} className="animate-spin" /> : <CheckCircle size={13} />} Confirmar lectura
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
