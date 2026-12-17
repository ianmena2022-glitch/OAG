import React, { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Send, X, Loader, Paperclip, Trash2, FileCheck } from 'lucide-react'
import { portalAPI } from '../lib/api'
import { useNotificationStore, useAuthStore, esSoloLectura } from '../store'
import { cn, formatDate } from '../lib/utils'

/** Botón + ventana para publicarle a Syngenta (su dashboard) una actualización o el informe final. */
export default function PublicarSyngenta({ expId, informeFinal, className }: { expId: number; informeFinal?: boolean; className?: string }) {
  const [abierto, setAbierto] = useState(false)
  const { user } = useAuthStore()
  if (esSoloLectura(user?.role)) return null
  return (
    <>
      <button type="button" onClick={() => setAbierto(true)}
        className={cn('w-full flex items-center justify-center gap-1.5 text-xs px-2 py-1.5 border border-oag-border rounded hover:bg-oag-light transition-colors text-oag-text', className)}>
        {informeFinal ? <FileCheck size={12} /> : <Send size={12} />}
        {informeFinal ? 'Publicar informe final para Syngenta' : 'Publicar para Syngenta'}
      </button>
      {abierto && <Ventana expId={expId} informeFinal={informeFinal} cerrar={() => setAbierto(false)} />}
    </>
  )
}

function Ventana({ expId, informeFinal, cerrar }: { expId: number; informeFinal?: boolean; cerrar: () => void }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [tipo, setTipo] = useState(informeFinal ? 'informe_final' : 'actualizacion')
  const [titulo, setTitulo] = useState(informeFinal ? 'Informe final' : '')
  const [texto, setTexto] = useState('')
  const [archivos, setArchivos] = useState<File[]>([])
  const [adjInforme, setAdjInforme] = useState(!!informeFinal)
  const [avisar, setAvisar] = useState(true)
  const [enviando, setEnviando] = useState(false)
  const { data: pubs = [] } = useQuery<any[]>({ queryKey: ['portal-pubs', expId], queryFn: () => portalAPI.publicaciones(expId).then((r) => r.data) })

  const publicar = async () => {
    setEnviando(true)
    try {
      const r = await portalAPI.publicar(expId, { tipo, titulo, texto, adjuntar_informe: tipo === 'informe_final' && adjInforme, avisar_mail: avisar, archivos })
      push('success', tipo === 'informe_final' ? 'Informe final publicado: el distribuidor pasó a IF - Reportado' : 'Publicado en el dashboard de Syngenta')
      if (r.data.aviso_mail) push(r.data.aviso_mail.startsWith('Aviso enviado') ? 'success' : 'error', r.data.aviso_mail)
      qc.invalidateQueries({ queryKey: ['portal-pubs', expId] }); qc.invalidateQueries({ queryKey: ['portal-syngenta'] })
      qc.invalidateQueries({ queryKey: ['expediente', String(expId)] }); qc.invalidateQueries({ queryKey: ['crm-tablero'] })
      setTitulo(''); setTexto(''); setArchivos([])
      if (informeFinal) cerrar()
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo publicar') } finally { setEnviando(false) }
  }
  const retirar = async (id: number) => {
    if (!window.confirm('¿Retirar esta publicación del dashboard de Syngenta?')) return
    try { await portalAPI.borrar(id); qc.invalidateQueries({ queryKey: ['portal-pubs', expId] }) } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo retirar') }
  }

  return (
    <div className="fixed inset-0 bg-black/30 z-50 flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[620px] max-h-[90vh] overflow-y-auto p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-sm">Publicar para Syngenta</h3>
          <button onClick={cerrar}><X size={16} className="text-oag-muted" /></button>
        </div>
        <p className="text-xs text-oag-muted">Lo que publiques lo ve Syngenta en su dashboard, en este distribuidor.</p>
        <div className="flex gap-4 text-xs">
          <label className="flex items-center gap-1.5"><input type="radio" checked={tipo === 'actualizacion'} onChange={() => setTipo('actualizacion')} />Actualización</label>
          <label className="flex items-center gap-1.5"><input type="radio" checked={tipo === 'informe_final'} onChange={() => { setTipo('informe_final'); if (!titulo) setTitulo('Informe final') }} />Informe final</label>
        </div>
        <div><label className="label">Título</label><input className="input-field" value={titulo} onChange={(e) => setTitulo(e.target.value)} placeholder="Ej. Primera etapa revisada" /></div>
        <div><label className="label">Detalle (opcional)</label><textarea className="input-field h-24" value={texto} onChange={(e) => setTexto(e.target.value)} /></div>
        {tipo === 'informe_final' && (<>
          <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={adjInforme} onChange={(e) => setAdjInforme(e.target.checked)} />Adjuntar el informe del Informe Ejecutivo</label>
          <p className="text-xs text-amber-700">Publicar el informe final es la liberación a Syngenta: el distribuidor pasa a "IF - Reportado". Se puede cuando el DS ya lo validó.</p>
        </>)}
        <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={avisar} onChange={(e) => setAvisar(e.target.checked)} />
          Avisar por mail a la línea de reporte de Syngenta (plantilla en Mails → "Aviso a Syngenta")</label>
        <div>
          <label className="btn-secondary !text-xs inline-flex items-center gap-1 cursor-pointer"><Paperclip size={12} /> Adjuntar archivos
            <input type="file" multiple className="hidden" onChange={(e) => { setArchivos([...archivos, ...Array.from(e.target.files || [])]); e.target.value = '' }} />
          </label>
          {archivos.map((f, i) => (
            <div key={i} className="text-xs flex items-center gap-2 mt-1">{f.name}
              <button onClick={() => setArchivos(archivos.filter((_, j) => j !== i))}><X size={11} className="text-oag-muted" /></button></div>
          ))}
        </div>
        <div className="flex justify-end gap-2">
          <button className="btn-secondary" onClick={cerrar}>Cerrar</button>
          <button className="btn-primary flex items-center gap-1.5" disabled={enviando || !titulo.trim()} onClick={publicar}>
            {enviando && <Loader size={13} className="animate-spin" />} Publicar
          </button>
        </div>
        <div className="border-t border-oag-border pt-3">
          <p className="text-xs font-semibold mb-1">Ya publicado ({pubs.length})</p>
          {!pubs.length && <p className="text-xs text-oag-muted">Todavía nada.</p>}
          {pubs.map((p) => (
            <div key={p.id} className="text-xs py-1.5 border-b border-oag-border flex items-start gap-2">
              <div className="flex-1">
                <b>{p.tipo === 'informe_final' && <span className="text-green-700 mr-1">INFORME FINAL ·</span>}{p.tipo === 'ipss' && <span className="text-amber-700 mr-1">IPSS ·</span>}{p.titulo}</b>
                <span className="text-oag-muted"> · {formatDate(p.fecha)} · {p.autor}</span>
                {p.texto && <div className="text-oag-muted whitespace-pre-wrap">{p.texto}</div>}
                {p.archivos.length > 0 && <div className="text-oag-muted">{p.archivos.map((a: any) => a.nombre).join(', ')}</div>}
              </div>
              <button title="Retirar" onClick={() => retirar(p.id)}><Trash2 size={12} className="text-oag-muted hover:text-red-600" /></button>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
