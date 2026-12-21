"""Modelos de mails de O&G (modelos emails 2026, finales).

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
        "Planificación reunión inicial",
        "{{ds}} – AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} – PLANIFICACIÓN REUNIÓN INICIAL",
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
Muchas gracias.
Saludos,"""),
    # Programación de la reunión de bajada: se arma al pasar a "Pendiente reunión de bajada";
    # al enviarlo pasa a "Programada reunión de bajada", lleva la invitación de calendario y
    # queda en la Agenda. La fecha va en el asunto (el cuerpo es el del modelo).
    "BAJADA_PROGRAMADA": (
        "Programación de reunión de bajada de información",
        "{{ds}} – AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} – PROGRAMACIÓN REUNIÓN DE BAJADA DE INFORMACIÓN – {{fecha_reunion}}",
        """Estimados,
Habiendo recibido su disponibilidad para realizar la reunión inicial, confirmamos la misma y enviamos el link para que podamos conectarnos virtualmente.
{{link_reunion}}
Saludos,"""),
    # Botón manual (front office), en cualquier momento del IPSS o del IF: no cambia el estado
    "MAIL_LIQUIDO": (
        "Confirmación líquido producto",
        "{{ds}} – AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} – OPERATORIA LÍQUIDO PRODUCTO",
        """Estimados,
Como parte del proceso de análisis tengo algunas consultas que necesito que nos respondan, si bien algunas ya las conversamos necesito la respuesta formal.
1- Ustedes emiten a sus clientes FACTURAS LÍQUIDO PRODUCTO por los productos que sus proveedores les dan en consignación? en caso afirmativo, esas facturas son de algún tipo de comprobante de AFIP comprendido entre los números 60 al 64?
2- Ustedes emiten a sus proveedores LIQUIDACIONES DE CUENTA Y ORDEN por los productos que reciben de ellos en consignación, una vez que efectivamente los venden? En caso afirmativo, esos documentos se encuentran en el Reporte de Gestión que ustedes nos entregaron?
3- Ustedes reciben de sus proveedores LIQUIDACIONES DE CUENTA Y ORDEN por productos que ellos les proveen? En caso afirmativo, esos documentos se encuentran en el Reporte de Gestión que ustedes nos entregaron?
4- También necesitamos si nos pudieras enviar el listado de ARCA de IVA Ventas Digital del mes de DIC {{anio}}.
Desde ya muchas gracias por su ayuda en todo este proceso.
Saludos,"""),
    # Botón: pedido de muestreo (adjunta el listado del muestreo)
    "MAIL_MUESTREO": (
        "Pedido de muestreo",
        "{{ds}} - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} – MUESTREO",
        """Estimados,
Como parte final de la auditoria necesitamos cumplir con el procedimiento de muestro de documentación.
Para lo cual les envío adjunto un listado de comprobantes que necesitamos nos envíen en formato pdf para poder llevar adelante el procedimiento de control.
Muchas gracias"""),
    # Botón: propuesta de reunión de cierre (Pendiente → Reunión de cierre propuesta)
    "MAIL_CIERRE": (
        "Planificación reunión de cierre",
        "{{ds}} - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} - PLANIFICACIÓN REUNION DE CIERRE",
        """Estimados,
Nos ponemos en contacto para comentarles que ya hemos preparado el informe de la auditoria {{anio}} y es necesario agendar la reunión cierre.
Las fechas propuestas serían:
**{{fechas_propuestas}}**
Por favor indicar que día seria de su preferencia. En caso de no tener disponibilidad para ninguno de esos días por favor avísenme lo antes posible para acordar otra fecha y horario.
Quedamos a la espera de su confirmación para poder agendarlo y enviarles el link para la video llamada (duración aproximada: 1/2 hora).
Muchas gracias,
Saludos"""),
    # Botón: programación de la reunión de cierre (→ Reunión de cierre programada), con invitación
    "MAIL_CIERRE_PROGRAMADO": (
        "Programación de reunión de cierre",
        "{{ds}} - AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} - PROGRAMACIÓN REUNION DE CIERRE – {{fecha_reunion}}",
        """Estimados,
Habiendo recibido su disponibilidad para realizar la reunión de cierre, confirmamos la misma y enviamos el link para que podamos conectarnos virtualmente.
{{link_reunion}}
Saludos,"""),
    # Botón: reporte final al DS (después de la reunión de cierre; adjunta el informe)
    "MAIL_INFORME_DS": (
        "Reporte final",
        "{{ds}} – AUDITORIA DE FACTURACIÓN SYNGENTA {{anio}} – REPORTE FINAL",
        """Estimados,
Les envío el reporte final que vimos y comentamos en la llamada del día de hoy.
Por favor revísenlo y cualquier consulta estamos a disposición.
En caso de que estén de acuerdo les pido por favor que nos envíen su conformidad por este medio, y la Declaración de Integridad de Información adjunta firmada y escaneada cuanto antes para poder reportarlo a Syngenta.
Muchas gracias.
Saludos,"""),
}
