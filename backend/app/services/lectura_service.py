"""Vista previa y configuración de lectura de la bajada de gestión (Cruce de Base de Datos).

Cada ERP exporta distinto: en vez de adivinar, el auditor confirma en una vista
previa qué columna es cada dato clave y cómo viene la moneda del importe. Eso
queda guardado en el archivo (config_lectura) y como perfil del DS
(perfil_lectura), que precarga los próximos archivos del mismo DS.

Datos clave (definidos por OGSA):
  1 fecha · 2 tipo · 3 número de comprobante · 4 cliente · 5 CUIT del cliente
  (opcional: si falta se completa desde ARCA por comprobante) · 6 producto ·
  7 unidades · 8 importe neto gravado · 9 cotización del USD (opcional).
Moneda del importe: todo en pesos / todo en dólares / mezclado con columna de moneda.
"""
from datetime import datetime
from typing import Optional

import pandas as pd

from ..ai.smart_parser import reparar_texto, detectar_header_row
from ..core.tabla import leer_tabla

CAMPOS_GESTION = [
    {"clave": "fecha", "label": "Fecha de comprobante", "obligatorio": True},
    {"clave": "tipo_comprobante", "label": "Tipo de comprobante", "obligatorio": True},
    {"clave": "numero_comprobante", "label": "Nro. de comprobante", "obligatorio": True},
    {"clave": "punto_venta", "label": "Punto de venta (solo si viene en otra columna)", "obligatorio": False},
    {"clave": "cliente", "label": "Nombre del cliente", "obligatorio": True},
    {"clave": "cuit_cliente", "label": "CUIT del cliente (si falta, se completa desde ARCA)", "obligatorio": False},
    {"clave": "articulo", "label": "Producto (si el archivo lo trae; las notas de ajuste pueden no tenerlo)", "obligatorio": False},
    {"clave": "cantidad", "label": "Unidades (si el archivo las trae)", "obligatorio": False},
    {"clave": "monto_neto", "label": "Importe neto sin IVA (gravado, o gravado + no gravado si viene sumado)", "obligatorio": True},
    {"clave": "monto_no_gravado", "label": "Importe no gravado / exento (solo si viene en otra columna; se suma al neto)", "obligatorio": False},
    {"clave": "tipo_cambio", "label": "Cotización del comprobante (pasa a pesos las filas en dólares)", "obligatorio": False},
    {"clave": "moneda", "label": "Moneda (si el importe viene mezclado)", "obligatorio": False},
]
CLAVES = [c["clave"] for c in CAMPOS_GESTION]
MODOS_MONEDA = ("ARS", "USD", "COLUMNA")
# Conversión a USD: siempre pesos / cotización BCRA del día (maestro de tipos de
# cambio). La cotización del archivo solo sirve para pasar a pesos las filas en USD.


# Datos del comprobante que pueden venir combinados en una sola columna
CAMPOS_COMPROBANTE = ("tipo_comprobante", "numero_comprobante", "punto_venta")


def numero_cotizacion(valor) -> Optional[float]:
    """Valor de una columna de moneda que en realidad es una cotización (ej. 1361 o 1),
    o None si es un código de moneda ("$", "USD", "Dólar")."""
    t = str(valor if valor is not None else "").strip().replace(",", ".")
    try:
        return float(t) if t and t.lower() != "nan" else None
    except ValueError:
        return None


def es_columna_cotizacion(serie) -> bool:
    """La columna "de moneda" trae cotizaciones (números) y no códigos de moneda.
    Pasa en ERP que exportan el importe en la moneda de la operación y la
    cotización del día: 1 = pesos, mayor a 1 = dólares a esa cotización."""
    vals = [v for v in serie.dropna() if str(v).strip()]
    nums = [numero_cotizacion(v) for v in vals]
    return bool(vals) and all(n is not None for n in nums) and max(nums) > 1


def _leer(path: str, header_row: int, hoja: Optional[str] = None) -> pd.DataFrame:
    """Lee la hoja elegida (por defecto la primera) desde la fila de títulos."""
    df = leer_tabla(path, sheet_name=hoja if hoja else 0, header=header_row, dtype=str)
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [reparar_texto(c) for c in df.columns]
    return df


def _sugerencia_automatica(path: str) -> tuple[int, dict]:
    """Lo que detecta solo el sistema (palabras clave / IA, con cache)."""
    from .paso1_service import leer_bajada_gestion
    try:
        _df, mapping, info = leer_bajada_gestion(path)
        return int(info.get("header_row", 0) or 0), {k: mapping.get(k) for k in CLAVES if mapping.get(k)}
    except Exception as e:
        print(f"[lectura] detección automática falló: {e}")
        return detectar_header_row(path), {}


