import React from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { expedientesAPI, pasosAPI } from '../../lib/api'
import BotonEjecutar from '../../components/BotonEjecutar'
import { useNotificationStore } from '../../store'
import { formatUSD } from '../../lib/utils'
import FileUpload from '../../components/FileUpload'
import DataTable, { Column } from '../../components/DataTable'
import { Info } from 'lucide-react'
import { cn } from '../../lib/utils'
import { AvisoRevision, bloqueadoPorRevision } from '../../components/VistaPreviaInforme'
import PasoFeedback, { itemsDiagnostico } from '../../components/PasoFeedback'

interface Props { expediente: any }

export default function Paso4({ expediente }: Props) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [uploading, setUploading] = React.useState(false)
  const [ran, setRan] = React.useState(false)

  const archivos = expediente.archivos || []
  const getArchivo = (tipo: string) => archivos.find((a: any) => a.tipo === tipo)

  const handleUpload = async (file: File) => {
    setUploading(true)
    try {
      await expedientesAPI.subirArchivo(expediente.id, 'CRM', file)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      push('success', 'CRM cargado correctamente')
    } catch { push('error', 'Error al subir archivo') }
    finally { setUploading(false) }
  }

  const { data: resultado } = useQuery({
    queryKey: ['paso4', expediente.id],
    queryFn: () => pasosAPI.resultadoPaso(expediente.id, 4).then((r) => r.data),
    enabled: !!expediente.pasos_completados?.includes(4) || ran,
    retry: false,
  })

  const ejecutarMutation = useMutation({
    mutationFn: () => pasosAPI.ejecutarPaso(expediente.id, 4),
    onSuccess: () => {
      setRan(true)
      qc.invalidateQueries({ queryKey: ['expediente', String(expediente.id)] })
      qc.invalidateQueries({ queryKey: ['paso4', expediente.id] })
      push('success', 'Cruce CRM completado')
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'Error en Cruce CRM'),
  })

  const canRun = expediente.pasos_completados?.includes(3) && getArchivo('CRM')
  const conciliacion = resultado?.conciliacion || []
  const resumen = resultado?.resumen || {}

  // Títulos y orden definidos por O&G: los mismos de COLUMNAS en backend/app/services/crm_cruce.py
  const columns: Column<any>[] = [
    { key: 'producto', label: 'ARTÍCULO', width: '160px' },
    { key: 'fecha', label: 'FECHA', type: 'date', width: '90px' },
    { key: 'concatenado', label: 'COMPROBANTE', width: '120px' },
    { key: 'cuit_cliente', label: 'CUIT', width: '120px' },
    { key: 'cantidad_gestion', label: 'VOLUMEN SEGÚN FACTURACIÓN', type: 'number', align: 'right', width: '120px' },
    { key: 'cantidad_crm', label: 'VOLUMEN SEGÚN REPORTE CRM', type: 'number', align: 'right', width: '120px' },
    { key: 'diferencia_cantidad', label: 'DIFERENCIA', type: 'number', align: 'right', width: '100px',
      render: (v) => <span className={cn('font-mono', v !== 0 ? 'text-red-700' : 'text-green-700')}>{v ?? '—'}</span>
    },
    { key: 'monto_gestion_usd', label: 'MONTO EN USD SEGÚN FACTURACIÓN', type: 'usd', align: 'right', width: '140px' },
    { key: 'monto_crm_usd', label: 'MONTO EN USD SEGÚN CRM', type: 'usd', align: 'right', width: '130px' },
    { key: 'diferencia_monto', label: 'DIFERENCIA', type: 'usd', align: 'right', width: '110px',
      render: (v) => <span className={cn('font-mono', Math.abs(v ?? 0) > 1 ? 'text-red-700 font-semibold' : 'text-green-700')}>{formatUSD(v)}</span>
    },
    { key: 'justificacion', label: 'JUSTIFICACIÓN', render: (v) => <span className="text-xs text-oag-muted">{v}</span> },
    { key: 'aclaraciones', label: 'DETALLES', render: (v) => <span className="text-xs text-oag-muted">{v}</span> },
    { key: 'comentarios_ds', label: 'COMENTARIOS DS', width: '180px', render: (v) => <span className="text-xs text-oag-muted">{v}</span> },
    { key: 'producto_erp', label: 'Producto en el ERP', width: '180px' },
  ]

  return (
    <div className="space-y-5">
      <AvisoRevision expediente={expediente} />
      <div>
        <h2 className="text-base font-semibold text-oag-text">Cruce CRM</h2>
        <p className="text-xs text-oag-muted mt-0.5">
          Cruce por producto (descripción homogénea) + comprobante + CUIT de lo facturado Syngenta SI contra el reporte CRM. Tolerancia de monto: 5% de lo facturado.
        </p>
      </div>

      <div className="card p-4">
        <h3 className="section-title">Archivos Requeridos</h3>
        <div className="max-w-sm">
          <FileUpload
            expedienteId={expediente.id}
            label="Reporte CRM Syngenta"
            description="Archivo Excel con las ventas reportadas en el CRM de Syngenta"
            onUpload={handleUpload}
            isLoading={uploading}
            isUploaded={!!getArchivo('CRM')}
            uploadedName={getArchivo('CRM')?.nombre_original}
            diagnostico={itemsDiagnostico(resultado?.parser_diagnostico).find((d: any) => d.archivo === 'CRM Syngenta')}
          />
        </div>
      </div>

      <div className="flex items-start gap-3">
        <div className="flex-1 card p-3 flex items-start gap-2">
          <Info size={14} className="text-oag-blue mt-0.5 flex-shrink-0" />
          <p className="text-xs text-oag-muted">
            Se usa lo facturado Agroquímico SI / Syngenta SI de la Tabla de Apertura. El producto del ERP se pasa a
            la descripción homogénea (maestro; la IA solo en caso de duda) y cada diferencia se justifica con las
            definiciones de O&G. Las justificaciones se pueden editar.
          </p>
        </div>
        <BotonEjecutar expId={expediente.id} paso={4} texto="Ejecutar Cruce CRM" enviando={ejecutarMutation.isPending}
          hayResultado={expediente.pasos_completados?.includes(4)} onClick={() => ejecutarMutation.mutate()}
          disabled={expediente.puede_editar === false || !canRun || bloqueadoPorRevision(expediente)} />
      </div>

      {resultado && (
        <>
          <div className="grid grid-cols-4 gap-3">
            {[
              { label: 'Total líneas', value: resumen.total_lineas, color: '' },
              { label: 'Sin diferencia', value: resumen.sin_diferencia, color: 'text-green-700' },
              { label: 'Con diferencia', value: resumen.con_diferencia, color: resumen.con_diferencia > 0 ? 'text-yellow-700' : 'text-green-700' },
              { label: 'Solo gestión / solo CRM', value: (resumen.solo_gestion ?? 0) + (resumen.solo_crm ?? 0), color: 'text-red-700' },
            ].map((s, i) => (
              <div key={i} className="card p-3">
                <p className="text-xs text-oag-muted">{s.label}</p>
                <p className={cn('text-xl font-bold mt-0.5', s.color || 'text-oag-text')}>{s.value}</p>
              </div>
            ))}
          </div>

          <PasoFeedback validacion={resultado.validacion} parserDiagnostico={resultado.parser_diagnostico} omitirArchivos={['CRM Syngenta']} />

          <div className="card p-5">
            <h3 className="section-title">Conciliación CRM</h3>
            <DataTable
              columns={columns}
              data={conciliacion}
              editable={{ expId: expediente.id, tabla: 'p4_conciliacion', ds: expediente.nombre_distribuidor }}
              searchable
              searchKeys={['producto', 'numero_comprobante', 'cuit_cliente']}
              maxHeight="360px"
              rowClassName={(row) =>
                row.estado === 'DIFERENCIA' ? 'bg-yellow-50/60' :
                row.estado === 'SOLO_GESTION' || row.estado === 'SOLO_CRM' ? 'bg-red-50/30' : ''
              }
            />
          </div>
        </>
      )}
    </div>
  )
}
