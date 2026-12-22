/** Acciones del flujo que hace el front office, y cómo se llaman en pantalla. */
export const ACCIONES_FRONT = ['mail_liquido', 'pedir_cierre', 'programar_cierre', 'enviar_informe_ds',
  'iniciar_muestreo', 'finalizar_muestreo', 'validar_muestreo']

export const NOMBRE_ACCION: Record<string, string> = {
  pedir_cierre: 'Proponer la reunión de cierre',
  programar_cierre: 'Confirmar la reunión de cierre',
  enviar_informe_ds: 'Enviar el informe y la certificación',
  iniciar_muestreo: 'Mandar el mail de muestreo',
  finalizar_muestreo: 'Marcar los documentos de muestreo recibidos',
  validar_muestreo: 'Validar el muestreo y finalizar',
}

type Equipo = { front_office_ids?: number[]; back_office_ids?: number[]; supervisor_ids?: number[] }

/** Funciones del usuario en el DS. */
export function funcionesEn(exp: Equipo | undefined, userId?: number) {
  const front = !!userId && (exp?.front_office_ids || []).includes(userId)
  const back = !!userId && (exp?.back_office_ids || []).includes(userId)
  const supervisor = !!userId && (exp?.supervisor_ids || []).includes(userId)
  return { front, back, supervisor }
}
