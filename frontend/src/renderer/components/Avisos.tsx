import React, { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { Bell } from 'lucide-react'
import { notifAPI } from '../lib/api'
import { cn, formatDate } from '../lib/utils'

/** Avisos del usuario (envíos a supervisión, devoluciones, aprobaciones). */
export default function Avisos() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [abierto, setAbierto] = useState(false)
  const { data } = useQuery<any>({ queryKey: ['avisos'], queryFn: () => notifAPI.mias().then((r) => r.data), refetchInterval: 60_000 })
  const abrir = async () => {
    setAbierto(!abierto)
    if (!abierto && data?.sin_leer) { await notifAPI.leidas(); qc.invalidateQueries({ queryKey: ['avisos'] }) }
  }
  return (
    <div className="relative">
      <button onClick={abrir} className="w-full flex items-center gap-2.5 px-3 py-2 rounded text-sm text-white/70 hover:bg-white/10 hover:text-white">
        <Bell size={15} /> Avisos
        {!!data?.sin_leer && <span className="ml-auto bg-red-500 text-white text-[10px] font-bold rounded-full px-1.5">{data.sin_leer}</span>}
      </button>
      {abierto && (
        <div className="absolute left-full bottom-0 ml-2 z-50 w-80 max-h-96 overflow-y-auto bg-white rounded-lg shadow-xl border border-oag-border">
          <p className="text-xs font-semibold px-3 py-2 border-b border-oag-border">Avisos</p>
          {!data?.items?.length && <p className="text-xs text-oag-muted px-3 py-3">No tenés avisos.</p>}
          {data?.items?.map((n: any) => (
            <button key={n.id} className={cn('w-full text-left px-3 py-2 text-xs border-b border-oag-border hover:bg-oag-zebra', !n.leida && 'bg-amber-50')}
              onClick={() => { setAbierto(false); if (n.expediente_id) navigate(`/expediente/${n.expediente_id}`) }}>
              <div className="text-oag-text">{n.texto}</div>
              <div className="text-oag-muted mt-0.5">{formatDate(n.fecha)}</div>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
