"""Cambios en la lógica de los pasos que cambian resultados.

Un resultado calculado antes de un cambio sigue mostrando la regla vieja hasta que se vuelve a
ejecutar el paso. Con esta lista Testing lo avisa y no deja comparar un resultado viejo contra el
auditor (aparecían como diferencias cosas ya corregidas).

Al cambiar la lógica de un paso hay que sumar acá qué cambió, con la hora UTC de publicación;
tests/regresion_reglas.py lo controla antes de publicar.
"""
from datetime import datetime

# (paso, desde cuándo rige en producción, UTC, qué cambió)
CAMBIOS = [
    (1, datetime(2026, 12, 29, 20, 14), "la moneda mal leída se corrige con ARCA, los remitos quedan afuera, las NC de "
                                        "exportación restan y se suman las percepciones que el ERP trae en dólares"),
    (2, datetime(2026, 12, 30, 6, 4), "las semillas y Carbon Dry Seed son agroquímico NO, y los productos dudosos se deciden por mayoría"),
    (3, datetime(2026, 12, 29, 20, 14), "los rankings y el muestreo incluyen todos los conceptos del ERP"),
    (4, datetime(2026, 12, 29, 0, 54), "las NC van con cantidad negativa y se unen más nombres del ERP con los del CRM"),
]

# Criterios que O&G ya definió: si el auditor hizo otra cosa, no es un problema ni un "criterio a definir".
CRITERIOS_DEFINIDOS = [
    "Las percepciones (IVA, IIBB) se suman en el total de gestión y en el de ARCA.",
    "Los pesos se pasan a dólares con la cotización que usan los auditores, cargada en el sistema; lo que viene en dólares "
    "queda en dólares.",
    "Las liquidaciones entran solo si cruzan con ARCA.",
    "Los rankings de clientes y de productos incluyen todos los conceptos del ERP (diferencias de cambio, fletes, "
    "percepciones, bonificaciones) y suman el total de gestión.",
    "El muestreo de 70 comprobantes sale de todos los conceptos del ERP y se sortea: que los comprobantes elegidos no sean "
    "los mismos que eligió el auditor es lo esperado.",
    "Syngenta SI solo si el producto está en la DH con la misma concentración y versión; un pack con un producto que no es "
    "de Syngenta es Syngenta NO.",
    "Limpiadores de tanque: agroquímico NO. Dash MSO Max: agroquímico y Syngenta SI (el auditor lo cambia a mano si el "
    "distribuidor lo compró a otro proveedor).",
    "Actellic: agroquímico SI, Syngenta NO. Semillas (tratadas o no) y Carbon Dry Seed: agroquímico NO.",
    "Engeo y Engeo S, y Flexstar y Flexstar GT, son productos distintos: facturar uno y reportar el otro es error de "
    "presentación.",
]


def cambios_pendientes(fechas: dict, paso: int) -> list[dict]:
    """Pasos, hasta `paso`, cuyo resultado es anterior a un cambio de reglas: [{paso, cambios}] en orden de ejecución.
    fechas = {paso: cuándo se ejecutó (UTC)}."""
    out = {}
    for p, desde, que in sorted(CAMBIOS, key=lambda c: (c[0], c[1])):
        if p <= paso and fechas.get(p) and fechas[p] < desde:
            out.setdefault(p, []).append(que)
    return [{"paso": p, "cambios": c} for p, c in out.items()]


def aviso_reejecutar(fechas: dict, paso: int) -> dict | None:
    """Si el resultado de `paso` (o de uno anterior, que es su entrada) quedó con reglas viejas: qué cambió y qué pasos
    hay que volver a ejecutar, desde el primero que cambió hasta este."""
    pend = cambios_pendientes(fechas, paso)
    if not pend:
        return None
    return {"pasos": [p for p in range(pend[0]["paso"], paso + 1) if fechas.get(p)], "cambios": pend}
