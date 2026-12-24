import IpssCongelado from '../../components/IpssCongelado'
import React, { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { expedientesAPI, pasosAPI } from '../../lib/api'
import BotonEjecutar from '../../components/BotonEjecutar'
import { useEnCurso } from '../../lib/ejecuciones'
import { useNotificationStore } from '../../store'
import { formatUSD } from '../../lib/utils'
import DrivePicker from '../../components/DrivePicker'
import VistaPreviaLectura from '../../components/VistaPreviaLectura'
import FileUpload from '../../components/FileUpload'
import DataTable, { Column } from '../../components/DataTable'
import { anclaCelda } from '../../lib/anclas'
import { Loader, Info, Plus, Trash2, FileText, AlertTriangle, Pencil, CheckCircle } from 'lucide-react'
import { cn } from '../../lib/utils'
import PasoFeedback, { DiagnosticoArchivo, itemsDiagnostico } from '../../components/PasoFeedback'
import EditAnotacionModal from '../../components/EditAnotacionModal'
import HipotesisPanel from '../../components/HipotesisPanel'

interface Props { expediente: any }

const ESTADO_COLORS: Record<string, string> = {
  OK: 'text-green-700 bg-green-50',
  DIFERENCIA: 'text-yellow-700 bg-yellow-50',
  // Diferencia que sale de un comprobante en USD sin su tipo de cambio: no es error del DS
  DIF_CAMBIO: 'text-cyan-800 bg-cyan-50',
  SOLO_ARCA: 'text-red-700 bg-red-50',
  SOLO_GESTION: 'text-orange-700 bg-orange-50',
  MANUAL: 'text-blue-700 bg-blue-50',
  // NC/ND con PV=0: movimientos internos del ERP, no van a ARCA por diseño.
  INTERNO: 'text-slate-700 bg-slate-100',
  // Punto de venta sin ningún comprobante en ARCA (controlador fiscal /
  // facturas manuales): cuenta como venta pero no se valida contra ARCA.
  PV_NO_ELECTRONICO: 'text-purple-700 bg-purple-50',
}

const ESTADO_LABELS: Record<string, string> = {
  PV_NO_ELECTRONICO: 'PV NO ELECTR.',
  DIF_CAMBIO: 'DIF. CAMBIO',
}

const ESTADO_TITULOS: Record<string, string> = {
  PV_NO_ELECTRONICO:
    'Punto de venta sin ningún comprobante en ARCA. Probablemente controlador fiscal ' +
    '(tickets) o facturas manuales: se cuenta como venta pero no se puede validar contra ARCA.',
  INTERNO: 'NC/ND interna del ERP: no se informa a ARCA.',
  DIF_CAMBIO: 'Diferencia de tipo de cambio: el comprobante está en dólares sin su cotización, así que no se pudo ' +
    'pasar por pesos y BCRA como el otro lado. No es un error del DS.',
}

// Estilo de los avisos según su nivel (antes todos se mostraban como error)
const ALERTA_ESTILOS: Record<string, { box: string; icon: string; title: string; text: string }> = {
  error:   { box: 'border-red-300 bg-red-50',       icon: 'text-red-600',    title: 'text-red-800',    text: 'text-red-700' },
  warning: { box: 'border-amber-300 bg-amber-50',   icon: 'text-amber-600',  title: 'text-amber-900',  text: 'text-amber-800' },
  info:    { box: 'border-blue-200 bg-blue-50',     icon: 'text-blue-600',   title: 'text-blue-900',   text: 'text-blue-800' },
}

function formatSize(bytes?: number) {
  if (!bytes) return ''
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export default function Paso1({ expediente }: Props) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [uploading, setUploading] = useState<Record<string, boolean>>({})
  const [erpUploading, setErpUploading] = useState(0)   // contador de uploads ERP en curso
  const [deletingId, setDeletingId] = useState<number | null>(null)
  const [editingRow, setEditingRow] = useState<any | null>(null)
  // Vista previa de lectura (columnas clave y moneda) del archivo de gestión
  const [previa, setPrevia] = useState<number | null>(null)

  const archivos = expediente.archivos || []
  const getArchivo = (tipo: string) => archivos.find((a: any) => a.tipo === tipo)
  const archivosGestion: any[] = archivos.filter((a: any) => a.tipo === 'BAJADA_GESTION')
  // El diagnóstico de lectura de cada archivo va debajo de su input
  const diagPorArchivo = (nombre?: string) => (resultadoDiag || []).find((d: any) => d.archivo === nombre)
  const ARCA_EMITIDOS = 'Comprobantes Emitidos (ARCA)'

  const handleUploadErp = async (file: File) => {
    setErpUploading((n) => n + 1)
    try {
      const r = await expedientesAPI.subirArchivo(expediente.id, 'BAJADA_GESTION', file)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      if (r.data?.ya_estaba) {
        push('success', `"${file.name}" ya estaba cargado: no se subió de nuevo`)
        return
      }
      push('success', `"${file.name}" cargado: confirmá sus columnas`)
      if (r.data?.id) setPrevia(r.data.id)   // abre la vista previa apenas se sube
    } catch (err: any) {
      push('error', err.response?.data?.detail || `Error al subir "${file.name}"`)
    } finally {
      setErpUploading((n) => n - 1)
    }
  }

  const handleUpload = async (tipo: string, file: File) => {
    setUploading((p) => ({ ...p, [tipo]: true }))
    try {
      await expedientesAPI.subirArchivo(expediente.id, tipo, file)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      push('success', 'Archivo cargado correctamente')
    } catch (err: any) {
      push('error', err.response?.data?.detail || 'Error al subir archivo')
    } finally {
      setUploading((p) => ({ ...p, [tipo]: false }))
    }
  }

  const handleDeleteArchivo = async (archivoId: number, nombre: string) => {
    setDeletingId(archivoId)
    try {
      await expedientesAPI.eliminarArchivo(expediente.id, archivoId)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      push('success', `"${nombre}" eliminado`)
    } catch {
      push('error', 'Error al eliminar archivo')
    } finally {
      setDeletingId(null)
    }
  }

  const handleErpFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || [])
    files.forEach((file) => handleUploadErp(file))
    // Resetear el input para que el mismo archivo pueda volver a seleccionarse
    e.target.value = ''
  }

  const { data: resultado, isLoading: loadingResultado } = useQuery({
    queryKey: ['paso1', expediente.id],
    queryFn: () => pasosAPI.resultadoPaso(expediente.id, 1).then((r) => r.data),
    enabled: expediente.pasos_completados?.includes(1),
    retry: false,
  })
  const resultadoDiag = itemsDiagnostico(resultado?.parser_diagnostico)

  const hipotesisMutation = useMutation({
    mutationFn: () => pasosAPI.regenerarHipotesis(expediente.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['paso1', expediente.id] }),
    onError: (err: any) => push('error', err.response?.data?.detail || 'No se pudo generar el análisis'),
  })

  // El análisis de la IA se hace SIEMPRE que haya discrepancias (match con
  // diferencia, solo gestión, solo ARCA, etc.): si el resultado no lo tiene
  // (ej. se corrió cuando la IA no estaba disponible), se genera solo una vez.
  const autoAnalisis = useRef(false)
  const enCurso = useEnCurso(expediente.id)
  // "pendiente": el cruce ya está y la IA todavía lo está analizando (o se cortó antes de terminar)
  const analizando = !!enCurso.ocupado && (enCurso.ocupado.tipo === 'hipotesis' || !!resultado?.hipotesis?.pendiente)
  useEffect(() => {
    if (!enCurso.cargado || enCurso.ocupado) return
    if (!resultado || (resultado.hipotesis && !resultado.hipotesis.pendiente) || autoAnalisis.current || hipotesisMutation.isPending) return
    const hayDiscrepancias = ['solo_arca', 'solo_gestion', 'pv_no_electronico', 'con_diferencia', 'interno']
      .some((k) => (resultado.resumen?.[k] ?? 0) > 0)
    if (hayDiscrepancias && expediente.puede_editar !== false) {
      autoAnalisis.current = true
      hipotesisMutation.mutate()
    }
  }, [resultado, enCurso.cargado, enCurso.ocupado?.id])

  const ejecutarMutation = useMutation({
    mutationFn: () => pasosAPI.ejecutarPaso(expediente.id, 1),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      qc.invalidateQueries({ queryKey: ['paso1', expediente.id] })
      push('success', 'Cruce de Base de Datos ejecutado correctamente')
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'Error al ejecutar Cruce de Base de Datos'),
  })

  const conciliacion = resultado?.conciliacion || []
  const resumen = resultado?.resumen || {}

  // El servidor dice si la lectura está aprobada (incluye la hoja, si el Excel tiene varias)
  const aprobadaArchivo = (a: any) => a.lectura_aprobada ?? !!(a.config_lectura?.confirmado_en && a.config_lectura?.ia_v === 2)
  const sinConfirmar = archivosGestion.filter((a: any) => !aprobadaArchivo(a))
  const canRun =
    archivosGestion.length > 0 &&
    getArchivo('COMPROBANTES_EMITIDOS') &&
    sinConfirmar.length === 0

  const columns: Column<any>[] = [
    { key: 'fecha', label: 'Fecha', type: 'date', width: '90px' },
    { key: 'tipo', label: 'Tipo', width: '60px', align: 'center' },
    { key: 'numero', label: 'Comprobante', width: '140px' },
    { key: 'cliente', label: 'Cliente' },
    { key: 'monto_usd_arca', label: 'Monto ARCA USD', type: 'usd', align: 'right', width: '130px' },
    { key: 'monto_usd_gestion', label: 'Monto Gestión USD', type: 'usd', align: 'right', width: '140px' },
    { key: 'diferencia_usd', label: 'Diferencia USD', type: 'usd', align: 'right', width: '120px',
      render: (v) => v != null ? (
        <span className={cn('font-mono', Math.abs(v) > 1 ? 'text-red-700 font-semibold' : 'text-green-700')}>
          {formatUSD(v)}
        </span>
      ) : '—'
    },
    {
      key: 'estado', label: 'Estado', width: '130px', align: 'center',
      render: (v, row: any) => {
        // Para MANUAL: marcar si está incompleta (sin clasificación agroquímico/Syngenta)
        // — no aporta al Cruce CRM hasta que se complete.
        const incompleta =
          v === 'MANUAL' &&
          (row?.anotacion?.es_agroquimico == null ||
            (row?.anotacion?.es_agroquimico === true && !row?.anotacion?.producto))
        return (
          <div className="flex flex-col items-center gap-0.5">
            <span
              className={cn('text-xs px-2 py-0.5 rounded font-medium', ESTADO_COLORS[v] || '')}
              title={ESTADO_TITULOS[v]}
            >
              {ESTADO_LABELS[v] || v}
            </span>
            {incompleta && (
              <span
                className="text-[10px] text-orange-700 font-medium"
                title="Falta clasificar como agroquímico Syngenta. No se incluye en Cruce CRM."
              >
                ⚠ sin clasificar
              </span>
            )}
          </div>
        )
      },
    },
    {
      key: '_edit', label: '', width: '40px', align: 'center',
      render: (_v: any, row: any) => (
        <button
          type="button"
          onClick={() => setEditingRow(row)}
          title="Editar anotación"
          className="w-7 h-7 flex items-center justify-center rounded bg-oag-blue text-white hover:bg-oag-blue/80 transition-colors flex-shrink-0"
        >
          <Pencil size={12} />
        </button>
      ),
    },
  ]

  return (
    <div className="space-y-5">
      <IpssCongelado expediente={expediente} paso={1} />
      {editingRow && (
        <EditAnotacionModal
          expedienteId={expediente.id}
          row={editingRow}
          ancla={anclaCelda('p1_conciliacion', conciliacion.findIndex((r: any) => r.key === editingRow.key), '_edit')}
          onClose={() => setEditingRow(null)}
        />
      )}
      {/* Header */}
      <div>
        <h2 className="text-base font-semibold text-oag-text">Cruce de Base de Datos</h2>
        <p className="text-xs text-oag-muted mt-0.5">
          Comparación de bajada de gestión vs comprobantes emitidos (ARCA). Universo de referencia: ARCA.
        </p>
      </div>

      {/* Carga de archivos */}
      <div className="card p-5">
        <h3 className="section-title">Archivos Requeridos</h3>

        {/* Bajada de Gestión — multi-archivo */}
        <div className="mb-4">
          {/* Input de archivo — siempre presente, activado por el label */}
          <input
            id="erp-file-input"
            type="file"
            multiple
            accept=".xlsx,.xls,.csv,.pdf"
            className="hidden"
            onChange={handleErpFileSelect}
          />

          <div className="flex items-center justify-between mb-2">
            <div>
              <p className="text-xs font-semibold text-oag-text">Bajada de Gestión (ERP)</p>
              <p className="text-xs text-oag-muted">
                Reportes de ventas del ERP en Excel, CSV o PDF — podés subir varios archivos (uno por tipo de comprobante o todo junto)
              </p>
            </div>
            <div className="flex items-center gap-3">
            {expediente.puede_editar !== false && <DrivePicker expedienteId={expediente.id} onPick={handleUploadErp} />}
            {expediente.puede_editar !== false && <label
              htmlFor="erp-file-input"
              className={cn(
                'flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium border transition-colors cursor-pointer',
                archivosGestion.length === 0
                  ? 'border-oag-blue text-oag-blue hover:bg-oag-blue/5'
                  : 'border-oag-border text-oag-muted hover:text-oag-text hover:border-oag-text'
              )}
            >
              {erpUploading > 0 ? (
                <Loader size={12} className="animate-spin" />
              ) : (
                <Plus size={12} />
              )}
              {archivosGestion.length === 0 ? 'Agregar archivo ERP' : 'Agregar otro'}
              {erpUploading > 0 && ` (${erpUploading} subiendo...)`}
            </label>}
            </div>
          </div>

          {archivosGestion.length === 0 && erpUploading === 0 ? (
            <label
              htmlFor="erp-file-input"
              className="border-2 border-dashed border-oag-border rounded-lg p-6 text-center cursor-pointer hover:border-oag-blue/50 hover:bg-oag-blue/5 transition-colors block"
            >
              <FileText size={24} className="text-oag-muted mx-auto mb-2" />
              <p className="text-xs text-oag-muted">
                Hacé click para subir archivos ERP
              </p>
              <p className="text-xs text-oag-muted/70 mt-0.5">
                Podés subir uno por tipo: facturas, notas de crédito, etc.
              </p>
            </label>
          ) : (
            <div className="space-y-1.5">
              {erpUploading > 0 && (
                <div className="flex items-center gap-2 px-3 py-2 rounded-lg border border-blue-200 bg-blue-50/50">
                  <Loader size={13} className="text-blue-600 animate-spin flex-shrink-0" />
                  <span className="text-xs text-blue-700">
                    Subiendo {erpUploading} archivo{erpUploading > 1 ? 's' : ''}...
                  </span>
                </div>
              )}
              {archivosGestion.map((a: any) => (
                <div key={a.id}>
                <div
                  className="flex items-center gap-2 px-3 py-2 rounded-lg border border-green-200 bg-green-50/50"
                >
                  <FileText size={13} className="text-green-700 flex-shrink-0" />
                  <span className="flex-1 min-w-0">
                    <span className="block text-xs font-medium text-oag-text truncate" title={a.nombre_original}>
                      {a.nombre_original}
                    </span>
                    {aprobadaArchivo(a) && <VerificadoPor conf={a.config_lectura} diag={diagPorArchivo(a.nombre_original)} />}
                  </span>
                  {a.size_bytes && (
                    <span className="text-xs text-oag-muted flex-shrink-0">{formatSize(a.size_bytes)}</span>
                  )}
                  {aprobadaArchivo(a) ? (
                    <button type="button" onClick={() => setPrevia(a.id)} title={`Ver o cambiar. ${resumenLectura(a.config_lectura)}`}
                      className="text-[11px] px-1.5 py-0.5 rounded bg-green-600 text-white font-medium flex-shrink-0 flex items-center gap-1 hover:bg-green-700">
                      <CheckCircle size={11} /> verificado
                    </button>
                  ) : (
                    <button type="button" onClick={() => setPrevia(a.id)}
                      className="text-[11px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 font-medium flex-shrink-0">revisar interpretación de la IA</button>
                  )}
                  {expediente.puede_editar !== false && <button
                    type="button"
                    onClick={() => handleDeleteArchivo(a.id, a.nombre_original)}
                    disabled={deletingId === a.id}
                    className="p-1 rounded hover:bg-red-100 text-oag-muted hover:text-red-700 transition-colors flex-shrink-0"
                    title="Eliminar este archivo"
                  >
                    {deletingId === a.id ? (
                      <Loader size={12} className="animate-spin" />
                    ) : (
                      <Trash2 size={12} />
                    )}
                  </button>}
                </div>
                {!aprobadaArchivo(a) && <DiagnosticoArchivo item={diagPorArchivo(a.nombre_original)} />}
                </div>
              ))}
            </div>
          )}
        </div>

        {sinConfirmar.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 bg-amber-50 border border-amber-200 rounded px-3 py-2 mb-3">
            <p className="text-xs text-amber-800">
              Antes de ejecutar, revisá y aprobá la interpretación de la IA de: {sinConfirmar.map((a: any) => a.nombre_original).join(', ')}.
            </p>
            <button type="button" className="btn-primary !text-xs" onClick={() => setPrevia(sinConfirmar[0].id)}>Revisar y aprobar</button>
          </div>
        )}

        {/* ARCA — Tipos de Cambio se gestionan globalmente en Administración */}
        <div className="grid grid-cols-2 gap-4">
          <FileUpload
            expedienteId={expediente.id}
            label="Comprobantes Emitidos (ARCA)"
            description="Descarga de mis comprobantes emitidos desde ARCA"
            onUpload={(f) => handleUpload('COMPROBANTES_EMITIDOS', f)}
            isLoading={uploading['COMPROBANTES_EMITIDOS']}
            isUploaded={!!getArchivo('COMPROBANTES_EMITIDOS')}
            uploadedName={getArchivo('COMPROBANTES_EMITIDOS')?.nombre_original}
            diagnostico={diagPorArchivo(ARCA_EMITIDOS)}
          />
        </div>
      </div>

      {/* Info + Ejecutar */}
      <div className="flex items-start gap-3">
        <div className="flex-1 card p-4 flex items-start gap-2">
          <Info size={14} className="text-oag-blue mt-0.5 flex-shrink-0" />
          <p className="text-xs text-oag-muted leading-relaxed">
            <strong className="text-oag-text">Importante:</strong> Las notas de crédito se negativizan automáticamente.
            Todo se convierte a USD usando los tipos de cambio provistos. La tolerancia de diferencia es de USD 1 por redondeo.
            La bajada de gestión normalizada queda disponible para el Análisis Producto Ventas.
          </p>
        </div>
        <BotonEjecutar expId={expediente.id} paso={1} texto="Ejecutar Cruce" enviando={ejecutarMutation.isPending}
          hayResultado={expediente.pasos_completados?.includes(1)} onClick={() => ejecutarMutation.mutate()}
          disabled={expediente.puede_editar === false || !canRun} />
      </div>

      {/* Resultado */}
      {loadingResultado && (
        <div className="flex items-center justify-center py-8">
          <Loader size={20} className="animate-spin text-oag-muted" />
        </div>
      )}

      {resultado && (
        <>
          {/* Resumen */}
          {resumen.archivos_gestion > 1 && (
            <div className="card p-3 border-blue-200 bg-blue-50/40 flex items-center gap-2">
              <FileText size={13} className="text-blue-700 flex-shrink-0" />
              <p className="text-xs text-blue-800">
                Se consolidaron <strong>{resumen.archivos_gestion} archivos ERP</strong> en el cruce
              </p>
            </div>
          )}
          <div className={cn('grid gap-3', (resumen.pv_no_electronico ?? 0) > 0 ? 'grid-cols-8' : 'grid-cols-7')}>
            {[
              { label: 'Total ARCA', value: resumen.total_arca, color: '' },
              { label: 'Total Gestión', value: resumen.total_gestion, color: '' },
              { label: 'Match OK', usd: resumen.usd_por_tipo?.ok, value: resumen.ok, color: 'text-green-700' },
              { label: 'Diferencias', usd: resumen.usd_por_tipo?.con_diferencia, value: resumen.con_diferencia, color: resumen.con_diferencia > 0 ? 'text-yellow-700' : 'text-green-700',
                title: resumen.dif_cambio ? `${resumen.dif_cambio} de tipo de cambio (comprobantes en USD sin cotización), no son errores del DS` : undefined,
                sub: resumen.dif_cambio ? `${resumen.dif_cambio} de tipo de cambio` : undefined },
              { label: 'Solo ARCA', usd: resumen.usd_por_tipo?.solo_arca, value: resumen.solo_arca, color: resumen.solo_arca > 0 ? 'text-red-700' : '' },
              { label: 'Solo Gestión', usd: resumen.usd_por_tipo?.solo_gestion, value: resumen.solo_gestion, color: resumen.solo_gestion > 0 ? 'text-red-700 font-extrabold' : '' },
              { label: 'Internos*', usd: resumen.usd_por_tipo?.interno, value: resumen.interno ?? 0, color: 'text-slate-700',
                title: 'NC/ND con PV=0: movimientos internos del ERP (auto-anulaciones, traslados). No van a ARCA.' },
              ...((resumen.pv_no_electronico ?? 0) > 0 ? [{
                label: 'PV no electrónico', usd: resumen.usd_por_tipo?.pv_no_electronico, value: resumen.pv_no_electronico, color: 'text-purple-700',
                title: ESTADO_TITULOS.PV_NO_ELECTRONICO,
              }] : []),
            ].map((s: any, i) => (
              <div key={i} className="card p-3" title={s.title || undefined}>
                <p className="text-xs text-oag-muted">{s.label}</p>
                <p className={cn('text-xl font-bold mt-0.5', s.color || 'text-oag-text')}>{s.value}</p>
                {s.usd != null && <p className="text-[11px] font-mono text-oag-muted">{formatUSD(s.usd)}</p>}
                {s.sub && <p className="text-[10px] text-cyan-800">{s.sub}</p>}
              </div>
            ))}
          </div>

          {/* Montos totales */}
          {(() => {
            const arca = resumen.monto_total_arca_usd ?? 0, gestion = resumen.monto_total_gestion_usd ?? 0
            const pArca = resumen.percepciones_arca_usd ?? 0, pGestion = resumen.percepciones_gestion_usd ?? 0
            const diff = gestion - arca
            const diffColor = Math.abs(diff) <= 1 ? 'text-green-700' : diff > 0 ? 'text-yellow-700' : 'text-red-700'
            const hayPercep = Math.abs(pArca) > 1 || Math.abs(pGestion) > 1
            const Percep = ({ v }: { v: number }) => (hayPercep ? (
              <p className="text-[11px] text-oag-muted leading-snug mt-0.5"
                title="Notas que son solo percepciones: suman en el total, pero no son venta de ningún producto.">
                Incluye percepciones: {formatUSD(v)}
              </p>
            ) : null)
            return (
              <div className="grid grid-cols-3 gap-3">
                <div className="card p-3">
                  <p className="text-xs text-oag-muted">Total Facturado ARCA (USD)</p>
                  <p className="text-lg font-bold text-oag-text">{formatUSD(arca)}</p>
                  <Percep v={pArca} />
                </div>
                <div className="card p-3">
                  <p className="text-xs text-oag-muted">Total Facturado Gestión (USD)</p>
                  <p className="text-lg font-bold text-oag-text">{formatUSD(gestion)}</p>
                  <Percep v={pGestion} />
                </div>
                <div className="card p-3">
                  <p className="text-xs text-oag-muted">Diferencia Total (USD)</p>
                  <p className={cn('text-lg font-bold', diffColor)}>{formatUSD(diff)}</p>
                  {Math.abs(pGestion - pArca) > 1 && <Percep v={pGestion - pArca} />}
                </div>
              </div>
            )
          })()}

          <PasoFeedback
            parserDiagnostico={resultado.parser_diagnostico}
            omitirArchivos={[ARCA_EMITIDOS, ...archivosGestion.map((a: any) => a.nombre_original)]}
          />

          {/* Alertas del cruce, hipótesis, revisión del resultado y chat: todo en el análisis */}
          <HipotesisPanel
            expId={expediente.id}
            datos={resultado.hipotesis?.pendiente ? undefined : resultado.hipotesis}
            hayDiferencias={['solo_arca', 'solo_gestion', 'pv_no_electronico', 'con_diferencia', 'interno']
              .some((k) => (resultado.resumen?.[k] ?? 0) > 0)}
            onGenerar={() => hipotesisMutation.mutate()}
            generando={hipotesisMutation.isPending || analizando}
            alertas={resultado.alertas || []}
            revision={resultado.validacion?.alertas || []}
          />

          {/* Tabla de conciliación */}
          <div className="card p-5">
            <h3 className="section-title">Conciliación por Comprobante</h3>
            <DataTable
              columns={columns}
              data={conciliacion}
              editable={{ expId: expediente.id, tabla: 'p1_conciliacion', ds: expediente.nombre_distribuidor }}
              searchable
              searchKeys={['numero', 'cliente', 'estado']}
              maxHeight="360px"
              rowClassName={(row) =>
                row.estado === 'DIFERENCIA' ? 'bg-yellow-50/60' :
                row.estado === 'DIF_CAMBIO' ? 'bg-cyan-50/50' :
                row.estado === 'SOLO_ARCA' ? 'bg-red-50/40' :
                row.estado === 'SOLO_GESTION' ? 'bg-orange-50/40' :
                row.estado === 'MANUAL' ? 'bg-blue-50/40' :
                row.estado === 'INTERNO' ? 'bg-slate-50/60' :
                row.estado === 'PV_NO_ELECTRONICO' ? 'bg-purple-50/40' : ''
              }
            />
          </div>
        </>
      )}
      {previa && <VistaPreviaLectura expId={expediente.id} archivoId={previa} cerrar={() => setPrevia(null)} />}
    </div>
  )
}


