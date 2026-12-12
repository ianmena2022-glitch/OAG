"""Justificaciones estándar del Cruce CRM (definiciones de O&G, planilla
"JUSTIFICACIONES CONC CRM - DEFINICION").

Las asigna el cruce con reglas (services/crm_cruce.py). Pueden aplicar varias a
la vez: se unen con SEPARADOR. Lo que cruza sin diferencia (cantidad igual y
monto dentro del 5%) no lleva justificación. La misma lista está en
frontend/src/renderer/lib/tablas.ts (JUSTIFICACIONES_P3).
"""
# Factura en CRM y en gestión, pero el producto facturado no es Syngenta / agroquímico
J_NO_CORRESPONDE_PRODUCTO = "REPORTADO EN CRM NO CORRESPONDE CON PRODUCTO FACTURADO"
# Factura en CRM y en gestión, pero el cliente facturado no es el declarado en CRM
J_NO_CORRESPONDE_CLIENTE = "REPORTADO EN CRM NO CORRESPONDE CON CLIENTE FACTURADO"
# La factura del CRM no está en la bajada de gestión (suelen ser de otros períodos)
SOLO_CRM = "REPORTADO EN CRM QUE NO SE ENCUENTRA EN FACTURACIÓN"
# Cantidad distinta, o producto reportado de otra familia que el facturado
J_REPORTE = "ERROR DE REPORTE"
# Producto reportado de la misma familia que el facturado, otra presentación
J_PRESENTACION = "ERROR DE REPORTE EN PRESENTACIÓN DE PRODUCTO"
# Cantidad igual, monto con diferencia mayor al 5%
J_MONTO = "ERROR DE REPORTE EN MONTO"
# Monto OK (o diferencia menor al 5%) y la cantidad difiere por la unidad de medida
J_UM = "DIFERENCIA UM"
# Error de tipeo en el número de factura, sin diferencia de cantidad ni monto
J_NUMERO = "ERROR NÚMERO FC EN CRM"
# No está reportado en CRM
SOLO_GESTION = "NO REPORTADO EN CRM"
# Monto con diferencia mayor al 5% que desaparece con el tipo de cambio BCRA
J_TC = "DIFERENCIA T/C APLICADO"
# El CUIT del cliente en la factura difiere del reportado en CRM
J_CUIT = "DIFIERE CUIT REPORTADO"

JUSTIFICACIONES_P3 = [
    J_NO_CORRESPONDE_PRODUCTO, J_NO_CORRESPONDE_CLIENTE, SOLO_CRM, J_REPORTE, J_PRESENTACION,
    J_MONTO, J_UM, J_NUMERO, SOLO_GESTION, J_TC, J_CUIT,
]
SEPARADOR = " + "
PENDIENTE = "PENDIENTE DE ANÁLISIS"