def vista_previa(path: str, config: Optional[dict], perfil: Optional[dict],
                 header_row: Optional[int] = None, filas: int = 30, hoja: Optional[str] = None) -> dict:
    """Primeras filas del archivo + la configuración propuesta.
    Prioridad de la propuesta: la ya confirmada del archivo > perfil del DS > detección automática."""
    origen = "archivo" if config else None
    base = config
    if not base and perfil:
        base, origen = perfil, "perfil_ds"
    from ..core.tabla import hojas as _hojas, fila_de_titulos
    lista_hojas = _hojas(path)
    if hoja is None:
        hoja = (base or {}).get("hoja")
    if hoja and hoja not in lista_hojas:
        hoja = None
    if header_row is None and hoja != (base or {}).get("hoja"):
        header_row = fila_de_titulos(path, hoja or 0)   # se eligió otra hoja: su propia fila de títulos
    if header_row is None:
        header_row = (base or {}).get("header_row")
    auto_header, auto_map = (None, {})
    if header_row is None or not base:
        auto_header, auto_map = _sugerencia_automatica(path)
        if header_row is None:
            header_row = auto_header
    df = _leer(path, int(header_row or 0), hoja)
    columnas = [str(c) for c in df.columns]

    mapping = {}
    cambios_formato = []
    for k in CLAVES:
        col = (base or {}).get("mapping", {}).get(k) if base else None
        if col and col not in columnas:
            cambios_formato.append(col)     # el perfil apunta a una columna que este archivo no tiene
            col = None
        mapping[k] = col or auto_map.get(k)
    if not origen:
        origen = "automatico"

    muestra = df.head(filas).fillna("")
    valores_moneda = []
    moneda_es_cotizacion = False
    col_mon = mapping.get("moneda")
    if col_mon and col_mon in df.columns:
        moneda_es_cotizacion = es_columna_cotizacion(df[col_mon])
        valores_moneda = sorted({str(v).strip() for v in df[col_mon].dropna() if str(v).strip()})[:50]
    return {
        "header_row": int(header_row or 0),
        "hoja": hoja or (lista_hojas[0] if lista_hojas else None),
        "hojas": lista_hojas,
        "columnas": columnas,
        "filas": [[str(v) for v in fila] for fila in muestra.values.tolist()],
        "total_filas": int(len(df)),
        "campos": CAMPOS_GESTION,
        "mapping": mapping,
        "moneda_modo": (base or {}).get("moneda_modo") or ("COLUMNA" if mapping.get("moneda") else "ARS"),
        "valores_usd": (base or {}).get("valores_usd") or [],
        "valores_moneda": valores_moneda,
        "moneda_es_cotizacion": moneda_es_cotizacion,
        "origen": origen,
        "confirmado": bool(config and config.get("confirmado_en")),
        "columnas_que_faltan_del_perfil": cambios_formato,
    }


def valores_de_columna(path: str, header_row: int, columna: str, hoja: Optional[str] = None) -> list[str]:
    df = _leer(path, header_row, hoja)
    if columna not in df.columns:
        return []
    return sorted({str(v).strip() for v in df[columna].dropna() if str(v).strip()})[:50]


