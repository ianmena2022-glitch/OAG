"""
Cruce de Base de Datos
Compara bajada de gestión vs comprobantes emitidos (ARCA).
Salida: conciliación por comprobante con diferencias.
"""
import os
import re
from collections import defaultdict
from datetime import date
from functools import lru_cache
import pandas as pd
import numpy as np

from ..ai.smart_parser import parsear_excel
from ..core.config import settings
from ..core.progreso import etapa
from ..core.tabla import escribir_excel, filas

# Tipos de comprobante reconocidos
TIPOS_FC = {"FC", "FACTURA", "FAC", "F"}
TIPOS_NC = {"NC", "NOTA DE CREDITO", "NOTA DE CRÉDITO", "NCD", "N/C"}
TIPOS_ND = {"ND", "NOTA DE DEBITO", "NOTA DE DÉBITO", "NDD", "N/D"}
# Remitos / movimientos internos (CRM Syngenta los usa para trackear entregas
# de mercadería). NO son facturas → no se cruzan con la facturación del
# distribuidor en Cruce CRM.
TIPOS_RM = {"RM", "REMITO", "REMITOS", "REM", "R"}


# ── Detección de conceptos que NO son productos ──────────────────────────────
# Líneas de NC/ND/FC que no corresponden a un producto vendido (diferencias de
# cambio, intereses, ajustes, servicios…). Inflarían los rankings, la tabla de
# apertura y generarían faltantes falsos en el cruce con CRM.
#
# Tres capas, de la más barata a la más general (no depende de cómo escriba
# cada ERP el concepto):
#   1. RAÍCES de palabras financieras/contables (no frases exactas de un caso).
#   2. FORMA del texto: un renglón que cita otro comprobante ("0009-00002501")
#      o que habla de tipo de cambio ("T/C", "TC") es un ajuste sobre otra
#      factura, no un producto.
#   3. IA del Análisis Producto Ventas: al clasificar cada artículo decide también si es un
#      producto o un concepto. Lo que marca como concepto se guarda por
#      expediente y el Cruce CRM lo usa vía `conceptos_extra`.

# Capa 1 — raíces (se buscan como comienzo de palabra, así "COTIZ" cubre
# COTIZACION/COTIZACIÓN/COTIZ. y "CAMBIARI" cubre CAMBIARIA/CAMBIARIO).
# Ojo con palabras que también nombran mercadería (probado contra un
# distribuidor de ferretería): "LLAVE AJUSTABLE" y "VÁLVULA DE RETENCIÓN" son
# productos → AJUSTE va como palabra entera y RETENCION/PERCEPCION quedan
# para la IA (capa 3), que entiende el contexto.
_RAICES_NO_PRODUCTO = (
    "AJUSTES?(?![A-Z])",
    "INTERES",         # INTERES(ES) POR FINANCIACION
    "RECARGO",
    "REINTEGR",
    "FINANCI",         # FINANCIACION, FINANCIERO, GASTOS FINANCIEROS
    "COTIZ",           # DIFERENCIA DE COTIZACIÓN, A COTIZ.
    "CAMBIARI",        # DIFERENCIA CAMBIARIA
    "BONIFIC",
    "COMISION",
    "FLETE",
    "GASTO",
    "REDONDEO",
    "SERVICIO",
    "HONORARIO",
    "PUNITORI",        # INTERESES PUNITORIOS
    "MORA(?![A-Z])",  # MORA como palabra, no MORADO
    "REFACTUR",
    "ANULAC",          # ANULACION DE FACTURA
    "DESCUENTO",
    "REBATE",
    "RAPPEL",
    "INCENTIV",
)

# Conceptos de acuerdos comerciales (bonificaciones, comisiones, rebates...).
# Syngenta tiene exclusividad con los DS: si el DS cobra/otorga estos
# conceptos puede estar trabajando con otras marcas → el Análisis Producto Ventas alerta.
MOTIVO_COMERCIAL = "bonificación / comisión"
_RE_COMERCIAL = re.compile(
    r"(?<![A-Z])(?:BONIF|COMISI|REBATE|RAPPEL|INCENTIV|PREMIO\s+(?:POR|COMERCIAL|DE\s+VENTA)"
    r"|ACUERDO\s+COMERCIAL|PLAN\s+COMERCIAL|APORTE\s+(?:COMERCIAL|DE\s+MARKETING))"
)


# Descuentos del DS a SUS clientes: no hablan de acuerdos con otras marcas.
#   - pronto pago / pago contado
#   - bonificación por calidad de grano: menciona toneladas o kilos ("43.24TN",
#     "30200 KG") — es el ajuste por calidad del cereal recibido en canje.
_RE_DESCUENTO_CLIENTE = re.compile(
    r"(?<![A-Z])(?:PRONTO\s+PAGO|PAGO\s+(?:CONTADO|ANTICIPADO)|CONTADO(?![A-Z])"
    r"|\d\s*(?:TN|TNS|TON|TONS|KG|KGS|KILOS)(?![A-Z])"
    r"|BANCARI|BCRIO|BANCO|TARJETA)"   # comisiones bancarias o de tarjeta
)


def es_concepto_comercial(articulo) -> bool:
    """True si el renglón es una bonificación/comisión o similar. TODOS se
    marcan: no se descarta información (ver `nota_concepto_comercial`)."""
    return bool(_RE_COMERCIAL.search(_texto_articulo(articulo)))


def nota_concepto_comercial(articulo) -> str:
    """Aclaración para el auditor (no oculta nada): si el texto sugiere un
    descuento del DS a su cliente o un gasto bancario, lo dice."""
    a = _texto_articulo(articulo)
    if _RE_COMERCIAL.search(a) and _RE_DESCUENTO_CLIENTE.search(a):
        return "parece descuento a cliente o gasto bancario"
    return ""
_RE_RAIZ_NO_PRODUCTO = re.compile(
    r"(?<![A-Z])(?:" + "|".join(_RAICES_NO_PRODUCTO) + r")"
)
# Frases de diferencia de cambio que no se arman con una sola raíz.
_RE_DIF_CAMBIO = re.compile(
    r"(?<![A-Z])(?:DIF(?:ERENCIA)?\.?|AJ\.?)\s*(?:DE\s+|X\s+|POR\s+)?"
    r"(?:CAMBIO|T\.?\s*/?\s*C\.?(?![A-Z])|COT\.?)"
)
# Capa 2 — forma: cita a otro comprobante (tipo de comprobante + PV-NÚMERO de
# 8 dígitos: "FC 0003-00001234", "S/FACT A 0001-00000045", "RCD 0001-00012725",
# "ND 0003A00000086", "FC 0202 00093875") o a un tipo de cambio ("A COT. 963,50", "T/C 1050", "TC:1.452,0").
# Exige el tipo de comprobante delante: un código de pieza "0802-12200021"
# tiene la misma forma numérica y es un producto.
_RE_CITA_COMPROBANTE = re.compile(
    r"(?<![A-Z])(?:F(?:AC?T?|V[A-Z]?\d*)|FC|N\s*/?\s*[CD]|RC[A-Z]?|REC|COMP)\.?\s*"
    r"(?:[ABCEM]\s+)?\d{4,5}(?:\s*[-A-Z]\s*|\s+)\d{8}(?!\d)"
)
_RE_TIPO_CAMBIO = re.compile(r"(?<![A-Z])(?:T\s*/\s*C\s*:?|TC\s*:|COT\.)\s*\$?\s*\d")


def _texto_articulo(articulo) -> str:
    if articulo is None:
        return ""
    try:
        if isinstance(articulo, float) and pd.isna(articulo):
            return ""
    except Exception:
        pass
    a = str(articulo).upper().strip()
    return "" if a in ("NAN", "NONE", "NULL") else a


def motivo_no_producto(articulo, conceptos_extra=None) -> str:
    """
    Devuelve por qué un artículo NO es un producto ('' si es producto):
    'concepto financiero', 'cita otro comprobante', 'marcado por la IA'.
    """
    a = _texto_articulo(articulo)
    if not a:
        return ""
    if _RE_COMERCIAL.search(a):
        return MOTIVO_COMERCIAL
    if conceptos_extra and a in conceptos_extra:
        return "marcado por la IA"
    if _RE_RAIZ_NO_PRODUCTO.search(a) or _RE_DIF_CAMBIO.search(a):
        return "concepto financiero"
    if _RE_CITA_COMPROBANTE.search(a) or _RE_TIPO_CAMBIO.search(a):
        return "cita otro comprobante"
    return ""


# Renglones cuyo texto solo dice que FALTA la descripción. No se sabe qué se
# vendió → nunca pueden excluirse como "concepto" (FELICE: la IA excluyó
# USD 907 mil de "SIN DESCRIPCIÓN", que eran ventas sin detalle de artículo).
_RE_SIN_DESCRIPCION = re.compile(
    r"^\W*(?:SIN\s+(?:DESCRIPCI|DETALLE|SELECCI|ARTIC|ART|NOMBRE|DATOS)\S*\s*\W*$"
    r"|S\s*/\s*[DN]\W*$|N\s*/\s*[AD]\W*$|VARIOS\W*$|OTROS\W*$|[-.\s_*]*$)"
)


def es_sin_descripcion(articulo) -> bool:
    """True si el artículo está vacío o solo indica que no tiene descripción."""
    a = _texto_articulo(articulo)
    return not a or bool(_RE_SIN_DESCRIPCION.match(a))


def es_articulo_no_producto(articulo, conceptos_extra=None) -> bool:
    """
    True si el texto del artículo es un ajuste financiero/contable y no un
    producto. `conceptos_extra`: set de artículos (en MAYÚSCULAS) que la IA
    del Análisis Producto Ventas marcó como concepto. Tolerante a None/NaN.
    """
    return bool(motivo_no_producto(articulo, conceptos_extra))


# Archivo por expediente donde el Análisis Producto Ventas deja los conceptos detectados por IA.
CONCEPTOS_IA_ARCHIVO = "conceptos_no_producto.json"


def cargar_conceptos_ia(upload_dir: str) -> set:
    """Lee los artículos que la IA del Análisis Producto Ventas marcó como no-producto."""
    import json
    path = os.path.join(upload_dir, CONCEPTOS_IA_ARCHIVO)
    try:
        with open(path, encoding="utf-8") as f:
            return {str(x).upper().strip() for x in json.load(f)}
    except (OSError, ValueError):
        return set()


def guardar_conceptos_ia(upload_dir: str, conceptos) -> None:
    import json
    os.makedirs(upload_dir, exist_ok=True)
    with open(os.path.join(upload_dir, CONCEPTOS_IA_ARCHIVO), "w", encoding="utf-8") as f:
        json.dump(sorted({str(x).upper().strip() for x in conceptos}), f, ensure_ascii=False)


# Códigos numéricos AFIP/ARCA → tipo estándar
CODIGOS_ARCA = {
    # Notas de Crédito (todos los tipos)
    3: "NC", 8: "NC", 13: "NC", 53: "NC",
    203: "NC", 208: "NC", 213: "NC",
    # Notas de Débito
    2: "ND", 7: "ND", 12: "ND", 52: "ND",
    202: "ND", 207: "ND", 212: "ND",
    # Exportación: sin esto la nota de crédito (21) se sumaba como factura
    19: "FC", 20: "ND", 21: "NC",
    # Otros comprobantes (RG 1415), liquidaciones y tiques
    37: "ND", 38: "NC", 90: "NC",
    43: "NC", 44: "NC", 48: "NC", 45: "ND", 46: "ND", 47: "ND",
    110: "NC", 112: "NC", 113: "NC", 114: "NC", 119: "NC",
    115: "ND", 116: "ND", 117: "ND", 120: "ND",
    # Facturas (1, 6, 11, 51, 201, 206, 211 y resto)
    1: "FC", 6: "FC", 11: "FC", 51: "FC",
    201: "FC", 206: "FC", 211: "FC",
}


# Letra del comprobante según el código ARCA. Las Facturas A y B llevan
# numeración INDEPENDIENTE: en un mismo punto de venta puede existir la
# FC A 0030-00000017 y la FC B 0030-00000017 (caso LUJAN). Sin la letra el
# cruce las emparejaba entre sí.
LETRA_ARCA = {
    1: "A", 2: "A", 3: "A", 4: "A", 5: "A",
    6: "B", 7: "B", 8: "B", 9: "B", 10: "B",
    11: "C", 12: "C", 13: "C", 15: "C",
    19: "E", 20: "E", 21: "E",
    51: "M", 52: "M", 53: "M",
    201: "A", 202: "A", 203: "A",
    206: "B", 207: "B", 208: "B",
    211: "C", 212: "C", 213: "C",
}
_LETRA_FINAL_RE = re.compile(r"(?:^|[\s\-])([ABCEM])\s*$")
_LETRA_EN_NUMERO_RE = re.compile(r"^\s*[A-Za-z/.]+\s+([ABCEM])\s+\d")


def letra_arca(codigo) -> str:
    """Letra (A/B/C/E/M) a partir del código de tipo de ARCA; "" si no se sabe."""
    try:
        return LETRA_ARCA.get(int(float(str(codigo).strip())), "")
    except (ValueError, TypeError):
        m = _LETRA_FINAL_RE.search(str(codigo or "").strip().upper())
        return m.group(1) if m else ""


def letra_gestion(tipo_raw=None, numero_raw=None) -> str:
    """
    Letra desde el tipo del ERP ("Factura B", "AR Nota de Crédito A") o desde
    el número combinado ("FC A 3-395"). "" si el ERP no la informa: en ese
    caso el cruce compara sin letra, como siempre.
    """
    for valor, patron in ((tipo_raw, _LETRA_FINAL_RE), (numero_raw, _LETRA_EN_NUMERO_RE)):
        if valor is None or (isinstance(valor, float) and pd.isna(valor)):
            continue
        txt = str(valor).strip().upper() if patron is _LETRA_FINAL_RE else str(valor)
        m = patron.search(txt)
        if m:
            return m.group(1).upper()
    return ""


def clave_comprobante(tipo: str, letra: str, numero: str) -> str:
    """Clave interna del comprobante: "FCA-00030-00000017" (o "FC-..." sin letra)."""
    return f"{tipo}{letra or ''}-{numero}"


def _completar_cuit_desde_arca(gestion: list, arca: list) -> int:
    """El ERP sin CUIT de cliente (algunos lo dan aparte) se completa con el que informa ARCA para
    el mismo comprobante. Si el ERP no informa la letra, vale si todas las letras de ese número
    son del mismo cliente. Devuelve cuántos renglones completó."""
    por_key, sin_letra = {}, {}
    for r in arca:
        if r.get("cuit_cliente"):
            por_key[r["key"]] = r["cuit_cliente"]
            sin_letra.setdefault((r["tipo"], r["numero"]), set()).add(r["cuit_cliente"])
    completados = 0
    for r in gestion:
        actual = str(r.get("cuit_cliente") or "").strip()
        if actual and actual.lower() != "nan":
            continue
        cuit = por_key.get(r.get("key"))
        if not cuit and r.get("key") == clave_comprobante(r.get("tipo"), "", r.get("numero")):
            posibles = sin_letra.get((r.get("tipo"), r.get("numero"))) or set()
            cuit = next(iter(posibles)) if len(posibles) == 1 else None
        if cuit:
            r["cuit_cliente"] = cuit
            completados += 1
    return completados


def normalizar_tipo_comprobante(tipo) -> str:
    if tipo is None or (isinstance(tipo, float) and pd.isna(tipo)):
        return "FC"
    # Primero intentar como código numérico AFIP/ARCA
    try:
        codigo = int(float(str(tipo).strip()))
        if codigo in CODIGOS_ARCA:
            return CODIGOS_ARCA[codigo]
    except (ValueError, TypeError):
        pass
    # Fallback: match por texto. Orden importante: chequear RM ANTES que FC
    # porque el texto "R" podria estar contenido en "FC" via "RA" o algo.
    tipo_upper = str(tipo).upper().strip()
    if tipo_upper in TIPOS_RM or any(t == tipo_upper for t in TIPOS_RM):
        return "RM"
    if any(t in tipo_upper for t in TIPOS_NC):
        return "NC"
    if any(t in tipo_upper for t in TIPOS_ND):
        return "ND"
    return "FC"


_FECHA_ISO_RE = re.compile(r"^\s*\d{4}[-/]\d{1,2}[-/]\d{1,2}")


def parse_fecha(valor):
    """
    Fecha → pd.Timestamp (NaT si no se puede). Formato argentino por defecto:
      - "09/01/2025", "9-1-2025"        → 9 de enero (día primero)
      - "2025-01-09", "2025-01-09 00:00" → ISO (año primero)
      - Timestamp/datetime               → sin cambios
    pd.to_datetime a secas lee "09/01/2025" como 1 de septiembre (formato
    EE.UU.), y con dayfirst=True rompe las ISO ("2025-01-09" → 1/9). Por eso
    se decide según el formato del texto.
    """
    if valor is None:
        return pd.NaT
    if isinstance(valor, (pd.Timestamp, date)):
        return pd.Timestamp(valor)
    if isinstance(valor, float) and pd.isna(valor):
        return pd.NaT
    txt = str(valor).strip()
    if not txt:
        return pd.NaT
    return _parse_fecha_texto(txt)


@lru_cache(maxsize=50_000)
def _parse_fecha_texto(txt: str):
    # Con memoria: una planilla repite las mismas fechas en miles de renglones
    es_iso = bool(_FECHA_ISO_RE.match(txt))
    return pd.to_datetime(txt, errors="coerce", dayfirst=not es_iso, yearfirst=es_iso)


def parse_fechas(serie: pd.Series) -> pd.Series:
    """parse_fecha aplicado a una Serie (devuelve dtype datetime64)."""
    return pd.to_datetime(serie.map(parse_fecha), errors="coerce")


# Abreviaturas de comprobantes MiPyME (Factura de Crédito Electrónica) que
# usan algunos ERP. Verificado contra ARCA en AGROSEMILLAS 2025:
# "CR A 3-22" = código 201 (FCE A), "CD A 3-1" = código 202 (ND FCE A).
_ABREV_FCE = {"FCE": "FC", "CR": "FC", "CD": "ND", "NCE": "NC", "NDE": "ND"}
_PREFIJO_TIPO_RE = re.compile(r"^\s*([A-Za-z][A-Za-z/.]*)")


def tipo_desde_comprobante(texto) -> str | None:
    """
    Para ERPs que exportan tipo y número en una sola columna ("FC A 3-395",
    "NC A 3-51", "CR A 3-22"): devuelve FC/NC/ND/RM según el prefijo, o None
    si el valor no empieza con letras.
    """
    if texto is None or (isinstance(texto, float) and pd.isna(texto)):
        return None
    m = _PREFIJO_TIPO_RE.match(str(texto))
    if not m:
        return None
    prefijo = m.group(1).upper().rstrip(".")
    if prefijo in _ABREV_FCE:
        return _ABREV_FCE[prefijo]
    return normalizar_tipo_comprobante(prefijo)


def normalizar_numero_comprobante(valor_combinado=None, pv=None, num=None) -> str:
    """
    Normaliza al formato PPPPP-NNNNNNNN (5 dígitos PV, 8 dígitos número).
    Acepta:
      - pv y num por separado
      - string "0002-00001063"
      - string "200001063" (los últimos 8 dígitos son NUM, el resto PV)
      - string "1063"
    Esto unifica el formato entre Gestión y ARCA para que matcheen.
    """
    def _digits(s):
        return ''.join(c for c in str(s or '') if c.isdigit())

    if pv is not None or num is not None:
        pv_d = _digits(pv) or "0"
        num_d = _digits(num) or "0"
        return f"{pv_d.zfill(5)}-{num_d.zfill(8)}"

    s = str(valor_combinado or '').strip()
    if '-' in s:
        parts = s.split('-')
        if len(parts) == 2:
            pv_d = _digits(parts[0]) or "0"
            num_d = _digits(parts[1]) or "0"
            return f"{pv_d.zfill(5)}-{num_d.zfill(8)}"

    digits = _digits(s)
    if len(digits) > 8:
        num_d = digits[-8:]
        pv_d = digits[:-8]
        return f"{pv_d.zfill(5)}-{num_d.zfill(8)}"
    return f"00000-{digits.zfill(8)}"


