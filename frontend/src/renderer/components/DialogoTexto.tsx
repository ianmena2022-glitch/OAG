/** Ventana para pedir un texto (reemplaza window.prompt, que la app de escritorio no soporta).
 *  Uso: const t = await pedirTexto({ titulo: '...', valor: '...', obligatorio: true }); null = canceló. */
import React, { useEffect, useRef, useState } from 'react'
import { create } from 'zustand'

type Pedido = { titulo: string; valor?: string; obligatorio?: boolean; multilinea?: boolean; aceptar?: string }
type Estado = { pedido: (Pedido & { resolver: (v: string | null) => void }) | null }
const useDialogo = create<Estado>(() => ({ pedido: null }))

export function pedirTexto(p: Pedido): Promise<string | null> {
  return new Promise((resolver) => useDialogo.setState({ pedido: { ...p, resolver } }))
}

export default function DialogoTexto() {
  const pedido = useDialogo((s) => s.pedido)
  const [texto, setTexto] = useState('')
  const ref = useRef<HTMLTextAreaElement | HTMLInputElement | null>(null)
  useEffect(() => {
    if (pedido) { setTexto(pedido.valor || ''); setTimeout(() => ref.current?.focus(), 0) }
  }, [pedido])
  if (!pedido) return null
  const cerrar = (v: string | null) => { pedido.resolver(v); useDialogo.setState({ pedido: null }) }
  const falta = !!pedido.obligatorio && !texto.trim()
  const aceptar = () => { if (!falta) cerrar(texto) }
  return (
    <div className="fixed inset-0 z-[100] bg-black/30 flex items-center justify-center p-4" onMouseDown={() => cerrar(null)}>
      <div className="bg-white rounded-lg shadow-xl w-full max-w-md p-5" onMouseDown={(e) => e.stopPropagation()}>
        <p className="text-sm font-semibold text-oag-text">{pedido.titulo}</p>
        {pedido.multilinea !== false ? (
          <textarea ref={ref as any} rows={3} className="input-field w-full mt-3 !text-sm" value={texto}
            onChange={(e) => setTexto(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape') cerrar(null); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) aceptar() }} />
        ) : (
          <input ref={ref as any} className="input-field w-full mt-3 !text-sm" value={texto}
            onChange={(e) => setTexto(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape') cerrar(null); if (e.key === 'Enter') aceptar() }} />
        )}
        {pedido.obligatorio && <p className={falta ? 'text-[11px] text-amber-700 mt-1' : 'text-[11px] text-oag-muted mt-1'}>Obligatorio</p>}
        <div className="flex justify-end gap-2 mt-4">
          <button className="btn-secondary" onClick={() => cerrar(null)}>Cancelar</button>
          <button className="btn-primary" disabled={falta} onClick={aceptar}>{pedido.aceptar || 'Aceptar'}</button>
        </div>
      </div>
    </div>
  )
}
