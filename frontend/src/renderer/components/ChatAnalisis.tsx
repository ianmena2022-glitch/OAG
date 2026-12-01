import React, { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { X, Send, Loader, Trash2, MessageSquare } from 'lucide-react'
import { pasosAPI } from '../lib/api'
import { useNotificationStore } from '../store'
import { cn } from '../lib/utils'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

/**
 * Chat del auditor con la IA (Opus) sobre el análisis de diferencias del
 * Paso 1. La IA tiene el mismo contexto que usó para el análisis; si la
 * pregunta menciona comprobantes ("8-8784"), el backend le adjunta sus datos.
 */

interface Mensaje {
  id: number | string
  rol: 'user' | 'assistant'
  contenido: string
}

interface Props {
  expId: number
  abierto: boolean
  preguntaInicial?: string
  onCerrar: () => void
}

const SUGERENCIAS = [
  '¿Qué revisarías primero y por qué?',
  '¿Cómo le explico esta diferencia al distribuidor?',
  'Armame la lista de comprobantes que tengo que pedir.',
]

export default function ChatAnalisis({ expId, abierto, preguntaInicial, onCerrar }: Props) {
  const qc = useQueryClient()
  const { push } = useNotificationStore()
  const [texto, setTexto] = useState('')
  const [pendiente, setPendiente] = useState<string | null>(null)
  const finRef = useRef<HTMLDivElement>(null)

  const { data: mensajes = [] } = useQuery<Mensaje[]>({
    queryKey: ['chat-paso1', expId],
    queryFn: () => pasosAPI.chatPaso1(expId).then((r) => r.data),
    enabled: abierto,
  })

  useEffect(() => {
    if (abierto && preguntaInicial) setTexto(preguntaInicial)
  }, [abierto, preguntaInicial])

  useEffect(() => {
    finRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [mensajes.length, pendiente])

  const enviar = useMutation({
    mutationFn: (mensaje: string) => pasosAPI.enviarChatPaso1(expId, mensaje),
    onMutate: (mensaje) => { setPendiente(mensaje); setTexto('') },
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
    const msg = (m ?? texto).trim()
    if (msg && !enviar.isPending) enviar.mutate(msg)
  }

  if (!abierto) return null

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/20" onClick={onCerrar}>
      <div
        className="w-full max-w-xl h-full bg-white shadow-xl flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 px-4 py-3 border-b border-oag-border">
          <MessageSquare size={16} className="text-indigo-600" />
          <div className="flex-1">
            <p className="text-sm font-semibold text-oag-text">Preguntarle a la IA sobre el análisis</p>
            <p className="text-[11px] text-oag-muted">
              Tiene todo el contexto del cruce. Si mencionás un comprobante (ej. 8-8784), mira sus datos.
            </p>
          </div>
          {mensajes.length > 0 && (
            <button
              type="button"
              className="p-1.5 rounded hover:bg-red-50 text-oag-muted hover:text-red-700"
              title="Borrar la conversación"
              onClick={() => { if (window.confirm('¿Borrar toda la conversación de este expediente?')) borrar.mutate() }}
            >
              <Trash2 size={14} />
            </button>
          )}
          <button type="button" className="p-1.5 rounded hover:bg-oag-zebra" onClick={onCerrar} title="Cerrar">
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
          {mensajes.length === 0 && !pendiente && (
            <div className="text-xs text-oag-muted space-y-2">
              <p>Podés preguntar por una hipótesis, pedir que profundice, contarle información nueva
                 ("esos PV son de controlador fiscal") o pedir algo concreto.</p>
              <div className="flex flex-col gap-1.5">
                {SUGERENCIAS.map((s) => (
                  <button key={s} type="button" onClick={() => mandar(s)}
                    className="text-left px-3 py-2 rounded border border-indigo-100 bg-indigo-50/50 text-indigo-900 hover:bg-indigo-50">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {mensajes.map((m) => (
            <Burbuja key={m.id} rol={m.rol} contenido={m.contenido} />
          ))}
          {pendiente && (
            <>
              <Burbuja rol="user" contenido={pendiente} />
              <div className="flex items-center gap-2 text-xs text-oag-muted">
                <Loader size={12} className="animate-spin" /> Analizando (puede tardar un minuto)...
              </div>
            </>
          )}
          <div ref={finRef} />
        </div>

        <div className="border-t border-oag-border p-3 flex gap-2">
          <textarea
            value={texto}
            onChange={(e) => setTexto(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); mandar() }
            }}
            rows={2}
            placeholder="Escribí tu pregunta (Enter para enviar, Shift+Enter para nueva línea)"
            className="input-field flex-1 text-xs resize-none"
            disabled={enviar.isPending}
          />
          <button
            type="button"
            className="btn-primary flex items-center gap-1.5 self-end"
            onClick={() => mandar()}
            disabled={enviar.isPending || !texto.trim()}
          >
            {enviar.isPending ? <Loader size={14} className="animate-spin" /> : <Send size={14} />}
          </button>
        </div>
      </div>
    </div>
  )
}

function Burbuja({ rol, contenido }: { rol: string; contenido: string }) {
  const esUsuario = rol === 'user'
  return (
    <div className={cn('flex', esUsuario ? 'justify-end' : 'justify-start')}>
      <div className={cn(
        'max-w-[90%] rounded-lg px-3 py-2 text-xs leading-relaxed',
        esUsuario ? 'bg-oag-blue text-white whitespace-pre-line'
                  : 'bg-indigo-50 text-oag-text border border-indigo-100 chat-md'
      )}>
        {esUsuario ? contenido : (
          // La IA responde en Markdown (títulos, listas, tablas)
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{contenido}</ReactMarkdown>
        )}
      </div>
    </div>
  )
}