def obtener_tipo_cambio_fecha(tc_map: dict, fecha: date, moneda: str) -> float:
    """Retorna el tipo de cambio para una fecha dada. Si no existe exacto, usa el más cercano anterior.
    Retorna 0 si no se puede determinar (importante: NUNCA retornar 1.0 para ARS porque infla los totales).
    """
    if str(moneda).upper() in ("USD", "U$S", "DOLAR", "DÓLAR", "DOL"):
        return 1.0

    if not tc_map:
        return 0  # Sin datos → no inventar

    fecha_str = fecha.strftime("%Y-%m-%d") if hasattr(fecha, "strftime") else str(fecha)

    if fecha_str in tc_map:
        return tc_map[fecha_str]

    # Buscar fecha más cercana anterior
    fechas_disponibles = sorted(tc_map.keys())
    anterior = None
    for f in fechas_disponibles:
        if f <= fecha_str:
            anterior = f
        else:
            break

    if anterior:
        return tc_map[anterior]

    # Usar primera disponible como fallback (la más antigua)
    if fechas_disponibles:
        return tc_map[fechas_disponibles[0]]

    return 0  # NUNCA 1.0 — eso inflaba los totales x10


TC_SCHEMA = {
    "fecha": ["fecha", "date", "dia", "día", "fec"],
    "cotizacion": ["cotizacion", "cotización", "cambio", "tc", "t/c", "dolar", "dólar",
                   "usd", "valor", "precio", "venta", "tipo de cambio"],
}

ARCA_SCHEMA = {
    "tipo_comprobante": ["tipo de comprobante", "tipo comprobante", "tipo"],
    "punto_venta": ["punto de venta", "pto. vta", "pto vta", "pto venta", "pv"],
    "numero_comprobante": [
        # Específicos de ARCA — van primero para ganar ante keywords genéricos
        "número desde", "numero desde", "nro desde",
        "desde",           # captura "NÃºmero Desde" con encoding roto (→ "namero desde")
        "nro comprobante", "nro. comprobante", "número comprobante",
        "comprobante", "factura", "número", "numero", "nro",
    ],
    "fecha": ["fecha de emisión", "fecha emisión", "fecha emision",
              "fecha comprobante", "fecha"],
    "moneda": ["moneda", "mon"],
    "tipo_cambio": ["tipo de cambio", "t/c", "tc", "cambio"],
    # Keywords ordenados de más a menos específico: primero buscar la columna
    # TOTAL del neto (suma de todos los tramos de IVA), no la columna parcial.
    # "neto gravado total" NO es substring de "imp. neto gravado" → no hay falso positivo.
    "monto_neto": [
        "total neto gravado",   # formato nuevo de ARCA (CSV 2025+): una columna por alícuota + el total
        "neto gravado total", "imp. neto gravado total", "importe neto gravado total",
        "gravado total",
        "neto gravado", "imp. neto gravado", "importe neto gravado",
        "importe neto", "neto", "gravado", "base imponible",
    ],
    "monto_total": ["importe total", "imp. total", "imp total", "total"],
    # CUIT del cliente (receptor): completa el CUIT cuando la bajada del DS no lo trae
    "cuit_cliente": ["nro. doc. comprador", "nro doc comprador", "doc. comprador",   # formato nuevo de ARCA
                     "nro. doc. receptor", "nro doc receptor", "nro. doc receptor",
                     "número doc. receptor", "numero doc receptor", "doc. receptor",
                     "cuit receptor", "cuit"],
}

ARCA_EXCLUSIONES = {
    "cuit_cliente": ["tipo", "denominacion", "denominación"],
    # No queremos que estos campos se confundan con datos del receptor
    "numero_comprobante": [
        "cuit", "receptor", "comprador", "doc receptor", "denominacion", "denominación",
        "tipo",   # evitar que "Tipo de Comprobante" se mapee como número
        "hasta",  # evitar "Número Hasta" — solo queremos "Número Desde"
    ],
    "tipo_comprobante": ["cuit", "receptor", "doc receptor", "doc. receptor"],
    "punto_venta": ["cuit", "receptor"],
    "fecha": ["vencimiento", "vto"],
}

# ── Schema Gestión ERP (altamente heterogéneo) ─────────────────────────────────
# Cubre sistemas: Tango/Restô, SAP B1, Dynamics, Bejerman, Evolution,
# Sap Hana, Oracle, Odoo, Flexxus y exportaciones ad-hoc de distribuidores.
GESTION_SCHEMA = {
    "fecha": [
        "fecha comprobante", "fecha de comprobante", "fecha emision", "fecha emisión",
        "fecha de emision", "fecha de emisión", "fecha factura", "fecha fc",
        "fecha doc", "fecha documento", "fecha operacion", "fecha operación",
        "fecha venta", "fecha movimiento", "emision", "emisión", "fecha", "fec comp", "fec. comp",
        "fec comprobante", "fec. comprobante", "date", "fec", "fecha registro",
    ],
    "articulo": [
        "descripcion articulo", "descripción artículo", "descripcion de articulo",
        "descripcion del articulo", "desc articulo", "desc. articulo",
        "nombre articulo", "nombre del articulo", "nombre de articulo",
        "descripcion producto", "descripción producto", "nombre producto",
        "desc producto", "desc. producto", "detalle articulo", "detalle producto",
        "denominacion articulo", "denominación artículo", "denominacion producto",
        "artículo", "articulo", "producto",
        "descripcion", "descripción", "detalle", "concepto", "item",
        "description", "product",
    ],
    "tipo_comprobante": [
        "tipo de comprobante", "tipo comprobante", "tipo documento", "tipo doc",
        "tipo de documento", "clase comprobante", "clase de comprobante",
        "tcomp", "t comp", "t. comp", "tipo", "clase", "cod tipo",
        "código tipo", "letra comprobante", "letra", "tipo fc",
        "tipo de factura", "descripcion tipo",
    ],
    "punto_venta": [
        "punto de venta", "pto. de venta", "pto de venta", "pto venta",
        "pto. venta", "pto vta", "pto. vta", "punto venta",
        "p.v.", "p. v.", "pv", "sucursal", "suc.", "suc",
        "local", "sede", "punto emision", "punto de emisión",
    ],
    "numero_comprobante": [
        "numero comprobante", "número comprobante", "nro. comprobante",
        "nro comprobante", "número de comprobante", "numero de comprobante",
        "nro factura", "numero factura", "número factura",
        "nro. factura", "número de factura", "numero de factura",
        "nro.", "nro", "numero", "número", "num", "num.",
        "comprobante nro", "comprobante número", "id comprobante",
        "doc nro", "nro doc", "numero doc", "número doc",
        "documento", "id doc", "numero de documento",
        "fc nro", "nro fc", "fact nro", "nro fact",
        # Último recurso: columna llamada solo "Comprobante" que trae tipo +
        # número juntos (ej. "FC A 3-395"). Las exclusiones evitan que tome
        # "Tipo de comprobante" o "Comprobante asociado".
        "nro cbte", "numero cbte", "número cbte", "cbte",
        "comprobante",
    ],
    "cliente": [
        "razon social", "razón social", "comprador", "nombre cliente", "cliente",
        "denominacion cliente", "denominación cliente", "denominacion",
        "denominación", "nombre receptor", "receptor", "nombre",
        "empresa cliente", "rs cliente", "rs", "nombre rs",
        "nombre empresa", "empresa", "comprador", "nombre comprador",
        "tercero",
    ],
    "cuit_cliente": [
        "cuit cliente", "cuit del cliente", "cuit receptor", "cuit comprador",
        "cuit cdor", "cuit cdor.", "cuit", "cuil", "cuit/cuil", "nro cuit", "número cuit",
        "documento receptor", "doc. receptor", "nro doc receptor",
        "cuit_cliente", "id fiscal", "rut", "identificacion fiscal",
    ],
    "moneda": [
        "moneda", "divisa", "currency", "tipo moneda", "cod moneda",
        "código moneda", "mon", "moneda comprobante", "divisa comprobante",
    ],
    "tipo_cambio": [
        "tipo de cambio", "tipo cambio", "cotizacion", "cotización",
        "cotiz", "tc", "t/c", "cambio", "valor dolar", "dolar",
        "dólar", "tc comprobante", "tipo cambio comprobante",
        "cotizacion dolar", "cotización dólar",
    ],
    "monto_total": [
        "importe total", "total comprobante", "total con iva", "total c/iva",
        "total general", "total factura", "monto total", "valor total",
        "total bruto", "importe bruto", "imp. total", "imp total",
        "total c/ iva", "neto mas iva", "neto + iva",
        "monto", "importe", "total",
    ],
    "monto_neto": [
        # Importe por RENGLÓN primero: en reportes por renglón, las columnas
        # "total factura"/"subtotal cbte" repiten el total en cada línea.
        "linea pesificado", "línea pesificado", "linea en pesos",
        "importe linea", "importe de linea", "importe línea",
        "total por linea", "total por línea", "total linea", "total línea",
        "importe neto gravado", "neto gravado", "importe neto",
        "monto neto", "base imponible", "subtotal", "gravado",
        "neto sin iva", "importe sin iva", "sin iva",
        "neto", "imp neto", "base", "importe base",
        "neto+nograv", "neto + nograv", "neto+no grav",
        "s/iva", "s.iva", "s/ iva", "total s/iva", "tot.s.iva",
    ],
    # Columna explícita en USD (algunos ERP exportan total ARS y total USD por separado)
    "monto_total_usd": [
        "total u$s", "total usd", "total dolares", "total dólares",
        "total en dolares", "total en dólares", "importe usd", "importe u$s",
        "monto usd", "monto dólares", "usd", "u$s", "dolares total",
        "dólares total", "total dol", "imp usd", "total $u",
    ],
    # Cantidad/unidades por línea — usado en Cruce CRM para cruzar con CRM
    "cantidad": [
        "cantidad", "cant.", "cant", "qty", "unidades", "vol",
        "volumen", "kilos", "kg", "litros", "lts",
    ],
    # Comprobante asociado: ERPs argentinos rellenan esto en NC/ND que ajustan
    # una FC original. Si la NC/ND no está en ARCA PERO el comprobante asociado
    # sí, es muy probable que sea un movimiento interno (no se reporta a ARCA).
    "comprobante_asociado": [
        "comprobante asociado", "comprob. asociado", "comp asociado",
        "comp. asociado", "fc asociada", "factura asociada",
        "asociado", "comprobante origen", "comp origen",
    ],
}

GESTION_EXCLUSIONES = {
    # El número de comprobante NO debe confundirse con CUIT ni nombre de cliente
    "numero_comprobante": [
        "cuit", "cuil", "receptor", "comprador", "doc receptor",
        "denominacion", "denominación", "nombre", "cliente", "razon",
        "tipo", "clase", "letra", "asociado", "origen",
        "generador", "interno", "int", "ref", "contrato", "lote",
        "serie", "articulo", "artículo",
    ],
    # El total CON IVA no debe tomar una columna "sin IVA"
    "monto_total": ["s/iva", "s.iva", "sin iva", "s/ iva", "linea", "línea"],
    # El neto por renglón no debe tomar el subtotal del comprobante entero
    # (se repite en cada renglón y multiplicaría el monto)
    "monto_neto": ["cbte", "comprobante"],
    # Cliente = comprador: no mails/teléfonos ni datos del vendedor
    "cliente": ["mail", "tel", "vendedor", "vdor", "cod.", "codigo", "código"],
    "cuit_cliente": ["vendedor", "vdor"],
    # tipo_cambio NO debe confundirse con tipo de comprobante
    "tipo_cambio": [
        "tipo comprobante", "tipo doc", "tcomp", "tipo de comprobante",
        "clase", "letra",
    ],
    # punto_venta NO debe confundirse con cuit, moneda, etc.
    "punto_venta": ["cuit", "cuil", "tipo", "moneda", "divisa", "cliente"],
    # fecha del comprobante, no de vencimiento
    "fecha": ["vencimiento", "vto", "venc", "pago", "cobro",
              "elab", "entrega", "proceso"],
    # articulo NO debe confundirse con cliente, CUIT, número de comprobante, fechas, montos
    # NI con "Código de Artículo" (que tiene un número, no la descripción).
    # Si el ERP exporta tanto "Código de Artículo" como "Detalle/Categoría",
    # queremos elegir la descripción, no el código.
    "articulo": [
        "cliente", "razon", "receptor", "comprador",
        "cuit", "cuil", "nro", "numero", "número", "comprobante",
        "tipo", "fecha", "moneda", "total", "importe", "monto",
        "subtotal", "iva", "impuesto",
        # Excluir columnas de código de artículo (numéricas) — preferimos
        # siempre la descripción/nombre del producto.
        "código", "codigo", "cod ", "cod.",
    ],
}


def leer_tipos_cambio(path: str | None = None, db=None) -> dict:
    """
    Lee tipos de cambio. Retorna {fecha_str: cotizacion}.

    Fuente:
    - Si se pasa `db`: lee desde el maestro global (TipoCambioMaestro). Esta es
      la fuente PRINCIPAL desde que los TC se gestionan en Administración.
    - Si se pasa `path` (legacy / fallback): parsea un archivo Excel.

    Si no hay datos en ningún lado, retorna un dict vacío y los pasos detectarán
    "sin_tc" para cada comprobante (queda en USD 0 hasta cargar TC).
    """
    if db is not None:
        from ..models.expediente import TipoCambioMaestro
        tc_map = {}
        items = db.query(TipoCambioMaestro).filter(TipoCambioMaestro.is_active == True).all()
        for it in items:
            if it.fecha and it.cotizacion_usd and it.cotizacion_usd > 0:
                tc_map[it.fecha.strftime("%Y-%m-%d")] = float(it.cotizacion_usd)
        print(f"[TC] fuente=maestro_db fechas={len(tc_map)}")
        return tc_map

    if not path:
        print("[TC] sin path ni db — retornando dict vacío")
        return {}

    resultado = parsear_excel(
        path=path,
        task_id="tipos_cambio",
        schema=TC_SCHEMA,
        columnas_criticas=["fecha", "cotizacion"],
    )
    df = resultado["df"]
    mapping = resultado["mapping"]
    col_fecha = mapping.get("fecha") or df.columns[0]
    col_tc = mapping.get("cotizacion") or (df.columns[1] if len(df.columns) > 1 else df.columns[0])

    print(f"[TC] fuente=archivo método={resultado['metodo']} conf={resultado['confianza']:.2f} "
          f"fecha={col_fecha} tc={col_tc} warnings={resultado['warnings']}")

    tc_map = {}
    for row in filas(df):
        try:
            fecha = parse_fecha(row[col_fecha])
            tc = normalizar_monto(row[col_tc])
            if tc <= 0:
                continue
            tc_map[fecha.strftime("%Y-%m-%d")] = tc
        except (ValueError, TypeError):
            continue
    return tc_map


def leer_bajada_gestion(path: str):
    """
    Lee bajada de gestión (formato altamente variable — distintos ERP por DS).
    Usa smart_parser con IA + extended thinking para detectar columnas.
    Retorna (df_raw, mapping, info_parser).
    Las columnas críticas incluyen monto_total_usd como alternativa a monto_total.
    """
    resultado = parsear_excel(
        path=path,
        task_id="bajada_gestion",
        schema=GESTION_SCHEMA,
        excluir_si_contiene=GESTION_EXCLUSIONES,
        columnas_criticas=["fecha", "numero_comprobante"],  # monto_total es opcional si hay monto_total_usd
    )
    print(f"[GESTION] método={resultado['metodo']} conf={resultado['confianza']:.2f} "
          f"mapping={resultado['mapping']} warnings={resultado['warnings']}")
    return resultado["df"], resultado["mapping"], resultado


def leer_comprobantes_emitidos_arca(path: str):
    """
    Lee archivo de comprobantes emitidos de ARCA usando smart_parser.
    Retorna (df, mapping, info_parser).
    """
    resultado = parsear_excel(
        path=path,
        task_id="arca_emitidos",
        schema=ARCA_SCHEMA,
        excluir_si_contiene=ARCA_EXCLUSIONES,
        columnas_criticas=["tipo_comprobante", "numero_comprobante", "fecha", "monto_total"],
    )
    print(f"[ARCA] método={resultado['metodo']} conf={resultado['confianza']:.2f} "
          f"mapping={resultado['mapping']} warnings={resultado['warnings']}")
    return resultado["df"], resultado["mapping"], resultado


def normalizar_monto(valor) -> float:
    """
    Normalización inteligente de montos monetarios.

    Detecta automáticamente el formato:
    - Argentino  (punto=miles, coma=decimal): 1.234,56  → 1234.56
    - Internacional (coma=miles, punto=decimal): 1,234.56 → 1234.56
    - Sin separadores:  1234.56 o 1234,56  →  1234.56
    - Negativos: -1234.56 o (1234.56)  →  -1234.56
    - Símbolos de moneda eliminados: $, U$S, USD, ARS

    Para un solo punto con exactamente 3 dígitos tras él y ≤3 dígitos antes
    (ej: 1.234, 12.345) se trata como separador de miles (formato argentino).
    Cualquier otro único punto se trata como decimal (ej: 1234.56, 0.50).
    """
    if valor is None:
        return 0.0
    if isinstance(valor, (int, float)):
        v = float(valor)
        return 0.0 if (v != v) else v   # nan check sin importar numpy

    s = str(valor).strip()

    # Eliminar símbolos de moneda y espacios
    for sym in ("U$S", "USD", "ARS", "$", "%"):
        s = s.replace(sym, "").strip()
    if not s:
        return 0.0

    # Detectar negativo: -1234 o (1234)
    negativo = False
    if s.startswith("(") and s.endswith(")"):
        s = s[1:-1].strip()
        negativo = True
    if s.startswith("-"):
        s = s[1:].strip()
        negativo = True

    # Conservar solo dígitos, punto y coma
    s = re.sub(r"[^\d.,]", "", s)
    if not s or not any(c.isdigit() for c in s):
        return 0.0

    n_dots   = s.count(".")
    n_commas = s.count(",")

    if n_dots >= 1 and n_commas >= 1:
        # Ambos presentes: el último es el separador decimal
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")   # AR: 1.234,56 → 1234.56
        else:
            s = s.replace(",", "")                      # US: 1,234.56 → 1234.56
    elif n_dots > 1:
        # Múltiples puntos = separadores de miles: 1.234.567 → 1234567
        s = s.replace(".", "")
    elif n_commas > 1:
        # Múltiples comas = separadores de miles: 1,234,567 → 1234567
        s = s.replace(",", "")
    elif n_dots == 1:
        idx    = s.index(".")
        before = s[:idx]
        after  = s[idx + 1:]
        if len(after) == 3 and 1 <= len(before) <= 3:
            # Patrón X.YYY con pocos dígitos antes → miles AR: 1.234 → 1234
            s = s.replace(".", "")
        # else: decimal estándar: 1234.56 queda igual
    elif n_commas == 1:
        # Una sola coma → decimal argentino: 1234,56 → 1234.56
        s = s.replace(",", ".")

    try:
        result = float(s)
    except ValueError:
        return 0.0

    return -result if negativo else result


