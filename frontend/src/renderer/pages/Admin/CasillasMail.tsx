import React, { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Loader, CheckCircle, XCircle, Mail } from 'lucide-react'
import { mailAPI, adminAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'
import { cn, formatDate } from '../../lib/utils'

const VACIA = {
  nombre: '', email: '', usuario: '', password: '', smtp_host: '', smtp_port: 465, smtp_seguridad: 'ssl',
  imap_host: '', imap_port: 993, firma: '', user_id: null as number | null, es_default: false, activa: true,
}

/** Casillas del hosting (SMTP para enviar, IMAP para leer). La contraseña se
 *  guarda cifrada y nunca vuelve al navegador. */
export default function CasillasMail() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const { data: casillas = [], isLoading } = useQuery<any[]>({ queryKey: ['mail-casillas'], queryFn: () => mailAPI.casillas().then((r) => r.data) })
  const { data: usuarios = [] } = useQuery<any[]>({ queryKey: ['usuarios'], queryFn: () => adminAPI.listarUsuarios().then((r) => r.data) })
  const [f, setF] = useState<any | null>(null)
  const [prueba, setPrueba] = useState<Record<number, any>>({})
  const [ocupado, setOcupado] = useState(false)

  const guardar = async () => {
    setOcupado(true)
    try {
      const d = { ...f, user_id: f.user_id || null, password: f.password || undefined }
      const r = f.id ? await mailAPI.editarCasilla(f.id, d) : await mailAPI.crearCasilla(d)
      push('success', 'Casilla guardada')
      setF(null)
      qc.invalidateQueries({ queryKey: ['mail-casillas'] })
      probar(r.data.id)
    } catch (e: any) { push('error', e.response?.data?.detail || 'No se pudo guardar') } finally { setOcupado(false) }
  }
  const probar = async (id: number) => {
    setPrueba((p) => ({ ...p, [id]: 'probando' }))
    try { const r = await mailAPI.probarCasilla(id); setPrueba((p) => ({ ...p, [id]: r.data })) } catch { setPrueba((p) => ({ ...p, [id]: { smtp: 'error', imap: 'error' } })) }
  }
  const Estado = ({ v }: { v?: string }) => !v ? null : v === 'ok'
    ? <span className="text-green-700 inline-flex items-center gap-1"><CheckCircle size={12} />ok</span>
    : <span className="text-red-700 inline-flex items-center gap-1" title={v}><XCircle size={12} />{v.slice(0, 80)}</span>

  return (
    <div className="space-y-4">
      <div className="card p-4 text-xs text-oag-muted">
        Casillas del hosting de <b>@ogsa.com.ar</b>: se envía por <b>SMTP</b> y se leen las respuestas por <b>IMAP</b>.
        Los datos de servidor y puertos los da el hosting (en cPanel: "Configurar cliente de correo"). La contraseña se guarda cifrada.
        Si una casilla está asignada a un auditor, sus expedientes salen desde esa casilla; si no, desde la casilla "por defecto".
      </div>
      <div className="flex justify-end">
        <button className="btn-primary !text-xs flex items-center gap-1" onClick={() => setF({ ...VACIA })}><Plus size={12} /> Nueva casilla</button>
      </div>
      {isLoading ? <Loader className="animate-spin text-oag-muted" /> : (
        <div className="card overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-oag-zebra text-xs text-oag-muted text-left">
              <tr><th className="px-4 py-2">Casilla</th><th className="px-4 py-2">Servidores</th><th className="px-4 py-2">Uso</th><th className="px-4 py-2">Lectura</th><th className="px-4 py-2">Prueba</th><th /></tr>
            </thead>
            <tbody>
              {casillas.map((c) => (
                <tr key={c.id} className={cn('border-t border-oag-border align-top', !c.activa && 'opacity-50')}>
                  <td className="px-4 py-2"><div className="font-medium flex items-center gap-1"><Mail size={13} />{c.email}</div><div className="text-xs text-oag-muted">{c.nombre}</div></td>
                  <td className="px-4 py-2 text-xs text-oag-muted">SMTP {c.smtp_host}:{c.smtp_port} ({c.smtp_seguridad})<br />IMAP {c.imap_host}:{c.imap_port}</td>
                  <td className="px-4 py-2 text-xs">{c.es_default && <span className="badge-ok mr-1">por defecto</span>}{c.usuario_asignado ? `de ${c.usuario_asignado}` : ''}{!c.activa && 'desactivada'}</td>
                  <td className="px-4 py-2 text-xs">
                    {c.ultima_lectura ? formatDate(c.ultima_lectura) : '—'}
                    {c.ultimo_error && <div className="text-red-700 max-w-[260px] truncate" title={c.ultimo_error}>{c.ultimo_error}</div>}
                  </td>
                  <td className="px-4 py-2 text-xs">
                    {prueba[c.id] === 'probando' ? <Loader size={12} className="animate-spin" /> : prueba[c.id] ? (
                      <div>SMTP: <Estado v={prueba[c.id].smtp} /><br />IMAP: <Estado v={prueba[c.id].imap} /></div>
                    ) : <button className="text-oag-blue hover:underline" onClick={() => probar(c.id)}>Probar conexión</button>}
                  </td>
                  <td className="px-4 py-2 text-right"><button className="text-xs text-oag-blue hover:underline" onClick={() => setF({ ...c, password: '' })}>Editar</button></td>
                </tr>
              ))}
              {!casillas.length && <tr><td colSpan={6} className="px-4 py-8 text-center text-oag-muted text-sm">Todavía no hay casillas.</td></tr>}
            </tbody>
          </table>
        </div>
      )}

      {f && (
        <div className="fixed inset-0 bg-black/30 z-50 flex items-center justify-center" onClick={() => setF(null)}>
          <div className="bg-white rounded-lg w-[620px] p-5 space-y-3 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-semibold text-sm">{f.id ? 'Editar casilla' : 'Nueva casilla'}</h3>
            <div className="grid grid-cols-2 gap-3">
              <div><label className="label">Nombre que ve el DS</label><input className="input-field" value={f.nombre} onChange={(e) => setF({ ...f, nombre: e.target.value })} placeholder="OGSA Auditorías" /></div>
              <div><label className="label">Dirección</label><input className="input-field" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value, usuario: f.usuario || e.target.value })} placeholder="auditorias@ogsa.com.ar" /></div>
              <div><label className="label">Usuario (login)</label><input className="input-field" value={f.usuario} onChange={(e) => setF({ ...f, usuario: e.target.value })} /></div>
              <div><label className="label">Contraseña {f.id && '(dejala vacía para no cambiarla)'}</label><input type="password" autoComplete="new-password" className="input-field" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></div>
              <div><label className="label">Servidor SMTP (salida)</label><input className="input-field" value={f.smtp_host} onChange={(e) => setF({ ...f, smtp_host: e.target.value, imap_host: f.imap_host || e.target.value })} placeholder="mail.ogsa.com.ar" /></div>
              <div className="grid grid-cols-2 gap-2">
                <div><label className="label">Puerto</label><input type="number" className="input-field" value={f.smtp_port} onChange={(e) => setF({ ...f, smtp_port: Number(e.target.value) })} /></div>
                <div><label className="label">Seguridad</label>
                  <select className="input-field" value={f.smtp_seguridad} onChange={(e) => setF({ ...f, smtp_seguridad: e.target.value, smtp_port: e.target.value === 'ssl' ? 465 : 587 })}>
                    <option value="ssl">SSL (465)</option><option value="starttls">STARTTLS (587)</option><option value="none">Ninguna</option>
                  </select></div>
              </div>
              <div><label className="label">Servidor IMAP (entrada)</label><input className="input-field" value={f.imap_host} onChange={(e) => setF({ ...f, imap_host: e.target.value })} /></div>
              <div><label className="label">Puerto IMAP (SSL)</label><input type="number" className="input-field" value={f.imap_port} onChange={(e) => setF({ ...f, imap_port: Number(e.target.value) })} /></div>
              <div><label className="label">Casilla propia de</label>
                <select className="input-field" value={f.user_id ?? ''} onChange={(e) => setF({ ...f, user_id: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">Nadie (compartida)</option>
                  {usuarios.map((u) => <option key={u.id} value={u.id}>{u.nombre}</option>)}
                </select></div>
              <div className="flex flex-col justify-end gap-1 text-xs">
                <label className="flex items-center gap-1"><input type="checkbox" checked={f.es_default} onChange={(e) => setF({ ...f, es_default: e.target.checked })} /> Casilla por defecto</label>
                <label className="flex items-center gap-1"><input type="checkbox" checked={f.activa} onChange={(e) => setF({ ...f, activa: e.target.checked })} /> Activa (se lee y se puede usar)</label>
              </div>
            </div>
            <div><label className="label">Firma</label><textarea className="input-field h-20" value={f.firma || ''} onChange={(e) => setF({ ...f, firma: e.target.value })} /></div>
            <div className="flex justify-end gap-2">
              <button className="btn-secondary" onClick={() => setF(null)}>Cancelar</button>
              <button className="btn-primary" disabled={ocupado || !f.email || !f.usuario || !f.smtp_host || !f.imap_host || (!f.id && !f.password)} onClick={guardar}>
                {ocupado ? 'Guardando…' : 'Guardar y probar'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
