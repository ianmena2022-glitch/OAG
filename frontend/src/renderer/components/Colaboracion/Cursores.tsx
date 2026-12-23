import React, { useEffect, useRef } from 'react'
import { anclaCampo, anclaDe, elementoDe } from '../../lib/anclas'
import { colorDe, cursores, marcar, marcas, moverCursor, useSala, type Persona } from '../../lib/sala'
import { useAuthStore } from '../../store'

const CADA_ENVIO = 80         // ms entre movimientos que se mandan
const QUIETO = 20_000         // cursor sin moverse: se oculta
const NO_ES_TEXTO = new Set(['checkbox', 'radio', 'file', 'password', 'button', 'submit', 'range', 'color'])
const esBusqueda = (el: any) => /^(buscar|filtrar)/i.test(el.placeholder || '')

/** Manda mi cursor y el campo en el que escribo, y dibuja los de los demás. Se monta dentro de un distribuidor. */
export default function Cursores() {
  const capa = useRef<HTMLDivElement>(null)

  // ── Lo mío ──
  useEffect(() => {
    let ultimo = 0, pendiente: ReturnType<typeof setTimeout> | null = null, ev: { el: Element | null; x: number; y: number } | null = null
    const enviar = () => {
      pendiente = null; ultimo = Date.now()
      if (!ev || !hayOtros()) return
      const a = anclaDe(ev.el)
      if (!a) return
      const r = a[1].getBoundingClientRect()
      moverCursor([a[0], +((ev.x - r.left) / r.width).toFixed(4), +((ev.y - r.top) / r.height).toFixed(4)])
    }
    const mover = (e: MouseEvent) => {
      ev = { el: e.target as Element, x: e.clientX, y: e.clientY }
      if (!pendiente) pendiente = setTimeout(enviar, Math.max(0, CADA_ENVIO - (Date.now() - ultimo)))
    }
    let enCampo: Element | null = null
    const irse = () => { ev = null; moverCursor(null) }
    const entrar = (e: FocusEvent) => {
      const el = e.target as any
      if (!el.matches?.('input,textarea,select,[contenteditable=true]') || NO_ES_TEXTO.has(el.type) || esBusqueda(el) || el.closest('[data-grilla]')) return
      const a = anclaCampo(el)
      if (a) { enCampo = el; marcar({ a, e: true }) }
    }
    const salir = (e: FocusEvent) => { if (!(e.target as Element).closest?.('[data-grilla]') && (e.target as Element).closest?.('[data-colab]')) marcar(null) }
    document.addEventListener('mousemove', mover, { passive: true })
    document.documentElement.addEventListener('mouseleave', irse)
    document.addEventListener('focusin', entrar)
    document.addEventListener('focusout', salir)
    // Si el campo desaparece con el foco puesto (guardar, cerrar la ventana) el navegador no siempre avisa
    const control = setInterval(() => { if (enCampo && !document.contains(enCampo)) { enCampo = null; marcar(null) } }, 1000)
    return () => {
      clearInterval(control)
      if (pendiente) clearTimeout(pendiente)
      document.removeEventListener('mousemove', mover)
      document.documentElement.removeEventListener('mouseleave', irse)
      document.removeEventListener('focusin', entrar)
      document.removeEventListener('focusout', salir)
      irse(); marcar(null)
    }
  }, [])

  // ── Los demás: se dibujan directo, sin pasar por React, para no redibujar las tablas ──
  useEffect(() => {
    const nodos = new Map<string, HTMLElement>()
    const pos = new Map<number, { x: number; y: number; t: number }>()
    const nodo = (id: string, html: string) => {
      let n = nodos.get(id)
      if (!n) { n = document.createElement('div'); n.style.cssText = 'position:absolute;left:0;top:0;will-change:transform'; nodos.set(id, n); capa.current!.appendChild(n) }
      if (n.dataset.h !== html) { n.innerHTML = html; n.dataset.h = html }
      return n
    }
    const dibujar = () => {
      if (!capa.current || (!nodos.size && !cursores.size && !marcas.size)) return
      const s = useSala.getState(), yo = useAuthStore.getState().user?.id
      const usados = new Set<string>()
      const gente = new Map<number, Persona>(s.personas.filter((p) => p.exp === s.exp && p.u !== yo).map((p) => [p.id, p]))

      marcas.forEach((m, id) => {
        const p = gente.get(id)
        if (!p || !m) return
        const caja = (ancla: string, clave: string, activa: boolean) => {
          const el = elementoDe(ancla), r = el?.getBoundingClientRect()
          if (!el || !r || !r.width || !seVe(el, r.left + r.width / 2, r.top + r.height / 2)) return
          const n = nodo(clave, activa ? etiqueta(p, m.e ? ' escribe…' : '') : '')
          usados.add(clave)
          Object.assign(n.style, { transform: `translate(${r.left}px,${r.top}px)`, width: `${r.width}px`, height: `${r.height}px`, border: `2px ${activa ? 'solid' : 'dashed'} ${colorDe(p)}`, borderRadius: '3px', background: activa && m.e ? `${colorDe(p)}22` : '' })
        }
        m.p?.forEach((a) => { if (a !== m.a) caja(a, `p${id}:${a}`, false) })
        if (m.a) caja(m.a, `m${id}`, true)
      })

      cursores.forEach((c, id) => {
        const p = gente.get(id)
        if (!p || !c.p || Date.now() - c.t > QUIETO) return
        const el = elementoDe(c.p[0]), r = el?.getBoundingClientRect()
        if (!el || !r) { pos.delete(id); return }
        const x = r.left + c.p[1] * r.width, y = r.top + c.p[2] * r.height
        if (!seVe(el, x, y)) { pos.delete(id); return }
        // Suaviza el movimiento recién llegado; con el scroll va pegado a su celda
        const q = pos.get(id), k = q && Date.now() - c.t < 200 ? 0.45 : 1
        const n = { x: q ? q.x + (x - q.x) * k : x, y: q ? q.y + (y - q.y) * k : y, t: c.t }
        pos.set(id, n)
        usados.add(`c${id}`)
        nodo(`c${id}`, FLECHA(colorDe(p)) + etiqueta(p, '', true)).style.transform = `translate(${n.x}px,${n.y}px)`
      })
      nodos.forEach((n, k) => { if (!usados.has(k)) { n.remove(); nodos.delete(k) } })
    }
    const t = setInterval(dibujar, 33)
    window.addEventListener('scroll', dibujar, true)
    return () => { clearInterval(t); window.removeEventListener('scroll', dibujar, true) }
  }, [])

  return <div ref={capa} data-cursores className="fixed inset-0 z-[65] pointer-events-none overflow-hidden" aria-hidden />
}

const hayOtros = () => { const s = useSala.getState(); return s.personas.some((p) => p.exp === s.exp && p.id !== s.yo) }
/** El punto está en pantalla y no lo tapa nada (scroll de la tabla, encabezado fijo, una ventana abierta). */
const seVe = (el: Element, x: number, y: number) => { const e = document.elementFromPoint(x, y); return !!e && el.contains(e) }
const escapar = (t: string) => t.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`)
const FLECHA = (c: string) => `<svg width="16" height="18" viewBox="0 0 16 18" style="position:absolute;left:-1px;top:-1px"><path d="M1 1l5.2 14.5 2.4-6 6.2-2.3z" fill="${c}" stroke="#fff" stroke-width="1.3" stroke-linejoin="round"/></svg>`
const etiqueta = (p: Persona, extra: string, cursor = false) =>
  `<span style="position:absolute;${cursor ? 'left:12px;top:14px' : 'left:-2px;bottom:100%'};background:${colorDe(p)};color:#fff;font:600 10px/15px Inter,sans-serif;padding:0 5px;border-radius:3px;white-space:nowrap">${escapar(p.nombre.split(' ')[0])}${extra}</span>`
