import React, { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Send, Loader, Trash2, MessageSquare, X, Quote, Maximize2, Minimize2 } from 'lucide-react'
import { pasosAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn } from '../lib/utils'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

/**
 * Chat del auditor con la IA (Opus) sobre el análisis de diferencias del
 * Cruce de Base de Datos, integrado al pie de la tarjeta del análisis. La IA tiene el mismo
 * contexto que usó para el análisis; si la pregunta menciona comprobantes
 * ("8-8784"), el backend le adjunta sus datos. Se pueden CITAR hallazgos
 * (hipótesis, alertas, revisiones) para preguntar directamente sobre ellos.
 */

interface Mensaje {
  id: number | string
  rol: 'user' | 'assistant'
  contenido: string
}

export interface Cita {
  titulo: string
  texto?: string
}

interface Props {
  expId: number
  cita: Cita | null
  onQuitarCita: () => void
}

const SUGERENCIAS = [
  '¿Qué revisarías primero y por qué?',
  '¿Cómo le explico esta diferencia al distribuidor?',
  'Armame la lista de comprobantes que tengo que pedir.',
]

// La cita viaja dentro del mensaje (así la IA y el historial la ven igual)
const MARCA = '📌 Sobre: '

function armarMensaje(cita: Cita | null, pregunta: string) {
  if (!cita) return pregunta
  const detalle = cita.texto ? `\n> ${cita.texto.replace(/\n/g, ' ').slice(0, 1200)}` : ''
  return `${MARCA}"${cita.titulo}"${detalle}\n\n${pregunta}`
}

