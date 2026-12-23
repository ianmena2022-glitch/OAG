/** Datos del mail que no se completan solos (ej. la fecha propuesta de la reunión inicial).
 *  En la plantilla van como {{variable}}; quien aprueba el mail los completa acá. */
const RE = /\{\{\s*(\w+)\s*\}\}/g

export const camposDe = (...textos: string[]) =>
  [...new Set(textos.join('\n').match(RE)?.map((x) => x.replace(/[{}\s]/g, '')) || [])]

const DIAS = ['Domingo', 'Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado']
const MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
/** "2026-08-11T11:00" → "Martes 11 de Agosto a las 11.00 hs." (formato de los modelos de mails) */
export const fechaTexto = (v: string) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(v || '')
  if (!m) return v
  const d = new Date(+m[1], +m[2] - 1, +m[3])
  return `${DIAS[d.getDay()]} ${+m[3]} de ${MESES[+m[2] - 1]} a las ${m[4]}.${m[5]} hs.`
}
/** Los datos que son fechas se eligen en un calendario. Cuando son varias ("fechas_…") se guardan separadas por "|". */
const esFecha = (k: string) => k.startsWith('fecha')
const esVarias = (k: string) => k.startsWith('fechas')
const vacio = (v?: string) => !(v || '').replace(/\|/g, '').trim()
export const valorTexto = (k: string, v: string) => {
  if (!esFecha(k)) return v.trim()
  return v.split('|').filter(Boolean).map(fechaTexto).join(' o ')
}
export const completar = (t: string, v: Record<string, string>) =>
  (t || '').replace(RE, (m, k) => (vacio(v[k]) ? m : valorTexto(k, v[k])))
/** Datos de la reunión para la invitación de calendario y la Agenda */
export const reunionDe = (v: Record<string, string>) =>
  v.fecha_reunion ? { inicio: v.fecha_reunion, link: v.link_reunion || '' } : undefined

/** Link de Google Meet: las reuniones se crean a mano en meet.new y el link es obligatorio */
const MEET = /^https?:\/\/meet\.google\.com\/\S+$/i
export const campoInvalido = (k: string, v?: string) => k === 'link_reunion' && !!v?.trim() && !MEET.test(v.trim())
/** Falta completar algún dato o alguno es inválido (no deja enviar el mail) */
export const faltanCampos = (campos: string[], v: Record<string, string>) =>
  campos.some((k) => vacio(v[k]) || campoInvalido(k, v[k]))

const ETIQUETA: Record<string, [string, string]> = {
  fecha_propuesta: ['Fecha propuesta', ''],
  fecha_reunion: ['Fecha y hora de la reunión (se manda la invitación de calendario y queda en la Agenda)', ''],
  link_reunion: ['Link de Meet (obligatorio)', 'https://meet.google.com/abc-defg-hij'],
  fechas_propuestas: ['Fechas propuestas', ''],
}

/** Una o varias fechas con calendario; abajo se ve cómo queda escrito en el mail. */
function Fechas({ campo, valor, onChange }: { campo: string; valor: string; onChange: (v: string) => void }) {
  const fechas = esVarias(campo) ? (valor || '|').split('|') : [valor]
  const poner = (i: number, x: string) => onChange(fechas.map((f, j) => (j === i ? x : f)).join('|'))
  return (
    <div className="space-y-1">
      {fechas.map((f, i) => (
        <div key={i} className="flex items-center gap-2">
          <input className="input-field" type="datetime-local" value={f} onChange={(e) => poner(i, e.target.value)} />
          {fechas.length > 2 && (
            <button type="button" className="text-xs text-oag-muted hover:text-red-700"
              onClick={() => onChange(fechas.filter((_, j) => j !== i).join('|'))}>Quitar</button>
          )}
        </div>
      ))}
      {esVarias(campo) && (
        <button type="button" className="text-[11px] text-oag-blue underline" onClick={() => onChange([...fechas, ''].join('|'))}>+ Agregar otra fecha</button>
      )}
      {!vacio(valor) && <p className="text-[11px] text-oag-muted">En el mail: {valorTexto(campo, valor)}</p>}
    </div>
  )
}

export default function CamposMail({ campos, valores, onChange }: {
  campos: string[]; valores: Record<string, string>; onChange: (v: Record<string, string>) => void
}) {
  if (!campos.length) return null
  return (
    <div className="rounded border border-amber-300 bg-amber-50 p-3 space-y-2">
      <p className="text-xs font-semibold text-amber-900 uppercase">Completá antes de enviar</p>
      {campos.map((k) => {
        const [label, ej] = ETIQUETA[k] || [k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()), '']
        return (
          <div key={k}>
            <label className="label">{label}</label>
            {esFecha(k)
              ? <Fechas campo={k} valor={valores[k] || ''} onChange={(x) => onChange({ ...valores, [k]: x })} />
              : <input className="input-field" type="text" value={valores[k] || ''}
                  placeholder={ej ? `Ej.: ${ej}` : ''} onChange={(e) => onChange({ ...valores, [k]: e.target.value })} />}
            {k === 'link_reunion' && (
              <p className={`text-[11px] mt-0.5 ${campoInvalido(k, valores[k]) ? 'text-red-700' : 'text-oag-muted'}`}>
                {campoInvalido(k, valores[k]) ? 'Tiene que ser un link de Google Meet (https://meet.google.com/…). ' : 'Creá la reunión en Meet y pegá el link acá. '}
                <a href="https://meet.new" target="_blank" rel="noreferrer" className="underline text-oag-blue">Crear reunión en Meet</a>
              </p>
            )}
          </div>
        )
      })}
      <p className="text-[11px] text-amber-800">En el mensaje aparece como {'{{'}…{'}}'}; se reemplaza al enviar.</p>
    </div>
  )
}
