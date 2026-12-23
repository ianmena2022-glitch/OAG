import React, { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Lock } from 'lucide-react'
import { crmAPI } from '../lib/api'
import { formatUSD } from '../lib/utils'
import DataTable, { Column } from './DataTable'

const MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']

const colsConciliacion: Column<any>[] = [
  { key: 'fecha', label: 'Fecha', type: 'date', width: '90px' },
  { key: 'tipo', label: 'Tipo', width: '60px', align: 'center' },
  { key: 'numero', label: 'Comprobante', width: '140px' },
  { key: 'cliente', label: 'Cliente' },
  { key: 'monto_usd_arca', label: 'USD ARCA', type: 'usd', align: 'right', width: '110px' },
  { key: 'monto_usd_gestion', label: 'USD gestión', type: 'usd', align: 'right', width: '110px' },
  { key: 'diferencia_usd', label: 'Diferencia', type: 'usd', align: 'right', width: '100px' },
  { key: 'estado', label: 'Estado', width: '120px' },
]
const colsApertura: Column<any>[] = [
  { key: 'articulo', label: 'Producto', width: '220px' },
  { key: 'syngenta', label: 'Syngenta', width: '80px', align: 'center' },
  { key: 'Total', label: 'Total USD', type: 'usd', align: 'right', width: '120px' },
  ...MESES.map((m) => ({ key: m, label: m.slice(0, 3), type: 'usd' as const, align: 'right' as const, width: '100px' })),
]

/** IPSS (informe preliminar) tal como se publicó a Syngenta: queda congelado arriba del paso;
 *  abajo se rehace el paso para el informe final. */
export default function IpssCongelado({ expediente, paso }: { expediente: any; paso: 1 | 2 }) {
  const [abierto, setAbierto] = useState(false)
  const { data } = useQuery<any>({
    queryKey: ['ipss', expediente.id, paso],
    queryFn: () => crmAPI.ipss(expediente.id, paso).then((r) => r.data),
    enabled: !!expediente.ipss_fecha,
    retry: false,
  })
  if (!expediente.ipss_fecha || !data) return null
  const r = data.resultado || {}
  const fecha = new Date(data.fecha).toLocaleDateString('es-AR')
  const res = r.resumen || {}
  const t = r.totales || {}
  const agro = Number(t.total_agro_usd) || 0
  const syn = Number(t.total_syngenta_usd) || 0
  const cifras = paso === 1
    ? [['Comprobantes ARCA', res.total_arca], ['Comprobantes gestión', res.total_gestion], ['OK', res.ok],
       ['Con diferencia', res.con_diferencia], ['Solo ARCA', res.solo_arca], ['Solo gestión', res.solo_gestion],
       ['Total ARCA', formatUSD(res.monto_total_arca_usd)], ['Total gestión', formatUSD(res.monto_total_gestion_usd)]]
    : [['Total agroquímicos', formatUSD(agro)], ['Total Syngenta', formatUSD(syn)],
       ['Participación Syngenta', agro ? `${((100 * syn) / agro).toFixed(1)}%` : '—'], ['Productos en la apertura', (r.tabla_apertura || []).length]]
  return (
    <div className="card border-amber-300 bg-amber-50/40">
      <button className="w-full flex items-center gap-2 px-4 py-3 text-left" onClick={() => setAbierto(!abierto)}>
        {abierto ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        <Lock size={13} className="text-amber-700" />
        <span className="text-sm font-semibold text-amber-900">IPSS publicado el {fecha}{data.user ? ` por ${data.user}` : ''} (congelado)</span>
        <span className="text-xs text-amber-800 ml-auto">Abajo se trabaja este paso para el informe final</span>
      </button>
      <div className="px-4 pb-3 grid grid-cols-4 gap-2">
        {cifras.map(([k, v]) => (
          <div key={String(k)} className="bg-white rounded border border-amber-200 px-3 py-2">
            <p className="text-[11px] text-oag-muted">{k}</p>
            <p className="text-[13px] font-bold text-oag-text break-words">{v ?? "—"}</p>
          </div>
        ))}
      </div>
      {abierto && (
        <div className="px-4 pb-4">
          {paso === 1
            ? <DataTable columns={colsConciliacion} data={r.conciliacion || []} searchable searchKeys={['numero', 'cliente', 'estado']} maxHeight="320px" vista="ipss_conciliacion" />
            : <DataTable columns={colsApertura} data={r.tabla_apertura || []} searchable searchKeys={['articulo']} maxHeight="320px" vista="ipss_apertura" />}
        </div>
      )}
    </div>
  )
}