# ── Filtro universal de filas basura en bajadas de ERP ─────────────────────────

# Palabras que indican que una fila es un totalizador/resumen, no un comprobante real
_RESUMEN_KEYWORDS = frozenset([
    "total", "subtotal", "sub total", "gran total", "grand total",
    "suma", "total general", "total comprobante", "total periodo",
    "totales", "suma total", "resumen", "acumulado",
])

# El texto EMPIEZA con la palabra ("Total general", "Subtotal"): un cliente que la contiene
# (AGROTOTAL S.R.L., CONSUMAR S.A.) es un cliente, no una fila de totales.
_RESUMEN_RE = re.compile(
    r"^\W*(" + "|".join(re.escape(k) for k in sorted(_RESUMEN_KEYWORDS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE)

# Prefijos en el campo cliente que delatan filas de descripción de producto
_PRODUCTO_PREFIJOS = (
    "producto:", "artículo:", "articulo:", "item:", "descripcion:",
    "descripción:", "detalle:", "referencia:",
)

# Umbral de monto: ninguna factura de un DS debería superar USD 50 M
# (atrapa totales acumulados sin separadores como 1190034980620155)
_MONTO_USD_MAX = 50_000_000


def _es_fila_basura_gestion(
    numero_raw: str,
    numero_normalizado: str,
    cliente_raw: str,
    monto_usd: float,
) -> bool:
    """
    Detecta filas que NO son comprobantes reales en bajadas de ERP.
    Retorna True si la fila debe ser omitida.

    Causas universales de filas basura:
    1. Número normalizado todo ceros → fila sin comprobante identificable
    2. Texto de totalizador en número o cliente ("Total", "Gran Total", etc.)
    3. Filas de descripción de producto intercaladas por algunos ERP
    4. Monto absurdamente alto → total acumulado leído sin separadores de miles
    """
    numero_lower  = str(numero_raw or "").lower().strip()
    cliente_lower = str(cliente_raw or "").lower().strip()

    # 1. Número vacío o todo ceros
    if numero_normalizado in ("00000-00000000", ""):
        return True

    # 2. Palabra de resumen en número o en cliente
    for text in (numero_lower, cliente_lower):
        if _RESUMEN_RE.match(text):
            return True

    # 3. Fila de descripción de producto (ERP que mezcla con comprobantes)
    if any(cliente_lower.startswith(p) for p in _PRODUCTO_PREFIJOS):
        return True

    # 4. Monto astronómico → captado por total acumulado / error de formato
    if abs(monto_usd) > _MONTO_USD_MAX:
        return True

    return False


def _deduplicar_gestion(registros: list) -> list:
    """
    Elimina duplicados inter-archivo cuando el mismo comprobante aparece en
    múltiples archivos ERP.

    Caso típico: el "Reporte Facturas" exporta FC + NC + ND todos juntos,
    y el usuario TAMBIÉN subió archivos separados de NC y ND.
    Resultado: cada NC aparece dos veces con keys distintas:
      - NC-00000-XXXXXXXX  (del archivo Facturas, sin columna PV)
      - NC-00001-XXXXXXXX  (del archivo NC, con PV real)

    Regla: solo se deduplica cuando coexisten PV=00000 Y PV real para el mismo
    (tipo, num_part). En ese caso el PV=00000 es el mismo comprobante visto desde
    un archivo sin columna PV → se descarta y se conserva el de PV real.

    Casos que NO se tocan:
    - PVs reales distintos (00001 y 00002, mismo número): comprobantes genuinamente
      diferentes → se mantienen ambos.
    - Todos PV=00000: pueden ser distintos PVs sin columna, o líneas de producto
      del mismo comprobante → se dejan pasar, _agregar_por_comprobante los une.
    """
    from collections import defaultdict

    # Agrupar por (tipo, num_part)
    por_tipo_num: dict = defaultdict(list)
    for r in registros:
        pv_part, num_part = r["numero"].split("-", 1)
        por_tipo_num[(r["tipo"], num_part)].append((pv_part, r))

    resultado = []
    eliminados = 0
    for (_tipo, _num), entries in por_tipo_num.items():
        if len(entries) == 1:
            resultado.append(entries[0][1])
            continue

        con_pv_real = [(pv, r) for pv, r in entries if pv != "00000"]
        sin_pv      = [(pv, r) for pv, r in entries if pv == "00000"]

        if con_pv_real and sin_pv:
            # Coexisten versiones con PV real y sin PV:
            # → las sin PV son el mismo comprobante visto desde un archivo sin columna PV
            # → conservar solo las de PV real
            resultado.extend(r for _, r in con_pv_real)
            eliminados += len(sin_pv)
        else:
            # Todos PV real (distintos PVs) → comprobantes genuinamente distintos → mantener todos
            # Todos PV=00000 → pueden ser PVs distintos sin columna, o líneas del mismo
            #   comprobante → NO deduplicar, _agregar_por_comprobante los maneja
            resultado.extend(r for _, r in entries)

    if eliminados:
        print(f"[GESTION] Deduplicación inter-archivo: {eliminados} duplicado(s) eliminado(s) "
              f"(mismo comprobante en múltiples archivos ERP)")
    return resultado


def _quitar_repetidos_entre_archivos(registros: list, diag: dict) -> list:
    """
    El DS manda después lo que faltaba, y a veces ese archivo repite comprobantes del original.
    Si un comprobante viene igual en dos archivos (mismo total, o los renglones de uno están
    todos en el otro) se cuenta una sola vez; si viene con importes distintos se suman (pueden
    ser renglones partidos). Los dos casos quedan anotados: nada se saca sin avisar.
    """
    from collections import Counter, defaultdict
    grupos = defaultdict(lambda: defaultdict(list))
    for r in registros:
        cuit = "".join(c for c in str(r.get("cuit_cliente") or "") if c.isdigit())
        grupos[(r["key"], cuit or str(r.get("cliente") or "").strip().upper())][r.get("archivo")].append(r)

    sacar = set()
    for (key, _cli), por_archivo in grupos.items():
        if len(por_archivo) < 2:
            continue
        quedan, repetido, distinto = [], False, False
        for filas in sorted(por_archivo.values(), key=len, reverse=True):   # primero el más detallado
            montos = Counter(round(abs(f["monto_original"]), 2) for f in filas)
            total = sum(abs(f["monto_original"]) for f in filas)
            if any(abs(total - t) <= 1.0 or not (montos - m) for m, t in quedan):
                sacar.update(id(f) for f in filas)
                repetido = True
            else:
                distinto = distinto or bool(quedan)
                quedan.append((montos, total))
        if repetido:
            diag.setdefault("repetidos_entre_archivos", []).append(key)
        if distinto:
            diag.setdefault("sumados_entre_archivos", []).append(key)
    return [r for r in registros if id(r) not in sacar]


def _percepciones_en_gestion(registros: list, arca: list, diag: dict) -> dict:
    """
    Notas que en ARCA son solo percepciones (se suman con su total): el ERP las trae con neto 0,
    pero suele tener el importe en otra columna (total del comprobante, percepción...). La columna
    se reconoce por los datos, no por el nombre: es la que da el importe de ARCA, al centavo, en
    casi todas esas notas. Con esa columna se leen todas; las que no coincidan quedan como
    diferencia real. Si el ERP lleva los importes en dólares, se compara contra ARCA en dólares, con
    un margen del 3% por la cotización. Devuelve {(archivo, clave): (importe, "ARS" | "USD")}.
    """
    from collections import Counter, defaultdict
    en_arca, en_arca_usd = {}, {}
    for r in arca:
        if r.get("solo_percepciones"):
            # Una nota emitida en dólares no tiene importe en pesos para comparar: solo el de dólares
            en_pesos = 0 if str(r.get("moneda") or "").upper() in MONEDAS_USD else abs(r["monto_original"])
            en_arca[r["key"]] = en_pesos
            en_arca.setdefault(clave_comprobante(r["tipo"], "", r["numero"]), en_pesos)  # ERP sin letra
            en_arca_usd[r["key"]] = abs(r.get("monto_usd_arca") or 0)
            en_arca_usd.setdefault(clave_comprobante(r["tipo"], "", r["numero"]), en_arca_usd[r["key"]])
    filas = defaultdict(list)
    con_neto = set()
    for r in registros:
        otros = r.pop("_otros_importes", None)
        k = (r.get("archivo"), r["key"])
        if r["monto_original"]:
            con_neto.add(k)
        elif otros and r["key"] in en_arca:
            filas[k].append(otros)

    def _valor(lista, col, modo):
        vals = [abs(o.get(col) or 0) for o in lista]
        if modo == "suma":
            return round(sum(vals), 2)
        return vals[0] if len(set(vals)) == 1 else 0   # total del comprobante repetido en cada renglón

    por_archivo = defaultdict(dict)
    for k, lista in filas.items():
        if k not in con_neto:
            por_archivo[k[0]][k] = lista
    out = {}
    for archivo, comps in por_archivo.items():
        aciertos = Counter()
        for k, lista in comps.items():
            for col in set().union(*lista):
                for modo in ("repetido", "suma"):
                    v, usd = _valor(lista, col, modo), en_arca_usd.get(k[1]) or 0
                    if en_arca[k[1]] and abs(v - en_arca[k[1]]) <= 0.05:
                        aciertos[(col, modo, "ARS")] += 1
                    elif usd and abs(v - usd) <= max(0.05, 0.03 * usd):
                        aciertos[(col, modo, "USD")] += 1
        if not aciertos:
            continue
        (col, modo, moneda), n = max(aciertos.items(), key=lambda x: (x[1], x[0][1] == "repetido", str(x[0][0])))
        if n < 0.8 * len(comps):
            continue
        for k, lista in comps.items():
            out[k] = (_valor(lista, col, modo), moneda)
        print(f"[GESTION] '{archivo}': {len(comps)} notas solo de percepciones, importe tomado de '{col}' ({modo})")
        diag.setdefault("percepciones_erp", []).append({"archivo": archivo, "columna": str(col), "comprobantes": len(comps)})
    return out


_RE_COL_RUBRO = re.compile(r"(?<![A-Z])(?:SUB\s*)?(?:RUBRO|FAMILIA)S?(?![A-Z])"
                           r"|(?:GRUPO|LINEA|TIPO|CATEGORIA)\s+(?:DE\s+)?(?:ARTICULO|PRODUCTO)S?(?![A-Z])")


def columnas_rubro(columnas, usadas=frozenset()) -> list:
    """Columnas del ERP que dicen a qué rubro o familia pertenece el artículo (hasta dos)."""
    import unicodedata
    def limpio(c):
        t = unicodedata.normalize("NFD", str(c).upper())
        return re.sub(r"[_.\-]+", " ", "".join(x for x in t if not unicodedata.combining(x)))
    return [c for c in dict.fromkeys(columnas) if c not in usadas and _RE_COL_RUBRO.search(limpio(c))][:2]


def _aplicar_percepciones(registros_gestion: list, percepciones: dict, tc_map: dict) -> float:
    """Pone el importe de la percepción en el comprobante para el cruce y devuelve cuánto sumó
    (USD). No toca los renglones de la bajada normalizada: no es venta de ningún producto."""
    sumado = 0.0
    for r in registros_gestion:
        importe, moneda = percepciones.get((r.get("archivo"), r["key"])) or (0, "ARS")
        if not importe or r["monto_original"]:
            continue
        usd, sin_tc = a_usd_bcra(importe, moneda, 0, pd.Timestamp(r["fecha"]), tc_map)
        signo = -1 if r["tipo"] == "NC" else 1
        r["monto_original"], r["monto_usd"], r["moneda"] = signo * importe, round(signo * abs(usd), 2), moneda
        if sin_tc:       # quedó en dólares: si no da igual que ARCA es por la cotización
            r["_usd_sin_tc"], r["_usd_via_tc"], r["_percepcion_usd"] = True, None, True
        sumado += r["monto_usd"]
    return round(sumado, 2)


def _agregar_por_comprobante(registros: list) -> list:
    """
    Agrupa registros de Gestión por clave (tipo+numero+CUIT) y suma los montos.

    Necesario cuando el ERP exporta una fila por línea de producto en lugar
    de una por comprobante (caso típico en Tango, SAP B1, Dynamics, etc.).

    Ejemplo:
      FC-00000-00002154  $500  (Roundup)    ┐
      FC-00000-00002154  $300  (Glifosato)  ├→  FC-00000-00002154  $1.200
      FC-00000-00002154  $400  (Herbicida)  ┘

    Para NC los montos son negativos — se suman igual (se preserva el signo).
    Metadatos (fecha, cliente, cuit) se toman del primer registro del grupo;
    si el primero tiene cliente vacío se busca el primer no vacío.

    IMPORTANTE: agrupamos también por CUIT_normalizado del cliente. Si dos
    filas tienen mismo (TIPO, PV, NUM) pero distinto CUIT, son DOS comprobantes
    distintos — el ERP reutilizó el número (caso Germinare: una ND a AGADIS
    como ajuste contable interno + una ND legítima a ZILLI con el mismo
    número). Sin esta protección, los montos se mezclan y se reporta una
    diferencia falsa en la conciliación. Si el ERP no expone CUIT (vacío en
    todas las filas), se mantiene el comportamiento legacy.
    """
    from collections import defaultdict as _dd2

    def _cuit_norm(s):
        return "".join(c for c in str(s or "") if c.isdigit())

    grupos: dict = _dd2(list)
    for r in registros:
        cuit = _cuit_norm(r.get("cuit_cliente", ""))
        # Si no hay CUIT, usar cliente normalizado como fallback (case-insensitive).
        # Si tampoco hay cliente, usar "" — se comporta como antes (un solo grupo).
        clave_secundaria = cuit or str(r.get("cliente", "") or "").strip().upper()
        grupos[(r["key"], clave_secundaria)].append(r)

    agregados = []
    for (key, _cli), rows in grupos.items():
        if len(rows) == 1:
            agregados.append(dict(rows[0]))    # copia: lo que se ajuste para el cruce no debe cambiar la bajada normalizada
            continue
        base = dict(rows[0])
        base["monto_usd"]      = round(sum(r["monto_usd"]      for r in rows), 2)
        base["monto_original"] = round(sum(r["monto_original"] for r in rows), 2)
        # Cliente: preferir el primero no vacío
        for r in rows:
            if r.get("cliente", "").strip():
                base["cliente"] = r["cliente"]
                break
        agregados.append(base)

    return agregados


def ejecutar_paso1(
    paths_bajada: list,   # lista de (path, nombre_original) tuples
    path_emitidos: str,
    expediente_id: int,
    db=None,
    contexto: dict = None,
    al_cruzar=None,
) -> dict:
    """
    al_cruzar(parcial): se llama con el cruce ya hecho, antes del análisis de la IA, para
    guardarlo y que se vea mientras la IA trabaja.
    Ejecuta el cruce completo del Cruce de Base de Datos.
    paths_bajada puede contener múltiples archivos ERP — cada uno se parsea
    individualmente con su propio schema/tipo_inferido y los registros se consolidan.
    Los tipos de cambio se leen del maestro global (Administración → Tipos de Cambio).
    """
    # 1. Cargar tipos de cambio desde el maestro global
    etapa("Leyendo los comprobantes de ARCA")
    tc_map = leer_tipos_cambio(db=db)

    # 2. Cargar comprobantes ARCA (smart_parser) — antes que la gestión, porque se usan para
    #    reconocer los códigos de documento del ERP y las notas que son solo percepciones.
    df_arca_raw, arca_mapping, arca_info = leer_comprobantes_emitidos_arca(path_emitidos)
    registros_arca = _procesar_arca(df_arca_raw, tc_map, mapping=arca_mapping)
    numeros_percepcion = {r["numero"] for r in registros_arca if r.get("solo_percepciones")}

    # 3. Procesar TODOS los archivos de bajada de gestión
    all_registros_gestion = []
    parser_diagnostico = []
    diag_gestion = {"sin_fecha": [], "sin_tc": []}   # acumulador para las guardas

    for n_archivo, item in enumerate(paths_bajada, 1):
        path_bajada, nombre_archivo = item[0], item[1]
        etapa(f"Leyendo el ERP: archivo {n_archivo} de {len(paths_bajada)}" if len(paths_bajada) > 1 else "Leyendo el ERP")
        conf = item[2] if len(item) > 2 else None
        if conf:
            # Columnas y moneda confirmadas por el auditor en la vista previa
            from .lectura_service import _leer
            df_gestion = _leer(path_bajada, conf.get("header_row", 0), conf.get("hoja"))
            gestion_mapping = {k: v for k, v in (conf.get("mapping") or {}).items() if v}
            gestion_info = {"metodo": "confirmado", "confianza": 1.0, "mapping": gestion_mapping,
                            "columnas_archivo": [str(c) for c in df_gestion.columns],
                            "columnas_faltantes": [], "columnas_no_mapeadas": [],
                            "warnings": [f"Columnas y moneda confirmadas por el auditor "
                                         f"(moneda: {dict(ARS='todo en pesos', USD='todo en dólares', COLUMNA='según columna de moneda')[conf.get('moneda_modo', 'ARS')]})"]}
            tipo_inferido = None
        else:
            df_gestion, gestion_mapping, gestion_info = leer_bajada_gestion(path_bajada)
            metadata = gestion_info.get("metadata_reporte", {})
            tipo_inferido = metadata.get("tipo_inferido")

        registros = _procesar_gestion(
            df_gestion, tc_map, mapping=gestion_mapping, tipo_inferido=tipo_inferido,
            archivo=nombre_archivo, diag=diag_gestion, conf_lectura=conf,
            numeros_percepcion=numeros_percepcion,
        )
        all_registros_gestion.extend(registros)

        gestion_warnings = list(gestion_info.get("warnings", []))
        if tipo_inferido:
            gestion_warnings.insert(
                0, f"Tipo inferido del título del reporte: todos los registros son {tipo_inferido}"
            )

        parser_diagnostico.append({
            "archivo": nombre_archivo,
            "metodo": gestion_info["metodo"],
            "confianza": gestion_info["confianza"],
            "mapping": gestion_info["mapping"],
            "columnas_archivo": gestion_info.get("columnas_archivo", []),
            "columnas_faltantes": gestion_info.get("columnas_faltantes", []),
            "columnas_no_mapeadas": gestion_info.get("columnas_no_mapeadas", []),
            "warnings": gestion_warnings,
            "registros_procesados": len(registros),
            "filas_en_archivo": len(df_gestion),
        })


    etapa(f"Cruzando {len(all_registros_gestion):,} renglones del ERP con ARCA".replace(",", "."))
    # CUIT del cliente: si el listado del DS no lo trae, se completa desde ARCA
    # por número de comprobante (más seguro que buscarlo por nombre)
    completados = _completar_cuit_desde_arca(all_registros_gestion, registros_arca)
    if completados:
        diag_gestion["cuit_desde_arca"] = completados

    # Antes de clasificar: los importes de los documentos excluidos también salen con la moneda correcta
    _corregir_moneda_aprobada(all_registros_gestion, registros_arca, diag_gestion)
    all_registros_gestion = _clasificar_tipos_con_arca(all_registros_gestion, registros_arca, diag_gestion)
    if diag_gestion.get("_registros_excluidos") and db is not None:
        try:
            from ..models.competidor import Competidor
            comp = operaciones_con_competencia(diag_gestion["_registros_excluidos"],
                                               [c.nombre for c in db.query(Competidor).all()])
            if comp:
                diag_gestion["excluidos_competencia"] = comp
        except Exception as e:
            print(f"[GESTION] control de competencia en documentos excluidos: {e}")
    diag_gestion.pop("_registros_excluidos", None)
    all_registros_gestion = _calibrar_moneda_con_arca(all_registros_gestion, registros_arca, diag_gestion)
    all_registros_gestion = _normalizar_signos(all_registros_gestion)

    if not all_registros_gestion:
        detalle = "; ".join(
            f"{d['archivo']}: {d['filas_en_archivo']} filas, faltan columnas "
            f"{d.get('columnas_faltantes') or '—'} (columnas del archivo: "
            f"{', '.join(map(str, d.get('columnas_archivo', [])[:12]))})"
            for d in parser_diagnostico
        )
        raise ValueError(
            "No se pudo leer ningún comprobante de los archivos de gestión, así que "
            "el cruce no tendría sentido. " + detalle + ". Revisá que el archivo tenga "
            "columnas de fecha y número de comprobante, o avisá a soporte técnico."
        )

    # Deduplicar registros inter-archivo (mismo comprobante en Facturas + NC/ND separados)
    all_registros_gestion = _deduplicar_gestion(all_registros_gestion)
    all_registros_gestion = _quitar_repetidos_entre_archivos(all_registros_gestion, diag_gestion)

    # Agregar líneas de producto → un registro por comprobante
    filas_gestion_raw = len(all_registros_gestion)
    percepciones = _percepciones_en_gestion(all_registros_gestion, registros_arca, diag_gestion)
    registros_gestion = _agregar_por_comprobante(all_registros_gestion)
    percepciones_usd = _aplicar_percepciones(registros_gestion, percepciones, tc_map)
    # En la bajada van en su propia columna (monto_usd sigue siendo solo venta): los rankings y el
    # muestreo las incluyen y así suman el total de gestión.
    percep_por_comp = {(r.get("archivo"), r["key"]): r["monto_usd"] for r in registros_gestion
                       if (r.get("archivo"), r["key"]) in percepciones and r["monto_usd"]}
    for r in all_registros_gestion:
        r["percepcion_usd"] = percep_por_comp.pop((r.get("archivo"), r["key"]), 0.0)
    if filas_gestion_raw != len(registros_gestion):
        print(f"[GESTION] Agregación: {filas_gestion_raw} líneas → "
              f"{len(registros_gestion)} comprobantes únicos")


    if arca_info:
        parser_diagnostico.append({
            "archivo": "Comprobantes Emitidos (ARCA)",
            "metodo": arca_info["metodo"],
            "confianza": arca_info["confianza"],
            "mapping": arca_info["mapping"],
            "columnas_archivo": arca_info.get("columnas_archivo", []),
            "columnas_faltantes": arca_info.get("columnas_faltantes", []),
            "columnas_no_mapeadas": arca_info.get("columnas_no_mapeadas", []),
            "warnings": arca_info.get("warnings", []),
        })

    # 4. Cruce / Conciliación
    conciliacion = _cruzar_comprobantes(registros_gestion, registros_arca)

    # Comprobantes en dólares contra pesos: si la diferencia es solo de cotización
    # (la del DS contra la del maestro), es de tipo de cambio, no un error del DS
    _clasificar_dif_cambio(conciliacion, all_registros_gestion
                           + [r for r in registros_gestion if r.get("_percepcion_usd")], registros_arca)

    # 5. Guardar bajada normalizada consolidada (para Análisis Producto Ventas)
    #
    # FUENTE ÚNICA DE VERDAD: la bajada normalizada se construye a partir de los
    # MISMOS registros limpios (all_registros_gestion: deduplicados, filtrados,
    # convertidos a USD con la lógica de _procesar_gestion) que se usan para el
    # total de gestión del Cruce de Base de Datos. De esta forma sum(líneas del Análisis Producto Ventas) es igual,
    # por construcción, al "Total Facturado Gestión" del Cruce de Base de Datos.
    #
    # Cada registro está a nivel LÍNEA (incluye 'articulo' por el forward-fill de
    # reportes agrupados por producto), que es lo que el Análisis Producto Ventas necesita para el
    # análisis por producto. No se agrega por comprobante porque eso perdería el
    # detalle de productos — pero la SUMA es idéntica a la agregada.
    etapa("Guardando el resultado")
    upload_dir = os.path.join(settings.UPLOAD_DIR, str(expediente_id))
    os.makedirs(upload_dir, exist_ok=True)
    path_normalizada = os.path.join(upload_dir, "bajada_gestion_normalizada.xlsx")
    if all_registros_gestion:
        df_norm = pd.DataFrame(all_registros_gestion)
        escribir_excel(df_norm, path_normalizada)

    # 6. Calcular resumen
    solo_arca = [r for r in conciliacion if r["estado"] == "SOLO_ARCA"]
    solo_gestion = [r for r in conciliacion if r["estado"] == "SOLO_GESTION"]
    diferencia = [r for r in conciliacion if r["estado"] in ("DIFERENCIA", "DIF_CAMBIO")]
    dif_cambio = [r for r in conciliacion if r["estado"] == "DIF_CAMBIO"]
    ok = [r for r in conciliacion if r["estado"] == "OK"]
    # INTERNO: NC/ND con PV=0, movimientos internos del ERP (auto-anulaciones,
    # traslados entre cuentas). No se facturan a ARCA, no son errores.
    interno = [r for r in conciliacion if r["estado"] == "INTERNO"]
    pvs_no_electronicos = resumen_pv_no_electronicos(conciliacion)

    resumen = {
        "total_arca": len(registros_arca),
        "total_gestion": len(registros_gestion),       # comprobantes únicos
        "filas_gestion_raw": filas_gestion_raw,         # líneas antes de agregar
        "archivos_gestion": len(paths_bajada),
        "ok": len(ok),
        "solo_arca": len(solo_arca),
        "solo_gestion": len(solo_gestion),
        "interno": len(interno),
        "pv_no_electronico": sum(p["comprobantes"] for p in pvs_no_electronicos),
        "monto_pv_no_electronico_usd": round(sum(p["monto_usd"] for p in pvs_no_electronicos), 2),
        "pvs_no_electronicos": pvs_no_electronicos,
        "con_diferencia": len(diferencia),
        "dif_cambio": len(dif_cambio),
        "monto_dif_cambio_usd": round(sum(r.get("diferencia_usd") or 0 for r in dif_cambio), 2),
        "monto_total_arca_usd": sum(r["monto_usd_arca"] for r in registros_arca),
        "monto_total_gestion_usd": sum(r["monto_usd"] for r in registros_gestion),
        # Incluidas en los totales; no son venta de ningún producto (van en renglón propio en los otros pasos)
        "percepciones_gestion_usd": percepciones_usd,
        "percepciones_arca_usd": round(sum(r["monto_usd_arca"] for r in registros_arca if r.get("solo_percepciones")), 2),
    }

    # ── Guardas deterministas (NO dependen de IA) ──
    # Separan problemas graves (alertas rojas que frenan) de avisos para revisar.
    guardas = _guardas_paso1(resumen, solo_gestion, diag_gestion, conciliacion)
    guardas["revision"] = _control_bajada(resumen, all_registros_gestion) + guardas["revision"]

    # IA — UNA sola llamada:
    #   - con diferencias: análisis completo (alertas de consistencia + puente
    #     de conciliación + hipótesis razonadas), ver ai/hipotesis.py
    #   - sin diferencias: validación liviana de siempre
    from ..ai.validator import validar_paso, combinar_validacion
    from ..ai.hipotesis import evidencia_paso1, generar_analisis_paso1, hay_algo_que_explicar
    analisis = None
    evidencia = None
    if al_cruzar:
        al_cruzar({"conciliacion": conciliacion, "resumen": resumen, "parser_diagnostico": parser_diagnostico,
                   "bajada_normalizada_path": path_normalizada, "con_ia": hay_algo_que_explicar(resumen)})
        etapa("IA analizando las diferencias (el cruce ya se puede ver)")
    if hay_algo_que_explicar(resumen):
        try:
            evidencia = evidencia_paso1(conciliacion, resumen,
                                        path_normalizada if all_registros_gestion else None,
                                        parser_diagnostico=parser_diagnostico)
            analisis = generar_analisis_paso1(evidencia, contexto or {})
            validacion_ia = {"alertas": analisis.get("alertas", [])}
        except Exception as e:
            print(f"[PASO 1] Análisis IA no disponible: {type(e).__name__}: {e}")
            analisis = {"error": f"El análisis con IA no está disponible ahora "
                                 f"({type(e).__name__}). Podés volver a generarlo más tarde."}
            validacion_ia = {}
    else:
        validacion_ia = validar_paso(1, resumen, muestra=conciliacion[:5])
    # Las guardas de "revisión" se muestran junto con las alertas de la IA
    validacion = combinar_validacion(guardas["revision"], validacion_ia)

    return {
        "conciliacion": conciliacion,
        "resumen": resumen,
        "alertas": guardas["criticas"],   # alertas rojas (problemas graves)
        "bajada_normalizada_path": path_normalizada,
        "parser_diagnostico": parser_diagnostico,
        "validacion": validacion,
        "analisis": analisis,
        "evidencia_ia": evidencia,   # contexto del chat con la IA
    }


def _codigo_de_tipo(valor) -> str:
    """Código de documento de la columna de tipo, sin el número de comprobante. Hay ERP que ponen todo
    junto ("NC A 3-83", "NCVEE 00012345"): sin separarlo, cada comprobante parecía un código distinto.
    Un número que es parte del código ("FVD8", "TIPO 2") queda."""
    t = " ".join(str(valor or "").upper().split())
    m = re.match(r"^(.*?[A-Z].*?)(?:[\s\-/:#º°]*\d{1,5}\s*-\s*\d{1,8}|\s+-\s*\d+|[\s\-/:#º°]+\d{3,}|\d{5,})$", t)
    return m.group(1).strip(" -/:#") if m else t


def _es_remito(codigo: str) -> bool:
    """RM, REM, REMITO, "REMITO X", "R 0001-…": respaldan una factura, no son una venta en sí."""
    c = _codigo_de_tipo(codigo)
    return re.sub(r"\s+[A-Z]$", "", c) in TIPOS_RM or c.startswith("REMITO")


def _clase_documento(codigo: str) -> str:
    """Qué tipo de documento no fiscal parece ser, por su código en el ERP (solo para describirlo)."""
    c = re.sub(r"[^A-Z]", " ", str(codigo or "").upper())
    if re.match(r"\s*(RM|REM)", c) or _es_remito(codigo):
        return "remitos (respaldan facturas, no son ventas)"
    if re.match(r"\s*(PED|PD\b|PEC\b)", c):
        return "pedidos"
    if re.search(r"\bLIQ|LPG|\bLIQUID", c):
        return "liquidaciones de granos / hacienda"
    if re.search(r"\bOP\b|ORDEN|\bOPP\b|PAGO", c):
        return "órdenes de pago"
    if re.search(r"\bREC|\bRCD|\bRC\b|RECIBO|COBR", c):
        return "recibos / cobranzas"
    if re.search(r"COMPR|\bFCC|\bFCP|PROV", c):
        return "compras"
    if re.search(r"ASIENT|\bAS\b|AJUST", c):
        return "asientos / ajustes"
    return "documentos no fiscales"


def operaciones_con_competencia(registros: list, competidores: list) -> list:
    """Documentos excluidos del cruce cuya contraparte es un proveedor de la competencia (lista de
    Administración): por ejemplo un canje de cereal con otra marca de agroquímicos. No se descartan:
    quedan a la vista como posible hallazgo de exclusividad."""
    from .marcas import compilar_marcas, contiene_marca
    genericas = {"AGRO", "QUIMICA", "QUÍMICA", "ARGENTINA", "COMPANIA", "COMPAÑIA", "CIA", "SOCIEDAD",
                 "ANONIMA", "LA", "EL", "LOS", "LAS", "DE", "DEL", "SA", "SRL", "SAS"}
    nombres = set()
    for n in competidores or []:
        base = re.sub(r"\b(S\.?\s?A\.?|S\.?\s?R\.?\s?L\.?|S\.?A\.?S\.?|SOCIEDAD ANONIMA)\s*$", "",
                      str(n or "").upper()).strip(" .,")
        if base:
            nombres.add(base)
            primera = base.split()[0]
            if len(primera) >= 3 and primera not in genericas:
                nombres.add(primera)
    patron = compilar_marcas(nombres)
    if not patron:
        return []
    return [x for x in registros if x.get("cliente") and contiene_marca(str(x["cliente"]), patron)]


def _es_la_de_arca(reg: dict, regs: list, en_arca: list) -> bool:
    """El documento de la gestión y el de ARCA con ese número son el mismo: igual CUIT, o igual importe
    si falta el CUIT en alguno de los dos."""
    cuit = lambda r: re.sub(r"\D", "", str(r.get("cuit_cliente") or r.get("cuit") or ""))
    total = abs(sum(r["monto_original"] or 0 for r in regs if r["numero"] == reg["numero"]))
    for a in en_arca:
        if cuit(reg) and cuit(a):
            if cuit(reg) == cuit(a):
                return True
        elif total and abs(total - abs(a.get("monto_original") or 0)) <= 0.01 * total:
            return True
    return False


def _clasificar_tipos_con_arca(registros: list, registros_arca: list, diag: dict) -> list:
    """
    Cada ERP usa sus propios códigos de documento ("FVD8", "CVD8", "OPP",
    "RCD", "FCGT"...). Un mayor contable completo (caso EL GUAYABO) mezcla
    facturas de venta con órdenes de pago, recibos, compras, etc., y antes
    todo lo que no decía NC/ND se contaba como FC.

    Por cada código crudo de tipo se mira qué proporción de sus números
    (PV-NUM) está en ARCA:
      - >= 50%: es un comprobante de venta → toma el tipo que dice ARCA
        (mayoría). Ej.: FVD8 → FC, CVD8 → NC, DVD8 → ND.
      - < 50%: documento no fiscal → se excluye y se informa en el aviso
        (código, renglones, monto).
    Los códigos que ya son un tipo fiscal explícito (FC, NC, ND, FA,
    "Factura", "Nota de crédito"…) NO pasan por esta regla: se respetan,
    así una venta que no está en ARCA sigue apareciendo como hallazgo.
    Los REMITOS respaldan una factura (sumarlos cuenta la venta dos veces): se excluyen y se
    informan. Solo quedan si sus números están en ARCA y ninguna factura de la gestión los trae
    (el ERP le dice "remito" a la factura).
    Solo aplica si el archivo tiene columna de tipo (tipo_raw).
    """
    from collections import Counter, defaultdict
    if not any(r.get("tipo_raw") for r in registros):
        return registros
    arca_tipo_por_num, arca_por_num = defaultdict(Counter), defaultdict(list)
    for r in registros_arca:
        arca_por_num[r["numero"]].append(r)
        arca_tipo_por_num[r["numero"]][r["tipo"]] += 1

    por_codigo = defaultdict(list)
    for r in registros:
        por_codigo[_codigo_de_tipo(r.get("tipo_raw"))].append(r)

    conocidos = TIPOS_FC | TIPOS_NC | TIPOS_ND | {"FA", "FACT"}
    frases = ("FACTURA", "NOTA DE CREDITO", "NOTA DE CRÉDITO", "NOTA DE DEBITO",
              "NOTA DE DÉBITO")

    def _es_tipo_fiscal_explicito(cod: str) -> bool:
        base = re.sub(r"\s+[A-EM]$", "", cod)
        return not _es_remito(cod) and (base in conocidos or any(f in cod for f in frases))

    numeros_fiscales = {r["numero"] for cod, regs in por_codigo.items()
                        if _es_tipo_fiscal_explicito(cod) for r in regs}
    resultado, excluidos = [], []
    for codigo, regs in por_codigo.items():
        # Sin código, o código que ya ES un tipo fiscal (FC/NC/ND/Factura…):
        # se respeta. Importante: hay ERP que reusan el mismo PV-NUM para una
        # ND y una NC (GERMINARE), así que no se puede "votar" por número.
        if not codigo or _es_tipo_fiscal_explicito(codigo):
            resultado.extend(regs)
            continue
        numeros = {r["numero"] for r in regs}
        en_arca = [n for n in numeros if n in arca_tipo_por_num
                   and not (_es_remito(codigo) and n in numeros_fiscales)]
        tasa = len(en_arca) / len(numeros) if numeros else 0
        if tasa < 0.5 and _clase_documento(codigo).startswith("liquidaciones"):
            # Criterio O&G: cada liquidación entra si cruza con ARCA (mismo número y mismo cliente o
            # importe: el número solo puede coincidir por casualidad con el de una factura)
            propias = [r for r in regs if r["numero"] not in numeros_fiscales
                       and _es_la_de_arca(r, regs, arca_por_num.get(r["numero"], []))]
            for r in propias:
                r["tipo"] = arca_por_num[r["numero"]][0]["tipo"]
                r["key"] = clave_comprobante(r["tipo"], r.get("letra"), r["numero"])
            resultado.extend(propias)
            ids = {id(r) for r in propias}
            regs = [r for r in regs if id(r) not in ids]
            if not regs:
                continue
            numeros = {r["numero"] for r in regs}
        if tasa >= 0.5:
            votos = Counter()
            for n in en_arca:
                votos.update(arca_tipo_por_num[n])
            tipo_arca = votos.most_common(1)[0][0]
            for r in regs:
                r["tipo"] = tipo_arca
                r["key"] = clave_comprobante(tipo_arca, r.get("letra"), r["numero"])
            resultado.extend(regs)
        else:
            por_cli = defaultdict(float)
            for x in regs:
                por_cli[(x.get("cliente") or "").strip()] += x.get("monto_usd") or 0
            excluidos.append({
                "codigo": codigo,
                "clase": _clase_documento(codigo),
                "renglones": len(regs),
                "comprobantes": len(numeros),
                "monto_usd": round(sum(r["monto_usd"] for r in regs), 2),
                "clientes": [c for c, _ in sorted(por_cli.items(), key=lambda kv: -abs(kv[1])) if c][:5],
            })
            diag.setdefault("_registros_excluidos", []).extend(
                {"codigo": codigo, "numero": x.get("numero"), "fecha": x.get("fecha"), "cliente": x.get("cliente"),
                 "articulo": x.get("articulo"), "monto_usd": x.get("monto_usd")} for x in regs)
    if excluidos:
        excluidos.sort(key=lambda x: -x["renglones"])
        diag["tipos_excluidos"] = excluidos
        print(f"[GESTION] Documentos no fiscales excluidos (no están en ARCA): "
              f"{[(e['codigo'], e['renglones']) for e in excluidos[:10]]}")
    return resultado


def _clasificar_dif_cambio(conciliacion: list, gestion: list, arca: list) -> None:
    """Un comprobante en dólares queda en dólares; si el otro lado está en pesos,
    la diferencia puede ser solo de cotización (la del DS contra la del maestro).
    Es DIF_CAMBIO si:
      - con la cotización de la operación (pasando los dólares por pesos) la
        diferencia desaparece (USD 1 o menos), o
      - el comprobante está en dólares sin cotización informada (no se puede
        verificar: se asume tipo de cambio, no error del DS).
    Si la diferencia sigue con la cotización de la operación, queda DIFERENCIA."""
    from collections import defaultdict
    def _norm(k):
        # La letra puede faltar de un lado (FC-… vs FCA-…): se compara tipo + PV + número
        partes = str(k or "").split("-")
        return "-".join([partes[0][:2]] + partes[1:]) if len(partes) > 1 else str(k or "")
    def _por_clave(regs, campo):
        suma, alt, en_usd, verificable = defaultdict(float), defaultdict(float), set(), set()
        for r in regs:
            k = _norm(r.get("key"))
            v = r.get(campo) or 0
            suma[k] += v
            via = r.get("_usd_via_tc")
            alt[k] += via if via is not None else v
            if r.get("_usd_sin_tc"):
                en_usd.add(k)
                if via is not None:
                    verificable.add(k)
        return suma, alt, en_usd, verificable
    _, g_alt, g_usd, g_ver = _por_clave(gestion, "monto_usd")
    _, a_alt, a_usd, a_ver = _por_clave(arca, "monto_usd_arca")
    en_usd, verificables = g_usd | a_usd, g_ver | a_ver
    for r in conciliacion:
        k = _norm(r.get("key"))
        if r.get("estado") != "DIFERENCIA" or k not in en_usd:
            continue
        if k in verificables:
            if abs(g_alt.get(k, 0) - a_alt.get(k, 0)) <= 1.0:
                r["estado"] = "DIF_CAMBIO"
        else:
            r["estado"] = "DIF_CAMBIO"


def _calibrar_moneda_con_arca(registros: list, registros_arca: list, diag: dict) -> list:
    """
    Filas con moneda "Dólar/U$S" y cotización > 1 son ambiguas:
      - GERMINARE: la moneda indica en qué se NOMINÓ, el monto está en ARS.
      - EL GUAYABO: el monto está realmente en USD.
    _procesar_gestion usa por defecto la lectura ARS y guarda la otra en
    "_usd_alternativo". Acá, por archivo, se comparan las dos contra ARCA
    (comprobantes que están en ambos) y se queda la que más coincide.
    """
    from collections import defaultdict
    arca_por_key = defaultdict(float)
    arca_por_tipo_num = defaultdict(float)   # para gestión sin letra
    for r in registros_arca:
        arca_por_key[r["key"]] += r["monto_usd_arca"]
        arca_por_tipo_num[(r["tipo"], r["numero"])] += r["monto_usd_arca"]

    por_archivo = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, False]))
    tipo_num_de = {}
    for r in registros:
        alt = r.get("_usd_alternativo")
        tipo_num_de[r["key"]] = (r["tipo"], r["numero"], bool(r.get("letra")))
        acc = por_archivo[r.get("archivo")][r["key"]]
        acc[0] += r["monto_usd"]
        acc[1] += alt if alt is not None else r["monto_usd"]
        acc[2] = acc[2] or alt is not None

    votos = {}
    for archivo, comps in por_archivo.items():
        votos_def = votos_alt = 0
        for key, (v_def, v_alt, ambiguo) in comps.items():
            arca = arca_por_key.get(key)
            tipo, numero, tiene_letra = tipo_num_de.get(key, (None, None, True))
            if not arca and not tiene_letra:
                arca = arca_por_tipo_num.get((tipo, numero))
            if not ambiguo or not arca:
                continue
            e_def = abs(abs(v_def) - abs(arca))
            e_alt = abs(abs(v_alt) - abs(arca))
            if e_alt < e_def:
                votos_alt += 1
            elif e_def < e_alt:
                votos_def += 1
        votos[archivo] = (votos_alt, votos_def)

    # Un archivo chico (lo que faltaba, mandado después) no junta comprobantes para decidir
    # solo: toma lo que dicen todos los archivos del DS juntos.
    def _alcanza(alt_, def_):
        return alt_ >= 5 and alt_ > 2 * def_

    juntos = (sum(v[0] for v in votos.values()), sum(v[1] for v in votos.values()))
    usar_alt = set()
    for archivo, (votos_alt, votos_def) in votos.items():
        if _alcanza(votos_alt, votos_def) or (votos_alt + votos_def < 5 and votos_alt >= votos_def and _alcanza(*juntos)):
            usar_alt.add(archivo)
            print(f"[GESTION] '{archivo}': los montos en U$S ya están en dólares "
                  f"(coincide con ARCA en {votos_alt} comprobantes vs {votos_def})")
            diag.setdefault("moneda_usd_directa", []).append(archivo)

    for r in registros:
        alt = r.pop("_usd_alternativo", None)
        if alt is not None and r.get("archivo") in usar_alt:
            r["monto_usd"] = round(alt, 2)
            r["moneda"] = "USD"
    return registros