def validar(config: dict, path: str) -> dict:
    """Normaliza y valida lo que confirmó el auditor. Lanza ValueError si falta algo."""
    header_row = int(config.get("header_row") or 0)
    from ..core.tabla import hojas as _hojas
    lista_hojas = _hojas(path)
    hoja = config.get("hoja") or None
    if hoja and hoja not in lista_hojas:
        raise ValueError(f"El archivo no tiene una hoja '{hoja}'")
    if lista_hojas and not hoja:
        hoja = lista_hojas[0]
    columnas = [str(c) for c in _leer(path, header_row, hoja).columns]
    mapping = {k: (config.get("mapping") or {}).get(k) or None for k in CLAVES}
    for c in CAMPOS_GESTION:
        col = mapping.get(c["clave"])
        if col and col not in columnas:
            raise ValueError(f"La columna '{col}' no está en el archivo")
        if c["obligatorio"] and not col:
            raise ValueError(f"Falta elegir la columna de: {c['label']}")
    # Datos que pueden salir de una misma columna: tipo, punto de venta y número juntos ("FC A 3-395"),
    # y moneda y cotización (una columna de cotización: 1 = pesos, mayor a 1 = dólares). El resto no se repite.
    grupos = [set(CAMPOS_COMPROBANTE), {"moneda", "tipo_cambio"}]
    usadas = [v for k, v in mapping.items() if v and not any(k in g for g in grupos)]
    for g in grupos:
        usadas += list({v for k, v in mapping.items() if v and k in g})
    repetidas = {v for v in usadas if usadas.count(v) > 1}
    if repetidas:
        raise ValueError(f"La misma columna está elegida para dos datos: {', '.join(sorted(repetidas))}")
    modo = config.get("moneda_modo") or "ARS"
    if modo not in MODOS_MONEDA:
        raise ValueError("Moneda inválida")
    valores_usd = [str(v) for v in (config.get("valores_usd") or [])]
    if modo == "COLUMNA":
        if not mapping.get("moneda"):
            raise ValueError("Si el importe viene mezclado, elegí la columna que indica la moneda")
        serie = _leer(path, header_row, hoja)[mapping["moneda"]]
        distintos = {str(v).strip() for v in serie.dropna() if str(v).strip()}
        if es_columna_cotizacion(serie):
            valores_usd = []   # columna de cotización: la moneda sale del número de cada fila
        elif len(distintos) > 20:
            # Una columna de moneda tiene pocos valores ("$", "USD"...). Con muchos no es
            # una columna de moneda, y marcar a mano dejaría filas afuera sin aviso.
            raise ValueError(f"La columna '{mapping['moneda']}' tiene {len(distintos)} valores distintos: no parece "
                             f"una columna de moneda. Elegí la que dice la moneda de cada comprobante, o una "
                             f"columna de cotización (1 = pesos, mayor a 1 = dólares).")
        elif not valores_usd:
            raise ValueError("Marcá qué valores de la columna de moneda significan dólares")
    return {"header_row": header_row, "hoja": hoja, "mapping": mapping, "moneda_modo": modo,
            "valores_usd": valores_usd}


# Versión de la lectura con IA: las lecturas confirmadas a mano antes de esto se vuelven a interpretar
IA_V = 2


def aprobada(conf: Optional[dict], path: Optional[str] = None) -> bool:
    """Lectura aprobada con la IA vigente. Un Excel con varias hojas necesita además la
    hoja elegida: las lecturas anteriores leían siempre la primera, aunque los renglones
    por producto estuvieran en otra (ej. GEAR: "Principal" y "SubDetalleArticulos")."""
    if not (conf and conf.get("confirmado_en") and conf.get("ia_v") == IA_V):
        return False
    return bool(conf.get("hoja")) or not path or len(_hojas_con_datos(path)) <= 1


def _hojas_con_datos(path: str) -> list[str]:
    from ..core.tabla import hojas as _hojas
    return _hojas(path)


def confirmar(db, archivo, ds, config: dict, user_id: int, user_nombre: str = "") -> dict:
    conf = validar(config, archivo.path)
    ia = (archivo.config_lectura or {}).get("propuesta_ia") or (archivo.config_lectura or {}).get("ia") or {}
    conf.update({"confirmado_por": user_id, "confirmado_por_nombre": user_nombre,
                 "confirmado_en": datetime.utcnow().isoformat(), "ia_v": IA_V,
                 "ia": {k: ia.get(k) for k in ("explicacion_moneda", "explicacion_hoja", "explicaciones",
                                               "advertencias", "confianza", "hoja",
                                               "header_row", "mapping", "moneda_modo", "valores_usd")},
                 "corregido": bool(ia) and any(conf.get(k) != ia.get(k) for k in ("header_row", "mapping", "moneda_modo"))
                              or bool(ia.get("hoja")) and conf.get("hoja") != ia.get("hoja")})
    archivo.config_lectura = conf
    if ds is not None:
        ds.perfil_lectura = {k: conf[k] for k in ("header_row", "hoja", "mapping", "moneda_modo", "valores_usd")}
    db.commit()
    return conf


def moneda_de_fila(conf: dict, valor_columna) -> str:
    modo = conf.get("moneda_modo") or "ARS"
    if modo == "USD":
        return "USD"
    if modo == "COLUMNA":
        # Columna de cotización (número): 1 = pesos, mayor a 1 = dólares. Vale
        # para TODAS las filas, no solo para los valores que se vieron en la
        # vista previa (antes se marcaban a mano y quedaban cotizaciones afuera).
        n = numero_cotizacion(valor_columna)
        marcados = conf.get("valores_usd") or []
        marcados_son_cotizaciones = bool(marcados) and all(
            (numero_cotizacion(v) or 0) > 1 for v in marcados)
        if n is not None and (not marcados or marcados_son_cotizaciones):
            return "USD" if n > 1 else "ARS"
        return "USD" if str(valor_columna or "").strip() in set(conf.get("valores_usd") or []) else "ARS"
    return "ARS"
