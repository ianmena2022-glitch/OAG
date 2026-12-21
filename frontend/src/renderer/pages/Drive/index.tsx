import { PASO_LABELS } from '../../lib/utils'
import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  HardDrive, Folder, FolderOpen, ChevronRight, ChevronDown, Upload, Download, Trash2,
  Loader, Search, FileSpreadsheet, ExternalLink, FolderPlus,
} from 'lucide-react'
import { driveAPI } from '../../lib/api'
import { useAuthStore, isAdminRole, useNotificationStore } from '../../store'
import { cn, formatDate, downloadBlob } from '../../lib/utils'
import { pedirTexto } from '../../components/DialogoTexto'

type Carpeta = { nombre: string; ruta: string; paso: number | null; archivos: number }
type ExpNodo = { expediente_id: number; nombre: string; cuit: string; ruta: string; carpetas: Carpeta[]; total: number }
type Sel = { exp: ExpNodo; carpeta: Carpeta } | null

function tamanio(b?: number) {
  if (!b) return ''
  return b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1e3)} KB`
}

export default function DrivePage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { push } = useNotificationStore()
  const { user } = useAuthStore()
  const [abiertos, setAbiertos] = useState<Record<string, boolean>>({})
  const [sel, setSel] = useState<Sel>(null)
  const [q, setQ] = useState('')
  const [subiendo, setSubiendo] = useState(0)
  const [migrando, setMigrando] = useState(false)

  const { data: estado } = useQuery({ queryKey: ['drive-estado'], queryFn: () => driveAPI.estado().then(r => r.data) })
  const { data: arbol = [], isLoading } = useQuery<{ anio: number; expedientes: ExpNodo[] }[]>({
    queryKey: ['drive-arbol'], queryFn: () => driveAPI.arbol().then(r => r.data),
  })
  const buscando = q.trim().length > 1
  const { data: archivos = [], isFetching } = useQuery<any[]>({
    queryKey: ['drive-archivos', buscando ? null : sel?.carpeta.ruta, buscando ? q : null],
    queryFn: () => driveAPI.listar(buscando ? { q } : { expediente_id: sel!.exp.expediente_id, carpeta: sel!.carpeta.ruta }).then(r => r.data),
    enabled: buscando || !!sel,
  })

  const refrescar = () => {
    qc.invalidateQueries({ queryKey: ['drive-arbol'] })
    qc.invalidateQueries({ queryKey: ['drive-archivos'] })
    qc.invalidateQueries({ queryKey: ['drive-picker'] })
  }
  const toggle = (k: string) => setAbiertos(a => ({ ...a, [k]: !a[k] }))

  const subir = async (files: FileList | null) => {
    if (!files || !sel) return
    for (const f of Array.from(files)) {
      setSubiendo(n => n + 1)
      try {
        await driveAPI.subir(sel.exp.expediente_id, f, {
          paso: sel.carpeta.paso, subcarpeta: sel.carpeta.paso ? undefined : sel.carpeta.nombre,
        })
      } catch (e: any) {
        push('error', e.response?.data?.detail || `Error al subir "${f.name}"`)
      } finally {
        setSubiendo(n => n - 1)
      }
    }
    refrescar()
  }

  const nuevaCarpeta = async (exp: ExpNodo) => {
    const nombre = (await pedirTexto({ titulo: 'Nombre de la carpeta nueva', multilinea: false, obligatorio: true, aceptar: 'Crear' }))?.trim()
    if (!nombre) return
    const c = { nombre, ruta: `${exp.ruta}/${nombre}`, paso: null, archivos: 0 }
    exp.carpetas.push(c)
    setSel({ exp, carpeta: c })
  }

  const bajar = async (a: any) => {
    try {
      const r = await driveAPI.descargar(a.id)
      downloadBlob(r.data, a.nombre)
    } catch { push('error', 'No se pudo descargar') }
  }

  const borrar = async (a: any) => {
    if (!window.confirm(`¿Eliminar "${a.nombre}" del Drive? No se puede deshacer.`)) return
    try { await driveAPI.eliminar(a.id); refrescar() } catch { push('error', 'No se pudo eliminar') }
  }

  const migrar = async () => {
    setMigrando(true)
    try {
      const r = await driveAPI.migrar()
      push('success', `Migración: ${r.data.subidos} archivos copiados al Drive`)
      if (r.data.errores?.length) push('error', `${r.data.errores.length} archivos con error`)
      refrescar()
    } catch (e: any) {
      push('error', e.response?.data?.detail || 'Falló la migración')
    } finally { setMigrando(false) }
  }

  if (estado && !estado.configurado) {
    return (
      <div className="p-6">
        <div className="card p-10 text-center">
          <HardDrive size={36} className="mx-auto text-oag-border mb-3" />
          <p className="text-sm text-oag-text">El Drive todavía no está configurado en el servidor.</p>
          <p className="text-xs text-oag-muted mt-1">Faltan las variables R2_* de Cloudflare.</p>
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 h-full flex flex-col">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h1 className="text-lg font-semibold text-oag-text">Drive</h1>
          <p className="text-xs text-oag-muted mt-0.5">Archivos por año analizado, distribuidor y paso</p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search size={14} className="absolute left-2 top-2.5 text-oag-muted" />
            <input className="input-field !pl-7 w-64" placeholder="Buscar en todo el Drive" value={q} onChange={e => setQ(e.target.value)} />
          </div>
          {isAdminRole(user?.role) && (
            <button className="btn-secondary !text-xs" disabled={migrando} onClick={migrar}
              title="Copia al Drive los insumos ya cargados en los distribuidores">
              {migrando ? <Loader size={12} className="animate-spin inline mr-1" /> : null}Migrar insumos existentes
            </button>
          )}
        </div>
      </div>

      <div className="flex gap-4 flex-1 min-h-0">
        {/* Árbol */}
        <div className="w-72 card p-2 overflow-y-auto flex-shrink-0 text-sm">
          {isLoading && <Loader className="animate-spin text-oag-muted m-4" />}
          {arbol.map(({ anio, expedientes }) => (
            <div key={anio}>
              <button className="w-full flex items-center gap-1 px-2 py-1 hover:bg-oag-zebra rounded font-semibold"
                onClick={() => toggle(`a${anio}`)}>
                {abiertos[`a${anio}`] === false ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                <Folder size={14} className="text-oag-accent" />{anio}
              </button>
              {abiertos[`a${anio}`] !== false && expedientes.map(exp => (
                <div key={exp.expediente_id} className="ml-4">
                  <button className="w-full flex items-center gap-1 px-2 py-1 hover:bg-oag-zebra rounded text-left"
                    onClick={() => toggle(`e${exp.expediente_id}`)}>
                    {abiertos[`e${exp.expediente_id}`] ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                    <Folder size={14} className="text-oag-blue flex-shrink-0" />
                    <span className="truncate flex-1">{exp.nombre}</span>
                    <span className="text-xs text-oag-muted">{exp.total || ''}</span>
                  </button>
                  {abiertos[`e${exp.expediente_id}`] && (
                    <div className="ml-5">
                      {exp.carpetas.map(c => {
                        const activa = sel?.carpeta.ruta === c.ruta && !buscando
                        return (
                          <button key={c.ruta} onClick={() => { setQ(''); setSel({ exp, carpeta: c }) }}
                            className={cn('w-full flex items-center gap-1.5 px-2 py-1 rounded text-left',
                              activa ? 'bg-oag-accent/20 font-medium' : 'hover:bg-oag-zebra')}>
                            {activa ? <FolderOpen size={13} /> : <Folder size={13} className="text-oag-muted" />}
                            <span className="flex-1 truncate">{c.paso ? PASO_LABELS[c.paso] : c.nombre}</span>
                            <span className="text-xs text-oag-muted">{c.archivos || ''}</span>
                          </button>
                        )
                      })}
                      <button onClick={() => nuevaCarpeta(exp)}
                        className="w-full flex items-center gap-1.5 px-2 py-1 rounded text-left text-xs text-oag-muted hover:bg-oag-zebra">
                        <FolderPlus size={13} /> Nueva carpeta
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          ))}
          {!isLoading && !arbol.length && <p className="text-xs text-oag-muted p-3">No hay distribuidores.</p>}
        </div>

        {/* Archivos */}
        <div className="flex-1 card flex flex-col min-w-0">
          <div className="flex items-center justify-between px-4 py-3 border-b border-oag-border">
            <div className="text-sm min-w-0">
              {buscando ? <span>Resultados para “{q}”</span>
                : sel ? (
                  <span className="flex items-center gap-2 truncate">
                    <span className="text-oag-muted truncate">{sel.exp.ruta} /</span>
                    <b>{sel.carpeta.paso ? PASO_LABELS[sel.carpeta.paso] : sel.carpeta.nombre}</b>
                    <button title="Abrir distribuidor" onClick={() => navigate(`/expediente/${sel.exp.expediente_id}`)}>
                      <ExternalLink size={13} className="text-oag-muted" />
                    </button>
                  </span>
                ) : <span className="text-oag-muted">Elegí una carpeta</span>}
            </div>
            {sel && !buscando && (
              <label className="btn-primary !text-xs flex items-center gap-1 cursor-pointer">
                {subiendo ? <Loader size={12} className="animate-spin" /> : <Upload size={12} />}
                {subiendo ? `Subiendo ${subiendo}…` : 'Subir archivos'}
                <input type="file" multiple className="hidden" onChange={e => { subir(e.target.files); e.target.value = '' }} />
              </label>
            )}
          </div>
          <div className="overflow-y-auto flex-1"
            onDragOver={e => { if (sel && !buscando) e.preventDefault() }}
            onDrop={e => { e.preventDefault(); if (sel && !buscando) subir(e.dataTransfer.files) }}>
            {isFetching && <Loader className="animate-spin text-oag-muted m-4" />}
            {!isFetching && (sel || buscando) && !archivos.length && (
              <p className="text-sm text-oag-muted text-center py-12">
                {buscando ? 'Sin resultados.' : 'Carpeta vacía. Arrastrá archivos acá o usá "Subir archivos".'}
              </p>
            )}
            {!isFetching && archivos.length > 0 && (
              <table className="w-full text-sm">
                <thead className="text-xs text-oag-muted text-left bg-oag-zebra">
                  <tr><th className="px-4 py-2">Nombre</th>{buscando && <th className="px-4 py-2">Carpeta</th>}
                    <th className="px-4 py-2">Tamaño</th><th className="px-4 py-2">Subido</th><th /></tr>
                </thead>
                <tbody>
                  {archivos.map(a => (
                    <tr key={a.id} className="border-t border-oag-border hover:bg-oag-zebra">
                      <td className="px-4 py-2"><span className="flex items-center gap-2"><FileSpreadsheet size={14} className="text-oag-muted flex-shrink-0" /><span className="truncate">{a.nombre}</span></span></td>
                      {buscando && <td className="px-4 py-2 text-xs text-oag-muted">{a.carpeta}</td>}
                      <td className="px-4 py-2 text-xs text-oag-muted whitespace-nowrap">{tamanio(a.size_bytes)}</td>
                      <td className="px-4 py-2 text-xs text-oag-muted whitespace-nowrap">{formatDate(a.updated_at)} · {a.subido_por ?? '—'}</td>
                      <td className="px-4 py-2 whitespace-nowrap text-right">
                        <button title="Descargar" onClick={() => bajar(a)} className="mr-3"><Download size={14} className="text-oag-muted hover:text-oag-text" /></button>
                        <button title="Eliminar" onClick={() => borrar(a)}><Trash2 size={14} className="text-oag-muted hover:text-red-600" /></button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
