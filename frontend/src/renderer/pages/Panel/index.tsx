import React, { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Loader, BarChart3 } from 'lucide-react'
import { dashboardAPI } from '../../lib/api'
import DataTable, { Column } from '../../components/DataTable'
import { cn, formatDate, nombreEstado } from '../../lib/utils'
import CRMPage from '../CRM'

/** Dashboard: cuadros por estado, asignaciones, por auditor, por distribuidor y, al final, el CRM. */
export default function PanelPage() {
  return <ResumenDashboard />
}

/** Resumen: un cuadro por estado, asignaciones, resumen por auditor y detalle por distribuidor. */
function ResumenDashboard() {
  const { data, isLoading } = useQuery<any>({ queryKey: ['dashboard'], queryFn: () => dashboardAPI.get().then((r) => r.data), refetchInterval: 120_000 })
  const [estado, setEstado] = useState('')
  const [soloAtrasados, setSoloAtrasados] = useState(false)
  if (isLoading || !data) return <div className="p-6"><Loader className="animate-spin text-oag-muted" /></div>
  const estados: any[] = data.por_estado
  const est = (c: string) => estados.find((e) => e.codigo === c)
  const aging = data.aging_dias
  const filas = data.por_ds.filter((f: any) => (!estado || f.etapa === estado) && (!soloAtrasados || f.atrasado))

  const persona = (v: any) => (v ? <span className="font-medium">{v}</span> : <span className="text-amber-700 text-xs">Sin asignar</span>)
  const colsEquipo: Column<any>[] = [
    { key: 'ds', label: 'Distribuidor', width: '220px' },
    { key: 'front_office', label: 'Front office', width: '150px', render: persona },
    { key: 'back_office', label: 'Back office', width: '150px', render: persona },
    { key: 'supervisor', label: 'Supervisión', width: '150px', render: persona },
    { key: 'etapa', label: 'Estado', width: '220px', render: (v) => (
      <span className="inline-flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: est(v)?.color }} />{est(v) ? nombreEstado(est(v).nombre) : v}</span>) },
  ]
  const sinEquipo = data.por_ds.filter((f: any) => !f.front_office || !f.back_office || !f.supervisor).length

  const colsAuditor: Column<any>[] = [
    { key: 'auditor', label: 'Auditor', width: '160px' },
    { key: 'total', label: 'Total', type: 'number', align: 'right', width: '60px' },
    ...estados.map((e) => ({ key: `e_${e.codigo}`, label: nombreEstado(e.nombre), type: 'number' as const, align: 'right' as const })),
    { key: 'avance_promedio', label: 'Avance %', type: 'number', align: 'right', width: '80px' },
    { key: 'atrasados', label: `+${aging} días`, type: 'number', align: 'right', width: '80px',
      render: (v) => <span className={cn(v && 'text-red-600 font-semibold')}>{v}</span> },
  ]
  const filasAuditor = data.por_auditor.map((a: any) => ({
    ...a, ...Object.fromEntries(estados.map((e) => [`e_${e.codigo}`, a.por_estado?.[e.codigo] || 0])),
  }))

  const colsDS: Column<any>[] = [
    { key: 'ds', label: 'Distribuidor', width: '200px' },
    { key: 'anio', label: 'Año', width: '60px' },
    { key: 'etapa', label: 'Estado', width: '230px', render: (v) => (
      <span className="inline-flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: est(v)?.color }} />{est(v) ? nombreEstado(est(v).nombre) : v}</span>) },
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
            className={cn('card p-2.5 text-center border-t-4 hover:bg-oag-zebra flex flex-col justify-between', estado === e.codigo && 'ring-2 ring-oag-blue')}
            style={{ borderTopColor: e.color }}>
            <p className="text-[13px] font-bold text-oag-text leading-snug uppercase">{nombreEstado(e.nombre)}</p>
            <p className="text-sm font-bold text-oag-text mt-1.5 text-center w-full">{e.cantidad}</p>
          </button>
        ))}
      </div>

      <div className="card p-4">
        <p className="text-xs font-semibold text-oag-text mb-2 uppercase text-center">Asignaciones por distribuidor
          {sinEquipo > 0 && <span className="ml-2 font-normal text-amber-700">· {sinEquipo} con funciones sin asignar</span>}</p>
        <DataTable columns={colsEquipo} data={data.por_ds} searchable searchKeys={['ds', 'front_office', 'back_office', 'supervisor']} maxHeight="320px" />
      </div>

      <div className="card p-4">
        <p className="text-xs font-semibold text-oag-text mb-2 uppercase text-center">Status por auditor</p>
        <DataTable columns={colsAuditor} data={filasAuditor} maxHeight="320px" />
      </div>

      <div className="card p-4">
        <p className="text-xs font-semibold text-oag-text mb-2 uppercase text-center">
          Por distribuidor{estado ? ` · ${nombreEstado(est(estado)?.nombre)}` : ''}{soloAtrasados ? ` · más de ${aging} días` : ''}
          {(estado || soloAtrasados) && <button className="ml-2 text-oag-blue font-normal hover:underline" onClick={() => { setEstado(''); setSoloAtrasados(false) }}>ver todos</button>}
        </p>
        <DataTable columns={colsDS} data={filas} searchable searchKeys={['ds', 'auditor', 'observaciones', 'etapa_comentario']} maxHeight="480px" />
        <p className="text-[11px] text-oag-muted mt-1">Para abrir un distribuidor, buscalo en Distribuidores o en el CRM.</p>
      </div>

      <CRMPage embebido />
    </div>
  )
}
