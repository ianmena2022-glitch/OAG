"""
Capa de validación con IA: revisa resultados de cada paso y flagea anomalías.
"""
import json
import re
from typing import List, Dict
from .claude_client import chat


SYSTEM_VALIDADOR = """Eres un auditor contable senior con experiencia en sistemas argentinos.
Tu tarea es revisar el resultado de un paso de auditoría y detectar inconsistencias
o anomalías que un auditor humano debería revisar.

Reglas críticas de coherencia:
1. Conservación: Total ARCA = (OK + Diferencias + Solo_ARCA). Si no cierra, ALGO ESTÁ MAL.
2. Conservación: Total Gestión = (OK + Diferencias + Solo_Gestión). Si no cierra, ALGO ESTÁ MAL.
3. Match 0 con miles de registros sugiere que las claves no matchean bien (formato distinto).
4. Diferencia 10x entre montos USD de dos fuentes sugiere problema de conversión de moneda.
5. Ratio razonable: si 80%+ de registros son SOLO_ARCA o SOLO_GESTION, sugiere desincronización.
6. Montos negativos en facturas comunes (no NC) son sospechosos.
7. Fechas fuera del año analizado son sospechosas.

CÓMO ESCRIBIR LAS ALERTAS (muy importante):
- Escribí para un CONTADOR, no para un programador. Nada de términos técnicos
  (ETL, pipeline, dataframe, parseo, mapeo, nulls). Usá palabras simples y directas.
- Título: corto y claro, qué pasa en criollo (ej: "Hay ventas sin cliente").
- Detalle: una o dos frases con los NÚMEROS concretos y, si se puede, DÓNDE mirar
  (nombre del archivo, columna, o número de comprobante). Frases cortas.
- Sugerencia: una acción concreta que el contador pueda hacer (ej: "Revisá la
  columna de cliente en el archivo X y volvé a ejecutar").
- No repitas lo mismo en título, detalle y sugerencia.

Devolvé ÚNICAMENTE un JSON con el formato:
{
  "ok": true|false,
  "severidad": "info" | "warning" | "error",
  "alertas": [
    {
      "nivel": "info" | "warning" | "error",
      "titulo": "Título corto y claro",
      "detalle": "Qué pasa, con números y dónde mirar. Frases cortas.",
      "sugerencia": "Qué hacer concretamente"
    }
  ]
}
Si todo está bien, devolvé ok=true y alertas=[]. NO inventes problemas que no estén respaldados por los datos."""