export default function ChatAnalisis({ expId, cita, onQuitarCita }: Props) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [texto, setTexto] = useState('')
  const [pendiente, setPendiente] = useState<string | null>(null)
  const [grande, setGrande] = useState(false)
  const lista = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)

  const { data: mensajes = [] } = useQuery<Mensaje[]>({
    queryKey: ['chat-paso1', expId],
    queryFn: () => pasosAPI.chatPaso1(expId).then((r) => r.data),
  })

  // Al citar algo, el foco va al campo para escribir la pregunta
  useEffect(() => { if (cita) input.current?.focus() }, [cita])
  useEffect(() => {
    const el = lista.current
    if (el) el.scrollTop = el.scrollHeight
  }, [mensajes.length, pendiente, grande])

  const enviar = useMutation({
    mutationFn: (mensaje: string) => pasosAPI.enviarChatPaso1(expId, mensaje),
    onMutate: (mensaje) => { setPendiente(mensaje); setTexto(''); onQuitarCita() },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['chat-paso1', expId] }),
    onError: (err: any, mensaje) => {
      setTexto(mensaje)
      push('error', err.response?.data?.detail || 'No se pudo enviar la pregunta')
    },
    onSettled: () => setPendiente(null),
  })

  const borrar = useMutation({
    mutationFn: () => pasosAPI.borrarChatPaso1(expId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['chat-paso1', expId] }),
  })

  const mandar = (m?: string) => {
    const pregunta = (m ?? texto).trim()
    if (!pregunta || enviar.isPending) return
    enviar.mutate(armarMensaje(cita, pregunta))
  }

  return (
    <div className="mt-4 bg-white border border-indigo-100 rounded-lg flex flex-col">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-indigo-100">
        <MessageSquare size={14} className="text-indigo-600" />
        <p className="text-xs font-semibold text-oag-text flex-1">
          Chat con la IA sobre el análisis
          <span className="font-normal text-oag-muted"> · tiene todo el contexto del cruce; si mencionás un comprobante (ej. 8-8784) mira sus datos</span>
        </p>
        <button type="button" className="p-1 rounded hover:bg-oag-zebra text-oag-muted" title={grande ? 'Achicar' : 'Agrandar'} onClick={() => setGrande((g) => !g)}>
          {grande ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
        </button>
        {mensajes.length > 0 && (
          <button type="button" className="p-1 rounded hover:bg-red-50 text-oag-muted hover:text-red-700" title="Borrar la conversación"
            onClick={() => { if (window.confirm('¿Borrar toda la conversación de este distribuidor?')) borrar.mutate() }}>
            <Trash2 size={13} />
          </button>
        )}
      </div>

      <div ref={lista} className={cn('overflow-y-auto px-3 py-3 space-y-3', grande ? 'max-h-[70vh]' : 'max-h-80')}>
        {mensajes.length === 0 && !pendiente && (
          <div className="text-xs text-oag-muted space-y-2">
            <p>Preguntá por un hallazgo (o citalo con <Quote size={10} className="inline" />), pedí que profundice,
              contale información nueva ("esos PV son de controlador fiscal") o pedí algo concreto.</p>
            <div className="flex flex-wrap gap-1.5">
              {SUGERENCIAS.map((s) => (
                <button key={s} type="button" onClick={() => mandar(s)}
                  className="text-left px-2.5 py-1 rounded border border-indigo-100 bg-indigo-50/50 text-indigo-900 hover:bg-indigo-50">
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {mensajes.map((m) => <Burbuja key={m.id} rol={m.rol} contenido={m.contenido} />)}
        {pendiente && (
          <>
            <Burbuja rol="user" contenido={pendiente} />
            <div className="flex items-center gap-2 text-xs text-oag-muted">
              <Loader size={12} className="animate-spin" /> Analizando (puede tardar un minuto)...
            </div>
          </>
        )}
      </div>

      <div className="border-t border-indigo-100 p-2 space-y-1.5">
        {cita && (
          <div className="flex items-start gap-2 text-xs bg-indigo-50 border-l-2 border-indigo-400 rounded px-2 py-1">
            <Quote size={12} className="text-indigo-500 mt-0.5 flex-shrink-0" />
            <div className="flex-1 min-w-0">
              <p className="font-medium text-indigo-900 truncate">{cita.titulo}</p>
              {cita.texto && <p className="text-indigo-800/80 line-clamp-2">{cita.texto}</p>}
            </div>
            <button type="button" onClick={onQuitarCita} title="Quitar cita"><X size={12} className="text-indigo-500" /></button>
          </div>
        )}
        <div className="flex gap-2">
          <textarea
            ref={input}
            value={texto}
            onChange={(e) => setTexto(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); mandar() } }}
            rows={2}
            placeholder={cita ? '¿Qué querés saber sobre esto? (Enter para enviar)' : 'Escribile a la IA (Enter para enviar, Shift+Enter para nueva línea)'}
            className="input-field flex-1 text-xs resize-none"
            disabled={enviar.isPending}
          />
          <button type="button" className="btn-primary flex items-center gap-1.5 self-end" onClick={() => mandar()}
            disabled={enviar.isPending || !texto.trim()}>
            {enviar.isPending ? <Loader size={14} className="animate-spin" /> : <Send size={14} />}
          </button>
        </div>
      </div>
    </div>
  )
}

function Burbuja({ rol, contenido }: { rol: string; contenido: string }) {
  const esUsuario = rol === 'user'
  // Si el mensaje del auditor trae una cita, se muestra aparte del texto
  let cita: { titulo: string; texto?: string } | null = null
  let cuerpo = contenido
  if (esUsuario && contenido.startsWith(MARCA)) {
    const [cabeza, ...resto] = contenido.split('\n\n')
    const [linea1, ...citado] = cabeza.split('\n')
    cita = { titulo: linea1.slice(MARCA.length).replace(/^"|"$/g, ''), texto: citado.join(' ').replace(/^>\s?/, '') }
    cuerpo = resto.join('\n\n')
  }
  return (
    <div className={cn('flex', esUsuario ? 'justify-end' : 'justify-start')}>
      <div className={cn(
        'max-w-[90%] rounded-lg px-3 py-2 text-xs leading-relaxed',
        esUsuario ? 'bg-oag-blue text-white whitespace-pre-line'
                  : 'bg-indigo-50 text-oag-text border border-indigo-100 chat-md'
      )}>
        {cita && (
          <div className="mb-1.5 border-l-2 border-white/60 pl-2 text-white/85">
            <p className="font-semibold">{cita.titulo}</p>
            {cita.texto && <p className="line-clamp-2">{cita.texto}</p>}
          </div>
        )}
        {esUsuario ? cuerpo : (
          // La IA responde en Markdown (títulos, listas, tablas)
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{contenido}</ReactMarkdown>
        )}
      </div>
    </div>
  )
}
