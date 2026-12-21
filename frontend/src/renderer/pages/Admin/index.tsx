import React, { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { adminAPI } from '../../lib/api'
import { useNotificationStore, useAuthStore } from '../../store'
import FileUpload from '../../components/FileUpload'
import CasillasMail from './CasillasMail'
import Competencia from './Competencia'
import StockTerceros from './StockTerceros'
import Asignaciones from './Asignaciones'
import { UserCog, Boxes, Swords, Mail, Users, Database, DollarSign, Loader, CheckCircle, XCircle, Plus, Sparkles, AlertTriangle } from 'lucide-react'
import { cn } from '../../lib/utils'

type Tab = 'usuarios' | 'asignaciones' | 'maestro' | 'tipos_cambio' | 'casillas' | 'competencia' | 'stock'

interface ParserInfo {
  count?: number
  mapping?: Record<string, string | null>
  metodo_deteccion?: 'keywords' | 'ia' | 'ia_thinking' | 'cache'
  confianza?: number
  warnings?: string[]
  columnas_archivo?: string[]
  columnas_faltantes?: string[]
  columnas_no_mapeadas?: string[]
}

function ParserInfoCard({ info }: { info: ParserInfo }) {
  const metodo = info.metodo_deteccion || 'keywords'
  const confianza = info.confianza ?? 1
  const warnings = info.warnings || []
  const mapping = info.mapping || {}
  const columnasArchivo = info.columnas_archivo || []
  const columnasFaltantes = info.columnas_faltantes || []

  const metodoLabel = {
    keywords: 'Detección automática (keywords)',
    ia: 'IA (Claude)',
    ia_thinking: 'IA con razonamiento profundo',
    cache: 'Cache (archivo ya procesado antes)',
  }[metodo]

  const usaIA = metodo === 'ia' || metodo === 'ia_thinking'
  const lowConf = confianza < 0.85
  const tieneFaltantes = columnasFaltantes.length > 0
  const hayProblema = tieneFaltantes || lowConf || warnings.length > 0

  return (
    <div className={cn(
      'mt-4 max-w-3xl rounded border p-3 space-y-3',
      hayProblema ? 'border-yellow-300 bg-yellow-50/60' : 'border-green-200 bg-green-50/40'
    )}>
      <div className="flex items-center gap-2">
        {usaIA ? <Sparkles size={12} className="text-oag-blue" /> :
         hayProblema ? <AlertTriangle size={12} className="text-yellow-700" /> :
         <CheckCircle size={12} className="text-oag-success" />}
        <p className="text-xs font-semibold text-oag-text">
          {metodoLabel} · confianza {Math.round(confianza * 100)}%
        </p>
      </div>

      {tieneFaltantes && (
        <p className="text-xs text-red-700 font-medium">
          ⚠ No se detectaron las columnas: {columnasFaltantes.join(', ')}
        </p>
      )}

      <div>
        <p className="text-xs font-medium text-oag-text mb-1">Mapeo detectado:</p>
        <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs bg-white rounded border border-oag-border p-2">
          {Object.entries(mapping).map(([std, orig]) => (
            <div key={std} className="flex gap-2">
              <span className="text-oag-muted min-w-[130px]">{std}:</span>
              <span className={orig ? 'font-medium text-oag-text truncate' : 'italic text-red-700'}>
                {orig || '(no detectada)'}
              </span>
            </div>
          ))}
        </div>
      </div>

      {columnasArchivo.length > 0 && (
        <div>
          <p className="text-xs font-medium text-oag-text mb-1">
            Columnas reales del archivo ({columnasArchivo.length}):
          </p>
          <div className="text-xs bg-white rounded border border-oag-border p-2 max-h-28 overflow-y-auto">
            {columnasArchivo.map((c, i) => (
              <span
                key={i}
                className={cn(
                  'inline-block mr-1.5 mb-1 px-1.5 py-0.5 rounded text-xs',
                  Object.values(mapping).includes(c)
                    ? 'bg-green-100 text-green-900 border border-green-300'
                    : 'bg-oag-light text-oag-muted border border-oag-border'
                )}
              >
                {c}
              </span>
            ))}
          </div>
          <p className="text-xs text-oag-muted mt-1 italic">Verde = usada · Gris = no se usó</p>
        </div>
      )}

      {warnings.length > 0 && (
        <ul className="text-xs text-yellow-800 space-y-0.5 bg-white rounded border border-yellow-200 p-2">
          {warnings.map((w, i) => <li key={i}>• {w}</li>)}
        </ul>
      )}

      {tieneFaltantes && (
        <div className="text-xs text-oag-muted bg-blue-50/50 border border-blue-200 rounded p-2">
          <strong className="text-oag-text">¿Qué hacer?</strong> Renombrá las columnas del Excel a nombres
          más claros y volvé a subir el archivo.
        </div>
      )}
    </div>
  )
}

export default function AdminPage() {
  const [tab, setTab] = useState<Tab>('usuarios')

  return (
    <div>
      <div className="mb-6">
        <h1 className="text-lg font-semibold text-oag-text">Administración</h1>
        <p className="text-xs text-oag-muted mt-0.5">Gestión de usuarios y datos maestros del sistema</p>
      </div>

      {/* Tabs */}
      <div className="flex gap-0 border-b border-oag-border mb-6">
        {[
          { key: 'usuarios', label: 'Usuarios', icon: Users },
          { key: 'asignaciones', label: 'Asignaciones', icon: UserCog },
          { key: 'maestro', label: 'Maestro Syngenta', icon: Database },
          { key: 'tipos_cambio', label: 'Tipos de Cambio', icon: DollarSign },
          { key: 'casillas', label: 'Casillas de mail', icon: Mail },
          { key: 'competencia', label: 'Competencia', icon: Swords },
          { key: 'stock', label: 'Stock de terceros', icon: Boxes },
        ].map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => setTab(key as Tab)}
            className={cn(
              'flex items-center gap-2 px-4 py-2.5 text-sm border-b-2 transition-colors',
              tab === key
                ? 'border-oag-blue text-oag-blue font-medium'
                : 'border-transparent text-oag-muted hover:text-oag-text'
            )}
          >
            <Icon size={14} />
            {label}
          </button>
        ))}
      </div>

      {tab === 'usuarios' && <TabUsuarios />}
      {tab === 'asignaciones' && <Asignaciones />}
      {tab === 'maestro' && <TabMaestro />}
      {tab === 'casillas' && <CasillasMail />}
      {tab === 'competencia' && <Competencia />}
      {tab === 'stock' && <StockTerceros />}
      {tab === 'tipos_cambio' && <TabTiposCambio />}
    </div>
  )
}

