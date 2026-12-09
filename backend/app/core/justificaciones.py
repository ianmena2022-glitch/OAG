"""Justificaciones estándar del Cruce CRM (definidas por O&G).

Cada diferencia del cruce gestión vs CRM se justifica con una o más de estas
(pueden aplicar dos a la vez: se unen con SEPARADOR, antes de ":" y el detalle). Si
ninguna aplica queda PENDIENTE para que la defina el auditor. La misma lista
está en frontend/src/renderer/lib/tablas.ts (JUSTIFICACIONES_P3).
"""
JUSTIFICACIONES_P3 = [
    "DIFERENCIA DE CAMBIO",
    "DIFIERE CUIT REPORTADO",
    "REPORTADO EN CRM NO CORRESPONDE CON PRODUCTO/CLIENTE FACTURADO",
    "NO REPORTADO EN CRM",
    "REPORTADO EN CRM QUE NO SE ENCUENTRA EN FACTURACIÓN",
    "ERROR DE REPORTE",
    "ERROR DE REPORTE EN PRESENTACIÓN DE PRODUCTO",
    "ERROR DE REPORTE EN MONTO",
    "DIFERENCIA UM",
    "ERROR NÚMERO FC EN CRM",
    "ERROR NÚMERO FC EN CRM / ERROR DE REPORTE",
]
SEPARADOR = " + "
PENDIENTE = "PENDIENTE DE ANÁLISIS"
SOLO_GESTION = "NO REPORTADO EN CRM"
SOLO_CRM = "REPORTADO EN CRM QUE NO SE ENCUENTRA EN FACTURACIÓN"
