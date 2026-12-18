"""Modelos de mails de O&G (modelos emails 2025).

Formato: **texto** va en negrita y las líneas que empiezan con "• " son viñetas
(el mail sale en HTML con ese formato y en texto plano como alternativa).
Variables:
- automáticas: {{ds}}, {{cuit}}, {{anio}}, {{contactos}}, {{periodo}}, {{meses_iva}}, {{remitente}}…
- las que no se sacan solas (ej. {{fecha_propuesta}}) las completa el front office
  al aprobar el mail: el sistema no deja enviarlo mientras falte alguna.
"""

MODELOS = {
    # Primer contacto: al enviarlo, el DS pasa a "Distribuidor contactado"
    "CONTACTADO": (
        "Reunión inicial (primer contacto)",
        "{{ds}} - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} - REUNION INICIAL",
        """Estimados,

De acuerdo con la comunicación que han recibido oportunamente sobre la realización de esta auditoría, nos ponemos en contacto para poder agendar la reunión inicial de bajada de información.

La fecha propuesta sería el día:
**{{fecha_propuesta}}**

En caso de no tener disponibilidad para ese día por favor avísenme lo antes posible para acordar otra fecha y horario.

Para llevar adelante las tareas es necesario que alguien de la firma tenga acceso a los servicios web de ARCA y a emitir listados y facturas desde el sistema de gestión.
En dicha reunión se solicitará compartan pantalla para bajar la siguiente información:

Desde Página de ARCA:
• Mis comprobantes emitidos y recibidos por el período {{periodo}}
• Relevamiento ABM de puntos de venta
• Iva Ventas y Compras del mes de {{meses_iva}}

Desde el sistema de gestión:
• Listado de facturación por el período {{periodo}} (con detalle de Fecha // N° comprobante // Tipo de comprobante // Unidades // Producto // Cliente // CUIT // Importe neto gravado)
• Impresión de parámetros de emisión del listado.
• Detalle de líquido producto para el mismo período, de existir.
• Emisión de factura en vivo con impresión del listado incluido en el primer punto donde figure el documento emitido.

Quedamos a la espera de su confirmación para poder agendarlo y enviarles el link para la video llamada (duración aproximada 1 hora).

Muchas gracias,
Saludos"""),
    # Programación de la reunión de bajada (texto base, editable en Mails → Plantillas):
    # el borrador se arma al pasar a "Pendiente reunión de bajada" y al enviarlo el DS pasa a
    # "Programada reunión de bajada"; lleva la invitación de calendario y queda en la Agenda.
    "BAJADA_PROGRAMADA": (
        "Confirmación de reunión de bajada de información",
        "{{ds}} - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} - REUNION DE BAJADA DE INFORMACION CONFIRMADA",
        """Estimados,
Les confirmamos la reunión inicial de bajada de información para el día:
**{{fecha_reunion}}**
Link de la video llamada: {{link_reunion}}
Les adjuntamos la invitación para agendarla (duración aproximada 1 hora).
Muchas gracias,
Saludos"""),
    # Botón: pedido de reunión de cierre (Pendiente → Reunión de cierre programada)
    "MAIL_CIERRE": (
        "Invitación a reunión de cierre",
        "{{ds}} - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} - REUNION DE CIERRE",
        """Estimados,
Nos ponemos en contacto para comentarles que ya tenemos listo el informe de la auditoria {{anio}} y poder agendar la reunión cierre.
Las fechas propuestas serían:
{{fechas_propuestas}}
Por favor indicar que día seria de su preferencia. En caso de no tener disponibilidad para ninguno de esos días por favor avísenme lo antes posible para acordar otra fecha y horario.
Quedamos a la espera de su confirmación para poder agendarlo y enviarles el link para la video llamada (duración aproximada 20min).
Muchas gracias,
Saludos"""),
    # Botón: confirmación de la reunión de cierre (texto base: no venía en los modelos 2025;
    # se edita en Mails → Plantillas. Invitación de Google Calendar: a definir)
    "MAIL_CIERRE_PROGRAMADO": (
        "Confirmación de reunión de cierre",
        "{{ds}} - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} - REUNION DE CIERRE CONFIRMADA",
        """Estimados,
Les confirmamos la reunión de cierre de la auditoria {{anio}} para el día:
**{{fecha_reunion}}**
Link de la video llamada: {{link_reunion}}
Les adjuntamos la invitación para agendarla (duración aproximada 20min).
Muchas gracias,
Saludos"""),
    # Botón: reporte final al DS (después de la reunión de cierre)
    "MAIL_INFORME_DS": (
        "Reporte final al DS (reunión de cierre)",
        "REPORTE FINAL - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} – {{ds}}",
        """Estimados {{contactos}},

Les envío el reporte final que vimos y comentamos en la llamada del día de hoy.
Por favor revísenlo y cualquier consulta estamos a disposición.

En caso de que estén de acuerdo les pido por favor que nos envíen su conformidad por este medio, y la Declaración de Integridad de Información adjunta firmada y escaneada cuanto antes para poder reportarlo a Syngenta.

Muchas gracias
Cordiales saludos"""),
    # Botón: pedido de muestreo
    "MAIL_MUESTREO": (
        "Pedido de muestreo",
        "REPORTE FINAL - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} – {{ds}} --MUESTREO",
        """Estimados {{contactos}},
Como parte final de la auditoria necesitamos cumplir con el procedimiento de muestreo de documentación.
Para lo cual les envío adjunto un listado de comprobantes que necesitamos nos envíen en .pdf para poder llevar adelante el procedimiento de control.
Muchas gracias
{{remitente}}"""),
}
