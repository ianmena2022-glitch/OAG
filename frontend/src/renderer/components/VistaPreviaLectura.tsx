import React, { useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { X, Loader, CheckCircle, AlertTriangle, Columns3, Sparkles, RefreshCw, GripVertical } from 'lucide-react'
import { expedientesAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn } from '../lib/utils'

/**
 * Lectura de la bajada de gestión (ERP): la IA (Opus) interpreta el archivo y
 * explica cada decisión; el auditor revisa, corrige arrastrando columnas a cada
 * dato (o tocando la columna y después el dato) y aprueba.
 */
const COMPROBANTE = ['tipo_comprobante', 'numero_comprobante', 'punto_venta']

export default function VistaPreviaLectura({ expId, archivoId, cerrar }: { expId: number; archivoId: number; cerrar: () => void }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [headerRow, setHeaderRow] = useState<number | undefined>(undefined)
  const [reinterpretar, setReinterpretar] = useState(0)
  const [nFilas, setNFilas] = useState(100)
  const [hoja, setHoja] = useState<string | undefined>(undefined)   // hoja elegida a mano (Excel con varias hojas)
  const { data, isFetching, error } = useQuery<any>({
    queryKey: ['vista-previa-lectura', expId, archivoId, headerRow, reinterpretar, nFilas, hoja],
    queryFn: () => expedientesAPI.vistaPreviaArchivo(expId, archivoId, headerRow, reinterpretar > 0, nFilas, hoja).then((r) => r.data),
    staleTime: Infinity,
    placeholderData: (prev: any) => prev,
  })
  const [mapping, setMapping] = useState<Record<string, string | null>>({})
  const [modo, setModo] = useState('ARS')
  const [valoresUsd, setValoresUsd] = useState<string[]>([])
  const [valoresMoneda, setValoresMoneda] = useState<string[]>([])
  const [guardando, setGuardando] = useState(false)
  const [elegida, setElegida] = useState<string | null>(null)   // columna tocada (alternativa a arrastrar)
  const [sobre, setSobre] = useState<string | null>(null)

  // Al pedir más filas no se pisan las correcciones del auditor
  const claveDatos = data ? `${data.archivo_id}-${data.hoja}-${data.header_row}-${reinterpretar}` : ''
  useEffect(() => {
    if (!data) return
    setMapping(data.mapping || {})
    setModo(data.moneda_modo || 'ARS')
    setValoresUsd(data.valores_usd || [])
    setValoresMoneda(data.valores_moneda || [])
  }, [claveDatos])

  useEffect(() => {
    const col = mapping.moneda
    if (!data || !col) { setValoresMoneda([]); return }
    expedientesAPI.valoresColumna(expId, archivoId, col, data.header_row, data.hoja || undefined).then((r) => setValoresMoneda(r.data)).catch(() => {})
  }, [mapping.moneda, data?.header_row])

  const campos: any[] = data?.campos || []
  const etiqueta = (c: any) => c.label.split(' (')[0]
  const camposDeColumna = useMemo(() => {
    const m: Record<string, string[]> = {}
    campos.forEach((c) => { const col = mapping[c.clave]; if (col) (m[col] ||= []).push(etiqueta(c)) })
    return m
  }, [mapping, data])
  const faltan = campos.filter((c) => c.obligatorio && !mapping[c.clave]).map(etiqueta)
  // Pueden compartir columna: tipo/punto de venta/número, y moneda/cotización (1 = pesos, mayor a 1 = dólares)
  const GRUPOS = [COMPROBANTE, ['moneda', 'tipo_cambio']]
  const usadas = [
    ...Object.entries(mapping).filter(([k, v]) => v && !GRUPOS.some((g) => g.includes(k))).map(([, v]) => v as string),
    ...GRUPOS.flatMap((g) => [...new Set(Object.entries(mapping).filter(([k, v]) => v && g.includes(k)).map(([, v]) => v as string))]),
  ]
  const repetidas = usadas.filter((v, i) => usadas.indexOf(v) !== i)
  const esCotizacion = valoresMoneda.length > 0
    && valoresMoneda.every((v) => v.trim() !== '' && !isNaN(Number(v.replace(',', '.'))))
    && valoresMoneda.some((v) => Number(v.replace(',', '.')) > 1)
  const errorModo = modo === 'COLUMNA' && (!mapping.moneda ? 'Arrastrá la columna que indica la moneda' : !esCotizacion && !valoresUsd.length ? 'Marcá qué valores son dólares' : null)
  const puedeConfirmar = data && !faltan.length && !repetidas.length && !errorModo
  const ia = data?.ia || {}

  const asignar = (clave: string, col: string | null) => {
    setMapping((m) => ({ ...m, [clave]: col }))
    if (clave === 'moneda') { setValoresUsd([]); if (col) setModo('COLUMNA') }
    setElegida(null)
  }
  const soltar = (clave: string) => (e: React.DragEvent) => {
    e.preventDefault(); setSobre(null)
    const col = e.dataTransfer.getData('text/columna'); if (col) asignar(clave, col)
  }
  const Chip = ({ col }: { col: string }) => (
    <span draggable onDragStart={(e) => e.dataTransfer.setData('text/columna', col)}
      onClick={() => setElegida(elegida === col ? null : col)}
      className={cn('inline-flex items-center gap-1 px-2 py-0.5 rounded border text-xs cursor-grab select-none whitespace-nowrap',
        elegida === col ? 'border-oag-blue bg-blue-100' : camposDeColumna[col] ? 'border-oag-accent bg-oag-accent/20' : 'border-oag-border bg-white hover:bg-oag-zebra')}
      title="Arrastrala a un dato, o tocala y después tocá el dato">
      <GripVertical size={10} className="text-oag-muted" />{col}
    </span>
  )

  const confirmar = async () => {
    setGuardando(true)
    try {
      await expedientesAPI.confirmarLectura(expId, archivoId, {
        header_row: data.header_row, hoja: data.hoja || null, mapping, moneda_modo: modo, valores_usd: esCotizacion ? [] : valoresUsd
      })
      push('success', `Interpretación de "${data.nombre}" aprobada`)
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
            <h3 className="font-semibold text-sm truncate">Interpretación del archivo: {data?.nombre || '…'}</h3>
            <p className="text-xs text-oag-muted">La IA leyó el archivo y propone qué columna es cada dato. Revisalo: para cambiar algo, arrastrá una columna al dato (o tocá la columna y después el dato). Después aprobalo.</p>
          </div>
          {data && !data.confirmado && (
            <button className="btn-secondary !text-xs flex items-center gap-1" disabled={isFetching}
              onClick={() => { if (window.confirm('¿Volver a interpretar el archivo con la IA? Se pierden los cambios que hiciste acá.')) { setHoja(undefined); setHeaderRow(undefined); setReinterpretar((n) => n + 1) } }}>
              <RefreshCw size={12} /> Volver a interpretar
            </button>
          )}
          <button onClick={cerrar}><X size={18} className="text-oag-muted" /></button>
        </div>
        {isFetching && !data && (
          <div className="flex-1 flex flex-col items-center justify-center gap-2 text-sm text-oag-muted">
            <Loader className="animate-spin" /> La IA está interpretando el archivo (puede tardar un minuto)…
          </div>
        )}
        {error && <p className="p-6 text-sm text-red-700">{(error as any).response?.data?.detail || 'No se pudo leer el archivo'}</p>}
        {data && (
          <div className="flex flex-1 min-h-0">
            {/* Datos clave: destinos donde se sueltan las columnas */}
            <div className="w-[400px] border-r border-oag-border overflow-y-auto p-4 space-y-3 flex-shrink-0">
              <div className={cn('text-xs rounded px-2 py-1.5', data.confirmado ? 'bg-green-50 text-green-800' : 'bg-blue-50 text-blue-800')}>
                {data.confirmado ? 'Interpretación ya aprobada para este archivo.'
                  : <><Sparkles size={11} className="inline mr-1" />Propuesta de la IA{typeof ia.confianza === 'number' ? ` (confianza ${Math.round(ia.confianza * 100)}%)` : ''}: revisala antes de aprobar.</>}
              </div>
              {ia.advertencias?.length > 0 && (
                <div className="text-xs rounded bg-amber-50 text-amber-900 px-2 py-1.5 space-y-1">
                  <p className="font-semibold flex items-center gap-1"><AlertTriangle size={11} /> Para revisar</p>
                  <ul className="list-disc pl-4 space-y-0.5">{ia.advertencias.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul>
                </div>
              )}
              {data.hojas?.length > 1 && (
                <div>
                  <label className="label">Hoja del Excel</label>
                  <select className="input-field" value={data.hoja || ''}
                    onChange={(e) => { setHeaderRow(undefined); setHoja(e.target.value) }}>
                    {data.hojas.map((h: string) => {
                      const r = (ia.hojas_resumen || []).find((x: any) => x.hoja === h)
                      return <option key={h} value={h}>{h}{r?.filas ? ` (${Number(r.filas).toLocaleString('es-AR')} filas, ${r.columnas} columnas)` : ''}</option>
                    })}
                  </select>
                  <p className="text-[11px] text-oag-muted mt-1">Este Excel tiene {data.hojas.length} hojas y se lee una sola: la del listado de ventas con más detalle.</p>
                  {ia.explicacion_hoja && (
                    <div className={cn('text-xs rounded border px-2 py-1.5 mt-1', data.hoja === ia.hoja ? 'border-blue-200 bg-blue-50 text-blue-900' : 'border-amber-200 bg-amber-50 text-amber-900')}>
                      <Sparkles size={11} className="inline mr-1" /><b>{data.hoja === ia.hoja ? 'Por qué esta hoja:' : `La IA había elegido "${ia.hoja}":`}</b> {ia.explicacion_hoja}
                    </div>
                  )}
                </div>
              )}
              <div>
                <label className="label">Fila de títulos</label>
                <div className="flex items-center gap-2">
                  <input type="number" min={0} className="input-field w-20" value={data.header_row}
                    onChange={(e) => setHeaderRow(Math.max(0, Number(e.target.value)))} />
                  <span className="text-xs text-oag-muted">0 = primera fila del archivo.</span>
                </div>
              </div>
              {campos.filter((c) => c.clave !== 'moneda').map((c) => (
                <div key={c.clave} onDragOver={(e) => { e.preventDefault(); setSobre(c.clave) }} onDragLeave={() => setSobre(null)}
                  onDrop={soltar(c.clave)} onClick={() => elegida && asignar(c.clave, elegida)}
                  className={cn('rounded border p-2 transition-colors',
                    sobre === c.clave ? 'border-oag-blue bg-blue-50' : elegida ? 'border-dashed border-oag-blue cursor-pointer' : 'border-oag-border',
                    c.obligatorio && !mapping[c.clave] && 'border-red-300 bg-red-50/40',
                    mapping[c.clave] && repetidas.includes(mapping[c.clave]!) && 'border-red-400')}>
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] font-semibold uppercase text-oag-text flex-1">{etiqueta(c)}{c.obligatorio && <span className="text-red-600"> *</span>}</span>
                    {mapping[c.clave]
                      ? <span className="inline-flex items-center gap-1 text-xs bg-oag-accent/20 border border-oag-accent rounded px-1.5">{mapping[c.clave]}
                          <button onClick={(e) => { e.stopPropagation(); asignar(c.clave, null) }} title="Sacar"><X size={11} /></button></span>
                      : <span className="text-[11px] text-oag-muted italic">{c.obligatorio ? 'Arrastrá la columna acá' : 'No viene en el archivo'}</span>}
                  </div>
                  {ia.explicaciones?.[c.clave] && <p className="text-[11px] text-oag-muted mt-1"><Sparkles size={9} className="inline mr-0.5 text-oag-blue" />{ia.explicaciones[c.clave]}</p>}
                </div>
              ))}

              <div className="border-t border-oag-border pt-3 space-y-2">
                <p className="text-xs font-semibold uppercase">Moneda del importe neto</p>
                {ia.explicacion_moneda && (
                  <div className="text-xs rounded border border-blue-200 bg-blue-50 text-blue-900 px-2 py-1.5">
                    <Sparkles size={11} className="inline mr-1" /><b>Lo que entendió la IA:</b> {ia.explicacion_moneda}
                  </div>
                )}
                {[['ARS', 'Todo en pesos'], ['USD', 'Todo en dólares'], ['COLUMNA', 'Mezclado: lo indica una columna']].map(([v, l]) => (
                  <label key={v} className="flex items-center gap-2 text-xs"><input type="radio" checked={modo === v} onChange={() => setModo(v)} />{l}</label>
                ))}
                {modo === 'COLUMNA' && (
                  <div className="pl-5 space-y-2">
                    <div onDragOver={(e) => { e.preventDefault(); setSobre('moneda') }} onDragLeave={() => setSobre(null)}
                      onDrop={soltar('moneda')} onClick={() => elegida && asignar('moneda', elegida)}
                      className={cn('rounded border p-2 flex items-center gap-2', sobre === 'moneda' ? 'border-oag-blue bg-blue-50' : !mapping.moneda ? 'border-red-300' : 'border-oag-border')}>
                      <span className="text-[11px] font-semibold uppercase flex-1">Columna de moneda</span>
                      {mapping.moneda
                        ? <span className="inline-flex items-center gap-1 text-xs bg-oag-accent/20 border border-oag-accent rounded px-1.5">{mapping.moneda}
                            <button onClick={(e) => { e.stopPropagation(); asignar('moneda', null) }}><X size={11} /></button></span>
                        : <span className="text-[11px] text-oag-muted italic">Arrastrá la columna acá</span>}
                    </div>
                    {esCotizacion && (
                      <div className="text-xs rounded bg-slate-50 border border-oag-border px-2 py-1.5 space-y-1">
                        <p><b>Es una columna de cotización.</b> Así se lee cada fila:</p>
                        <ul className="list-disc pl-4">
                          <li>Cotización <b>1</b> → el importe está en <b>pesos</b> y se pasa a dólares con la cotización del BCRA del día.</li>
                          <li>Cotización <b>mayor a 1</b> → el importe ya está en <b>dólares</b> y queda así; ese número es el tipo de cambio del comprobante.</li>
                        </ul>
                        <p className="text-oag-muted">Aplica a todas las filas del archivo, no solo a las que se ven acá.</p>
                      </div>
                    )}
                    {!esCotizacion && valoresMoneda.length > 0 && (
                      <div className="text-xs">
                        <p className="text-oag-muted mb-1">Valores que significan <b>dólares</b>:</p>
                        {valoresMoneda.map((v) => (
                          <label key={v} className="flex items-center gap-2"><input type="checkbox" checked={valoresUsd.includes(v)}
                            onChange={() => setValoresUsd((x) => (x.includes(v) ? x.filter((y) => y !== v) : [...x, v]))} /><code>{v}</code></label>
                        ))}
                      </div>
                    )}
                    {errorModo && <p className="text-xs text-red-700">{errorModo}</p>}
                  </div>
                )}
                <p className="text-[11px] text-oag-muted pt-1">Los importes en pesos se pasan a dólares con la cotización del BCRA del día; los que ya están en dólares quedan en dólares.</p>
              </div>
            </div>

            {/* Archivo: columnas para arrastrar + primeras filas */}
            <div className="flex-1 flex flex-col min-w-0">
              <div className="px-4 py-2 border-b border-oag-border">
                <p className="text-[11px] text-oag-muted mb-1">Las {data.columnas.length} columnas del archivo (arrastralas a la izquierda; en la tabla, deslizá hacia el costado para verlas):</p>
                <div className="flex flex-wrap gap-1 max-h-32 overflow-y-auto">{data.columnas.map((col: string) => <Chip key={col} col={col} />)}</div>
              </div>
              <div className="flex-1 overflow-auto relative">
                {isFetching && <div className="absolute inset-0 bg-white/60 flex items-center justify-center z-20 text-sm gap-2"><Loader className="animate-spin" /> {reinterpretar && !data?.confirmado ? "Interpretando…" : "Cargando…"}</div>}
                <table className="text-xs border-collapse">
                  <thead className="sticky top-0 z-10">
                    <tr>
                      <th className="bg-slate-100 border border-oag-border w-10" />
                      {data.columnas.map((col: string) => (
                        <th key={col} draggable onDragStart={(e) => e.dataTransfer.setData('text/columna', col)} onClick={() => setElegida(elegida === col ? null : col)}
                          className={cn('border border-oag-border px-2 py-1 text-left whitespace-nowrap cursor-grab',
                            elegida === col ? 'bg-blue-100' : camposDeColumna[col] ? 'bg-oag-accent/30' : 'bg-slate-100')}>
                          {camposDeColumna[col] && <div className="text-[10px] font-bold text-oag-dark uppercase">{camposDeColumna[col].join(' · ')}</div>}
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
                          <td key={j} className={cn('border border-oag-border px-2 py-0.5 whitespace-nowrap max-w-[240px] truncate', camposDeColumna[data.columnas[j]] && 'bg-oag-accent/10')} title={v}>{v}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex items-center gap-3 px-4 py-3 border-t border-oag-border">
                <span className="text-xs text-oag-muted flex-1">
                  Se ven las primeras {data.filas.length.toLocaleString('es-AR')} de {data.total_filas.toLocaleString('es-AR')} filas.
                  {data.filas.length < data.total_filas && nFilas < 2000 && (
                    <button className="ml-1 text-oag-blue hover:underline" disabled={isFetching} onClick={() => setNFilas((n) => Math.min(2000, n * 4))}>
                      Ver más filas</button>
                  )}
                  {faltan.length > 0 && <span className="text-red-700"> Falta: {faltan.join(', ')}.</span>}
                  {repetidas.length > 0 && <span className="text-red-700"> Columna repetida: {[...new Set(repetidas)].join(', ')}.</span>}
                </span>
                <button className="btn-secondary" onClick={cerrar}>Después</button>
                <button className="btn-primary flex items-center gap-1.5" disabled={!puedeConfirmar || guardando || isFetching} onClick={confirmar}>
                  {guardando ? <Loader size={13} className="animate-spin" /> : <CheckCircle size={13} />} Aprobar interpretación
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
