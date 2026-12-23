import React, { useEffect, useState } from 'react'
import { useLocation, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { expedientesAPI, pasosAPI } from '../../lib/api'
import { useAuthStore, isAdminRole, canSeeLogs, useNotificationStore } from '../../store'
import { cn, PASO_LABELS, PASOS_ACTIVOS, downloadBlob, formatCUIT } from '../../lib/utils'
import { Loader, CheckCircle, Circle, ArrowRight, Users, Terminal, Download, History, AlertTriangle, Mail, Lock } from 'lucide-react'
import Paso1 from './Paso1'
import Paso2 from './Paso2'
import Paso3 from './Paso3'
import Paso5 from './Paso5'
import Paso4 from './Paso4'
import ColaboradoresPanel from '../../components/ColaboradoresPanel'
import LogsPanel from '../../components/LogsPanel'
import { EtapaSelect, ComunicacionMail, Observaciones, ComentarioEstado, EquipoDS } from '../CRM'
import { useNavigate } from 'react-router-dom'
import HistorialEdiciones from '../../components/HistorialEdiciones'
import FlujoAcciones from '../../components/FlujoAcciones'
import PublicarSyngenta from '../../components/PublicarSyngenta'
import { SoloLecturaContext } from '../../lib/soloLectura'
import { tablasAPI } from '../../lib/api'
import RevisionPanel from '../../components/RevisionPanel'
import EstadosProgreso from '../../components/EstadosProgreso'
import VistaFrontOffice from '../../components/VistaFrontOffice'
import { funcionesEn } from '../../lib/frontOffice'
import { cursores, entrarAlDS, estoyEn, marcas, useSala } from '../../lib/sala'
import { elementoDe } from '../../lib/anclas'
import { useEstoyMirando } from '../../lib/ejecuciones'
import { EnEstePaso } from '../../components/Colaboracion/Personas'
import Cursores from '../../components/Colaboracion/Cursores'

function Seccion({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <div className="border-t border-oag-border pt-3 mt-3">
      <p className="text-[10px] font-semibold uppercase tracking-wider text-oag-muted mb-2">{titulo}</p>
      {children}
    </div>
  )
}

function BotonHerramienta({ icon, children, onClick, disabled, title, activo, className }: {
  icon: React.ReactNode; children: React.ReactNode; onClick: () => void; disabled?: boolean; title?: string
  activo?: boolean; className?: string
}) {
  return (
    <button onClick={onClick} disabled={disabled} title={title}
      className={cn('flex items-center justify-center gap-1.5 text-[11px] px-2 py-1.5 border rounded transition-colors disabled:opacity-50',
        activo ? 'border-purple-300 bg-purple-50 text-purple-700' : 'border-oag-border text-oag-text hover:bg-oag-light', className)}>
      {icon}{children}
    </button>
  )
}

const PASO_COMPONENTS: Record<number, React.ComponentType<{ expediente: any }>> = {
  1: Paso1,
  2: Paso2,
  3: Paso3,
  5: Paso5,
  4: Paso4,
}

const ESTADO_COLORS: Record<string, string> = {
  BORRADOR: 'bg-gray-100 text-gray-700',
  EN_PROCESO: 'bg-blue-100 text-blue-700',
  COMPLETADO: 'bg-green-100 text-green-700',
}

export default function ExpedientePage() {
  const { id } = useParams<{ id: string }>()
  const qc = useQueryClient()
  const [pasoActivo, setPasoActivo] = useState(1)
  const [colabOpen, setColabOpen] = useState(false)
  const [historialOpen, setHistorialOpen] = useState(false)
  const navigate = useNavigate()
  const { data: estadoTablas } = useQuery<any>({
    queryKey: ['tablas-estado', id],
    queryFn: () => tablasAPI.estado(Number(id)).then((r) => r.data),
    enabled: !!id,
  })
  const [logsOpen, setLogsOpen] = useState(false)
  const currentUser = useAuthStore((s) => s.user)
  const { push } = useNotificationStore()
  const puedeVerLogs = canSeeLogs(currentUser?.role)
  const [exportando, setExportando] = useState(false)
  const [vistaElegida, setVistaElegida] = useState<'front' | 'completa' | null>(null)
  const [tabFront, setTabFront] = useState<'front' | 'pasos'>('front')

  const exportarPasoActual = async () => {
    setExportando(true)
    try {
      const res = await pasosAPI.exportarPaso(Number(id), pasoActivo)
      const ts = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '')
      downloadBlob(res.data, `OAG_paso${pasoActivo}_exp${id}_${ts}.zip`)
      push('success', `${PASO_LABELS[pasoActivo] ?? pasoActivo} exportado`)
    } catch (err: any) {
      push('error', err.response?.data?.detail || `No se pudo exportar el ${PASO_LABELS[pasoActivo] ?? pasoActivo}`)
    } finally {
      setExportando(false)
    }
  }

  const { data: expediente, isLoading, refetch } = useQuery({
    queryKey: ['expediente', id],
    queryFn: () => expedientesAPI.obtener(Number(id)).then((r) => r.data),
  })

  // ── Trabajo en conjunto (lib/sala.ts) ──
  useEffect(() => { entrarAlDS(Number(id)); return () => entrarAlDS(null) }, [id])
  const fnMias = expediente ? funcionesEn(expediente as any, currentUser?.id) : null
  const enFront = !!fnMias && !(expediente as any).es_prueba && tabFront === 'front' && (vistaElegida
    ? vistaElegida === 'front' : fnMias.front && !fnMias.back && !fnMias.supervisor && currentUser?.role !== 'ADMIN')
  useEffect(() => {
    if (!expediente) return
    if (enFront) estoyEn(null, null)
    else if (pasoActivo !== 2 && pasoActivo !== 3) estoyEn(pasoActivo, null)     // esos dos avisan con su pestaña
  }, [!!expediente, enFront, pasoActivo, id])
  useEstoyMirando(expediente ? Number(id) : undefined, enFront ? null : pasoActivo)
  // Desde la isla de ejecuciones: abrir ese paso
  const location = useLocation()
  useEffect(() => {
    const p = (location.state as any)?.paso
    if (p) { setPasoActivo(p); setTabFront('pasos') }
  }, [location.key])
  // Clic en el círculo de alguien: ir a su paso y a la fila donde está
  const ir = useSala((s) => s.ir)
  useEffect(() => {
    if (!ir) return
    if (ir.paso) { setPasoActivo(ir.paso); setTabFront('pasos') } else if (fnMias?.front) { setVistaElegida('front'); setTabFront('front') }
    const t = setTimeout(() => {
      const a = marcas.get(ir.de)?.a || cursores.get(ir.de)?.p?.[0]
      if (a) elementoDe(a)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
      useSala.setState({ ir: null })
    }, 700)
    return () => clearTimeout(t)
  }, [ir])

  // Colaborador = invitado al expediente (no el dueño). Admin, revisor y lector lo ven por su rol.
  const esColaborador =
    expediente && currentUser && expediente.user_id !== currentUser.id && currentUser.role === 'AUDITOR'
    && ![...((expediente as any).front_office_ids || []), ...((expediente as any).back_office_ids || []), ...((expediente as any).supervisor_ids || [])].includes(currentUser.id)

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader size={24} className="animate-spin text-oag-muted" />
      </div>
    )
  }

  if (!expediente) return <div>Distribuidor no encontrado</div>

  const PasoComponent = PASO_COMPONENTS[pasoActivo]
  // Vista de front office: para quien en este DS es solo front office; quien además tiene otra función puede elegirla
  const fn = funcionesEn(expediente as any, currentUser?.id)
  const soloFront = fn.front && !fn.back && !fn.supervisor && currentUser?.role !== 'ADMIN'
  const puedeElegirVista = fn.front && !soloFront && !(expediente as any).es_prueba
  const vistaFront = !(expediente as any).es_prueba && (vistaElegida ? vistaElegida === 'front' : soloFront)
  const verPasos = !vistaFront || tabFront === 'pasos'
  const soloLectura = expediente.puede_editar === false ? (expediente.motivo_solo_lectura || 'Solo lectura')
    : vistaFront ? 'Vista de front office (para modificar los pasos, pasá a la vista completa)' : null

  return (
    <div className="flex gap-6 h-full">
      {/* Sidebar de pasos */}
      <Cursores />
      <div className="w-60 flex-shrink-0" data-colab="lateral">
        <div className="card p-4 mb-4">
          {/* Encabezado */}
          <h2 className="font-semibold text-sm text-oag-text leading-snug break-words">{expediente.nombre_distribuidor}</h2>
          <p className="text-xs text-oag-muted mt-0.5">CUIT {formatCUIT(expediente.cuit_distribuidor)} · Período {expediente.anio_analisis}</p>
          {puedeElegirVista && (
            <div className="mt-2 flex rounded border border-oag-border overflow-hidden text-[11px]">
              {([['completa', 'Vista completa'], ['front', 'Front office']] as const).map(([v, l]) => (
                <button key={v} onClick={() => { setVistaElegida(v); setTabFront('front') }}
                  className={cn('flex-1 py-1 transition-colors', (vistaFront ? 'front' : 'completa') === v ? 'bg-oag-blue text-white' : 'text-oag-muted hover:bg-oag-light')}>{l}</button>
              ))}
            </div>
          )}
          {soloFront && (
            <span className="inline-block mt-1.5 text-xs bg-sky-100 text-sky-800 px-2 py-0.5 rounded font-medium">Sos front office</span>
          )}
          {esColaborador && (
            <span className="inline-block mt-1.5 text-xs bg-blue-100 text-blue-700 px-2 py-0.5 rounded font-medium">Colaborador</span>
          )}

          {(expediente as any).es_prueba ? (
            <div className="mt-3 text-xs rounded border border-violet-300 bg-violet-50 text-violet-900 px-2 py-1.5">
              <b>Caso de prueba (Testing).</b> Subí los archivos y ejecutá los pasos como en un distribuidor real; no pasa por
              supervisión, no manda mails y no aparece en los listados. Los archivos resueltos se cargan en Testing.
            </div>
          ) : (<>
            <Seccion titulo="Progreso">
              <EstadosProgreso expId={expediente.id} etapa={expediente.etapa ?? null} />
              <div className="mt-2"><ComentarioEstado exp={expediente as any} /></div>
              <details className="mt-2 group">
                <summary className="text-[11px] text-oag-muted cursor-pointer hover:text-oag-text select-none">Cambiar estado a mano</summary>
                <EtapaSelect expId={expediente.id} etapa={expediente.etapa ?? null} className="w-full mt-1" />
              </details>
            </Seccion>

            {vistaFront ? (
              <Seccion titulo="Syngenta">
                <PublicarSyngenta expId={expediente.id} />
              </Seccion>
            ) : (
              <Seccion titulo="Acciones">
                <FlujoAcciones expId={expediente.id} />
                <PublicarSyngenta expId={expediente.id} className="mt-1.5" />
                <div className="mt-1.5"><ComunicacionMail expId={expediente.id} compacto /></div>
              </Seccion>
            )}

            <Seccion titulo="Equipo">
              <EquipoDS exp={expediente as any} editable />
            </Seccion>

            <Seccion titulo="Observaciones">
              <Observaciones expId={expediente.id} valor={expediente.observaciones} />
            </Seccion>
          </>)}

          <Seccion titulo="Herramientas">
            <div className="grid grid-cols-2 gap-1.5">
              <BotonHerramienta icon={<Mail size={12} />} onClick={() => navigate(`/mails?exp=${expediente.id}`)}>Mails</BotonHerramienta>
              <BotonHerramienta icon={<Users size={12} />} onClick={() => setColabOpen(true)}>Colaboradores</BotonHerramienta>
              <BotonHerramienta icon={<History size={12} />} onClick={() => setHistorialOpen(true)}>Ediciones</BotonHerramienta>
              <BotonHerramienta icon={exportando ? <Loader size={12} className="animate-spin" /> : <Download size={12} />}
                onClick={exportarPasoActual} disabled={exportando}
                title={`Descargar un .zip con todos los datos generados por ${PASO_LABELS[pasoActivo]} (para soporte)`}>
                Descargar
              </BotonHerramienta>
              {puedeVerLogs && (
                <BotonHerramienta icon={<Terminal size={12} />} onClick={() => setLogsOpen(!logsOpen)} activo={logsOpen}
                  className="col-span-2">
                  {logsOpen ? 'Volver al paso' : 'Ver logs (técnico)'}
                </BotonHerramienta>
              )}
            </div>
          </Seccion>
          {verPasos && !vistaFront && expediente.pasos_completados?.includes(pasoActivo) && (currentUser?.role === 'TECNICO' || (currentUser?.role !== 'LECTOR' && expediente.puede_editar !== false)) && (
            <div className="mt-2">
              <RevisionPanel
                expedienteId={id!}
                paso={pasoActivo}
                onApplied={() => qc.invalidateQueries({ queryKey: ['expediente', String(id)] })}
              />
            </div>
          )}
        </div>

        {verPasos && <div className="card overflow-hidden">
          {PASOS_ACTIVOS.map((p, i) => {
            const done = expediente.pasos_completados?.includes(p)
            const active = pasoActivo === p
            const available = i === 0 || expediente.pasos_completados?.includes(PASOS_ACTIVOS[i - 1]) || done

            return (
              <button
                key={p}
                disabled={!available}
                onClick={() => setPasoActivo(p)}
                className={cn(
                  'w-full flex items-center gap-2.5 px-3 py-2.5 text-left transition-colors border-b border-oag-border last:border-0',
                  active ? 'bg-oag-blue text-white' : available ? 'hover:bg-oag-light' : 'opacity-40 cursor-not-allowed',
                  !active && available && 'text-oag-text'
                )}
              >
                <div className="flex-shrink-0">
                  {done ? (
                    <CheckCircle size={14} className={active ? 'text-white' : 'text-oag-success'} />
                  ) : (
                    <Circle size={14} className={active ? 'text-white/60' : 'text-oag-border'} />
                  )}
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-medium">{PASO_LABELS[p]}</div>
                </div>
                <EnEstePaso paso={p} />
              </button>
            )
          })}
        </div>}
      </div>

      {/* Contenido del paso (o logs si el técnico los pidió) */}
      <div className="flex-1 min-w-0" data-colab={vistaFront && tabFront === 'front' ? 'front' : `paso${pasoActivo}`}>
        {vistaFront && (
          <div className="flex gap-1 mb-4 border-b border-oag-border">
            {([['front', 'Front office'], ['pasos', 'Pasos (consulta)']] as const).map(([t, l]) => (
              <button key={t} onClick={() => setTabFront(t)}
                className={cn('px-3 py-2 text-sm -mb-px border-b-2', tabFront === t ? 'border-oag-accent text-oag-text font-medium' : 'border-transparent text-oag-muted hover:text-oag-text')}>{l}</button>
            ))}
          </div>
        )}
        {vistaFront && tabFront === 'front' ? (
          <VistaFrontOffice expediente={expediente} />
        ) : (<>
        {(estadoTablas?.desactualizados || []).length > 0 && !vistaFront && (
          <div className="card p-3 mb-4 border-amber-300 bg-amber-50 flex items-start gap-2">
            <AlertTriangle size={15} className="text-amber-700 flex-shrink-0 mt-0.5" />
            <div className="text-xs text-amber-900">
              Hay ediciones manuales que todavía no llegaron a:{' '}
              {estadoTablas.desactualizados.map((d: any) => (
                <span key={d.paso} className="mr-2"><b>{PASO_LABELS[d.paso] ?? d.paso}</b> (por {d.por.join(', ')})</span>
              ))}
              — volvé a correr esos pasos.
            </div>
          </div>
        )}
        {logsOpen && puedeVerLogs ? (
          <LogsPanel expedienteId={Number(id)} />
        ) : (
          PasoComponent && (
            <SoloLecturaContext.Provider value={soloLectura}>
              {soloLectura && (
                <div className="card p-3 mb-4 border-slate-300 bg-slate-50 text-xs text-slate-700 flex items-center gap-2">
                  <Lock size={13} /> {soloLectura}: podés ver todo, pero no modificarlo.
                </div>
              )}
              <PasoComponent expediente={{ ...expediente, refetch }} />
            </SoloLecturaContext.Provider>
          )
        )}
        </>)}
      </div>

      {historialOpen && <HistorialEdiciones expId={Number(id)} cerrar={() => setHistorialOpen(false)} />}
      {colabOpen && (
        <ColaboradoresPanel
          expedienteId={Number(id)}
          onClose={() => setColabOpen(false)}
        />
      )}
    </div>
  )
}
