/** Para que un cursor o una marca caigan en el mismo lugar en todas las pantallas (otro tamaño de ventana, otro
 *  scroll) se guardan respecto de un elemento: la celda (data-ancla), el campo o la tarjeta donde están. */
const TITULO = 'h1,h2,h3,h4,p'
const limpio = (t?: string | null) => (t || '').trim().replace(/\s+/g, ' ').slice(0, 60)
const tituloDe = (el: Element) => limpio(el.querySelector(TITULO)?.textContent)
const CAMPOS = 'input,textarea,select,[contenteditable=true]'
const nombreCampo = (el: any) => limpio(el.name || el.placeholder || el.getAttribute('aria-label') || el.closest('label')?.textContent || el.parentElement?.querySelector('label')?.textContent) || el.tagName

export const anclaCelda = (tabla: string, fila: number, col: string) => `t:${tabla}:${fila}:${col}`

/** El n-ésimo elemento con ese mismo nombre dentro de la zona. */
function numerar(zona: Element, selector: string, nombre: (e: Element) => string, el: Element) {
  const n = nombre(el)
  return `${n}|${[...zona.querySelectorAll(selector)].filter((x) => nombre(x) === n).indexOf(el)}`
}

export function anclaDe(el: Element | null): [string, Element] | null {
  const zona = el?.closest('[data-colab]')
  if (!el || !zona) return null
  const z = zona.getAttribute('data-colab')
  const a = el.closest('[data-ancla]')
  if (a) return [`${z}>${a.getAttribute('data-ancla')}`, a]
  const c = el.closest('.card')
  if (c && zona.contains(c)) return [`${z}>card:${numerar(zona, '.card', tituloDe, c)}`, c]
  return null
}

export function anclaCampo(el: Element): string | null {
  const zona = el.closest('[data-colab]')
  if (!zona) return null
  const z = zona.getAttribute('data-colab')
  const a = el.closest('[data-ancla]')
  return a ? `${z}>${a.getAttribute('data-ancla')}` : `${z}>campo:${numerar(zona, CAMPOS, nombreCampo, el)}`
}

export function elementoDe(ancla: string): Element | null {
  const i = ancla.indexOf('>'), z = ancla.slice(0, i), id = ancla.slice(i + 1)
  const zona = document.querySelector(`[data-colab="${CSS.escape(z)}"]`)
  if (!zona) return null
  const numerado = (selector: string, nombre: (e: Element) => string, resto: string) => {
    const j = resto.lastIndexOf('|')
    return [...zona.querySelectorAll(selector)].filter((x) => nombre(x) === resto.slice(0, j))[Number(resto.slice(j + 1))] || null
  }
  if (id.startsWith('card:')) return numerado('.card', tituloDe, id.slice(5))
  if (id.startsWith('campo:')) return numerado(CAMPOS, nombreCampo, id.slice(6))
  // Con la tabla en pantalla completa, la celda es la de la grilla y no la de atrás
  return (zona.querySelector('[data-grilla]') || zona).querySelector(`[data-ancla="${CSS.escape(id)}"]`)
}