def _corregir_moneda_aprobada(registros: list, registros_arca: list, diag: dict) -> None:
    """La lectura aprobada puede tener mal la moneda: "Moneda Original = D" suele decir en qué se pactó la
    venta, con el importe igual en pesos. ARCA lo resuelve: por archivo y valor de esa columna se comparan
    las dos lecturas (en pesos / en dólares) y, si la aprobada no coincide casi nunca y la otra casi
    siempre, se usa la otra y se avisa. Con pocos comprobantes o sin una diferencia clara no se toca."""
    from collections import defaultdict
    arca = defaultdict(float)
    for r in registros_arca:
        arca[r["key"]] += r["monto_usd_arca"]
    sin_letra = defaultdict(float)
    for r in registros_arca:
        sin_letra[clave_comprobante(r["tipo"], "", r["numero"])] += r["monto_usd_arca"]
    grupos = defaultdict(list)
    comps = defaultdict(lambda: [0.0, 0.0, set()])
    for r in registros:
        otra = r.get("_otra_moneda")
        if otra is None or not r["monto_original"]:
            continue
        g = (r.get("archivo"), otra["valor"], r["moneda"])
        grupos[g].append(r)
        c = comps[(r.get("archivo"), r["key"])]
        c[0] += r["monto_usd"]
        c[1] += otra["usd"]
        c[2].add(g)
    votos = defaultdict(lambda: [0, 0, 0])      # comparables, coincide la aprobada, coincide la otra
    for (_archivo, key), (dicha, otra, gs) in comps.items():
        real = abs(arca.get(key) or sin_letra.get(key) or 0)
        if len(gs) != 1 or real <= 1:
            continue
        v = votos[next(iter(gs))]
        v[0] += 1
        v[1] += abs(abs(dicha) - real) <= 0.1 * real
        v[2] += abs(abs(otra) - real) <= 0.1 * real
    for g, (n, bien, otra_bien) in votos.items():
        if n < 10 or otra_bien < 0.8 * n or bien > 0.1 * n:
            continue
        for r in grupos[g]:
            o = r["_otra_moneda"]
            r["monto_usd"], r["moneda"] = round(o["usd"], 2), o["moneda"]
            r["_usd_sin_tc"], r["_usd_via_tc"] = o["sin_tc"], o["via"]
        archivo, valor, era = g
        print(f"[GESTION] '{archivo}': moneda '{valor}' leída como {era} no coincide con ARCA -> se usa la otra "
              f"({otra_bien} de {n} comprobantes)")
        diag.setdefault("moneda_corregida", []).append(
            {"archivo": archivo, "valor": valor, "era": era, "comprobantes": n, "coinciden": otra_bien})
    # Lo que sigue siendo enorme y no existe en ARCA es un total acumulado, no un comprobante
    en_arca = {r["numero"] for r in registros_arca}
    quedan = []
    for r in registros:
        r.pop("_otra_moneda", None)
        if abs(r["monto_usd"]) > _MONTO_USD_MAX and r["numero"] not in en_arca:
            diag.setdefault("descartados", []).append({"archivo": r.get("archivo"), "numero": r["numero"],
                                                       "cliente": r.get("cliente"), "monto_usd": r["monto_usd"]})
        else:
            quedan.append(r)
    registros[:] = quedan


