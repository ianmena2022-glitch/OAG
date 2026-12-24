import IpssCongelado from '../../components/IpssCongelado'
import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { pasosAPI } from '../../lib/api'
import BotonEjecutar from '../../components/BotonEjecutar'
import { useNotificationStore } from '../../store'
import { formatUSD } from '../../lib/utils'
import DataTable, { Column } from '../../components/DataTable'
import { useTabEnSala } from '../../lib/sala'
import { Loader, Info, AlertTriangle, CheckCircle } from 'lucide-react'
import { cn } from '../../lib/utils'
import PasoFeedback from '../../components/PasoFeedback'

interface Props { expediente: any }

const MESES_FULL = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']

/** Tabla de Apertura (paso 2): la IA
 *  clasifica los productos y se arma la tabla de apertura. Sus resultados se guardan
 *  junto a los del Análisis Producto Ventas y se leen de ahí. */
export default function Paso2({ expediente }: Props) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [tab, setTab] = useTabEnSala<'clasificacion' | 'apertura'>(2, 'apertura')
  const [ran, setRan] = useState(false)
  const [validacion, setValidacion] = useState<any>(null)

  const { data: resultado, isLoading: loadingResultado } = useQuery({
    queryKey: ['paso2', expediente.id],
    queryFn: () => pasosAPI.resultadoPaso(expediente.id, 2).then((r) => r.data),
    enabled: !!expediente.pasos_completados?.includes(2) || ran,
    retry: false,
  })

  const ejecutarMutation = useMutation({
    mutationFn: () => pasosAPI.ejecutarPaso(expediente.id, 2),
    onSuccess: (r: any) => {
      setRan(true)
      setValidacion(r?.data?.validacion || null)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      qc.invalidateQueries({ queryKey: ['paso2', expediente.id] })
      push('success', 'Tabla de Apertura lista. Seguí con el Análisis Producto Ventas.')
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'Error en Tabla de Apertura'),
  })

  const canRun = expediente.pasos_completados?.includes(1)
  const listo = (expediente.pasos_completados?.includes(2) || ran) && resultado?.tabla_apertura

  const colsStock: Column<any>[] = [
    { key: 'empresa', label: 'Empresa', width: '140px' },
    { key: 'producto', label: 'Producto', width: '220px' },
    { key: 'principio_activo', label: 'Principio activo', width: '180px' },
    { key: 'activo', label: 'Activo', width: '140px' },
    { key: 'volumen', label: 'Volumen', type: 'number', align: 'right', width: '100px' },
    { key: 'presentacion', label: 'Presentación', width: '110px' },
    { key: 'fecha', label: 'Fecha', width: '100px' },
  ]

  const colsApertura: Column<any>[] = [
    { key: 'articulo', label: 'Producto', width: '220px' },
    { key: 'syngenta', label: 'Syngenta', width: '80px', align: 'center',
      render: (v) => v === 'SI' ? <span className="badge-ok">SÍ</span> : <span className="text-oag-muted text-xs">—</span> },
    { key: 'Total', label: 'Total USD', type: 'usd', align: 'right', width: '120px' },
    ...MESES_FULL.map((m) => ({ key: m, label: m.slice(0, 3), type: 'usd' as const, align: 'right' as const, width: '100px' })),
  ]

  const colsClasificacion: Column<any>[] = [
    { key: 'articulo', label: 'Producto facturado' },
    { key: 'producto_maestro', label: 'Producto según maestro Syngenta',
      render: (v, row: any) => v ? <span>{v}</span> : <span className={cn('text-xs', row.syngenta === 'SI' ? 'text-amber-700' : 'text-oag-muted')}>— sin match</span> },
    { key: 'criterio_match', label: 'Criterio del match', width: '150px',
      render: (v) => <span className={cn('text-xs', String(v).startsWith('solo IA') ? 'text-amber-700' : 'text-oag-muted')}>{v}</span> },
    {
      key: 'agroquimico', label: 'Agroquímico', width: '100px', align: 'center',
      render: (v) => v === 'SI' ? <span className="badge-ok">SÍ</span> :
        v === 'NO' ? <span className="badge-error">NO</span> :
        <span className="badge-warning">{v}</span>,
    },
    {
      key: 'syngenta', label: 'Syngenta', width: '90px', align: 'center',
      render: (v) => v === 'SI' ? <span className="badge-ok">SÍ</span> :
        v === 'NO' ? <span className="badge-error">NO</span> :
        <span className="badge-warning">{v}</span>,
    },
    { key: 'justificacion', label: 'Justificación IA', render: (v) => <span className="text-xs text-oag-muted">{v}</span> },
  ]

  return (
    <div className="space-y-5">
      <IpssCongelado expediente={expediente} paso={2} />
      <div>
        <h2 className="text-base font-semibold text-oag-text">Tabla de Apertura</h2>
        <p className="text-xs text-oag-muted mt-0.5">
          Clasificación de productos (agroquímico / Syngenta) y tabla de apertura de agroquímicos por mes.
        </p>
      </div>

      <div className="flex items-start gap-3">
        <div className="flex-1 card p-3 flex items-start gap-2">
          <Info size={14} className="text-oag-blue mt-0.5 flex-shrink-0" />
          <p className="text-xs text-oag-muted">
            La clasificación de productos (agroquímico / Syngenta) se hace con IA y el maestro Syngenta (cargado en
            Administración). La IA también marca los conceptos que no son productos, que el Análisis Producto Ventas
            excluye. Puede demorar unos minutos. Si lo volvés a ejecutar, hay que volver a correr el Análisis Producto Ventas.
          </p>
        </div>
        <BotonEjecutar expId={expediente.id} paso={2} texto="Ejecutar Tabla de Apertura" enviando={ejecutarMutation.isPending}
          hayResultado={expediente.pasos_completados?.includes(2)} onClick={() => ejecutarMutation.mutate()}
          disabled={expediente.puede_editar === false || !canRun} />
      </div>

      {!canRun && <p className="text-xs text-oag-muted">Primero ejecutá el Cruce de Base de Datos.</p>}

      {loadingResultado && (
        <div className="flex items-center justify-center py-8">
          <Loader size={20} className="animate-spin text-oag-muted" />
        </div>
      )}

      {listo && (
        <>
          <div className="grid grid-cols-4 gap-3">
            {[
              { label: 'Total Agroquímicos', value: formatUSD(resultado.totales?.total_agro_usd) },
              { label: 'Total Syngenta', value: formatUSD(resultado.totales?.total_syngenta_usd) },
              { label: 'Productos agroquímicos', value: resultado.totales?.cant_productos_agro },
              { label: 'Productos Syngenta', value: resultado.totales?.cant_productos_syngenta },
            ].map((s, i) => (
              <div key={i} className="card p-3 flex flex-col items-center text-center">
                <p className="text-xs text-oag-muted leading-tight min-h-[2.4em] flex items-center justify-center">{s.label}</p>
                <p className="text-base font-bold text-oag-text mt-1">{s.value ?? '—'}</p>
              </div>
            ))}
          </div>

          {resultado.totales?.cuadre && <CuadreApertura c={resultado.totales.cuadre} cruce={resultado.control_apertura} />}

          {validacion && <PasoFeedback validacion={validacion} />}

          <div className="card overflow-hidden">
            <div className="flex border-b border-oag-border bg-oag-light">
              {[
                { key: 'apertura', label: 'Tabla de Apertura' },
                { key: 'clasificacion', label: 'Clasificación IA' },
              ].map((t) => (
                <button key={t.key} onClick={() => setTab(t.key as any)}
                  className={cn('px-4 py-2.5 text-xs font-medium transition-colors border-b-2',
                    tab === t.key ? 'border-oag-blue text-oag-blue bg-white' : 'border-transparent text-oag-muted hover:text-oag-text')}>
                  {t.label}
                </button>
              ))}
            </div>
            <div className="p-5">
              {tab === 'clasificacion' && (
                <>
                {resultado.sin_match_maestro && (
                  <div className={cn('mb-2 flex items-center gap-2 text-xs rounded px-3 py-2 border',
                    resultado.sin_match_maestro.syngenta_solo_ia ? 'border-amber-200 bg-amber-50 text-amber-900' : 'border-green-200 bg-green-50/50 text-green-900')}>
                    {resultado.sin_match_maestro.syngenta_solo_ia ? <AlertTriangle size={13} className="text-amber-600" /> : <CheckCircle size={13} className="text-green-700" />}
                    <span>
                      {resultado.sin_match_maestro.syngenta_solo_ia
                        ? <><b>{resultado.sin_match_maestro.syngenta_solo_ia} producto(s) Syngenta sin match en el maestro</b> (los marcó solo la IA): revisalos.</>
                        : <b>Todos los productos Syngenta matchean con el maestro.</b>}
                      {' '}{resultado.sin_match_maestro.sin_match} producto(s) sin match en total (filtrá la columna "Producto según maestro" por vacías para verlos).
                      La columna del maestro se puede corregir en pantalla completa.
                    </span>
                  </div>
                )}
                <DataTable columns={colsClasificacion} data={resultado.clasificacion || []} editable={{ expId: expediente.id, tabla: 'p2_clasificacion', ds: expediente.nombre_distribuidor }} searchable searchKeys={['articulo', 'producto_maestro']} maxHeight="340px" />
                </>
              )}
              {tab === 'apertura' && (() => {
                const totalApertura = (resultado.tabla_apertura || []).reduce((a: number, r: any) => a + (Number(r.Total) || 0), 0)
                const totalAgro = Number(resultado.totales?.total_agro_usd) || 0
                const ok = Math.abs(totalApertura - totalAgro) <= 1
                return (
                <>
                <div className={cn('mb-2 flex items-center gap-2 text-xs rounded px-3 py-2 border',
                  ok ? 'border-green-200 bg-green-50/50 text-green-900' : 'border-red-200 bg-red-50/60 text-red-900')}>
                  {ok ? <CheckCircle size={13} className="text-green-700" /> : <AlertTriangle size={13} className="text-red-600" />}
                  <span><b>Total de la tabla de apertura: {formatUSD(totalApertura)}</b> · Total agroquímicos: {formatUSD(totalAgro)}
                    {ok ? ' · coinciden' : ` · no coinciden (diferencia ${formatUSD(totalApertura - totalAgro)})`}</span>
                </div>
                <DataTable columns={colsApertura} data={resultado.tabla_apertura || []} searchable searchKeys={['articulo']} maxHeight="340px"
                  rowClassName={(row: any) => (row.syngenta === 'SI' ? 'bg-blue-50/60' : '')}
                  editable={{ expId: expediente.id, tabla: 'p2_tabla_apertura', ds: expediente.nombre_distribuidor }} />
                <div className="mt-5">
                  <p className="text-xs font-semibold text-oag-text mb-1">Stock de productos de la competencia (informado por Syngenta)</p>
                  {(resultado.stock_competencia || []).length ? (
                    <DataTable columns={colsStock} data={resultado.stock_competencia} searchable searchKeys={['empresa', 'producto', 'activo']} maxHeight="300px" vista="p2_stock" />
                  ) : (
                    <p className="text-xs text-oag-muted">No aplica: este distribuidor no figura en el archivo de stock de terceros de {expediente.anio_analisis} (Administración → Stock de terceros).</p>
                  )}
                </div>
                </>
                )
              })()}
            </div>
          </div>
        </>
      )}
    </div>
  )
}


