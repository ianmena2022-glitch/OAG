import React, { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Loader, BarChart3 } from 'lucide-react'
import { dashboardAPI } from '../../lib/api'
import DataTable, { Column } from '../../components/DataTable'
import { cn, formatDate } from '../../lib/utils'

/** Dashboard interno: un cuadro por estado, resumen por auditor y detalle por distribuidor. */
export default function PanelPage() {
  const { data, isLoading } = useQuery<any>({ queryKey: ['dashboard'], queryFn: () => dashboardAPI.get().then((r) => r.data), refetchInterval: 120_000 })
  const [estado, setEstado] = useState('')
  const [soloAtrasados, setSoloAtrasados] = useState(false)
  if (isLoading || !data) return <div className="p-6"><Loader className="animate-spin text-oag-muted" /></div>
  const estados: any[] = data.por_estado
  const est = (c: string) => estados.find((e) => e.codigo === c)
  const aging = data.aging_dias
  const filas = data.por_ds.filter((f: any) => (!estado || f.etapa === estado) && (!soloAtrasados || f.atrasado))

  const colsDS: Column<any>[] = [
    { key: 'ds', label: 'Distribuidor', width: '200px' },
    { key: 'anio', label: 'Año', width: '60px' },
    { key: 'etapa', label: 'Estado', width: '230px', render: (v) => (
      <span className="inline-flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: est(v)?.color }} />{est(v)?.nombre ?? v}</span>) },
    { key: 'etapa_desde', label: 'Fecha del estado', width: '110px', render: (v) => (v ? formatDate(v) : '—') },
    { key: 'dias_en_etapa', label: 'Días en estado', type: 'number', align: 'right', width: '110px',
      render: (v, r) => <span className={cn('font-mono', r.atrasado && 'text-red-600 font-semibold')}>{v ?? '—'}</span> },
    { key: 'etapa_comentario', label: 'Comentario del estado', width: '220px', render: (v) => <span className="text-xs">{v}</span> },
    { key: 'avance', label: 'Avance %', type: 'number', align: 'right', width: '90px' },
    { key: 'auditor', label: 'Auditor', width: '150px' },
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
        <p className="text-xs text-oag-muted mt-0.5">
          {data.kpis.distribuidores} distribuidores · avance promedio {data.kpis.avance_promedio}% ·{' '}
          <button className={cn('hover:underline', data.kpis.atrasados && 'text-red-600 font-semibold', soloAtrasados && 'underline')}
            onClick={() => setSoloAtrasados(!soloAtrasados)}>
            {data.kpis.atrasados} con más de {aging} días en el mismo estado
          </button>
        </p>
      </div>

      {/* Un cuadro por estado: al tocarlo filtra el detalle */}
      <div className="grid grid-cols-4 xl:grid-cols-6 gap-2">
        {estados.map((e) => (
          <button key={e.codigo} onClick={() => setEstado(estado === e.codigo ? '' : e.codigo)}
            className={cn('card p-2.5 text-left border-l-4 hover:bg-oag-zebra', estado === e.codigo && 'ring-2 ring-oag-blue')}
            style={{ borderLeftColor: e.color }}>
            <p className="text-xl font-bold text-oag-text">{e.cantidad}</p>
            <p className="text-[11px] text-oag-muted leading-tight">{e.nombre}</p>
          </button>
        ))}
      </div>

      <div className="card p-4">
        <p className="text-xs font-semibold text-oag-text mb-2">Status por auditor</p>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-oag-muted"><tr>
              <th className="py-1 text-left">Auditor</th><th className="py-1 text-right">Total</th>
              {estados.map((e) => <th key={e.codigo} className="py-1 px-1 text-right font-normal max-w-[70px]" title={e.nombre}>{e.nombre.replace(/^\d+\.\s*/, '')}</th>)}
              <th className="py-1 text-right">Avance</th><th className="py-1 text-right">+{aging} días</th>
            </tr></thead>
            <tbody>
              {data.por_auditor.map((a: any) => (
                <tr key={a.auditor} className="border-t border-oag-border">
                  <td className="py-1.5">{a.auditor}</td><td className="py-1.5 text-right font-semibold">{a.total}</td>
                  {estados.map((e) => <td key={e.codigo} className="py-1.5 px-1 text-right">{a.por_estado?.[e.codigo] || <span className="text-oag-muted">·</span>}</td>)}
                  <td className="py-1.5 text-right">{a.avance_promedio}%</td>
                  <td className={cn('py-1.5 text-right', a.atrasados && 'text-red-600 font-semibold')}>{a.atrasados}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card p-4">
        <p className="text-xs font-semibold text-oag-text mb-2">
          Por distribuidor{estado ? ` · ${est(estado)?.nombre}` : ''}{soloAtrasados ? ` · más de ${aging} días` : ''}
          {(estado || soloAtrasados) && <button className="ml-2 text-oag-blue font-normal hover:underline" onClick={() => { setEstado(''); setSoloAtrasados(false) }}>ver todos</button>}
        </p>
        <DataTable columns={colsDS} data={filas} searchable searchKeys={['ds', 'auditor', 'observaciones', 'etapa_comentario']} maxHeight="480px" />
        <p className="text-[11px] text-oag-muted mt-1">Para abrir un distribuidor, buscalo en Distribuidores o en el CRM.</p>
      </div>
    </div>
  )
}