def _normalizar_signos(registros: list) -> list:
    """
    Signo por COMPROBANTE: NC suma negativo, FC/ND positivo. Si el ERP ya
    exporta las NC en negativo se respeta; si las exporta en positivo se
    invierte el comprobante entero (y con él sus renglones de descuento).
    La cantidad sigue la misma regla por su cuenta: hay ERP que traen el importe
    de las NC en negativo y la cantidad en positivo.
    """
    from collections import defaultdict
    suma, cant = defaultdict(float), defaultdict(float)
    for r in registros:
        suma[(r.get("archivo"), r["key"])] += r["monto_usd"]
        cant[(r.get("archivo"), r["key"])] += r.get("cantidad") or 0
    for r in registros:
        total_cant = cant[(r.get("archivo"), r["key"])]
        if r.get("cantidad") and (total_cant > 0 if r["tipo"] == "NC" else total_cant < 0):
            r["cantidad"] = -r["cantidad"]
        total = suma[(r.get("archivo"), r["key"])]
        invertir = (r["tipo"] == "NC" and total > 0) or (r["tipo"] != "NC" and total < 0)
        if invertir:
            r["monto_usd"] = -r["monto_usd"]
            if r.get("_usd_via_tc") is not None:
                r["_usd_via_tc"] = -r["_usd_via_tc"]
    return registros


def _comprobantes_desfasados_por_cotizacion(conciliacion: list) -> list:
    """Comprobantes con diferencia cuyo cociente gestión/ARCA (o ARCA/gestión) cae
    en el rango de una cotización del dólar: uno de los dos lados quedó en pesos
    leído como dólares, o dividido dos veces. Es un error de lectura, no de facturación."""
    out = []
    for r in conciliacion or []:
        if r.get("estado") != "DIFERENCIA":
            continue
        g, a = abs(r.get("monto_usd_gestion") or 0), abs(r.get("monto_usd_arca") or 0)
        if g > 1 and a > 1 and (300 <= g / a <= 3000 or 300 <= a / g <= 3000):
            out.append(r)
    return out


def _control_bajada(resumen: dict, bajada: list) -> list:
    """Lo que pasa a los otros pasos tiene que sumar lo mismo que la gestión de este cruce, sin las percepciones."""
    venta = resumen["monto_total_gestion_usd"] - resumen["percepciones_gestion_usd"]
    pasa = sum(r["monto_usd"] for r in bajada)
    if abs(pasa - venta) <= 1:
        return []
    return [{
        "nivel": "error", "control": True,
        "titulo": "La venta que pasa a la Tabla de Apertura no coincide con este cruce",
        "detalle": (f"La gestión sin percepciones suma USD {venta:,.2f} y a los otros pasos pasan USD {pasa:,.2f} "
                    f"(diferencia USD {pasa - venta:,.2f})."),
        "sugerencia": "Es un error del sistema, no del distribuidor: avisá a soporte antes de seguir.",
    }]


def _guardas_paso1(resumen: dict, solo_gestion: list, diag: dict, conciliacion: list = None) -> dict:
    """
    Controles determinísticos del Cruce de Base de Datos. Devuelve {criticas, revision}:
      - criticas: problemas graves (las cuentas no cierran, ventas no registradas en ARCA)
      - revision: avisos para mirar (faltan cotizaciones, filas sin fecha)
    Mensajes en lenguaje simple y con la ubicación del problema en los archivos.
    """
    criticas = []
    revision = []

    # 0. Escala: si gestión y ARCA quedan en órdenes de magnitud distintos, la
    #    moneda elegida en la vista previa está mal (ej. GERMINARE: la columna
    #    "Moneda" dice en qué se pactó, pero el importe está en pesos; si se
    #    marca "Dólar" como USD, la gestión se multiplica por la cotización).
    g, a = abs(resumen.get("monto_total_gestion_usd") or 0), abs(resumen.get("monto_total_arca_usd") or 0)
    if g and a and (g / a > 3 or a / g > 3):
        criticas.append({
            "nivel": "error",
            "titulo": "La moneda del archivo de gestión parece mal elegida",
            "detalle": (
                f"El total de gestión (USD {g:,.0f}) y el de ARCA (USD {a:,.0f}) están en escalas muy distintas "
                f"({max(g, a) / min(g, a):,.1f} veces). Casi siempre es la moneda indicada en la vista previa."
            ),
            "sugerencia": ("Abrí 'columnas confirmadas' del archivo de gestión y revisá la moneda y la columna de "
                           "importe: si la columna de moneda solo dice en qué se pactó la venta pero el importe está "
                           "en pesos, elegí 'Todo en pesos'; si el importe está en dólares y hay una columna de "
                           "cotización, elegila como columna de moneda. Después volvé a ejecutar el paso."),
        })

    # 0b. Lo mismo comprobante por comprobante: aunque los totales no se alejen 3
    #     veces, si varios comprobantes difieren justo por una cotización del dólar
    #     la lectura de moneda está mal para esas filas (ej. columna de cotización
    #     elegida como moneda y filas en dólares tomadas como pesos).
    desfasados = _comprobantes_desfasados_por_cotizacion(conciliacion)
    if desfasados and not criticas and (len(desfasados) >= 5 or
                                        len(desfasados) >= 0.02 * max(resumen.get("total_arca") or 1, 1)):
        ej = ", ".join(f"{r.get('tipo')} {r.get('numero')}" for r in desfasados[:3])
        criticas.append({
            "nivel": "error",
            "titulo": f"{len(desfasados)} comprobante(s) difieren justo por la cotización del dólar",
            "detalle": (f"En esos comprobantes un lado es entre 300 y 3.000 veces el otro: uno quedó en pesos leído "
                        f"como dólares, o dividido dos veces por la cotización. Es un error de lectura del "
                        f"archivo, no de facturación. Ejemplos: {ej}{'…' if len(desfasados) > 3 else ''}."),
            "sugerencia": ("Abrí 'columnas confirmadas' del archivo de gestión y revisá la moneda y la columna de "
                           "importe (si el importe está en dólares y hay una columna de cotización, elegila como "
                           "columna de moneda: 1 = pesos, mayor a 1 = dólares). Después volvé a ejecutar el paso "
                           "antes de analizar el resto de las diferencias."),
        })

    # 1. Conservación: el total tiene que ser igual a la suma de sus partes
    suma_arca = resumen["ok"] + resumen["con_diferencia"] + resumen["solo_arca"]
    if suma_arca != resumen["total_arca"]:
        criticas.append({
            "nivel": "error",
            "titulo": "Las cuentas de ARCA no cierran",
            "detalle": (
                f"Los {resumen['total_arca']} comprobantes de ARCA deberían repartirse en "
                f"OK ({resumen['ok']}) + Diferencias ({resumen['con_diferencia']}) + "
                f"Solo ARCA ({resumen['solo_arca']}) = {suma_arca}. "
                f"Sobran o faltan {abs(resumen['total_arca'] - suma_arca)} comprobante(s)."
            ),
            "sugerencia": "Es un error interno del cálculo. No uses estos totales para el informe y avisá a soporte técnico.",
        })

    suma_gestion = (resumen["ok"] + resumen["con_diferencia"] + resumen["solo_gestion"]
                    + resumen.get("interno", 0) + resumen.get("pv_no_electronico", 0))
    if suma_gestion != resumen["total_gestion"]:
        criticas.append({
            "nivel": "error",
            "titulo": "Las cuentas de Gestión no cierran",
            "detalle": (
                f"Los {resumen['total_gestion']} comprobantes de Gestión deberían repartirse en "
                f"OK ({resumen['ok']}) + Diferencias ({resumen['con_diferencia']}) + "
                f"Solo Gestión ({resumen['solo_gestion']}) = {suma_gestion}. "
                f"Sobran o faltan {abs(resumen['total_gestion'] - suma_gestion)} comprobante(s)."
            ),
            "sugerencia": "Es un error interno del cálculo. No uses estos totales para el informe y avisá a soporte técnico.",
        })

    # 2. Ventas en Gestión que ARCA no registró
    if solo_gestion:
        monto_sg = sum(r["monto_usd_gestion"] for r in solo_gestion)
        ejemplos = ", ".join(r["numero"] for r in solo_gestion[:3])
        criticas.append({
            "nivel": "error",
            "titulo": f"{len(solo_gestion)} comprobante(s) están en tu sistema pero NO en ARCA",
            "detalle": (
                f"Suman US$ {monto_sg:,.2f}. Significa que el ERP tiene facturas que ARCA no registró. "
                f"Ejemplos (número de comprobante): {ejemplos}"
                f"{'…' if len(solo_gestion) > 3 else ''}."
            ),
            "sugerencia": (
                "Buscá esos números en el archivo de ARCA. Puede que falte cargar un archivo de ARCA, "
                "que esos comprobantes estén anulados, o que se hayan emitido fuera del sistema."
            ),
        })

    # 3. Faltan cotizaciones del dólar → comprobantes que quedaron en USD 0
    sin_tc = diag.get("sin_tc", [])
    if sin_tc:
        fechas = sorted({r["fecha"] for r in sin_tc})
        archivos = sorted({r["archivo"] for r in sin_tc if r.get("archivo")})
        fechas_txt = ", ".join(fechas[:8]) + ("…" if len(fechas) > 8 else "")
        revision.append({
            "nivel": "warning",
            "titulo": "Faltan cotizaciones del dólar para algunas fechas",
            "detalle": (
                f"{len(sin_tc)} comprobante(s) quedaron en US$ 0 porque el archivo de Tipos de Cambio "
                f"no tiene cotización para estas fechas: {fechas_txt}. "
                f"Archivo(s) afectado(s): {', '.join(archivos) if archivos else 'gestión'}."
            ),
            "sugerencia": (
                "Agregá esas fechas con su cotización ARS/USD al archivo 'Tipos de Cambio' "
                "y volvé a ejecutar el Cruce de Base de Datos."
            ),
        })

    # 4. Filas sin fecha que se saltearon (suelen ser totales/subtotales)
    sin_fecha = diag.get("sin_fecha", [])
    if sin_fecha:
        archivos = sorted({r["archivo"] for r in sin_fecha if r.get("archivo")})
        total_sf = diag.get("sin_fecha_total", len(sin_fecha))
        con_monto = diag.get("sin_fecha_con_monto", 0)
        monto_sf = diag.get("sin_fecha_monto_original", 0)
        ejemplos = ", ".join(
            f'"{r["cliente"]}"' for r in sin_fecha[:3] if r.get("cliente")
        )
        revision.append({
            # Con monto puede ser venta real perdida (ej. renglones partidos
            # por un salto de página del reporte) → warning, no info.
            "nivel": "warning" if con_monto else "info",
            "titulo": f"Se saltearon {total_sf:,} fila(s) sin fecha"
                      + (f" ({con_monto} con importe)" if con_monto else ""),
            "detalle": (
                f"No se procesaron porque no tienen fecha (suelen ser filas de totales, "
                f"subtotales o encabezados repetidos). "
                + (f"{con_monto} de ellas tienen importe, por un total de {monto_sf:,.2f} "
                   f"en la moneda del archivo: pueden ser ventas reales. " if con_monto else "")
                + f"Archivo(s): {', '.join(archivos) if archivos else 'gestión'}."
                + (f" Ejemplos (columna cliente): {ejemplos}." if ejemplos else "")
            ),
            "sugerencia": (
                "Abrí el archivo original y buscá filas con importe pero sin fecha ni comprobante "
                "(suelen aparecer después de un salto de página). Si son ventas, corregí el archivo "
                "y volvé a ejecutar." if con_monto else
                "Es normal si son filas de totales o encabezados."
            ),
        })

    for m in diag.get("moneda_corregida") or []:
        leida, real = ("dólares", "pesos") if m["era"] == "USD" else ("pesos", "dólares")
        filas = f"los renglones con moneda '{m['valor']}'" if m["valor"] else "los importes"
        revision.append({
            "nivel": "warning",
            "titulo": f"Se corrigió la moneda: {filas} están en {real}, no en {leida}",
            "detalle": f"En '{m['archivo']}' la interpretación aprobada los tomaba en {leida}. Comparados con ARCA, "
                       f"{m['coinciden']:,} de {m['comprobantes']:,} comprobantes coinciden leyéndolos en {real}, "
                       f"así que el cruce se hizo de esa forma.",
            "sugerencia": "No hace falta corregir la interpretación ni volver a ejecutar.",
        })

    netos = diag.get("neto_recuperado") or []
    if netos:
        revision.append({
            "nivel": "warning",
            "titulo": f"{len(netos)} renglón(es) con el neto en 0 o ilegible: se tomó cantidad × precio",
            "detalle": "; ".join(f"{x['comprobante']} {x['cliente']}: el archivo dice \"{x['leido']}\", se usó "
                                 f"{x['neto']:,.2f}" for x in netos[:15]) + ("…" if len(netos) > 15 else ""),
            "sugerencia": "Controlá esos renglones contra el listado original del distribuidor.",
        })

    # 5. Documentos del ERP excluidos por no ser comprobantes de venta
    excluidos = diag.get("tipos_excluidos") or []
    if excluidos:
        lista = "; ".join(
            f"{e['codigo']} = {e.get('clase') or 'documentos no fiscales'} ({e['renglones']:,} renglones, "
            f"USD {e.get('monto_usd', 0):,.2f}"
            + (f", ej. {', '.join(e['clientes'][:3])}" if e.get("clientes") else "") + ")"
            for e in excluidos[:40]
        ) + ("…" if len(excluidos) > 40 else "")
        revision.append({
            "nivel": "info",
            "titulo": f"Se excluyeron {len(excluidos)} tipo(s) de documento que no son ventas",
            "detalle": (
                f"El archivo de gestión trae documentos que no son facturas ni notas de venta: {lista}. "
                f"No se usan en el cruce, en la Tabla de Apertura ni en el análisis de ventas."
            ),
            "sugerencia": (
                "Revisá la lista: si algún código SÍ es una factura o nota de venta, puede ser "
                "una venta no declarada en ARCA. Avisá a soporte para incluirlo."
            ),
        })

    comp = diag.get("excluidos_competencia") or []
    if comp:
        por_cli = defaultdict(lambda: [0, 0.0])
        for x in comp:
            por_cli[x.get("cliente") or ""][0] += 1
            por_cli[x.get("cliente") or ""][1] += x.get("monto_usd") or 0
        ejemplos = "; ".join(
            f"{x.get('codigo')} {x.get('numero')} {str(x.get('fecha') or '')[:10]} {x.get('cliente')}"
            + (f" — {str(x.get('articulo'))[:50]}" if x.get("articulo") else "")
            + f" (USD {x.get('monto_usd') or 0:,.2f})"
            for x in sorted(comp, key=lambda x: -abs(x.get("monto_usd") or 0))[:5])
        revision.append({
            "nivel": "warning",
            "titulo": f"Hay {len(comp)} documento(s) excluidos con proveedores de la competencia",
            "detalle": (
                "Entre los documentos que no son ventas hay operaciones con "
                + ", ".join(f"{c} ({n} doc., USD {m:,.2f})" for c, (n, m) in
                            sorted(por_cli.items(), key=lambda kv: -abs(kv[1][1])))
                + f". Ejemplos: {ejemplos}. Puede ser un canje o una compra a otra marca de agroquímicos."
            ),
            "sugerencia": "Revisalos como posible hallazgo de exclusividad: pedile al DS el detalle de la operación.",
        })

    desc = diag.get("descartados") or []
    if desc:
        en_arca = {r["numero"] for r in conciliacion or [] if r.get("estado") == "SOLO_ARCA"}
        faltan = {d["numero"] for d in desc} & en_arca
        (criticas if faltan else revision).append({
            "nivel": "error" if faltan else "warning",
            "titulo": f"{len(desc)} renglón(es) del ERP con número e importe no se usaron en el cruce",
            "detalle": "; ".join(f"{d['numero']} · {d['cliente']} ({d['archivo']})" for d in desc[:15])
                       + (f" y {len(desc) - 15} más" if len(desc) > 15 else "") + ".",
            "sugerencia": (f"{len(faltan)} comprobante(s) que figuran como 'Solo en ARCA' SÍ están en el ERP: no se los pidas "
                           "al distribuidor, avisá a soporte técnico." if faltan
                           else "Parecen filas de totales. Si alguno es un comprobante real, avisá a soporte técnico."),
        })

    perc = diag.get("percepciones_erp") or []
    if perc:
        revision.append({
            "nivel": "info",
            "titulo": f"{sum(x['comprobantes'] for x in perc)} nota(s) son solo de percepciones: se cruzaron con el importe que trae el ERP",
            "detalle": ("El neto es 0, así que el importe se tomó de: "
                        + "; ".join(f"columna '{x['columna']}' de {x['archivo']} ({x['comprobantes']})" for x in perc[:15]) + "."),
            "sugerencia": "No cuentan como venta en la Tabla de Apertura ni en el Análisis Producto Ventas.",
        })

    for clave, titulo, sugerencia in (
        ("repetidos_entre_archivos", "comprobante(s) venían repetidos en más de un archivo del ERP: se contaron una sola vez",
         "Si no eran repetidos sino renglones distintos, subí los renglones juntos en un solo archivo."),
        ("sumados_entre_archivos", "comprobante(s) están en más de un archivo con importes distintos: se sumaron",
         "Si el segundo archivo es una corrección y no un agregado, sacá esos comprobantes del primero y volvé a ejecutar."),
    ):
        keys = sorted(set(diag.get(clave) or []))
        if keys:
            revision.append({
                "nivel": "warning",
                "titulo": f"{len(keys)} {titulo}",
                "detalle": ", ".join(keys[:30]) + (f" y {len(keys) - 30} más." if len(keys) > 30 else "."),
                "sugerencia": sugerencia,
            })

    return {"criticas": criticas, "revision": revision}