const MONEDA_TXT: Record<string, string> = { ARS: 'todo en pesos', USD: 'todo en dólares', COLUMNA: 'según columna (moneda o cotización)' }

/** Resumen corto de un archivo de gestión con la lectura confirmada por el auditor. */
function resumenLectura(conf: any) {
  const usd = conf.moneda_modo === 'COLUMNA' && conf.valores_usd?.length ? ` (USD: ${conf.valores_usd.join(', ')})` : ''
  return `${conf.hoja ? `Hoja: ${conf.hoja}. ` : ''}Moneda: ${MONEDA_TXT[conf.moneda_modo] || conf.moneda_modo}${usd}.`
}

/** Quién aprobó la interpretación del archivo, en chico debajo del nombre. */
function VerificadoPor({ conf, diag }: { conf: any; diag?: any }) {
  const fecha = conf.confirmado_en ? new Date(conf.confirmado_en + (conf.confirmado_en.endsWith('Z') ? '' : 'Z')).toLocaleDateString('es-AR') : ''
  // El diagnóstico es de la última corrida: si fue antes de aprobar, todavía no aplica
  const filas = diag?.metodo === 'confirmado'
    ? ` · ${Number(diag.registros_procesados).toLocaleString('es-AR')} de ${Number(diag.filas_en_archivo).toLocaleString('es-AR')} filas leídas` : ''
  return (
    <span className="block text-[10px] text-oag-muted truncate">
      Verificado{conf.confirmado_por_nombre ? ` por ${conf.confirmado_por_nombre}` : ''}{fecha ? ` el ${fecha}` : ''}{conf.corregido ? ' (con correcciones)' : ''}{filas}
    </span>
  )
}