/** Cuadre de punta a punta: gestión del Cruce de Base de Datos = percepciones + venta del ERP → no productos + no agroquímicos + agroquímicos → no Syngenta + Syngenta. */
function CuadreApertura({ c, cruce }: { c: any; cruce?: any }) {
  const n = (v: any) => Number(v) || 0
  const pct = (v: any, base: any) => (n(base) ? `${((100 * n(v)) / n(base)).toFixed(1)}%` : '—')
  const ok1 = Math.abs(n(c.no_productos_usd) + n(c.no_agro_usd) + n(c.agro_usd) - n(c.total_erp_usd)) <= 1
  const ok2 = Math.abs(n(c.no_syngenta_usd) + n(c.syngenta_usd) - n(c.agro_usd)) <= 1
  const ok = ok1 && ok2 && cruce?.ok !== false
  const percep = n(cruce?.percepciones_usd), total = n(c.total_erp_usd) + percep
  const Fila = ({ label, v, base, nivel = 0, fuerte = false }: { label: string; v: any; base?: any; nivel?: number; fuerte?: boolean }) => (
    <div className={cn('flex items-center gap-3 py-1 text-sm', fuerte && 'font-semibold')} style={{ paddingLeft: nivel * 20 }}>
      <span className="flex-1">{nivel > 0 && <span className="text-oag-muted mr-1">└</span>}{label}</span>
      <span className="w-36 text-right tabular-nums">{formatUSD(n(v))}</span>
      <span className="w-16 text-right text-xs text-oag-muted">{base !== undefined ? pct(v, base) : ''}</span>
    </div>
  )
  return (
    <div className="card p-4">
      <div className="flex items-center gap-2 mb-2">
        <p className="text-xs font-semibold uppercase flex-1">Cuadre de la venta</p>
        <span className={cn('flex items-center gap-1 text-xs', ok ? 'text-green-700' : 'text-red-700')}>
          {ok ? <CheckCircle size={13} /> : <AlertTriangle size={13} />}{ok ? (cruce ? 'Igual al Cruce de Base de Datos' : 'Cruza') : 'No cruza'}
        </span>
      </div>
      {cruce && !cruce.ok && (
        <>
          <Fila label="Total gestión del Cruce de Base de Datos" v={cruce.total_paso1_usd} />
          <Fila label="Diferencia" v={cruce.diferencia_usd} fuerte />
          <div className="border-t border-oag-border my-1" />
        </>
      )}
      <Fila label="Total gestión" v={total} fuerte />
      {Math.abs(percep) > 1 && <Fila label="Percepciones (no son venta de ningún producto)" v={percep} base={total} nivel={1} />}
      <Fila label="Conceptos que no son productos (ajustes, intereses, fletes…)" v={c.no_productos_usd} base={total} nivel={1} />
      <Fila label="No agroquímicos" v={c.no_agro_usd} base={total} nivel={1} />
      <Fila label="Agroquímicos" v={c.agro_usd} base={total} nivel={1} fuerte />
      <Fila label="No Syngenta" v={c.no_syngenta_usd} base={c.agro_usd} nivel={2} />
      <Fila label="Syngenta" v={c.syngenta_usd} base={c.agro_usd} nivel={2} fuerte />
      {cruce && !cruce.ok && (
        <p className="mt-2 text-xs text-red-800">
          El total de gestión no coincide con el del Cruce de Base de Datos. {cruce.desactualizado
            ? 'El cruce se ejecutó después: volvé a ejecutar la Tabla de Apertura.'
            : 'Volver a ejecutar no lo corrige: avisá a soporte.'}
        </p>
      )}
    </div>
  )
}