def _inferir_moneda_por_valor(montos: list) -> str:
    """
    Infiere si los montos están en ARS o USD basándose en los valores.
    Lógica de mercado agroquímico argentino 2024-2025:
    - Facturas en ARS: típicamente > 100.000 (con TC ~1000 ARS/USD)
    - Facturas en USD: típicamente entre 100 y 500.000
    - Si la mediana supera 100.000 → muy probablemente ARS
    - Si la mediana es < 50.000 → probablemente USD
    """
    montos_validos = [m for m in montos if m and m > 0]
    if not montos_validos:
        return "ARS"
    mediana = sorted(montos_validos)[len(montos_validos) // 2]
    # Umbral: si la mediana > 100.000 → ARS (ningún producto agroquímico vale 100k USD)
    return "ARS" if mediana > 100_000 else "USD"


_NUM_RE = re.compile(r"^\s*-?[\d.,]+\s*$")
_IVA_RATIOS = (1.0, 1.105, 1.21, 1.27)


def _num_estricto(v):
    """Número si la celda es SOLO un número (sin letras); si no, None."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if not _NUM_RE.match(str(v)):
        return None
    n = normalizar_monto(v)
    return n if n else None


def _relacion_iva_ok(neto, total) -> bool:
    if not neto or not total or (neto > 0) != (total > 0):
        return False
    ratio = total / neto
    return any(abs(ratio - r) <= 0.006 * r for r in _IVA_RATIOS)


def _reparar_filas_corridas(df: pd.DataFrame, mapping: dict, diag: dict = None) -> pd.DataFrame:
    """
    Algunos reportes de ERP (ej. "Listado de Facturación" de AGROSEMILLAS)
    traen renglones desalineados una columna:
      - A la DERECHA: la descripción ocupa dos celdas ("Cotiz. Actual $1292.5"
        | "Por diferencia de cambio Factura A") y el neto cae en la columna
        del total → se realinea.
      - A la IZQUIERDA, sin comprobante ni fecha, al principio de cada página:
        es el "transporte" (el reporte repite la última línea de la página
        anterior). Verificado contra ARCA: el comprobante ya cierra sin ese
        renglón → se descarta como duplicado.
    Regla (genérica, no depende del ERP): se toca un renglón SOLO si tal cual
    viene, neto y total NO guardan relación de IVA (x1 / x1,105 / x1,21 /
    x1,27) y corrido una columna SÍ.
    """
    col_art, col_neto, col_total = (mapping.get("articulo"), mapping.get("monto_neto"),
                                    mapping.get("monto_total"))
    col_num, col_fecha = mapping.get("numero_comprobante"), mapping.get("fecha")
    cols = list(df.columns)
    if not all(c in cols for c in (col_art, col_neto, col_total)):
        return df
    pos = {c: i for i, c in enumerate(cols)}
    i_art, i_neto, i_total = pos[col_art], pos[col_neto], pos[col_total]
    if not (i_art < i_neto < i_total):
        return df

    def _vacia(fila, col):
        return col not in pos or pd.isna(fila[pos[col]])

    vals = df.to_numpy(dtype=object, copy=True)
    descartar = []
    corridas_der = 0
    ultima = None   # (neto, total) de la última línea con comprobante y fecha
    for r in range(len(vals)):
        fila = vals[r]
        neto, total = _num_estricto(fila[i_neto]), _num_estricto(fila[i_total])
        if _relacion_iva_ok(neto, total):
            if not _vacia(fila, col_num) and not _vacia(fila, col_fecha):
                ultima = (neto, total)
            continue
        # Corrido a la derecha → realinear
        if i_total + 1 < len(cols) and _relacion_iva_ok(
                _num_estricto(fila[i_neto + 1]), _num_estricto(fila[i_total + 1])):
            nueva = fila.copy()
            extra = fila[i_art + 1]
            nueva[i_art] = " ".join(str(x) for x in (fila[i_art], extra)
                                    if x is not None and not pd.isna(x))
            for c in range(i_art + 1, len(cols) - 1):
                nueva[c] = fila[c + 1]
            nueva[len(cols) - 1] = None
            vals[r] = nueva
            corridas_der += 1
            if not _vacia(nueva, col_num) and not _vacia(nueva, col_fecha):
                ultima = (_num_estricto(nueva[i_neto]), _num_estricto(nueva[i_total]))
            continue
        # Corrido a la izquierda, sin comprobante ni fecha, y repite la última
        # línea → transporte de página: descartar
        n_izq, t_izq = _num_estricto(fila[i_neto - 1]), _num_estricto(fila[i_total - 1])
        if (_vacia(fila, col_num) and _vacia(fila, col_fecha) and ultima
                and _relacion_iva_ok(n_izq, t_izq)
                and abs(n_izq - ultima[0]) < 1 and abs(t_izq - ultima[1]) < 1):
            descartar.append(r)

    if not corridas_der and not descartar:
        return df
    print(f"[GESTION] Renglones corridos realineados: {corridas_der} | "
          f"transportes de página descartados (repiten la línea anterior): {len(descartar)}")
    if diag is not None:
        diag["realineadas"] = diag.get("realineadas", 0) + corridas_der
        diag["transportes_descartados"] = diag.get("transportes_descartados", 0) + len(descartar)
    out = pd.DataFrame(vals, columns=cols, index=df.index)
    return out.drop(index=out.index[descartar])


_NUM_COMP_RE = re.compile(r"\d")


def _columna_numero_partida(df: pd.DataFrame, col_num: str):
    """
    Encabezado "Comprobante" combinado sobre dos celdas (ej. FELICE): la
    columna mapeada trae solo el tipo ("ND A") y el número está en la
    columna sin nombre de al lado ("0003-00001165"). Devuelve el nombre de
    esa columna vecina, o None si no aplica.
    """
    if not col_num or col_num not in df.columns:
        return None
    cols = list(df.columns)
    i = cols.index(col_num)
    if i + 1 >= len(cols) or not str(cols[i + 1]).lower().startswith("unnamed"):
        return None
    actual = df[col_num].dropna().astype(str).head(200)
    vecina = df[cols[i + 1]].dropna().astype(str).head(200)
    if len(actual) < 3 or len(vecina) < 3:
        return None
    con_digitos = actual.str.contains(_NUM_COMP_RE).mean()
    vecina_num = vecina.str.match(r"^\s*\d[\d\s-]*$").mean()
    return cols[i + 1] if con_digitos < 0.2 and vecina_num > 0.8 else None


def _recuperar_neto(df: pd.DataFrame, mapping: dict, archivo: str, diag: dict,
                    numeros_percepcion: set = frozenset()) -> pd.DataFrame:
    """Neto ilegible (dos importes encimados en un PDF) o en 0 aunque el renglón tiene cantidad, precio y
    total: se toma cantidad × precio. Solo si en ese archivo el neto ES cantidad × precio (en el 90% de
    los renglones o más), y cada renglón corregido queda en el aviso. Un neto en 0 sin otro importe es
    una bonificación o una entrega sin cargo: no se toca. Una percepción tampoco: su neto es 0."""
    col_neto, col_cant = mapping.get("monto_neto"), mapping.get("cantidad")
    if not col_neto or not col_cant or col_neto not in df.columns or col_cant not in df.columns:
        return df
    usadas = {v for v in mapping.values() if v}
    precios = [c for c in df.columns if c not in usadas and re.search(r"PRECIO|P\.? ?UNIT|UNITARIO", str(c).upper())
               and not re.search(r"LISTA|TOTAL", str(c).upper())]
    if not precios:
        return df
    col_num, col_pv = mapping.get("numero_comprobante"), mapping.get("punto_venta")

    def _es_percepcion(fila) -> bool:
        if any(re.search(r"PERCEP|RETENC", str(v).upper()) for v in fila.values):
            return True
        pv = fila.get(col_pv) if col_pv and col_pv != col_num else None
        con_pv = pv is not None and not pd.isna(pv) and str(pv).strip()
        numero = (normalizar_numero_comprobante(pv=pv, num=fila.get(col_num)) if con_pv
                  else normalizar_numero_comprobante(valor_combinado=fila.get(col_num)))
        return numero in numeros_percepcion

    neto = [normalizar_monto(v) for v in df[col_neto]]
    cant = [normalizar_monto(v) for v in df[col_cant]]
    for col_precio in precios:
        cuenta = [c * normalizar_monto(p) for c, p in zip(cant, df[col_precio])]
        con_dato = [(n, x) for n, x in zip(neto, cuenta) if n and x]
        if len(con_dato) < 20 or sum(abs(n - x) <= 1 + 0.005 * abs(n) for n, x in con_dato) < 0.9 * len(con_dato):
            continue
        otros = [c for c in df.columns if c not in usadas and c != col_precio
                 and re.search(r"TOTAL|IMPORTE|BRUTO|FINAL", str(c).upper())]
        corregidos = {}
        for i, (n, x) in enumerate(zip(neto, cuenta)):
            if n or abs(x) < 0.01:
                continue
            crudo = str(df[col_neto].iloc[i])
            ilegible = bool(re.search(r"[1-9]", crudo))
            if ((ilegible or any(abs(normalizar_monto(df[c].iloc[i])) >= 0.99 * abs(x) for c in otros))
                    and not _es_percepcion(df.iloc[i])):
                corregidos[i] = (x, crudo)
        if not corregidos:
            return df
        df = df.copy()
        vals = df[col_neto].astype(object).tolist()
        for i, (x, crudo) in corregidos.items():
            vals[i] = round(x, 2)
            if diag is not None:
                fila = df.iloc[i]
                diag.setdefault("neto_recuperado", []).append({
                    "archivo": archivo, "comprobante": str(fila.get(mapping.get("numero_comprobante")) or ""),
                    "cliente": str(fila.get(mapping.get("cliente")) or ""), "leido": crudo, "neto": round(x, 2)})
        df[col_neto] = vals
        print(f"[GESTION] '{archivo}': {len(corregidos)} renglones con el neto en 0 o ilegible → cantidad × '{col_precio}'")
        return df
    return df


def _procesar_gestion(df: pd.DataFrame, tc_map: dict, mapping: dict = None,
                      tipo_inferido: str = None, archivo: str = "",
                      diag: dict = None, conf_lectura: dict = None,
                      numeros_percepcion: set = frozenset()) -> list:
    """
    Procesa la bajada de gestión usando el mapping detectado por smart_parser.
    El df tiene columnas con sus nombres ORIGINALES del ERP.
    El mapping indica qué columna original corresponde a cada campo estándar.

    tipo_inferido: "NC" | "ND" | None — tipo forzado si se detectó en el título del reporte.
    archivo: nombre del archivo original (para mensajes de error ubicables).
    diag: dict acumulador opcional. Se llenan listas:
          - "sin_fecha": filas omitidas por no tener fecha (suelen ser totales)
          - "sin_tc":    filas con monto en ARS que no se pudieron pasar a USD
                         (falta cotización para esa fecha)
    """
    mapping = mapping or {}
    if diag is not None:
        diag.setdefault("sin_fecha", [])
        diag.setdefault("sin_tc", [])

    col_tipo      = mapping.get("tipo_comprobante")
    col_pv        = mapping.get("punto_venta")
    if col_pv and col_pv == mapping.get("numero_comprobante"):
        col_pv = None   # PV y número en la misma columna ("FC A 3-395"): se separan del número combinado
    col_num       = mapping.get("numero_comprobante")
    col_fecha     = mapping.get("fecha")
    col_cliente   = mapping.get("cliente")
    col_cuit      = mapping.get("cuit_cliente")
    col_moneda    = mapping.get("moneda")
    col_tc        = mapping.get("tipo_cambio")
    col_neto      = mapping.get("monto_neto")
    col_total     = mapping.get("monto_total")
    col_total_usd = mapping.get("monto_total_usd")  # columna explícita en USD
    col_articulo  = mapping.get("articulo")
    col_cantidad  = mapping.get("cantidad")
    col_comp_asoc = mapping.get("comprobante_asociado")

    # Reportes agrupados por producto ("Producto: X" como cabecera de grupo):
    # reconstruir el artículo por línea con forward-fill y descartar las cabeceras.
    # Este es el ÚNICO lugar donde se procesa la gestión → garantiza que el detalle
    # de productos del Análisis Producto Ventas use exactamente los mismos registros que el total.
    _prod_ff, _header_mask = _detectar_grupos_producto(df, col_num, col_fecha)
    if _prod_ff is not None:
        df = df.copy()
        df["__articulo__"] = _prod_ff
        df = df[~_header_mask]
        col_articulo = "__articulo__"

    # Número de comprobante partido en dos celdas (tipo | número)
    col_num_extra = _columna_numero_partida(df, col_num)
    if col_num_extra:
        print(f"[GESTION] '{col_num}' trae solo el tipo; el número está en "
              f"'{col_num_extra}' → se combinan")

    # Renglones desalineados una columna (descripción partida, saltos de página)
    df = _reparar_filas_corridas(df, {**mapping, "articulo": col_articulo}, diag)

    df = _recuperar_neto(df, mapping, archivo, diag, numeros_percepcion)

    # Neto en dos columnas (gravado + no gravado/exento): se suman en una sola, sin IVA.
    col_no_grav = mapping.get("monto_no_gravado")
    if "monto_no_gravado" not in mapping and re.search(r"GRAVAD", str(col_neto or "").upper()):
        # Lectura aprobada antes de que existiera este campo: el neto es solo lo gravado
        usadas_ng = {v for v in mapping.values() if v}
        col_no_grav = next((c for c in df.columns if c not in usadas_ng
                            and re.search(r"NO\s*GRAVAD|EXENT", str(c).upper())), None)
    if col_neto and col_no_grav and col_no_grav in df.columns and col_no_grav != col_neto:
        df = df.copy()
        df["__neto_total__"] = [normalizar_monto(a) + normalizar_monto(b)
                                for a, b in zip(df[col_neto], df[col_no_grav])]
        print(f"[GESTION] Neto = '{col_neto}' + '{col_no_grav}' (no gravado / exento)")
        col_neto = "__neto_total__"

    # Columna de monto a usar: neto > total > total_usd
    # Neto es la base de comparación correcta para auditoría (excluye IVA)
    col_monto_base = col_neto or col_total
    if col_neto:
        print(f"[GESTION] Usando monto NETO: '{col_neto}'")
    elif col_total:
        print(f"[GESTION] Monto neto no encontrado — usando TOTAL: '{col_total}' (puede incluir IVA)")

    # El TC del ERP se usa SOLO para reconstruir ARS cuando el archivo exporta
    # únicamente en USD (Caso B). Para la conversión ARS→USD siempre se usa
    # el TC del usuario (tc_map). Nunca se usa el TC del ERP para convertir ARS.
    if col_tc:
        print(f"[GESTION] Columna TC del ERP detectada ('{col_tc}') — "
              f"ignorada para conversión, se usa el TC del archivo del usuario")

    # Columnas de importes sin usar: de ahí sale la percepción de las notas con neto 0
    cols_importe = []
    if numeros_percepcion:
        usadas = {v for v in mapping.values() if v}
        cols_importe = [c for c in dict.fromkeys(df.columns) if c not in usadas and not str(c).startswith("__")]

    # Rubro con el que el ERP agrupa el artículo: contexto para clasificar los productos
    cols_rubro = columnas_rubro(df.columns, {v for v in mapping.values() if v})

    # Pre-calcular moneda inferida si no hay columna de moneda ni de total USD
    moneda_global = None
    if not conf_lectura and not col_moneda and not col_total_usd and col_monto_base:
        # Leer muestra de montos para inferir moneda por valor
        muestra_montos = []
        for _, row in df.head(50).iterrows():
            m = normalizar_monto(row.get(col_monto_base))
            if m > 0:
                muestra_montos.append(m)
        moneda_global = _inferir_moneda_por_valor(muestra_montos)
        print(f"[GESTION] Moneda inferida por valor (mediana de muestra): {moneda_global}")

    registros = []
    for row in filas(df):
        usd_sin_tc = False
        usd_alt_tc = None
        try:
            # Fecha — columna crítica
            fecha_raw = row.get(col_fecha) if col_fecha else None
            fecha = parse_fecha(fecha_raw)
            if pd.isna(fecha):
                if diag is not None:
                    _mon = normalizar_monto(row.get(col_monto_base)) if col_monto_base else 0
                    diag["sin_fecha_total"] = diag.get("sin_fecha_total", 0) + 1
                    if _mon:
                        diag["sin_fecha_con_monto"] = diag.get("sin_fecha_con_monto", 0) + 1
                        diag["sin_fecha_monto_original"] = diag.get("sin_fecha_monto_original", 0) + _mon
                if diag is not None and len(diag["sin_fecha"]) < 20:
                    _cli = str(row.get(col_cliente, "") if col_cliente else "").strip()
                    diag["sin_fecha"].append({
                        "archivo": archivo,
                        "cliente": _cli or "(vacío)",
                        "monto_original": _mon,
                    })
                continue

            # Tipo de comprobante: prioridad → columna > título del reporte > FC por defecto
            usd_alternativo = None
            otra_moneda = None
            numero_raw = row.get(col_num) if col_num else ""
            if col_num_extra:
                partes = [row.get(col_num), row.get(col_num_extra)]
                numero_raw = " ".join(str(x).strip() for x in partes
                                      if x is not None and not pd.isna(x))
            if col_tipo:
                tipo = normalizar_tipo_comprobante(row.get(col_tipo))
            elif tipo_inferido:
                tipo = tipo_inferido
            else:
                # Sin columna de tipo: probar el prefijo del número combinado
                # ("NC A 3-51" → NC). Si no hay prefijo, FC.
                tipo = tipo_desde_comprobante(numero_raw) or "FC"

            pv_raw = row.get(col_pv) if col_pv else None

            if pv_raw is not None and not pd.isna(pv_raw) and str(pv_raw).strip():
                numero = normalizar_numero_comprobante(pv=pv_raw, num=numero_raw)
            else:
                numero = normalizar_numero_comprobante(valor_combinado=numero_raw)

            # ── Conversión de montos ─────────────────────────────────────────
            #
            # REGLA: el TC del usuario (tc_map) es siempre la fuente de verdad.
            # El TC del ERP NUNCA se usa para convertir ARS→USD.
            #
            # Caso A (normal): el archivo tiene columna ARS (neto o total)
            #   → leer ARS y dividir por TC del usuario
            #   → ignorar completamente el TC del ERP y la columna USD del ERP
            #
            # Caso B (especial): el archivo solo exporta en USD y tiene su propio TC
            #   → reconstruir ARS = USD_erp × TC_erp
            #   → convertir ARS → USD con el TC del usuario
            #   → resultado diferente al USD del ERP si sus TCs difieren
            #
            # Caso C: el archivo exporta en USD real (moneda USD, sin TC o TC=0)
            #   → usar USD directamente (no hay ARS para reconstruir)

            tc_row = 0
            if col_monto_base and conf_lectura:
                # Lectura CONFIRMADA por el auditor (vista previa): la moneda de
                # cada fila sale de lo que eligió (todo $, todo US$ o columna de
                # moneda) y los pesos se pasan a USD con la cotización de la
                # operación si el archivo la trae; si no, con el maestro.
                from .lectura_service import moneda_de_fila, numero_cotizacion
                monto_original = normalizar_monto(row.get(col_monto_base))
                moneda = moneda_de_fila(conf_lectura, row.get(col_moneda) if col_moneda else None)
                tc_op = normalizar_monto(row.get(col_tc)) if col_tc else 0
                if not tc_op and col_moneda and moneda == "USD":
                    # La columna de moneda es la cotización de la operación
                    tc_op = numero_cotizacion(row.get(col_moneda)) or 0
                monto_usd, usd_sin_tc = a_usd_bcra(monto_original, moneda, tc_op, fecha, tc_map)
                if usd_sin_tc:
                    usd_alt_tc = usd_via_tc(monto_usd, tc_op, fecha, tc_map)
                # La misma fila leída en la otra moneda, por si ARCA muestra que la aprobada está mal
                m2 = "ARS" if usd_sin_tc else "USD"
                usd2, sin2 = a_usd_bcra(monto_original, m2, tc_op, fecha, tc_map)
                valor_m = row.get(col_moneda) if col_moneda else None
                if numero_cotizacion(valor_m) is not None:      # columna de cotización: un valor por día
                    valor_m = "1" if numero_cotizacion(valor_m) == 1 else "cotización"
                otra_moneda = {"usd": usd2, "moneda": m2, "sin_tc": bool(sin2), "valor": str(valor_m or "").strip(),
                               "via": usd_via_tc(usd2, tc_op, fecha, tc_map) if sin2 else None}
            elif col_monto_base:
                # Caso A — fuente ARS disponible: usa SIEMPRE TC del usuario
                monto_original = normalizar_monto(row.get(col_monto_base))
                if col_moneda:
                    moneda = str(row.get(col_moneda, "ARS")).upper().strip() or "ARS"
                else:
                    moneda = moneda_global or "ARS"

                # ── Detección de "moneda de operación" vs "moneda del monto" ──
                # Algunos ERP (ej Germinare) exportan SIEMPRE en pesos, pero la
                # columna Moneda indica la moneda en la que se NOMINÓ el
                # comprobante ("Dólar" / "Peso"). En esos casos, aunque la
                # moneda diga "Dólar", el monto ESTÁ en pesos y hay que dividir
                # por la cotización del comprobante (no tratarlo como USD).
                #
                # Heurística: moneda="Dólar/USD" + cotización del archivo > 1
                # → es ARS, dividir por la cotización del comprobante (más
                #   precisa que el TC del maestro porque es la del día exacto).
                # Sin cotización del archivo (o ≤1) → es USD real.
                tc_row = normalizar_monto(row.get(col_tc)) if col_tc else 0
                moneda_dice_usd = moneda in (
                    "USD", "U$S", "DOLAR", "DÓLAR", "DOL", "$U", "USD$",
                )
                if moneda_dice_usd and tc_row > 1:
                    # Ambiguo: por defecto el monto está en ARS (caso
                    # GERMINARE) y se divide por la cotización del
                    # comprobante. Se guarda la otra lectura (monto ya en USD,
                    # caso EL GUAYABO); _calibrar_moneda_con_arca elige por
                    # archivo la que coincide con ARCA.
                    monto_usd = monto_original / tc_row
                    usd_alternativo = monto_original
                else:
                    # Caso normal: tc_row=0 fuerza a _convertir_a_usd a usar
                    # el maestro del usuario.
                    monto_usd = _convertir_a_usd(monto_original, moneda, 0, fecha, tc_map)

            elif col_total_usd:
                monto_usd_erp = normalizar_monto(row.get(col_total_usd))
                tc_erp = normalizar_monto(row.get(col_tc)) if col_tc else 0
                if tc_erp > 1:
                    # Caso B — importe en USD con su cotización: queda en USD
                    # (criterio O&G); la cotización solo sirve para clasificar
                    # una diferencia como de tipo de cambio.
                    monto_original = monto_usd_erp
                    monto_usd = monto_usd_erp
                    moneda = "USD"
                    usd_sin_tc = True
                    usd_alt_tc = usd_via_tc(monto_usd_erp, tc_erp, fecha, tc_map)
                else:
                    # Caso C — USD real sin TC del ERP: usar directo
                    monto_original = monto_usd_erp
                    monto_usd = monto_usd_erp
                    moneda = "USD"
            else:
                monto_original = 0.0
                monto_usd = 0.0
                moneda = "ARS"

            # Diagnóstico: monto en ARS sin cotización disponible para esa fecha.
            # Se chequea la DISPONIBILIDAD real del TC (no el resultado), para no
            # confundir "falta cotización" con "monto chico que da ~0 USD".
            if (diag is not None and monto_original
                    and str(moneda).upper() not in ("USD", "U$S", "DOLAR", "DÓLAR", "DOL")
                    and len(diag["sin_tc"]) < 50):
                _fecha_tc = fecha.date() if hasattr(fecha, "date") else fecha
                _tc_disp = obtener_tipo_cambio_fecha(tc_map, _fecha_tc, moneda)
                if not _tc_disp or _tc_disp <= 1:
                    diag["sin_tc"].append({
                        "archivo": archivo,
                        "fecha": fecha.strftime("%Y-%m-%d"),
                        "monto_original": monto_original,
                        "moneda": moneda,
                    })

            # El signo se resuelve por COMPROBANTE en _normalizar_signos (no
            # por renglón: un renglón de descuento negativo dentro de una FC
            # tiene que seguir restando).

            cliente_raw = str(row.get(col_cliente, "") if col_cliente else "")

            # ── Filtro universal de filas basura ────────────────────────────
            # Elimina: totalizadores, filas de producto, montos astronómicos
            # Un importe enorme puede ser solo la moneda mal leída: acá se mide con la lectura más chica y,
            # una vez corregida contra ARCA, _corregir_moneda_aprobada saca los que sigan siendo enormes.
            tope = min(abs(monto_usd), abs(otra_moneda["usd"])) if otra_moneda else monto_usd
            if _es_fila_basura_gestion(
                numero_raw=str(numero_raw or ""),
                numero_normalizado=numero,
                cliente_raw=cliente_raw,
                monto_usd=tope,
            ):
                if diag is not None and numero not in ("00000-00000000", "") and monto_original:
                    diag.setdefault("descartados", []).append(
                        {"archivo": archivo, "numero": numero, "cliente": cliente_raw, "monto_usd": round(monto_usd, 2)})
                continue

            # Normalizar comprobante_asociado al formato PV-NUM
            comp_asoc_norm = ""
            if col_comp_asoc:
                ca_raw = str(row.get(col_comp_asoc, "") or "").strip()
                if ca_raw and ca_raw.lower() != "nan":
                    # Puede venir como "00008-00000859" (ya normalizado) o
                    # variantes "8-859" / "00008-859" / "859"
                    comp_asoc_norm = normalizar_numero_comprobante(valor_combinado=ca_raw)

            registros.append({
                "tipo": tipo,
                "_usd_alternativo": usd_alternativo,
                "_otra_moneda": otra_moneda,
                "tipo_raw": (str(row.get(col_tipo)).strip().upper()
                             if col_tipo and not pd.isna(row.get(col_tipo)) else None),
                "numero": numero,
                "fecha": fecha.strftime("%Y-%m-%d"),
                "cliente": cliente_raw,
                "cuit_cliente": str(row.get(col_cuit, "") if col_cuit else ""),
                "articulo": str(row.get(col_articulo, "") if col_articulo else "").strip(),
                "rubro": " / ".join(v for c in cols_rubro if (v := _texto_articulo(row.get(c)))),
                "cantidad": normalizar_monto(row.get(col_cantidad)) if col_cantidad else 0,
                "archivo": archivo,
                "moneda": moneda,
                "monto_original": monto_original,
                "monto_usd": round(monto_usd, 2),
                "comprobante_asociado": comp_asoc_norm,
                "letra": letra_gestion(row.get(col_tipo) if col_tipo else None, numero_raw),
                "key": clave_comprobante(
                    tipo, letra_gestion(row.get(col_tipo) if col_tipo else None, numero_raw), numero),
                "_usd_sin_tc": bool(usd_sin_tc),
                "_usd_via_tc": usd_alt_tc,
            })
            if numeros_percepcion and not monto_original and numero in numeros_percepcion:
                registros[-1]["_otros_importes"] = {
                    c: v for c in cols_importe if (v := _num_estricto(row.get(c)))}
        except Exception as e:
            if diag is not None:
                diag.setdefault("descartados", []).append(
                    {"archivo": archivo, "numero": str(row.get(col_num) if col_num else ""),
                     "cliente": f"error al leer el renglón: {e}"[:120], "monto_usd": None})
            continue
    return registros


def _procesar_arca(df: pd.DataFrame, tc_map: dict, mapping: dict = None) -> list:
    """Procesa comprobantes emitidos de ARCA usando el mapping del smart_parser."""
    registros = []
    mapping = mapping or {}

    col_tipo  = mapping.get("tipo_comprobante")
    col_pv    = mapping.get("punto_venta")
    col_num   = mapping.get("numero_comprobante")
    col_fecha = mapping.get("fecha")
    col_moneda = mapping.get("moneda")
    col_tc    = mapping.get("tipo_cambio")
    col_neto  = mapping.get("monto_neto")
    col_total = mapping.get("monto_total")
    col_otros_trib = next((c for c in df.columns
                           if "otros tributos" in str(c).lower().replace("_", " ")), None)
    cols_exento = [c for c in df.columns
                   if c not in (col_neto, col_total)
                   and any(k in str(c).lower().replace("_", " ") for k in ("exent", "no gravado", "no grav"))]

    # Neto > total — misma lógica que gestión para comparación consistente
    col_monto_base = col_neto or col_total
    if col_neto:
        print(f"[ARCA] Usando monto NETO: '{col_neto}'")
    elif col_total:
        print(f"[ARCA] Monto neto no encontrado — usando TOTAL: '{col_total}'")

    for row in filas(df):
        try:
            tipo = normalizar_tipo_comprobante(row.get(col_tipo, "FC"))
            fecha_raw = row.get(col_fecha)
            fecha = parse_fecha(fecha_raw)
            if pd.isna(fecha):
                continue

            pv_raw = row.get(col_pv) if col_pv else None
            num_raw = row.get(col_num) if col_num else None
            numero = normalizar_numero_comprobante(pv=pv_raw, num=num_raw)

            moneda = str(row.get(col_moneda, "ARS")).upper().strip() if col_moneda else "ARS"
            tc = normalizar_monto(row.get(col_tc)) if col_tc else 0
            monto_base = normalizar_monto(row.get(col_monto_base, 0) if col_monto_base else 0)
            # NC/ND en ARCA pueden tener neto=0 en la columna gravado — se usa el total.
            # Criterio de O&G (2026-12-21): también las ND que son solo "Otros Tributos"
            # (percepciones de IVA/IIBB) se suman con su total, como en el reproceso manual.
            solo_percepciones = False
            # De qué está compuesto el importe tomado (lo usan las posibles causas de la IA)
            composicion = "neto gravado" if monto_base else ""
            exento = sum(normalizar_monto(row.get(c, 0)) for c in cols_exento) if col_neto else 0
            total = normalizar_monto(row.get(col_total, 0)) if col_total else 0
            # El neto es gravado + exento + no gravado (sin IVA ni Otros Tributos), igual que en la
            # gestión. Si la suma supera el total, la columna de neto ya los incluía: no se suman.
            if monto_base and exento and (not total or abs(monto_base + exento) <= abs(total) + 0.05):
                monto_base += exento
                composicion = "neto gravado + exento / no gravado"
            elif monto_base == 0 and col_total and col_neto:
                otros = normalizar_monto(row.get(col_otros_trib, 0)) if col_otros_trib else 0
                solo_percepciones = bool(otros and abs(abs(total) - abs(otros)) < 0.01)
                if solo_percepciones:
                    composicion = "solo percepciones (Otros Tributos), sin neto gravado"
                elif exento and abs(abs(total) - abs(exento)) < 0.01:
                    composicion = "solo exento / no gravado, sin neto gravado"
                elif total:
                    composicion = "sin neto gravado: se toma el total" + (
                        f" (exento/no gravado {exento:,.2f}, otros tributos {otros:,.2f})" if (exento or otros) else "")
                    if exento and otros and abs(exento) < abs(total):
                        composicion = "exento / no gravado (los otros tributos no se suman)"
                # Exento con percepciones: el importe es el exento, las percepciones van aparte
                monto_base = exento if exento and otros and abs(exento) < abs(total) else total

            monto_usd, usd_sin_tc = a_usd_bcra(monto_base, moneda, tc, fecha, tc_map)
            usd_alt_tc = usd_via_tc(monto_usd, tc, fecha, tc_map) if usd_sin_tc else None

            # ARCA: NC siempre positivo → negativizar
            if tipo == "NC":
                monto_usd = -abs(monto_usd)
            else:
                monto_usd = abs(monto_usd)

            registros.append({
                "tipo": tipo,
                "numero": numero,
                "fecha": fecha.strftime("%Y-%m-%d"),
                "moneda": moneda,
                "monto_original": monto_base,
                "monto_usd_arca": round(monto_usd, 2),
                "solo_percepciones": solo_percepciones,
                "composicion_arca": composicion,
                "letra": letra_arca(row.get(col_tipo)),
                "cuit_cliente": re.sub(r"\D", "", str(row.get(mapping.get("cuit_cliente")) or ""))
                                if mapping.get("cuit_cliente") else "",
                "_usd_sin_tc": usd_sin_tc,
                "_usd_via_tc": (-abs(usd_alt_tc) if tipo == "NC" else abs(usd_alt_tc)) if usd_alt_tc else None,
                "key": clave_comprobante(tipo, letra_arca(row.get(col_tipo)), numero),
            })
        except Exception as e:
            continue

    return registros


MONEDAS_USD = ("USD", "U$S", "DOLAR", "DÓLAR", "DOL", "$U", "USD$")


def a_usd_bcra(monto: float, moneda: str, tc_comprobante: float, fecha, tc_map: dict) -> tuple:
    """Criterio O&G para pasar a USD (ARCA y gestión):

    - En pesos: pesos / cotización del día del maestro de tipos de cambio
      (Administración).
    - En dólares: quedan en dólares, tal cual. Se marca (True) para que, si el
      comprobante da diferencia contra el otro lado en pesos, se evalúe si es de
      tipo de cambio (ver _usd_via_tc / _clasificar_dif_cambio).
    """
    if not monto:
        return 0.0, False
    fecha_d = fecha.date() if hasattr(fecha, "date") else fecha
    if str(moneda or "").upper().strip() in MONEDAS_USD:
        return monto, True
    bcra = obtener_tipo_cambio_fecha(tc_map, fecha_d, "ARS")
    if bcra and bcra > 1:
        return monto / bcra, False
    print(f"[WARN] Sin cotización BCRA para {fecha_d} -> monto={monto} se ignora en total USD")
    return 0.0, False


def usd_via_tc(monto_usd: float, tc_comprobante: float, fecha, tc_map: dict):
    """Lectura alternativa de un importe en dólares: pasado a pesos con la
    cotización de la operación y de vuelta a USD con la del maestro. Solo sirve
    para decidir si una diferencia es de tipo de cambio; no es el monto del cruce."""
    if not monto_usd or not tc_comprobante or tc_comprobante <= 1:
        return None
    fecha_d = fecha.date() if hasattr(fecha, "date") else fecha
    bcra = obtener_tipo_cambio_fecha(tc_map, fecha_d, "ARS")
    return monto_usd * tc_comprobante / bcra if bcra and bcra > 1 else None


def _convertir_a_usd(monto_ars: float, moneda: str, tc_row: float, fecha, tc_map: dict) -> float:
    """Convierte un monto a USD usando la moneda, el TC del row (si existe) y el mapa de TCs."""
    if not monto_ars:
        return 0.0
    moneda_norm = (moneda or "").upper().strip()
    if moneda_norm in ("USD", "U$S", "DOLAR", "DÓLAR", "DOL", "$U", "USD$"):
        return monto_ars
    # Preferir TC del comprobante si es válido (>1 para evitar 0 o 1.0 falso)
    if tc_row and tc_row > 1:
        return monto_ars / tc_row
    # Sino buscar en el mapa de tipos de cambio
    tc_fecha = obtener_tipo_cambio_fecha(tc_map, fecha.date() if hasattr(fecha, 'date') else fecha, moneda_norm)
    if tc_fecha and tc_fecha > 1:
        return monto_ars / tc_fecha
    # Si no hay TC válido, dejarlo en ARS (no inventar) — devolvemos 0 para no inflar totales
    print(f"[WARN] Sin TC para {fecha} moneda={moneda} → monto={monto_ars} se ignora en total USD")
    return 0.0



def _cruzar_comprobantes(gestion: list, arca: list) -> list:
    """
    Cruza registros Gestión vs ARCA en tres pasos:

    Cruce de Base de Datos"{tipo}-{PV}-{NUM}".
              Si una key aparece N veces en cada lado se generan N pares.

    Análisis Producto Ventas
              Ocurre cuando el ERP no exporta la columna de Punto de Venta:
              Gestión genera key "FC-00000-00002154" y ARCA tiene "FC-00001-00002154".
              Se intenta emparejar por (tipo, NUM) ignorando el PV faltante.

    Cruce CRM
    """
    from collections import defaultdict

    # ── Índices principales ──────────────────────────────────────────────────
    arca_groups    = defaultdict(list)
    gestion_groups = defaultdict(list)
    for r in arca:
        arca_groups[r["key"]].append(r)
    for r in gestion:
        gestion_groups[r["key"]].append(r)

    # Índice secundario ARCA: (tipo, num_only) → lista de registros
    # num_only = la parte numérica tras el guion (los 8 dígitos del número)
    arca_por_tipo_num = defaultdict(list)
    for r in arca:
        _, num_part = r["numero"].split("-", 1)
        arca_por_tipo_num[(r["tipo"], num_part)].append(r)

    conciliacion  = []
    arca_usados   = set()   # id(r_arca) ya emparejados
    gestion_usados = set()  # id(r_gest) ya emparejados

    # ── Cruce de Base de Datos: Match exacto ─────────────────────────────────────────────────
    # Cuando hay múltiples registros con la misma key (mismo TIPO-PV-NUM),
    # preferir matchear gestión↔ARCA POR CUIT del cliente. Si solo hay un
    # registro de cada lado, empareja directo (caso normal).
    def _cuit_n(s):
        return "".join(c for c in str(s or "") if c.isdigit())

    all_keys = set(arca_groups.keys()) | set(gestion_groups.keys())
    for key in all_keys:
        a_list = list(arca_groups.get(key, []))
        g_list = list(gestion_groups.get(key, []))
        if not a_list or not g_list:
            continue

        # Si hay ambigüedad (más de un registro en cualquier lado), priorizar
        # match por CUIT. Para los matcheados, sacar del pool. El resto va al
        # emparejamiento por orden (legacy).
        pares = []
        if len(a_list) > 1 or len(g_list) > 1:
            arca_remain = list(a_list)
            gest_remain = list(g_list)
            for r_arca in list(arca_remain):
                cuit_a = _cuit_n(r_arca.get("cuit_cliente", ""))
                if not cuit_a:
                    continue
                for r_gest in list(gest_remain):
                    if _cuit_n(r_gest.get("cuit_cliente", "")) == cuit_a:
                        pares.append((r_arca, r_gest))
                        arca_remain.remove(r_arca)
                        gest_remain.remove(r_gest)
                        break
            # Lo que sobró: emparejar por orden
            n_resto = min(len(arca_remain), len(gest_remain))
            for i in range(n_resto):
                pares.append((arca_remain[i], gest_remain[i]))
        else:
            pares.append((a_list[0], g_list[0]))

        for r_arca, r_gest in pares:
            diff = round(r_gest["monto_usd"] - r_arca["monto_usd_arca"], 2)
            estado = "OK" if abs(diff) <= 1.0 else "DIFERENCIA"
            arca_usados.add(id(r_arca))
            gestion_usados.add(id(r_gest))
            conciliacion.append({
                "key": key,
                "tipo": r_arca["tipo"],
                "numero": r_arca["numero"],
                "fecha": r_arca["fecha"],
                "cliente": r_gest.get("cliente", ""),
                "monto_usd_arca": r_arca["monto_usd_arca"],
                "composicion_arca": r_arca.get("composicion_arca", ""),
                "monto_usd_gestion": r_gest["monto_usd"],
                "diferencia_usd": diff,
                "estado": estado,
            })

    # ── Paso 1b: gestión SIN letra contra ARCA (que siempre la tiene) ───────
    # Si el ERP no informa la letra, se empareja por tipo + número como antes.
    arca_sin_usar_por_tn = defaultdict(list)
    for r in arca:
        if id(r) not in arca_usados:
            arca_sin_usar_por_tn[(r["tipo"], r["numero"])].append(r)
    for r_gest in gestion:
        if id(r_gest) in gestion_usados or r_gest.get("letra"):
            continue
        candidatos = [r for r in arca_sin_usar_por_tn.get((r_gest["tipo"], r_gest["numero"]), [])
                      if id(r) not in arca_usados]
        if not candidatos:
            continue
        r_arca = candidatos[0]
        diff = round(r_gest["monto_usd"] - r_arca["monto_usd_arca"], 2)
        arca_usados.add(id(r_arca))
        gestion_usados.add(id(r_gest))
        conciliacion.append({
            "key": r_arca["key"],
            "tipo": r_arca["tipo"],
            "numero": r_arca["numero"],
            "fecha": r_arca["fecha"],
            "cliente": r_gest.get("cliente", ""),
            "monto_usd_arca": r_arca["monto_usd_arca"],
            "composicion_arca": r_arca.get("composicion_arca", ""),
            "monto_usd_gestion": r_gest["monto_usd"],
            "diferencia_usd": diff,
            "estado": "OK" if abs(diff) <= 1.0 else "DIFERENCIA",
        })

    # ── Análisis Producto Ventas: Fuzzy PV — Gestión sin PV válido o con PV ajeno a ARCA ─────
    #
    # Dos causas frecuentes de PV incorrecto en Gestión:
    #   a) ERP no exporta PV → normalizar_numero_comprobante() pone "00000"
    #   b) ERP usa el código de tipo AFIP como prefijo del número
    #      (ej: "0003-00000204" donde 0003 = NC-A, no el PV real)
    #      → Gestión queda con PV=00003 pero ARCA tiene PV=00001
    #
    # Estrategia: si el PV del Gestión NO aparece entre los PVs reales de ARCA,
    # intentar match por (tipo, NUM) ignorando el PV.
    # Si el PV SÍ existe en ARCA pero no hubo match exacto → SOLO_GESTION genuino.

    # PVs reales de ARCA separados por tipo (FC, NC, ND)
    # Así un PV=3 de FC no bloquea el fuzzy de NC donde "0003" es código AFIP
    from collections import defaultdict as _dd
    arca_pvs_por_tipo: dict = _dd(set)
    for r in arca:
        pv, _ = r["numero"].split("-", 1)
        arca_pvs_por_tipo[r["tipo"]].add(pv)

    def _aplicar_fuzzy(r_gest: dict) -> bool:
        """Intenta match fuzzy para r_gest. Retorna True si matcheó."""
        pv_part, num_part = r_gest["numero"].split("-", 1)
        # Solo aplicar si el PV es desconocido (00000) o no existe en ARCA para ese tipo
        if pv_part != "00000" and pv_part in arca_pvs_por_tipo[r_gest["tipo"]]:
            return False
        candidatos = arca_por_tipo_num.get((r_gest["tipo"], num_part), [])
        for r_arca in candidatos:
            if id(r_arca) in arca_usados:
                continue
            if r_gest.get("letra") and r_arca.get("letra") and r_gest["letra"] != r_arca["letra"]:
                continue   # FC A ≠ FC B aunque compartan número
            diff = round(r_gest["monto_usd"] - r_arca["monto_usd_arca"], 2)
            estado = "OK" if abs(diff) <= 1.0 else "DIFERENCIA"
            arca_usados.add(id(r_arca))
            gestion_usados.add(id(r_gest))
            conciliacion.append({
                "key": r_arca["key"],
                "tipo": r_arca["tipo"],
                "numero": r_arca["numero"],
                "fecha": r_arca["fecha"],
                "cliente": r_gest.get("cliente", ""),
                "monto_usd_arca": r_arca["monto_usd_arca"],
                "composicion_arca": r_arca.get("composicion_arca", ""),
                "monto_usd_gestion": r_gest["monto_usd"],
                "diferencia_usd": diff,
                "estado": estado,
            })
            return True
        return False

    for r_gest in gestion:
        if id(r_gest) in gestion_usados:
            continue
        _aplicar_fuzzy(r_gest)

    # ── Cruce CRM: Sobrantes ────────────────────────────────────────────────────
    for r_arca in arca:
        if id(r_arca) not in arca_usados:
            monto = r_arca["monto_usd_arca"]
            conciliacion.append({
                "key": r_arca["key"],
                "tipo": r_arca["tipo"],
                "numero": r_arca["numero"],
                "fecha": r_arca["fecha"],
                "cliente": "",
                "monto_usd_arca": monto,
                "composicion_arca": r_arca.get("composicion_arca", ""),
                "monto_usd_gestion": 0.0,
                "diferencia_usd": round(monto, 2),   # arca - gestion = arca - 0
                "estado": "SOLO_ARCA",
            })

    # Índice ARCA por (PV, NUM) sin tipo — para detectar internos que
    # comparten numero con un comprobante real en ARCA pero de otro tipo
    arca_keys_pvnum = set()
    arca_keys_full = set()    # "TIPO-PV-NUM" para chequear comprobante_asociado
    for r in arca:
        try:
            pv_part, num_part = r["numero"].split("-", 1)
            arca_keys_pvnum.add((pv_part, num_part))
            arca_keys_full.add(r["numero"])
        except ValueError:
            continue

    for r_gest in gestion:
        if id(r_gest) not in gestion_usados:
            monto = r_gest["monto_usd"]
            # Lógica de clasificación INTERNO (NC/ND no encontradas en ARCA):
            #   a) PV=0/00000  → movimiento interno por diseño del ERP
            #   b) Mismo PV-NUM existe en ARCA con OTRO tipo → es probable
            #      anulación contable interna (caso Germinare: el ERP reusa
            #      el mismo PV-NUM para una NC interna que ajusta una ND ya
            #      emitida)
            #   c) Tiene comprobante_asociado y ese asociado SÍ está en ARCA
            #      → es un ajuste financiero (interés/recargo) vinculado a
            #      una FC presentada → no se reporta a ARCA por separado
            numero = r_gest.get("numero", "") or ""
            comp_asoc = r_gest.get("comprobante_asociado", "") or ""
            es_nota = r_gest["tipo"] in ("NC", "ND")

            pv_es_cero = numero.startswith("00000-") or numero.startswith("0-")
            comparte_pvnum = False
            asociado_en_arca = False
            try:
                pv_part, num_part = numero.split("-", 1)
                comparte_pvnum = (pv_part, num_part) in arca_keys_pvnum
            except ValueError:
                pass
            if comp_asoc and comp_asoc in arca_keys_full:
                asociado_en_arca = True

            es_interno = es_nota and (pv_es_cero or comparte_pvnum or asociado_en_arca)
            estado = "INTERNO" if es_interno else "SOLO_GESTION"
            conciliacion.append({
                "key": r_gest["key"],
                "tipo": r_gest["tipo"],
                "numero": r_gest["numero"],
                "fecha": r_gest["fecha"],
                "cliente": r_gest.get("cliente", ""),
                "monto_usd_arca": 0.0,
                "monto_usd_gestion": monto,
                "diferencia_usd": round(-monto, 2),  # arca - gestion = 0 - gestion
                "estado": estado,
            })

    _marcar_pv_no_electronicos(conciliacion, arca)
    conciliacion.sort(key=lambda x: x["fecha"])
    return conciliacion


# Mínimo de comprobantes de un PV ausente en ARCA para tratarlo como PV no
# electrónico (por debajo siguen siendo SOLO_GESTION: pocos comprobantes
# sueltos de un PV desconocido son un hallazgo, no un patrón de facturación).
_MIN_COMPROBANTES_PV_NO_ELECTRONICO = 20


def _marcar_pv_no_electronicos(conciliacion: list, arca: list) -> None:
    """
    SOLO_GESTION → PV_NO_ELECTRONICO cuando el punto de venta no tiene NINGÚN
    comprobante en ARCA y en gestión tiene al menos 20. Caso típico (LUJAN):
    ventas del local con controlador fiscal (ticket / ticket factura) o
    facturas manuales con CAI, que "Mis Comprobantes Emitidos" no lista
    porque solo trae comprobantes electrónicos. Siguen sumando en ventas y en
    el Análisis Producto Ventas; lo que no se puede es validarlas contra ARCA en este cruce.
    """
    from collections import Counter
    pvs_arca = {r["numero"].split("-", 1)[0] for r in arca if "-" in r.get("numero", "")}
    candidatos = Counter(
        r["numero"].split("-", 1)[0]
        for r in conciliacion
        if r["estado"] == "SOLO_GESTION" and "-" in r.get("numero", "")
    )
    pvs = {pv for pv, n in candidatos.items()
           if pv not in pvs_arca and pv.strip("0") and n >= _MIN_COMPROBANTES_PV_NO_ELECTRONICO}
    for r in conciliacion:
        if r["estado"] == "SOLO_GESTION" and r["numero"].split("-", 1)[0] in pvs:
            r["estado"] = "PV_NO_ELECTRONICO"


def resumen_pv_no_electronicos(conciliacion: list) -> list:
    """[{pv, comprobantes, monto_usd}] de los comprobantes PV_NO_ELECTRONICO."""
    from collections import defaultdict
    acc = defaultdict(lambda: [0, 0.0])
    for r in conciliacion:
        if r.get("estado") == "PV_NO_ELECTRONICO":
            pv = str(int(r["numero"].split("-", 1)[0]))
            acc[pv][0] += 1
            acc[pv][1] += r.get("monto_usd_gestion") or 0
    return [{"pv": pv, "comprobantes": n, "monto_usd": round(m, 2)}
            for pv, (n, m) in sorted(acc.items(), key=lambda x: -x[1][0])]


def alerta_pv_no_electronicos(pvs: list) -> dict | None:
    """Aviso explicativo para el auditor (se muestra en el resultado del Cruce de Base de Datos)."""
    if not pvs:
        return None
    n = sum(p["comprobantes"] for p in pvs)
    monto = sum(p["monto_usd"] for p in pvs)
    lista = ", ".join(f"PV {p['pv']} ({p['comprobantes']:,} comp.)" for p in pvs[:8])
    return {
        "nivel": "warning",
        "titulo": (f"{n:,} comprobantes de puntos de venta sin factura electrónica "
                   f"(US$ {monto:,.2f})"),
        "detalle": (
            f"Estos puntos de venta no tienen NINGÚN comprobante en el archivo de ARCA, "
            f"pero en el sistema del distribuidor sí tienen ventas: {lista}. "
            f"Lo más probable es que sean ventas con controlador fiscal (tickets o "
            f"tickets factura del local) o facturas manuales con CAI. ARCA no las "
            f"incluye en \"Mis Comprobantes Emitidos\" porque ese listado solo trae "
            f"comprobantes electrónicos. Por eso no se marcan como error: se suman al "
            f"total de ventas y al análisis de productos (Análisis Producto Ventas), pero en este cruce "
            f"no se pueden validar contra ARCA."
        ),
        "sugerencia": (
            "Confirmá con el distribuidor que esos puntos de venta son de controlador "
            "fiscal o de facturas manuales, y pedí el respaldo (reportes Z o Libro IVA "
            "Ventas de esos puntos de venta). Si alguno debería emitir factura "
            "electrónica, esas ventas no estarían declaradas en ARCA."
        ),
    }


# Marcador de reportes ERP agrupados por producto: filas tipo "Producto: ACURON ..."
# Cubre las variantes más comunes de etiqueta de grupo entre distintos ERP.
_PROD_HEADER_RE = re.compile(
    r"^\s*(producto|productos|articulo|art[ií]culo|art[ií]culos|art\.?|item|"
    r"concepto|rubro|mercader[ií]a|insumo|descripci[oó]n|detalle)\s*:",
    re.IGNORECASE,
)


def _detectar_grupos_producto(df: pd.DataFrame, col_num: str = None, col_fecha: str = None):
    """
    Detecta reportes ERP agrupados POR PRODUCTO (caso típico de "Listado de
    Facturas por Producto" de Tango y similares): el nombre del producto aparece
    en una fila marcador "Producto: X" y las filas de detalle debajo (con cliente,
    montos y fecha) tienen el artículo vacío.

    Estrategia general (independiente del mapping, basada en contenido):
      1. Buscar la columna que contiene los marcadores "Producto:" / "Artículo:".
      2. Extraer el nombre del producto (texto tras ':' o la primera celda no vacía
         a la derecha del marcador).
      3. Forward-fill el producto hacia las filas de detalle.

    Retorna (serie_articulo_ffill, mask_filas_cabecera) o (None, None) si el
    archivo no tiene esta estructura.
    """
    # Una fila con fecha y número es un comprobante, aunque una observación empiece con
    # "PRODUCTOS: ...": no es un título de grupo.
    es_comprobante = pd.Series(False, index=df.index)
    if col_num in df.columns and col_fecha in df.columns:
        es_comprobante = (df[col_num].astype(str).str.contains(r"\d", na=False)
                          & ~df[col_num].astype(str).str.match(_PROD_HEADER_RE)
                          & df[col_fecha].map(lambda v: not pd.isna(parse_fecha(v))))

    marker_col = None
    mask = None
    for c in df.columns:
        s = df[c].astype(str)
        m = s.str.match(_PROD_HEADER_RE) & ~es_comprobante
        if m.sum() >= 2:
            marker_col, mask = c, m
            break
    if marker_col is None:
        return None, None

    cols = list(df.columns)
    mi = cols.index(marker_col)

    def _nombre_producto(row):
        cell = str(row[marker_col])
        mt = _PROD_HEADER_RE.match(cell)
        after = cell[mt.end():].strip(" :") if mt else ""
        if after:
            return after
        # nombre en una columna a la derecha del marcador
        for c in cols[mi + 1:]:
            v = row[c]
            if pd.notna(v) and str(v).strip() and str(v).strip().lower() not in ("nan", "none"):
                return str(v).strip()
        return None

    prod = pd.Series(index=df.index, dtype="object")
    prod.loc[mask] = df[mask].apply(_nombre_producto, axis=1)
    return prod.ffill(), mask
