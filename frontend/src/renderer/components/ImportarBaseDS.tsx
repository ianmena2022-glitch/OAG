import React, { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { X, Upload, Loader, CheckCircle, FileSpreadsheet } from 'lucide-react'
import { expedientesAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn } from '../lib/utils'

/** Importar la base de DS que pasa Syngenta el primer día: un Excel con CUIT y razón social
 *  (y, si vienen, mail, contacto y teléfono). Primero se previsualiza y después se crean. */
const ESTADO: Record<string, [string, string]> = {
  nuevo: ['Se crea', 'bg-green-100 text-green-800'],
  creado: ['Creado', 'bg-green-100 text-green-800'],
  existe: ['Ya existe', 'bg-slate-100 text-oag-muted'],
  error: ['Error', 'bg-red-100 text-red-800'],
}

export default function ImportarBaseDS({ cerrar }: { cerrar: () => void }) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [file, setFile] = useState<File | null>(null)
  const [anio, setAnio] = useState(new Date().getFullYear())
  const [mail, setMail] = useState(true)
  const [prev, setPrev] = useState<any | null>(null)
  const [ocupado, setOcupado] = useState(false)

  const elegir = (f: File | null) => {
    setFile(f); setPrev(null)
    const m = /(20\d\d)/.exec(f?.name || '')
    if (m) setAnio(Number(m[1]))
  }
  const enviar = async (confirmar: boolean) => {
    if (!file) return
    setOcupado(true)
    try {
      const r = await expedientesAPI.importar(file, anio, confirmar, mail)
      setPrev(r.data)
      if (confirmar) {
        push('success', `${r.data.creados} distribuidores creados`)
        qc.invalidateQueries()
      }
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo leer el archivo') } finally { setOcupado(false) }
  }
  const nuevos = prev?.resumen?.nuevo ?? 0
  const creado = (prev?.creados ?? 0) > 0

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center" onClick={cerrar}>
      <div className="bg-white rounded-lg w-[760px] max-w-[96vw] max-h-[90vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 px-5 py-3 border-b border-oag-border">
          <FileSpreadsheet size={16} className="text-oag-blue" />
          <h3 className="font-semibold text-sm flex-1 uppercase">Importar base de distribuidores</h3>
          <button onClick={cerrar}><X size={18} className="text-oag-muted" /></button>
        </div>
        <div className="p-5 space-y-3 overflow-y-auto">
          <p className="text-xs text-oag-muted">Subí el Excel con la base de DS (columnas de CUIT y razón social; si trae mail, contacto o teléfono, también se cargan como contacto). Primero vas a ver qué se crea y qué ya existe.</p>
          <div className="flex items-end gap-3 flex-wrap">
            <label className="btn-secondary flex items-center gap-1.5 cursor-pointer">
              <Upload size={13} /> {file ? file.name : 'Elegir archivo'}
              <input type="file" accept=".xlsx,.xls,.csv" className="hidden" onChange={(e) => elegir(e.target.files?.[0] || null)} />
            </label>
            <div>
              <label className="label">Año de la auditoría</label>
              <input type="number" className="input-field w-24" value={anio} onChange={(e) => { setAnio(Number(e.target.value)); setPrev(null) }} />
            </div>
            <label className="flex items-center gap-2 text-xs mb-2"><input type="checkbox" checked={mail} onChange={(e) => setMail(e.target.checked)} />
              Dejar listo el mail de reunión inicial de cada uno (en Mails → Para aprobar)</label>
            <button className="btn-secondary" disabled={!file || ocupado} onClick={() => enviar(false)}>
              {ocupado && !prev ? <Loader size={13} className="animate-spin" /> : 'Ver qué se carga'}</button>
          </div>
          {prev && (
            <>
              <div className="text-xs flex gap-3 flex-wrap">
                {creado ? <span className="text-green-800 font-semibold flex items-center gap-1"><CheckCircle size={12} />{prev.creados} creados</span>
                  : <span><b>{nuevos}</b> se crean</span>}
                <span><b>{prev.resumen.existe}</b> ya existen (se saltean)</span>
                {prev.resumen.error > 0 && <span className="text-red-700"><b>{prev.resumen.error}</b> con error</span>}
                <span className="text-oag-muted">· año {prev.anio}</span>
              </div>
              <div className="border border-oag-border rounded max-h-[45vh] overflow-y-auto">
                <table className="text-xs w-full border-collapse">
                  <thead className="sticky top-0 bg-slate-100"><tr>{['Fila', 'Distribuidor', 'CUIT', 'Estado'].map((h) => <th key={h} className="text-left px-2 py-1 uppercase border-b border-oag-border">{h}</th>)}</tr></thead>
                  <tbody>
                    {prev.filas.map((r: any) => {
                      const [l, c] = ESTADO[r.estado] || [r.estado, '']
                      return (
                        <tr key={r.fila} className="border-b border-oag-border">
                          <td className="px-2 py-0.5 text-oag-muted">{r.fila}</td>
                          <td className="px-2 py-0.5">{r.nombre}{r.email ? <span className="text-oag-muted"> · {r.email}</span> : null}</td>
                          <td className="px-2 py-0.5 whitespace-nowrap">{r.cuit_fmt}</td>
                          <td className="px-2 py-0.5"><span className={cn('px-1.5 rounded', c)}>{l}</span>{r.motivo && <span className="text-oag-muted ml-1">{r.motivo}</span>}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 border-t border-oag-border">
          <button className="btn-secondary" onClick={cerrar}>{creado ? 'Cerrar' : 'Cancelar'}</button>
          {prev && !creado && (
            <button className="btn-primary flex items-center gap-1.5" disabled={!nuevos || ocupado} onClick={() => enviar(true)}>
              {ocupado ? <Loader size={13} className="animate-spin" /> : <CheckCircle size={13} />} Crear {nuevos} distribuidores
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
