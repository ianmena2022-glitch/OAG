import React, { useState } from 'react'
import { EnEsteDS } from '../components/Colaboracion/Personas'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, FolderOpen, Trash2, Calendar, Building2, Loader, Pencil, X, Search, FileSpreadsheet } from 'lucide-react'
import { expedientesAPI } from '../lib/api'
import { useNotificationStore, useAuthStore, puedeCrearExpedientes } from '../store'
import { formatDate, PASO_LABELS, PASOS_ACTIVOS, formatCUIT, mascaraCUIT } from '../lib/utils'
import { cn } from '../lib/utils'
import ImportarBaseDS from '../components/ImportarBaseDS'

const ESTADO_COLORS: Record<string, string> = {
  BORRADOR: 'bg-gray-100 text-gray-700',
  EN_PROCESO: 'bg-blue-100 text-blue-700',
  COMPLETADO: 'bg-green-100 text-green-700',
}

const ESTADO_LABELS: Record<string, string> = {
  BORRADOR: 'Borrador',
  EN_PROCESO: 'En Proceso',
  COMPLETADO: 'Completado',
}

export default function Dashboard() {
  const { user } = useAuthStore()
  const navigate = useNavigate()
  const { push } = useNotificationStore()
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [importar, setImportar] = useState(false)
  const [form, setForm] = useState({ nombre_distribuidor: '', cuit_distribuidor: '', anio_analisis: new Date().getFullYear() })

  const { data: expedientes, isLoading } = useQuery({
    queryKey: ['expedientes'],
    queryFn: () => expedientesAPI.listar().then((r) => r.data),
  })

  const crearMutation = useMutation({
    mutationFn: (data: typeof form) => expedientesAPI.crear(data),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['expedientes'] })
      push('success', 'Distribuidor creado')
      setShowForm(false)
      setForm({ nombre_distribuidor: '', cuit_distribuidor: '', anio_analisis: new Date().getFullYear() })
      navigate(`/expediente/${res.data.id}`)
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'Error al crear distribuidor'),
  })

  const eliminarMutation = useMutation({
    mutationFn: (id: number) => expedientesAPI.eliminar(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['expedientes'] })
      push('success', 'Distribuidor eliminado')
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'Error al eliminar'),
  })

  // Edición de expediente existente
  const [editExp, setEditExp] = useState<any | null>(null)
  const [busqueda, setBusqueda] = useState('')
  const norm = (t: any) => String(t ?? '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
  const filtrados = [...(expedientes || [])].sort((a: any, b: any) =>
    String(a.nombre_distribuidor).localeCompare(String(b.nombre_distribuidor), 'es', { sensitivity: 'base' }) || (b.anio_analisis - a.anio_analisis)
  ).filter((e: any) => {
    const q = norm(busqueda).trim()
    return !q || q.split(/\s+/).every((w) => norm(`${e.nombre_distribuidor} ${e.cuit_distribuidor} ${formatCUIT(e.cuit_distribuidor)} ${e.anio_analisis}`).includes(w))
  })
  const editarMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: any }) => expedientesAPI.actualizar(id, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['expedientes'] })
      qc.invalidateQueries({ queryKey: ['expediente'] })
      push('success', 'Distribuidor actualizado')
      setEditExp(null)
    },
    onError: (err: any) => push('error', err.response?.data?.detail || 'Error al actualizar'),
  })

  return (
    <div>
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-lg font-semibold text-oag-text">Distribuidores</h1>
          <p className="text-xs text-oag-muted mt-0.5">
            {busqueda ? `${filtrados.length} de ` : ''}{expedientes?.length ?? 0} distribuidor{expedientes?.length !== 1 ? 'es' : ''}
          </p>
        </div>
        {puedeCrearExpedientes(user?.role) && (
          <div className="flex gap-2">
            <button className="btn-secondary flex items-center gap-2" onClick={() => setImportar(true)}>
              <FileSpreadsheet size={15} />
              Importar base de DS
            </button>
            <button className="btn-primary flex items-center gap-2" onClick={() => setShowForm(true)}>
              <Plus size={15} />
              Nuevo distribuidor
            </button>
          </div>
        )}
        {importar && <ImportarBaseDS cerrar={() => setImportar(false)} />}
      </div>

      {/* Formulario nuevo expediente */}
      {showForm && (
        <div className="card p-5 mb-6 border-oag-blue border">
          <h2 className="section-title">Nuevo distribuidor</h2>
          <div className="grid grid-cols-3 gap-4">
            <div>
              <label className="label">Distribuidor</label>
              <input
                className="input-field"
                placeholder="Nombre o razón social"
                value={form.nombre_distribuidor}
                onChange={(e) => setForm({ ...form, nombre_distribuidor: e.target.value })}
              />
            </div>
            <div>
              <label className="label">CUIT</label>
              <input
                className="input-field"
                placeholder="XX-XXXXXXXX-X"
                value={form.cuit_distribuidor}
                inputMode="numeric"
                onChange={(e) => setForm({ ...form, cuit_distribuidor: mascaraCUIT(e.target.value) })}
              />
            </div>
            <div>
              <label className="label">Año bajo análisis</label>
              <input
                type="number"
                className="input-field"
                value={form.anio_analisis}
                min={2020}
                max={2030}
                onChange={(e) => setForm({ ...form, anio_analisis: Number(e.target.value) })}
              />
            </div>
          </div>
          <div className="flex gap-2 mt-4">
            <button
              className="btn-primary flex items-center gap-2"
              onClick={() => crearMutation.mutate(form)}
              disabled={crearMutation.isPending || !form.nombre_distribuidor || !form.cuit_distribuidor}
            >
              {crearMutation.isPending && <Loader size={14} className="animate-spin" />}
              Crear distribuidor
            </button>
            <button className="btn-secondary" onClick={() => setShowForm(false)}>
              Cancelar
            </button>
          </div>
        </div>
      )}

      {(expedientes?.length ?? 0) > 0 && (
        <div className="relative mb-3">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-oag-muted" />
          <input className="input-field !pl-9" placeholder="Buscar por nombre, CUIT o año…" value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)} autoFocus />
        </div>
      )}

      {/* Lista de expedientes */}
      {isLoading ? (
        <div className="flex items-center justify-center py-20">
          <Loader size={24} className="animate-spin text-oag-muted" />
        </div>
      ) : expedientes?.length === 0 ? (
        <div className="card p-12 text-center">
          <FolderOpen size={40} className="mx-auto text-oag-border mb-3" />
          <p className="text-sm text-oag-muted">No hay distribuidores aún.</p>
          <p className="text-xs text-oag-muted mt-1">Creá uno nuevo para comenzar.</p>
        </div>
      ) : (
        <div className="grid gap-3">
          {filtrados.length === 0 && <p className="text-sm text-oag-muted text-center py-8">Ningún distribuidor coincide con "{busqueda}".</p>}
          {filtrados.map((exp: any) => (
            <div
              key={exp.id}
              className="card p-4 hover:border-oag-blue transition-colors cursor-pointer group"
              onClick={() => navigate(`/expediente/${exp.id}`)}
            >
              <div className="flex items-start justify-between">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <span className={cn('text-xs px-2 py-0.5 rounded font-medium', ESTADO_COLORS[exp.estado])}>
                      {ESTADO_LABELS[exp.estado]}
                    </span>
                    <span className="text-xs text-oag-muted">Exp. #{exp.id}</span>
                  </div>
                  <h3 className="font-semibold text-sm text-oag-text truncate">{exp.nombre_distribuidor}</h3>
                  <div className="flex items-center gap-4 mt-1.5 text-xs text-oag-muted">
                    <span className="flex items-center gap-1">
                      <Building2 size={11} />
                      CUIT: {formatCUIT(exp.cuit_distribuidor)}
                    </span>
                    <span className="flex items-center gap-1">
                      <Calendar size={11} />
                      Período: {exp.anio_analisis}
                    </span>
                  </div>
                </div>

                <EnEsteDS exp={exp.id} />
                {/* Progreso de pasos */}
                <div className="flex items-center gap-1 ml-4">
                  {PASOS_ACTIVOS.map((p, i) => {
                    const done = exp.pasos_completados?.includes(p)
                    const current = exp.paso_actual === p
                    return (
                      <div
                        key={p}
                        title={PASO_LABELS[p]}
                        className={cn(
                          'w-6 h-6 rounded text-xs flex items-center justify-center font-medium',
                          done
                            ? 'bg-oag-success text-white'
                            : current
                            ? 'bg-oag-blue text-white'
                            : 'bg-oag-border text-oag-muted'
                        )}
                      >
                        {i + 1}
                      </div>
                    )
                  })}
                </div>

                <div className="ml-3 flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-all">
                  <button
                    title="Editar datos del distribuidor"
                    className="p-1.5 text-oag-muted hover:text-oag-blue hover:bg-blue-50 rounded"
                    onClick={(e) => {
                      e.stopPropagation()
                      setEditExp({
                        id: exp.id,
                        nombre_distribuidor: exp.nombre_distribuidor,
                        cuit_distribuidor: exp.cuit_distribuidor,
                        anio_analisis: exp.anio_analisis,
                      })
                    }}
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    title="Eliminar distribuidor"
                    className="p-1.5 text-oag-muted hover:text-oag-error hover:bg-red-50 rounded"
                    onClick={(e) => {
                      e.stopPropagation()
                      if (confirm(`¿Eliminar distribuidor "${exp.nombre_distribuidor}"?`)) {
                        eliminarMutation.mutate(exp.id)
                      }
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
              <p className="text-xs text-oag-muted mt-2">
                Creado: {formatDate(exp.created_at)}
              </p>
            </div>
          ))}
        </div>
      )}

      {/* Modal de edición de expediente existente */}
      {editExp && (
        <div
          className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4"
          onClick={() => setEditExp(null)}
        >
          <div
            className="bg-white rounded-lg shadow-xl w-full max-w-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-5 py-3 border-b border-oag-border">
              <h3 className="text-sm font-semibold text-oag-text">Editar distribuidor #{editExp.id}</h3>
              <button onClick={() => setEditExp(null)} className="text-oag-muted hover:text-oag-text">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3">
              <div>
                <label className="label">Distribuidor</label>
                <input
                  className="input-field"
                  value={editExp.nombre_distribuidor || ''}
                  onChange={(e) => setEditExp({ ...editExp, nombre_distribuidor: e.target.value })}
                />
              </div>
              <div>
                <label className="label">CUIT</label>
                <input
                  className="input-field"
                  value={mascaraCUIT(editExp.cuit_distribuidor || '')}
                  inputMode="numeric" placeholder="XX-XXXXXXXX-X"
                  onChange={(e) => setEditExp({ ...editExp, cuit_distribuidor: mascaraCUIT(e.target.value) })}
                />
                <p className="text-xs text-oag-muted mt-1">
                  Se usa para filtrar el archivo CRM al distribuidor correcto en el Cruce CRM.
                </p>
              </div>
              <div>
                <label className="label">Año bajo análisis</label>
                <input
                  type="number"
                  className="input-field"
                  value={editExp.anio_analisis}
                  min={2020}
                  max={2030}
                  onChange={(e) => setEditExp({ ...editExp, anio_analisis: Number(e.target.value) })}
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 px-5 py-3 border-t border-oag-border bg-oag-light/40 rounded-b-lg">
              <button className="btn-secondary" onClick={() => setEditExp(null)}>
                Cancelar
              </button>
              <button
                className="btn-primary flex items-center gap-2"
                onClick={() =>
                  editarMutation.mutate({
                    id: editExp.id,
                    data: {
                      nombre_distribuidor: editExp.nombre_distribuidor,
                      cuit_distribuidor: editExp.cuit_distribuidor,
                      anio_analisis: editExp.anio_analisis,
                    },
                  })
                }
                disabled={editarMutation.isPending}
              >
                {editarMutation.isPending && <Loader size={14} className="animate-spin" />}
                Guardar cambios
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
