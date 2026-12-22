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

/** Estados en los que el front office tiene que hacer algo con el DS (contactarlo, mandarle un mail,
 *  pedirle información, agendar o confirmar una reunión, publicar o cerrar el muestreo). */
export const ETAPAS_FRONT: Record<string, string> = {
  NO_INICIADO: 'Mandar el mail de reunión inicial',
  CONTACTADO: 'Seguir la respuesta del DS a la reunión inicial',
  BAJADA_PENDIENTE: 'Programar la reunión de bajada',
  BAJADA_PROGRAMADA: 'Hacer la reunión de bajada y pedir la información',
  IPSS_INFO_FALTANTE: 'Pedirle al DS la información que falta',
  IF_INFO_FALTANTE: 'Pedirle al DS la información que falta',
  PENDIENTE_CIERRE: 'Proponer la reunión de cierre',
  CIERRE_PROPUESTO: 'Confirmar la reunión de cierre',
  CIERRE_PROGRAMADO: 'Enviar el informe y la certificación',
  PENDIENTE_VALIDACION: 'Seguir la validación del DS y publicar el informe final',
  IF_REPORTADO: 'Mandar el mail de muestreo',
  MUESTREO_INICIADO: 'Recibir los documentos de muestreo',
  MUESTREO_FINALIZADO: 'Validar el muestreo y finalizar',
}

/** Qué se espera en cada estado, visto desde el front office. */
export const EN_QUE_ESTA: Record<string, string> = {
  NO_INICIADO: 'Mandar el mail de reunión inicial (Mails → Para aprobar)',
  CONTACTADO: 'Esperando que el DS responda la reunión inicial',
  BAJADA_PENDIENTE: 'Programar la reunión de bajada con el DS',
  BAJADA_PROGRAMADA: 'Reunión de bajada programada; después, que el DS mande la información',
  IPSS_EN_PROCESO: 'El back office trabaja en el informe preliminar',
  IPSS_INFO_FALTANTE: 'Pedirle al DS la información que falta',
  IPSS_EN_SUPERVISION: 'El IPSS está en supervisión',
  IPSS_REPORTADO: 'IPSS publicado; el back office arranca el informe final',
  IF_EN_PROCESO: 'El back office trabaja en el informe final',
  IF_INFO_FALTANTE: 'Pedirle al DS la información que falta',
  IF_EN_SUPERVISION: 'El informe final está en supervisión',
  PENDIENTE_CIERRE: 'Proponer la reunión de cierre al DS',
  CIERRE_PROPUESTO: 'Esperando que el DS confirme la reunión de cierre',
  CIERRE_PROGRAMADO: 'Reunión de cierre programada',
  PENDIENTE_VALIDACION: 'Esperando que el DS valide el informe',
  IF_REPORTADO: 'Informe final publicado',
  MUESTREO_INICIADO: 'Esperando los documentos de muestreo del DS',
  MUESTREO_FINALIZADO: 'Validar el muestreo y finalizar el proceso',
  PROCESO_FINALIZADO: 'Proceso finalizado',
}
