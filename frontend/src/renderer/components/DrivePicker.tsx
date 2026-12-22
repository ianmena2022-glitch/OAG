import React, { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { HardDrive, X, Loader, FileSpreadsheet, Search } from 'lucide-react'
import { driveAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn } from '../lib/utils'

function tamanio(b?: number) {
  if (!b) return ''
  return b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1e3)} KB`
}

/**
 * Botón "Desde Drive": abre un selector con los archivos del Drive y devuelve
 * el elegido como File, igual que si se hubiera elegido desde la PC.
 */
export default function DrivePicker({ expedienteId, onPick, className }: {
  expedienteId?: number; onPick: (f: File) => void | Promise<void>; className?: string
}) {
  const [abierto, setAbierto] = useState(false)
  const [todos, setTodos] = useState(false)
  const [q, setQ] = useState('')
  const [bajando, setBajando] = useState<number | null>(null)
  const { push } = useNotificationStore()
  const { data: estado } = useQuery({ queryKey: ['drive-estado'], queryFn: () => driveAPI.estado().then(r => r.data), staleTime: 60_000 })
  const { data = [], isLoading } = useQuery<any[]>({
    queryKey: ['drive-picker', todos ? null : expedienteId, q],
    // Primero lo que mandó el DS (Bases de datos), de donde se importa al proceso
    queryFn: () => driveAPI.listar({ expediente_id: todos ? undefined : expedienteId, q: q || undefined })
      .then(r => [...r.data].sort((a: any, b: any) => Number(!a.carpeta?.endsWith('/Bases de datos')) - Number(!b.carpeta?.endsWith('/Bases de datos')))),
    enabled: abierto,
  })
  if (!estado?.configurado) return null

  const elegir = async (a: any) => {
    setBajando(a.id)
    try {
      const f = await driveAPI.comoFile(a.id, a.nombre)
      setAbierto(false)
      await onPick(f)
    } catch {
      push('error', `No se pudo traer "${a.nombre}" del Drive`)
    } finally {
      setBajando(null)
    }
  }

  return (
    <>
      <button type="button" onClick={e => { e.stopPropagation(); setAbierto(true) }}
        className={cn('flex items-center gap-1 text-xs text-oag-blue hover:underline', className)}>
        <HardDrive size={12} /> Elegir desde Drive
      </button>
      {abierto && (
        <div className="fixed inset-0 bg-black/30 z-50 flex items-center justify-center" onClick={() => setAbierto(false)}>
          <div className="bg-white rounded-lg w-[640px] max-h-[75vh] flex flex-col" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-3 border-b border-oag-border">
              <h3 className="font-semibold text-sm flex items-center gap-2"><HardDrive size={15} />Elegir archivo del Drive</h3>
              <button onClick={() => setAbierto(false)}><X size={16} className="text-oag-muted" /></button>
            </div>
            <div className="flex items-center gap-3 px-5 py-2 border-b border-oag-border">
              <div className="relative flex-1">
                <Search size={13} className="absolute left-2 top-2.5 text-oag-muted" />
                <input className="input-field !pl-7" placeholder="Buscar por nombre" value={q} onChange={e => setQ(e.target.value)} />
              </div>
              {expedienteId && (
                <label className="text-xs flex items-center gap-1 text-oag-muted whitespace-nowrap">
                  <input type="checkbox" checked={todos} onChange={e => setTodos(e.target.checked)} />
                  Todo el Drive
                </label>
              )}
            </div>
            <div className="overflow-y-auto flex-1">
              {isLoading ? <Loader className="animate-spin text-oag-muted m-6" /> :
                !data.length ? <p className="text-sm text-oag-muted p-6 text-center">No hay archivos.</p> :
                data.map(a => (
                  <button key={a.id} disabled={bajando !== null} onClick={() => elegir(a)}
                    className="w-full text-left px-5 py-2 border-b border-oag-border hover:bg-oag-zebra flex items-center gap-3">
                    {bajando === a.id ? <Loader size={14} className="animate-spin" /> : <FileSpreadsheet size={14} className="text-oag-muted" />}
                    <div className="flex-1 min-w-0">
                      <div className="text-sm truncate">{a.nombre}</div>
                      <div className="text-xs text-oag-muted truncate">{a.carpeta}</div>
                    </div>
                    <span className="text-xs text-oag-muted">{tamanio(a.size_bytes)}</span>
                  </button>
                ))}
            </div>
          </div>
        </div>
      )}
    </>
  )
}