function TabUsuarios() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState({ email: '', nombre: '', password: '', role: 'AUDITOR' })
  const [editId, setEditId] = useState<number | null>(null)   // cuenta que se está modificando
  const cerrarForm = () => { setShowForm(false); setEditId(null); setForm({ email: '', nombre: '', password: '', role: 'AUDITOR' }) }
  const abrirEdicion = (u: any) => {
    setEditId(u.id)
    setForm({ email: u.email, nombre: u.nombre, password: '', role: ['ADMIN', 'SYNGENTA'].includes(u.role) ? u.role : 'AUDITOR' })
    setShowForm(true)
  }

  const { data: usuarios, isLoading } = useQuery({
    queryKey: ['admin-usuarios'],
    queryFn: () => adminAPI.listarUsuarios().then((r) => r.data),
  })

  const crearMutation = useMutation({
    mutationFn: () => editId
      ? adminAPI.editarUsuario(editId, { ...form, password: form.password || undefined })
      : adminAPI.crearUsuario(form),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-usuarios'] })
      push('success', editId ? 'Cuenta modificada' : 'Usuario creado correctamente')
      cerrarForm()
    },
    onError: (err: any) => push('error', err.response?.data?.detail || (editId ? 'No se pudo modificar la cuenta' : 'Error al crear usuario')),
  })

  const yo = useAuthStore((s: any) => s.user)
  const eliminarMutation = useMutation({
    mutationFn: (id: number) => adminAPI.eliminarUsuario(id),
    onSuccess: (r: any) => {
      qc.invalidateQueries({ queryKey: ['admin-usuarios'] })
      push('success', `Cuenta de ${r.data?.eliminado || 'usuario'} eliminada`)
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'No se pudo eliminar la cuenta'),
  })
  const eliminar = (u: any) => {
    if (window.confirm(`¿Eliminar la cuenta de ${u.nombre} (${u.email})?\n\n` +
      'No se puede deshacer. No se pierde información: los distribuidores que creó pasan a tu nombre, ' +
      'se la saca de los equipos y su historial queda sin autor. Si solo querés que no entre más, usá "Desactivar".'))
      eliminarMutation.mutate(u.id)
  }

  const toggleMutation = useMutation({
    mutationFn: (id: number) => adminAPI.toggleUsuario(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin-usuarios'] }),
    onError: () => push('error', 'Error al actualizar usuario'),
  })

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="text-sm font-semibold text-oag-text">Usuarios del sistema</h2>
        <button className="btn-primary flex items-center gap-2" onClick={() => { cerrarForm(); setShowForm(true) }}>
          <Plus size={14} />
          Nuevo usuario
        </button>
      </div>

      {showForm && (
        <div className="card p-5 border-oag-blue border">
          <h3 className="section-title">{editId ? `Modificar cuenta de ${usuarios?.find((x: any) => x.id === editId)?.nombre || ''}` : 'Nuevo Usuario'}</h3>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="label">Nombre completo</label>
              <input className="input-field" value={form.nombre} onChange={(e) => setForm({ ...form, nombre: e.target.value })} />
            </div>
            <div>
              <label className="label">Email</label>
              <input type="email" className="input-field" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            </div>
            <div>
              <label className="label">{editId ? 'Nueva contraseña (vacía = no se cambia)' : 'Contraseña'}</label>
              <input type="password" className="input-field" value={form.password} autoComplete="new-password" onChange={(e) => setForm({ ...form, password: e.target.value })} />
            </div>
            <div>
              <label className="label">Rol</label>
              <select className="input-field" value={form.role} disabled={editId === yo?.id} title={editId === yo?.id ? 'No podés cambiar tu propio rol' : undefined} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                <option value="AUDITOR">Equipo O&G (front, back o supervisor según el distribuidor)</option>
                <option value="ADMIN">Administrador</option>
                <option value="SYNGENTA">Syngenta (solo su dashboard)</option>
              </select>
            </div>
          </div>
          <div className="flex gap-2 mt-4">
            <button
              className="btn-primary"
              onClick={() => crearMutation.mutate()}
              disabled={crearMutation.isPending || !form.email || !form.nombre || (!editId && !form.password)}
            >
              {editId ? 'Guardar cambios' : 'Crear'}
            </button>
            <button className="btn-secondary" onClick={cerrarForm}>Cancelar</button>
          </div>
        </div>
      )}

      {isLoading ? (
        <div className="flex justify-center py-8"><Loader size={20} className="animate-spin text-oag-muted" /></div>
      ) : (
        <div className="card overflow-hidden">
          <table className="w-full text-xs">
            <thead>
              <tr>
                {['Nombre', 'Email', 'Rol', 'Supervisor predeterminado', 'Estado', ''].map((h) => (
                  <th key={h} className="table-header text-left">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {usuarios?.map((u: any, i: number) => (
                <tr key={u.id} className={i % 2 === 0 ? 'bg-white' : 'bg-oag-zebra'}>
                  <td className="table-cell font-medium">{u.nombre}</td>
                  <td className="table-cell text-oag-muted">{u.email}</td>
                  <td className="table-cell">
                    <span className={cn('px-2 py-0.5 rounded text-xs font-medium',
                      u.role === 'ADMIN' ? 'bg-blue-100 text-blue-700'
                        : 'bg-gray-100 text-gray-700'
                    )}>
                      {u.role === 'ADMIN' ? 'Administrador' : u.role === 'SYNGENTA' ? 'Syngenta' : 'Equipo O&G'}
                    </span>
                  </td>
                  <td className="table-cell">
                    {u.role === 'AUDITOR' ? (
                      <select className="input-field !py-0.5 !text-xs" value={u.supervisor_id ?? ''}
                        onChange={async (e) => {
                          await adminAPI.supervisorUsuario(u.id, e.target.value ? Number(e.target.value) : null)
                          qc.invalidateQueries({ queryKey: ['admin-usuarios'] })
                        }}>
                        <option value="">— Sin asignar —</option>
                        {(usuarios || []).filter((x: any) => x.is_active && x.id !== u.id && (x.role === 'AUDITOR' || x.role === 'ADMIN')).map((x: any) => (
                          <option key={x.id} value={x.id}>{x.nombre}</option>
                        ))}
                      </select>
                    ) : <span className="text-oag-muted">—</span>}
                  </td>
                  <td className="table-cell">
                    {u.is_active
                      ? <span className="flex items-center gap-1 text-green-700"><CheckCircle size={12} /> Activo</span>
                      : <span className="flex items-center gap-1 text-red-600"><XCircle size={12} /> Inactivo</span>
                    }
                  </td>
                  <td className="table-cell whitespace-nowrap">
                    <button className="mr-3 text-oag-blue hover:text-oag-text text-xs underline" onClick={() => abrirEdicion(u)}>
                      Editar
                    </button>
                    <button
                      className="text-oag-muted hover:text-oag-text text-xs underline"
                      onClick={() => toggleMutation.mutate(u.id)}
                    >
                      {u.is_active ? 'Desactivar' : 'Activar'}
                    </button>
                    {u.id !== yo?.id && (
                      <button className="ml-3 text-red-600 hover:text-red-800 text-xs underline"
                        disabled={eliminarMutation.isPending} onClick={() => eliminar(u)}>
                        Eliminar
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function TabMaestro() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [uploading, setUploading] = useState(false)
  const [uploadInfo, setUploadInfo] = useState<any>(null)

  const { data: maestro, isLoading } = useQuery({
    queryKey: ['maestro-syngenta'],
    queryFn: () => adminAPI.obtenerMaestro().then((r) => r.data),
  })

  const handleUpload = async (file: File) => {
    setUploading(true)
    try {
      const res = await adminAPI.cargarMaestro(file)
      setUploadInfo(res.data)
      qc.invalidateQueries({ queryKey: ['maestro-syngenta'] })
      push('success', res.data.message || 'Maestro de productos Syngenta actualizado')
    } catch (err: any) {
      push('error', err.response?.data?.detail || 'Error al cargar maestro')
    } finally {
      setUploading(false) }
  }

  return (
    <div className="space-y-5">
      <div className="card p-5">
        <h3 className="section-title">Maestro de Productos Syngenta</h3>
        <p className="text-xs text-oag-muted mb-4">
          Archivo Excel con la lista oficial de productos de Syngenta Argentina.
          Columnas esperadas: código (opcional), nombre_estandar, principio_activo (opcional), categoría (opcional).
          Al cargar un nuevo archivo, reemplaza el maestro completo.
        </p>
        <div className="max-w-sm">
          <FileUpload
            label="Archivo Maestro Syngenta (.xlsx)"
            onUpload={handleUpload}
            isLoading={uploading}
            isUploaded={maestro?.length > 0}
            uploadedName={maestro?.length > 0 ? `${maestro.length} productos cargados` : undefined}
          />
        </div>
        {uploadInfo && (
          <ParserInfoCard info={uploadInfo} />
        )}
      </div>

      {isLoading ? (
        <Loader size={20} className="animate-spin text-oag-muted" />
      ) : maestro?.length > 0 && (
        <div className="card p-5">
          <h3 className="section-title">Productos en el sistema ({maestro.length})</h3>
          <div className="overflow-auto max-h-80">
            <table className="w-full text-xs border-collapse">
              <thead><tr>
                {['Código', 'Nombre Estandarizado', 'Principio Activo', 'Categoría'].map((h) => (
                  <th key={h} className="table-header text-left">{h}</th>
                ))}
              </tr></thead>
              <tbody>
                {maestro.map((p: any, i: number) => (
                  <tr key={i} className={i % 2 === 0 ? 'bg-white' : 'bg-oag-zebra'}>
                    <td className="table-cell text-oag-muted">{p.codigo || '—'}</td>
                    <td className="table-cell font-medium">{p.nombre_estandar}</td>
                    <td className="table-cell text-oag-muted">{p.principio_activo || '—'}</td>
                    <td className="table-cell text-oag-muted">{p.categoria || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function TabTiposCambio() {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [uploading, setUploading] = useState(false)
  const [uploadInfo, setUploadInfo] = useState<any>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['tipos-cambio'],
    queryFn: () => adminAPI.obtenerTiposCambio().then((r) => r.data),
  })

  const total = data?.total ?? 0
  const items = data?.items ?? []

  const handleUpload = async (file: File) => {
    setUploading(true)
    try {
      const res = await adminAPI.cargarTiposCambio(file)
      setUploadInfo(res.data)
      qc.invalidateQueries({ queryKey: ['tipos-cambio'] })
      push('success', res.data.message || 'Tipos de cambio actualizados')
    } catch (err: any) {
      push('error', err.response?.data?.detail || 'Error al cargar tipos de cambio')
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="card p-5">
        <h3 className="section-title">Tipos de Cambio (maestro global)</h3>
        <p className="text-xs text-oag-muted mb-4">
          Archivo Excel con dos columnas: <strong>fecha</strong> y <strong>cotización</strong> (ARS/USD).
          Al cargar, reemplaza el maestro completo. Este maestro se usa para
          convertir a USD en el Cruce de Base de Datos de <em>todos</em> los distribuidores —
          ya no hace falta subir el archivo de TC por distribuidor.
        </p>
        <div className="max-w-sm">
          <FileUpload
            label="Archivo Tipos de Cambio (.xlsx)"
            onUpload={handleUpload}
            isLoading={uploading}
            isUploaded={total > 0}
            uploadedName={total > 0 ? `${total} fechas cargadas` : undefined}
          />
        </div>
        {uploadInfo && (
          <ParserInfoCard info={uploadInfo} />
        )}
      </div>

      {isLoading ? (
        <Loader size={20} className="animate-spin text-oag-muted" />
      ) : items.length > 0 && (
        <div className="card p-5">
          <h3 className="section-title">
            Muestra ({items.length} de {total} fechas) — más recientes
          </h3>
          <div className="overflow-auto max-h-80">
            <table className="w-full text-xs border-collapse">
              <thead><tr>
                <th className="table-header text-left">Fecha</th>
                <th className="table-header text-right">Cotización USD</th>
              </tr></thead>
              <tbody>
                {items.map((t: any, i: number) => (
                  <tr key={i} className={i % 2 === 0 ? 'bg-white' : 'bg-oag-zebra'}>
                    <td className="table-cell font-medium">{t.fecha}</td>
                    <td className="table-cell text-right font-mono">{t.cotizacion_usd?.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
