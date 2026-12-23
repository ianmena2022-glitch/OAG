import React, { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Mail } from 'lucide-react'
import { mailAPI } from '../../lib/api'
import { useNotificationStore } from '../../store'

/** Aviso fijo mientras la persona no conectó su correo: sus mails salen desde su casilla. No se puede cerrar. */
export default function BannerCorreo() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [conectando, setConectando] = useState(false)
  const [error, setError] = useState('')
  const { data } = useQuery<any>({
    queryKey: ['mi-casilla'],
    queryFn: () => mailAPI.miCasilla().then((r) => r.data),
    refetchInterval: 300000,
  })
  useEffect(() => { if (data?.email) setEmail((x) => x || data.email) }, [data?.email])
  if (!data?.falta) return null

  const conectar = async (e: React.FormEvent) => {
    e.preventDefault()
    setConectando(true); setError('')
    try {
      await mailAPI.conectarMiCasilla({ email: email.trim(), password })
      setPassword('')
      push('success', `Listo: tus mails salen desde ${email.trim()}`)
      qc.invalidateQueries({ queryKey: ['mi-casilla'] })
    } catch (err: any) {
      setError(err.response?.data?.detail || 'No se pudo conectar')
    } finally { setConectando(false) }
  }

  return (
    <form onSubmit={conectar} className="border-b border-amber-300 bg-amber-50 px-6 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
          <Mail size={16} />
          {data.rota ? 'Tu correo dejó de conectar: cargá de nuevo la contraseña' : 'Conectá tu correo para que los mails salgan desde tu casilla'}
        </div>
        <input className="input-field !w-60" type="email" required value={email} placeholder={`tunombre@${data.dominio}`}
          onChange={(e) => setEmail(e.target.value)} />
        <input className="input-field !w-56" type="password" required value={password} placeholder="Contraseña de tu correo"
          autoComplete="off" onChange={(e) => setPassword(e.target.value)} />
        <button className="btn-primary" type="submit" disabled={conectando}>{conectando ? 'Probando…' : 'Conectar'}</button>
      </div>
      {error && <p className="text-xs text-red-700 mt-1">{error}</p>}
      <p className="text-[11px] text-amber-800 mt-1">
        Es la contraseña de tu correo, no la de esta app. Se guarda cifrada. De tu bandeja el sistema guarda solo los mails de los distribuidores y las respuestas a mails del sistema.
      </p>
    </form>
  )
}
