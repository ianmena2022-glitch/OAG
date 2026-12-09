import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { expedientesAPI, pasosAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'
import { formatUSD, formatPercent } from '../../lib/utils'
import FileUpload from '../../components/FileUpload'
import DataTable, { Column } from '../../components/DataTable'
import { Play, Loader, Info, AlertTriangle, CheckCircle } from 'lucide-react'
import { cn } from '../../lib/utils'
import PasoFeedback from '../../components/PasoFeedback'

interface Props { expediente: any }

const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
const MESES_FULL = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']

export default function Paso2({ expediente }: Props) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [tab, setTab] = useState<'ranking_c' | 'ranking_p' | 'muestreo' | 'clasificacion' | 'apertura' | 'excluidos' | 'facturas'>('ranking_c')
  const [uploading, setUploading] = useState<Record<string, boolean>>({})
  // ran: true después de ejecutar por primera vez en esta sesión,
  // para que el query se dispare aunque pasos_completados aún no esté actualizado
  const [ran, setRan] = useState(false)

  const archivos = expediente.archivos || []
  const getArchivo = (tipo: string) => archivos.find((a: any) => a.tipo === tipo)

  const handleUpload = async (tipo: string, file: File) => {
    setUploading((p) => ({ ...p, [tipo]: true }))
    try {
      await expedientesAPI.subirArchivo(expediente.id, tipo, file)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      push('success', 'Archivo cargado')
    } catch {
      push('error', 'Error al subir archivo')
    } finally {
      setUploading((p) => ({ ...p, [tipo]: false }))
    }
  }

  const { data: resultado, isLoading: loadingResultado } = useQuery({
    queryKey: ['paso2', expediente.id],
    queryFn: () => pasosAPI.resultadoPaso(expediente.id, 2).then((r) => r.data),
    enabled: !!expediente.pasos_completados?.includes(2) || ran,
    retry: false,
  })

  const ejecutarMutation = useMutation({
    mutationFn: () => pasosAPI.ejecutarPaso(expediente.id, 2),
    onSuccess: () => {
      setRan(true)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      qc.invalidateQueries({ queryKey: ['paso2', expediente.id] })
      push('success', 'Análisis Producto Ventas ejecutado — clasificación con IA completada')
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'Error en Análisis Producto Ventas'),
  })

  const canRun = expediente.pasos_completados?.includes(1)

  // Columnas ranking clientes
  const colsClientes: Column<any>[] = [
    { key: 'cliente', label: 'Cliente', searchable: true },
    { key: 'total_usd', label: 'Total USD', type: 'usd', align: 'right', width: '130px' },
    { key: 'porcentaje', label: '% del total', type: 'percent', align: 'right', width: '100px' },
  ]

  const colsProductos: Column<any>[] = [
    { key: 'articulo', label: 'Producto' },
    { key: 'total_usd', label: 'Total USD', type: 'usd', align: 'right', width: '130px' },
    { key: 'porcentaje', label: '% del total', type: 'percent', align: 'right', width: '100px' },
  ]

  const colsMuestreo: Column<any>[] = [
    { key: 'fecha', label: 'Fecha', type: 'date', width: '90px' },
    { key: 'tipo_comprobante', label: 'Tipo', width: '60px', align: 'center' },
    { key: 'numero_comprobante', label: 'Comprobante', width: '140px' },
    { key: 'cliente', label: 'Cliente' },
    { key: 'monto_usd', label: 'Monto USD', type: 'usd', align: 'right', width: '120px' },
    {
      key: 'es_especial', label: 'Especial', width: '80px', align: 'center',
      render: (v) => v ? <span className="badge-warning">SÍ</span> : null,
    },
  ]

  const colsStock: Column<any>[] = [
    { key: 'empresa', label: 'Empresa', width: '140px' },
    { key: 'producto', label: 'Producto', width: '220px' },
    { key: 'principio_activo', label: 'Principio activo', width: '180px' },
    { key: 'activo', label: 'Activo', width: '140px' },
    { key: 'volumen', label: 'Volumen', type: 'number', align: 'right', width: '100px' },
    { key: 'presentacion', label: 'Presentación', width: '110px' },
    { key: 'fecha', label: 'Fecha', width: '100px' },
  ]

  const colsFacturas: Column<any>[] = [
    { key: 'fecha', label: 'Fecha', width: '95px' },
    { key: 'tipo', label: 'Tipo', width: '60px' },
    { key: 'numero', label: 'Comprobante', width: '140px' },
    { key: 'cliente', label: 'Cliente', width: '200px' },
    { key: 'renglones', label: 'Renglones que lo marcaron', render: (v) => <span className="text-xs">{v}</span> },
    { key: 'motivo', label: 'Motivo', width: '200px',
      render: (v, row: any) => <span className={cn('text-xs', row.competidor ? 'text-red-700 font-medium' : 'text-oag-text')} title={row.nota || undefined}>
        {v}{row.nota ? <span className="block text-[10px] text-oag-muted">{row.nota}</span> : null}</span> },
    { key: 'monto_usd', label: 'Monto USD', type: 'usd', align: 'right', width: '120px' },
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

  const colsExcluidos: Column[] = [
    { key: 'articulo', label: 'Renglón', searchable: true },
    { key: 'motivo', label: 'Motivo', width: '190px',
      render: (v, row: any) => row.alerta_exclusividad
        ? <span className="text-red-700 font-medium" title={row.nota_alerta || undefined}>
            bonificación / comisión{row.nota_alerta ? <span className="block text-[10px] font-normal text-oag-muted">{row.nota_alerta}</span> : null}
          </span>
        : v },
    { key: 'monto_usd', label: 'Monto USD', type: 'usd', align: 'right', width: '130px' },
  ]

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-base font-semibold text-oag-text">Análisis Producto Ventas</h2>
        <p className="text-xs text-oag-muted mt-0.5">
          Rankings, muestreo, clasificación con IA y tabla de apertura de agroquímicos.
        </p>
      </div>

      {/* Archivos opcionales */}
      <div className="card p-4">
        <h3 className="section-title">Archivos Opcionales</h3>
        <div className="grid grid-cols-2 gap-4">
          <FileUpload
            expedienteId={expediente.id}
            label="Clientes Especiales (Muestreo)"
            description="Lista de clientes que deben incluirse forzosamente en el muestreo"
            onUpload={(f) => handleUpload('CLIENTES_ESPECIALES', f)}
            isLoading={uploading['CLIENTES_ESPECIALES']}
            isUploaded={!!getArchivo('CLIENTES_ESPECIALES')}
            uploadedName={getArchivo('CLIENTES_ESPECIALES')?.nombre_original}
          />
        </div>
      </div>

      <div className="flex items-start gap-3">
        <div className="flex-1 card p-3 flex items-start gap-2">
          <Info size={14} className="text-oag-blue mt-0.5 flex-shrink-0" />
          <p className="text-xs text-oag-muted">
            La clasificación de productos (agroquímico/Syngenta) se realiza con IA (Claude Opus).
            Requiere el maestro Syngenta cargado en Administración. El proceso puede demorar varios minutos.
          </p>
        </div>
        <button
          className="btn-primary flex items-center gap-2 flex-shrink-0"
          onClick={() => ejecutarMutation.mutate()}
          disabled={expediente.puede_editar === false || !canRun || ejecutarMutation.isPending}
        >
          {ejecutarMutation.isPending ? <Loader size={14} className="animate-spin" /> : <Play size={14} />}
          {ejecutarMutation.isPending ? 'Procesando con IA...' : 'Ejecutar Análisis'}
        </button>
      </div>

      {loadingResultado && (
        <div className="flex items-center justify-center py-8">
          <Loader size={20} className="animate-spin text-oag-muted" />
        </div>
      )}

      {resultado && (
        <>
          {/* Totales */}
          <div className="grid grid-cols-5 gap-3">
            {[
              { label: 'Total Facturado', value: formatUSD(resultado.totales?.total_facturado_usd) },
              { label: 'Total Agroquímicos', value: formatUSD(resultado.totales?.total_agro_usd) },
              { label: 'Total Syngenta', value: formatUSD(resultado.totales?.total_syngenta_usd) },
              { label: 'Productos únicos', value: resultado.totales?.cant_productos },
              { label: 'Productos agroquímicos', value: resultado.totales?.cant_productos_agro },
            ].map((s, i) => (
              <div key={i} className="card p-3 flex flex-col items-center text-center">
                <p className="text-xs text-oag-muted leading-tight min-h-[2.4em] flex items-center justify-center">
                  {s.label}
                </p>
                <p className="text-base font-bold text-oag-text mt-1">{s.value}</p>
              </div>
            ))}
          </div>

          {resultado.control_paso1 && (
            <div className={cn('card p-3 flex items-center gap-2 text-xs',
              resultado.control_paso1.ok ? 'border-green-200 bg-green-50/50 text-green-900' : 'border-red-200 bg-red-50/60 text-red-900')}>
              {resultado.control_paso1.ok ? <CheckCircle size={14} className="text-green-700" /> : <AlertTriangle size={14} className="text-red-600" />}
              <span>
                <b>{resultado.control_paso1.ok ? 'Misma bajada que el Cruce de Base de Datos' : 'La bajada no coincide con la del Cruce de Base de Datos'}:</b>{' '}
                productos {formatUSD(resultado.totales?.total_facturado_usd)} + no productos {formatUSD(resultado.totales?.excluido_no_producto_usd)}
                {' '}= {formatUSD(resultado.control_paso1.total_paso2_usd)} · gestión del Cruce de Base de Datos: {formatUSD(resultado.control_paso1.total_paso1_usd)}
                {!resultado.control_paso1.ok && <> · diferencia {formatUSD(resultado.control_paso1.diferencia_usd)}. Volvé a correr el Análisis Producto Ventas con el Cruce de Base de Datos actual.</>}
              </span>
            </div>
          )}

          {(resultado.totales?.alerta_exclusividad?.renglones ?? 0) > 0 && (
            <div className="card p-3 border-red-200 bg-red-50/60 flex items-start gap-2">
              <AlertTriangle size={15} className="text-red-600 flex-shrink-0 mt-0.5" />
              <p className="text-xs text-red-900 flex-1">
                <strong>Posible venta de otras marcas:</strong> hay{' '}
                {resultado.totales.alerta_exclusividad.renglones} renglón(es) de bonificaciones / comisiones
                por {formatUSD(resultado.totales.alerta_exclusividad.monto_usd)}. Syngenta tiene exclusividad
                con el DS: revisá de qué marca son.
                {(resultado.totales.alerta_exclusividad.probables_descuentos ?? 0) > 0 && (
                  <> De esos, {resultado.totales.alerta_exclusividad.probables_descuentos} parecen descuentos a
                  clientes o gastos bancarios (igual quedan marcados para revisar).</>
                )}
              </p>
              <button className="text-xs text-red-700 font-medium hover:underline whitespace-nowrap"
                onClick={() => setTab('facturas')}>Ver las facturas</button>
            </div>
          )}

          <PasoFeedback validacion={resultado.validacion} />

          {/* Tabs */}
          <div className="card overflow-hidden">
            <div className="flex border-b border-oag-border bg-oag-light">
              {[
                { key: 'ranking_c', label: 'Ranking Clientes' },
                { key: 'ranking_p', label: 'Ranking Productos' },
                { key: 'muestreo', label: `Muestreo (${resultado.muestreo?.length ?? 0})` },
                { key: 'clasificacion', label: 'Clasificación IA' },
                { key: 'apertura', label: 'Tabla de Apertura' },
                { key: 'excluidos', label: `No productos (${resultado.totales?.excluidos_no_producto?.length ?? 0})` },
                { key: 'facturas', label: `Facturas a revisar (${resultado.totales?.facturas_revisar?.length ?? 0})` },
              ].map((t) => (
                <button
                  key={t.key}
                  onClick={() => setTab(t.key as any)}
                  className={cn(
                    'px-4 py-2.5 text-xs font-medium transition-colors border-b-2',
                    tab === t.key
                      ? 'border-oag-blue text-oag-blue bg-white'
                      : 'border-transparent text-oag-muted hover:text-oag-text'
                  )}
                >
                  {t.label}
                  {(t.key === 'excluidos' || t.key === 'facturas') && (resultado.totales?.alerta_exclusividad?.renglones ?? 0) > 0 && (
                    <span className="inline-block w-2 h-2 rounded-full bg-red-500 ml-1.5 align-middle"
                      title="Hay bonificaciones / comisiones: posible venta de otras marcas" />
                  )}
                </button>
              ))}
            </div>

            <div className="p-5">
              {tab === 'ranking_c' && (
                <DataTable columns={colsClientes} data={resultado.ranking_clientes || []} editable={{ expId: expediente.id, tabla: 'p2_ranking_clientes', ds: expediente.nombre_distribuidor }} searchable searchKeys={['cliente']} maxHeight="340px" />
              )}
              {tab === 'ranking_p' && (
                <DataTable columns={colsProductos} data={resultado.ranking_productos || []} editable={{ expId: expediente.id, tabla: 'p2_ranking_productos', ds: expediente.nombre_distribuidor }} searchable searchKeys={['articulo']} maxHeight="340px" />
              )}
              {tab === 'muestreo' && (
                <>
                  <div className="flex items-center gap-2 mb-3">
                    <span className="badge-warning">ESPECIAL</span>
                    <span className="text-xs text-oag-muted">= Cliente de la lista de especiales (forzado)</span>
                  </div>
                  <DataTable columns={colsMuestreo} data={resultado.muestreo || []} editable={{ expId: expediente.id, tabla: 'p2_muestreo', ds: expediente.nombre_distribuidor }} searchable searchKeys={['cliente', 'numero_comprobante']} maxHeight="340px" />
                </>
              )}
              {tab === 'excluidos' && (
                <>
                  <p className="text-xs text-oag-muted mb-3">
                    Renglones que no se cuentan como venta de productos (diferencias de cambio, intereses,
                    ajustes, servicios…). Suman {formatUSD(resultado.totales?.excluido_no_producto_usd)}.
                    Si alguno es un producto real, avisá: la IA pudo equivocarse.
                  </p>
                  <DataTable columns={colsExcluidos} data={resultado.totales?.excluidos_no_producto || []}
                    rowClassName={(row: any) => (row.alerta_exclusividad ? '!bg-red-50' : '')} editable={{ expId: expediente.id, tabla: 'p2_excluidos', ds: expediente.nombre_distribuidor }} searchable searchKeys={['articulo']} maxHeight="340px" />
                </>
              )}
              {tab === 'facturas' && (
                <>
                  <p className="text-xs text-oag-muted mb-3">
                    Comprobantes con renglones de bonificaciones, comisiones o similares, y comprobantes a proveedores de la competencia
                    (lista en Administración → Competencia). Syngenta tiene exclusividad con el DS: revisá de qué marca son.
                    Arriba, los que cruzan las dos señales.
                  </p>
                  <DataTable columns={colsFacturas} data={resultado.totales?.facturas_revisar || []} searchable
                    searchKeys={['numero', 'cliente', 'renglones', 'motivo']} maxHeight="400px"
                    rowClassName={(row: any) => (row.competidor ? '!bg-red-50' : '')} />
                </>
              )}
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
                    <DataTable columns={colsStock} data={resultado.stock_competencia} searchable searchKeys={['empresa', 'producto', 'activo']} maxHeight="300px" />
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
