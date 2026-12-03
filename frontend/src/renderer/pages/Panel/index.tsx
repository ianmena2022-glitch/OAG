import React from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Loader, BarChart3 } from 'lucide-react'
import { dashboardAPI } from '../../lib/api'
import { useAuthStore } from '../../store'
import DataTable, { Column } from '../../components/DataTable'
import { cn } from '../../lib/utils'

const COLOR_ESTADO: Record<string, string> = {
  CONTACTADO: 'bg-slate-300', BAJADA_PROGRAMADA: 'bg-sky-300', BAJADA_PENDIENTE: 'bg-sky-500',
  EN_PROCESO: 'bg-oag-accent', EN_SUPERVISION: 'bg-amber-400', PENDIENTE_CIERRE: 'bg-orange-400',
  PENDIENTE_VALIDACION: 'bg-violet-400', REPORTADO: 'bg-green-600',
}

/** Dashboard por estado, por auditor y por distribuidor (equipo y Syngenta). */
export default function PanelPage() {
  const navigate = useNavigate()
  const { user } = useAuthStore()
  const esSyngenta = user?.role === 'SYNGENTA'
  const { data, isLoading } = useQuery<any>({ queryKey: ['dashboard'], queryFn: () => dashboardAPI.get().then((r) => r.data), refetchInterval: 120_000 })
  if (isLoading || !data) return <div className="p-6"><Loader className="animate-spin text-oag-muted" /></div>
  const nombreEstado = (c: string) => data.por_estado.find((e: any) => e.codigo === c)?.nombre ?? c
  const total = data.kpis.distribuidores || 1

  const colsDS: Column<any>[] = [
    { key: 'ds', label: 'Distribuidor', width: '200px' },
    { key: 'anio', label: 'Año', width: '60px' },
    { key: 'etapa', label: 'Estado', width: '220px', render: (v) => (
      <span className="inline-flex items-center gap-1.5"><span className={cn('w-2 h-2 rounded-full', COLOR_ESTADO[v] || 'bg-slate-300')} />{nombreEstado(v)}</span>) },
    { key: 'avance', label: 'Avance %', type: 'number', align: 'right', width: '90px' },
    { key: 'dias_en_etapa', label: 'Días en estado', type: 'number', align: 'right', width: '110px',
      render: (v) => <span className={cn('font-mono', v > 14 && 'text-red-600 font-semibold')}>{v ?? '—'}</span> },
    ...(!esSyngenta ? [{ key: 'auditor', label: 'Auditor', width: '150px' } as Column<any>] : []),
    { key: 'match_pct', label: 'Match ARCA %', type: 'number', align: 'right', width: '110px' },
    { key: 'diferencia_usd', label: 'Dif. gestión − ARCA', type: 'usd', align: 'right', width: '150px' },
    { key: 'total_syngenta_usd', label: 'Ventas Syngenta USD', type: 'usd', align: 'right', width: '150px' },
    { key: 'alertas_exclusividad', label: 'Bonif./comisiones', type: 'number', align: 'right', width: '120px' },
    { key: 'observaciones', label: 'Observaciones', render: (v) => <span className="text-xs text-oag-muted">{v}</span> },
  ]

  return (
    <div className="p-6 space-y-5">
      <div>
        <h1 className="text-lg font-semibold text-oag-text flex items-center gap-2"><BarChart3 size={18} />Dashboard</h1>
        <p className="text-xs text-oag-muted mt-0.5">Estado de la auditoría por distribuidor{esSyngenta ? '' : ' y por auditor'}</p>
      </div>

      <div className="grid grid-cols-5 gap-3">
        {[
          ['Distribuidores', data.kpis.distribuidores, ''],
          ['En proceso / supervisión', data.kpis.en_proceso, ''],
          ['Reportados', data.kpis.reportados, 'text-green-700'],
          ['Avance promedio', `${data.kpis.avance_promedio}%`, ''],
          ['Más de 14 días en el mismo estado', data.kpis.atrasados, data.kpis.atrasados ? 'text-red-600' : ''],
        ].map(([l, v, c]: any) => (
          <div key={l} className="card p-3"><p className="text-xs text-oag-muted">{l}</p><p className={cn('text-xl font-bold mt-0.5', c || 'text-oag-text')}>{v}</p></div>
        ))}
      </div>

      <div className="card p-4">
        <p className="text-xs font-semibold text-oag-text mb-2">Distribuidores por estado</p>
        <div className="flex h-4 rounded overflow-hidden">
          {data.por_estado.filter((e: any) => e.cantidad).map((e: any) => (
            <div key={e.codigo} className={COLOR_ESTADO[e.codigo]} style={{ width: `${(100 * e.cantidad) / total}%` }} title={`${e.nombre}: ${e.cantidad}`} />
          ))}
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 mt-2">
          {data.por_estado.map((e: any) => (
            <span key={e.codigo} className="text-xs flex items-center gap-1.5">
              <span className={cn('w-2 h-2 rounded-full', COLOR_ESTADO[e.codigo])} />{e.nombre}: <b>{e.cantidad}</b>
            </span>
          ))}
        </div>
      </div>

      {!esSyngenta && (
        <div className="card p-4">
          <p className="text-xs font-semibold text-oag-text mb-2">Por auditor</p>
          <table className="w-full text-sm">
            <thead className="text-xs text-oag-muted text-left"><tr>
              <th className="py-1">Auditor</th><th className="py-1 text-right">Distribuidores</th><th className="py-1 text-right">Avance promedio</th>
              <th className="py-1 text-right">En supervisión</th><th className="py-1 text-right">Reportados</th><th className="py-1 text-right">+14 días en el estado</th>
            </tr></thead>
            <tbody>
              {data.por_auditor.map((a: any) => (
                <tr key={a.auditor} className="border-t border-oag-border">
                  <td className="py-1.5">{a.auditor}</td><td className="py-1.5 text-right">{a.total}</td>
                  <td className="py-1.5 text-right">{a.avance_promedio}%</td><td className="py-1.5 text-right">{a.en_supervision}</td>
                  <td className="py-1.5 text-right">{a.reportados}</td>
                  <td className={cn('py-1.5 text-right', a.atrasados && 'text-red-600 font-semibold')}>{a.atrasados}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card p-4">
        <p className="text-xs font-semibold text-oag-text mb-2">Por distribuidor</p>
        <DataTable columns={colsDS} data={data.por_ds} searchable searchKeys={['ds', 'auditor', 'observaciones']} maxHeight="480px"
          rowClassName={() => (esSyngenta ? '' : 'cursor-pointer')} />
        {!esSyngenta && <p className="text-[11px] text-oag-muted mt-1">Para abrir un distribuidor, buscalo en Distribuidores o en el CRM.</p>}
      </div>
    </div>
  )
}