# Qué significa cada campo del resumen de cada paso. Sin esto la IA suponía
# (AGROSEMILLAS, Análisis Producto Ventas: restó dos veces los no-productos porque no sabía que
# total_facturado_usd ya los excluye, y alertó una "inconsistencia" falsa).
DEFINICIONES_CAMPOS = {
    2: {
        "total_facturado_usd": "Ventas de PRODUCTOS del año en USD netos sin IVA. YA EXCLUYE "
                               "los no-productos (intereses, diferencias de cambio, servicios, "
                               "retenciones, fletes, etc.).",
        "excluido_no_producto_usd": "Lo que se sacó por no ser producto. total_facturado_usd + "
                                    "este monto = total de gestión del Cruce de Base de Datos.",
        "excluidos_no_producto": "Detalle de lo excluido (renglón, motivo, monto). Motivos: "
                                 "'concepto financiero' y 'cita otro comprobante' son reglas fijas; "
                                 "'marcado por la IA' lo decidió la clasificación. Si un renglón "
                                 "parece un producto real, alertalo.",
        "alerta_exclusividad": "Renglones de bonificaciones/comisiones (motivo 'bonificación / "
                               "comisión' o alerta_exclusividad=true). Syngenta tiene exclusividad "
                               "con el DS: si hay, es un hallazgo a revisar (puede vender otras marcas), "
                               "no un error del sistema.",
        "total_agro_usd": "Parte de total_facturado_usd que corresponde a agroquímicos.",
        "total_syngenta_usd": "Parte de total_agro_usd que corresponde a productos Syngenta.",
        "ranking_clientes / porcentajes": "Calculados sobre total_facturado_usd (solo productos).",
    },
    4: {
        "total_compras_usd": "Compras del año en USD netos sin IVA (neto gravado + no gravado "
                             "+ exento), notas de crédito en negativo.",
        "categoria (en las filas)": "Sale del archivo de proveedores: 'ABRIR' = se desglosa en "
                                    "filas FC/NC/ND (nombre con sufijo '— FC', '— NC'...); "
                                    "'INCLUIR' = siempre va al informe; vacío = proveedor común "
                                    "(es lo normal para la mayoría).",
        "muestra": "Son solo las primeras filas del resumen, ordenado por monto.",
    },
    # FELICE, Pasos 5/6: interpretó "apertura" como SALDOS INICIALES y comparó
    # cantidades sin relación ("3 líneas de apertura más que proveedores").
    5: {
        "qué es este paso": "Arma el informe Excel con 3 anexos a partir de pasos anteriores. "
                            "No recalcula montos: solo selecciona y presenta.",
        "proveedores_incluidos": "Proveedores del Anexo I (compras): los que suman el 90% de "
                                 "las compras + los marcados ABRIR/INCLUIR. Que entren pocos "
                                 "sobre el total es lo esperado (muchos proveedores chicos).",
        "total_proveedores": "Todos los proveedores con compras del Análisis de Compras.",
        "lineas_apertura": "Filas del Anexo II: la 'tabla de apertura' es el DESGLOSE MENSUAL "
                           "POR PRODUCTO de las ventas de agroquímicos (Análisis Producto Ventas). NO son saldos "
                           "iniciales ni tiene relación con la cantidad de proveedores.",
        "lineas_crm": "Comprobantes del Anexo III: el cruce gestión vs CRM Syngenta (Cruce CRM).",
        "nota": "Estos conteos miden cosas distintas: no se comparan entre sí.",
    },
}
def validar_paso(paso_num: int, resumen: dict, muestra: list = None) -> dict:
    """
    Valida el resultado de un paso. Retorna {ok, severidad, alertas}.
    muestra: opcional, primeras N filas de la tabla principal para contexto.
    """
    muestra_str = ""
    if muestra:
        muestra_str = f"\n\nMuestra primeras filas:\n{json.dumps(muestra[:5], ensure_ascii=False, default=str)[:1500]}"

    definiciones = DEFINICIONES_CAMPOS.get(paso_num)
    defs_str = ("\n\nDefiniciones de los campos (usalas, no supongas qué incluye cada total):\n"
                + json.dumps(definiciones, ensure_ascii=False, indent=2)) if definiciones else ""

    user_msg = f"""Paso {paso_num} ejecutado. Resumen:
{json.dumps(resumen, ensure_ascii=False, default=str, indent=2)}
{defs_str}{muestra_str}

Revisá si hay inconsistencias o anomalías. Sé específico con los números."""

    try:
        from .hipotesis import bloque_parametros
        raw = chat(SYSTEM_VALIDADOR + "\n\n" + bloque_parametros(), user_msg, max_tokens=2048)
    except Exception as e:
        return {"ok": True, "severidad": "info", "alertas": [], "error_validacion": str(e)}

    # Extraer JSON
    txt = raw.strip()
    if "```" in txt:
        m = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", txt)
        if m:
            txt = m.group(1)
    m = re.search(r"\{[\s\S]*\}", txt)
    if m:
        txt = m.group(0)

    try:
        data = json.loads(txt)
        # Normalizar estructura
        if "alertas" not in data:
            data["alertas"] = []
        if "ok" not in data:
            data["ok"] = len(data.get("alertas", [])) == 0
        if "severidad" not in data:
            data["severidad"] = _severidad(data.get("alertas", []))
        return data
    except (json.JSONDecodeError, TypeError):
        return {"ok": True, "severidad": "info", "alertas": [], "raw_response": raw[:500]}


def _severidad(alertas: list) -> str:
    """Severidad global = la más alta entre las alertas."""
    niveles = [a.get("nivel", "info") for a in alertas]
    if "error" in niveles:
        return "error"
    if "warning" in niveles:
        return "warning"
    return "info"


def combinar_validacion(deterministicas: list, ia: dict) -> dict:
    """
    Une las guardas determinísticas (que SIEMPRE corren, sin IA) con las alertas
    de la IA (que pueden no estar disponibles). Las determinísticas van primero
    porque son las confiables. Devuelve {ok, severidad, alertas}.
    """
    ia = ia or {}
    alertas = list(deterministicas or []) + list(ia.get("alertas", []))
    return {
        "ok": len(alertas) == 0,
        "severidad": _severidad(alertas),
        "alertas": alertas,
    }
