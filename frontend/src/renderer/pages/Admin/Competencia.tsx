import React, { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { adminAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'

/** Proveedores de la competencia de Syngenta: el Análisis Producto Ventas marca las facturas a esos
 *  nombres (o que los mencionan) para buscar bonificaciones y comisiones. */
export default function Competencia() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { data = [] } = useQuery<string[]>({ queryKey: ['competidores'], queryFn: () => adminAPI.competidores().then((r) => r.data) })
  const [texto, setTexto] = useState('')
  const [guardando, setGuardando] = useState(false)
  useEffect(() => setTexto(data.join('\n')), [data])
  const guardar = async () => {
    setGuardando(true)
    try {
      const r = await adminAPI.guardarCompetidores(texto.split('\n'))
      push('success', `Lista guardada (${r.data.cantidad} proveedores). El Análisis Producto Ventas se actualiza al abrirlo.`)
      qc.invalidateQueries()
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo guardar') } finally { setGuardando(false) }
  }
  return (
    <div className="card p-5 space-y-3 max-w-2xl">
      <h3 className="section-title">Proveedores de la competencia</h3>
      <p className="text-xs text-oag-muted">
        Un nombre por renglón (ej. BAYER, BASF, CORTEVA). En el Análisis Producto Ventas, las facturas a estos proveedores o que los mencionan
        se listan en "Facturas a revisar" junto con las bonificaciones y comisiones. Se busca la palabra completa.
      </p>
      <textarea className="input-field h-72 font-mono !text-xs" value={texto} onChange={(e) => setTexto(e.target.value)} />
      <div className="flex justify-end"><button className="btn-primary" disabled={guardando} onClick={guardar}>{guardando ? 'Guardando…' : 'Guardar'}</button></div>
    </div>
  )
}
