import React, { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { crmAPI } from '../../lib/api'
import { EquipoDS } from '../CRM'
import { formatCUIT, nombreEstado } from '../../lib/utils'

/** Asignación del equipo de cada distribuidor (front office, back office y supervisión).
 *  Solo el admin la cambia, desde acá; en el distribuidor el equipo se ve pero no se edita. */
export default function Asignaciones() {
  const [q, setQ] = useState('')
  const [soloSin, setSoloSin] = useState(false)
  const { data: exps = [], isLoading } = useQuery<any[]>({ queryKey: ['crm-tablero'], queryFn: () => crmAPI.tablero().then((r) => r.data) })
  const { data: etapas = [] } = useQuery<any[]>({ queryKey: ['crm-etapas'], queryFn: () => crmAPI.etapas().then((r) => r.data), staleTime: 300_000 })
  const nombreEtapa = (c: string) => nombreEstado(etapas.find((e) => e.codigo === c)?.nombre ?? c)
  const norm = (s: string) => (s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
  const filas = useMemo(() => exps
    .filter((e) => !q || norm(`${e.nombre_distribuidor} ${e.cuit_distribuidor} ${e.anio_analisis}`).includes(norm(q)))
    .filter((e) => !soloSin || !e.front_office_ids?.length || !e.back_office_ids?.length || !e.supervisor_ids?.length)
    .sort((a, b) => a.nombre_distribuidor.localeCompare(b.nombre_distribuidor, 'es')), [exps, q, soloSin])
  return (
    <div className="space-y-3">
      <p className="text-xs text-oag-muted">Asigná a cada distribuidor su front office, back office y supervisión (puede haber varias personas por función). Respeta el período elegido arriba a la izquierda.</p>
      <div className="flex items-center gap-3 flex-wrap">
        <div className="relative flex-1 min-w-[220px] max-w-md">
          <Search size={14} className="absolute left-2.5 top-2.5 text-oag-muted" />
          <input className="input-field !pl-8" placeholder="Buscar distribuidor, CUIT o año" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={soloSin} onChange={(e) => setSoloSin(e.target.checked)} />Solo con funciones sin asignar</label>
        <span className="text-xs text-oag-muted">{filas.length} distribuidores</span>
      </div>
      {isLoading && <p className="text-xs text-oag-muted">Cargando…</p>}
      <div className="space-y-2">
        {filas.map((e) => (
          <div key={e.id} className="card p-3 grid md:grid-cols-[260px_1fr] gap-3">
            <div>
              <p className="font-semibold text-sm">{e.nombre_distribuidor} <span className="text-oag-muted font-normal">{e.anio_analisis}</span></p>
              <p className="text-xs text-oag-muted">CUIT {formatCUIT(e.cuit_distribuidor)}</p>
              <p className="text-[11px] text-oag-muted mt-1 uppercase">{nombreEtapa(e.etapa)}</p>
            </div>
            <EquipoDS exp={e} editable />
          </div>
        ))}
      </div>
    </div>
  )
}
