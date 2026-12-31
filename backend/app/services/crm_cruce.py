"""Cruce CRM por producto (lineamientos O&G).

Se cruza lo facturado Agroquímico SI / Syngenta SI (Tabla de Apertura) contra lo
reportado al CRM con tres criterios conjuntos:
    ARTÍCULO (descripción homogénea) + COMPROBANTE CONCATENADO (tipo, punto de
    venta y número) + CUIT del cliente.
Cada diferencia se justifica con reglas fijas según las definiciones de O&G
(core/justificaciones.py). Tolerancia de monto: 5% de lo facturado, redondeado
a porcentaje entero como en la planilla de O&G (5,2% es OK; 5,7% no).
"""
from datetime import date, timedelta

from ..core.justificaciones import (
    SEPARADOR, SOLO_CRM, SOLO_GESTION,
    J_TC, J_MONTO, J_UM, J_REPORTE, J_PRESENTACION, J_CUIT, J_NUMERO, J_NO_CORRESPONDE_PRODUCTO,
)
from . import equivalencias as eqv

TOLERANCIA = 0.05


def _monto_ok(facturado, reportado) -> bool:
    """Diferencia dentro del 5% de lo facturado (redondeado a porcentaje entero), o de
    centavos (bonificaciones facturadas en 0 y reportadas en 0,04)."""
    if abs(facturado - reportado) < 1:
        return True
    r = _rel(reportado, facturado)
    return r != float("inf") and round(r * 100) <= TOLERANCIA * 100


def _digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def _comprobante(numero) -> tuple:
    """'00003-00012152' / '300012152' / 'A000300012152' → (pv, número de 8 dígitos)."""
    texto = str(numero or "").strip()
    if texto.endswith(".0"):                      # número leído como decimal (300012152.0)
        texto = texto[:-2]
    d = _digitos(texto)
    if not d:
        return 0, ""
    return int(d[:-8] or 0), d[-8:].zfill(8)


def concatenado(tipo, pv, num8) -> str:
    """Como lo arma O&G: tipo + punto de venta + número (FC300012152)."""
    return f"{tipo}{pv if pv else ''}{num8}"


def _rel(a, b) -> float:
    if abs(b) < 0.005:
        return 0.0 if abs(a) < 0.005 else float("inf")
    return abs(a - b) / abs(b)


def _igual_cant(a, b) -> bool:
    return abs(a - b) <= max(0.001, 0.001 * max(abs(a), abs(b)))


def _num(v) -> str:
    return f"{v:,.4f}".rstrip("0").rstrip(".").replace(",", "X").replace(".", ",").replace("X", ".")


def _conversion(g, c):
    """Conversión automática de unidad: la cantidad cuadra al pasarla por el contenido
    del envase o de la caja (CLEARSOL DF 2X600 G: 1 caja = 1,2 kg; 12 cajas = 14,4 kg).
    El contenido sale de la presentación de la descripción homogénea (o de la del ERP).
    Devuelve el texto de la aclaración, o None si no cuadra."""
    cant_g, cant_c = g["cantidad"], c["cantidad"]
    if not cant_g or not cant_c:
        return None
    for desc in [g["producto"], *sorted(g.get("erp") or [])]:
        p = eqv._pres(desc)
        if not p:
            continue
        for f, que in ((p[1], "caja"), (p[0], "envase")):
            if not f or f == 1:
                continue
            u = p[2]
            if _rel(cant_g * f, cant_c) <= 0.02:
                return (f"Cantidad convertida: facturado {_num(cant_g)} {que}(s), reportado {_num(cant_c)} {u} "
                        f"(1 {que} = {_num(f)} {u})")
            if _rel(cant_c * f, cant_g) <= 0.02:
                return (f"Cantidad convertida: facturado {_num(cant_g)} {u}, reportado {_num(cant_c)} {que}(s) "
                        f"(1 {que} = {_num(f)} {u})")
    return None


def tc_en_fecha(tc_bcra: dict, f):
    """Cotización BCRA del día o del último día hábil anterior."""
    if not tc_bcra or not f:
        return None
    try:
        d = f if isinstance(f, date) else date.fromisoformat(str(f)[:10])
    except ValueError:
        return None
    for i in range(10):
        v = tc_bcra.get(d - timedelta(days=i))
        if v:
            return v
    return None


def _comparar(g, c) -> tuple:
    """(justificaciones, aclaración) de una línea que está en los dos lados (vacío = OK).
    La tolerancia es solo sobre el monto; la cantidad tiene que coincidir, convirtiendo
    sola la unidad cuando el DS reportó en cajas/envases y el producto se mide en kg o L."""
    aclaracion = ""
    cant_ok = _igual_cant(g["cantidad"], c["cantidad"])
    if not cant_ok:
        conv = _conversion(g, c)
        if conv:
            cant_ok, aclaracion = True, conv
    monto_ok = _monto_ok(g["monto"], c["monto"])
    if cant_ok and monto_ok:
        return [], aclaracion
    if cant_ok:
        # Si con el tipo de cambio BCRA la diferencia desaparece, es el T/C que usó el DS
        if g.get("monto_bcra") is not None and _monto_ok(g["monto_bcra"], c["monto"]):
            return [J_TC], aclaracion
        return [J_MONTO], aclaracion
    if monto_ok:
        return [J_UM], ""
    return [J_REPORTE], ""


def _signo_cantidad(filas) -> list:
    """Cantidad por comprobante con el signo del tipo: NC resta, FC/ND suma. Hay ERP que traen la
    cantidad de las NC en positivo; sin esto se compara +400 contra −400 y parece otra unidad."""
    clave = lambda f: (f["tipo"], f["num8"], f["pv"], f["cuit"])
    total = {}
    for f in filas:
        total[clave(f)] = total.get(clave(f), 0.0) + (f["cantidad"] or 0)
    return [{**f, "cantidad": -f["cantidad"]}
            if f["cantidad"] and (total[clave(f)] > 0 if f["tipo"] == "NC" else total[clave(f)] < 0) else f
            for f in filas]


def _agrupar(filas, lado) -> list:
    filas = _signo_cantidad(filas)
    grupos = {}
    for f in filas:
        k = (f["tipo"], f["num8"], f["pv"], f["cuit"], f["producto"])
        g = grupos.get(k)
        if g is None:
            g = grupos[k] = {**f, "cantidad": 0.0, "monto": 0.0, "monto_bcra": 0.0,
                             "erp": set(), "lado": lado, "usado": False}
        g["cantidad"] += f["cantidad"]
        g["monto"] += f["monto"]
        if g["monto_bcra"] is not None:
            g["monto_bcra"] = None if f.get("monto_bcra") is None else g["monto_bcra"] + f["monto_bcra"]
        if f.get("erp"):
            g["erp"].add(f["erp"])
        if not g.get("fecha") and f.get("fecha"):
            g["fecha"] = f["fecha"]
        if not g.get("cliente") and f.get("cliente"):
            g["cliente"] = f["cliente"]
    return list(grupos.values())


def _pv_ok(a, b) -> bool:
    return not a["pv"] or not b["pv"] or a["pv"] == b["pv"]


def _cuit_ok(a, b) -> bool:
    return not a["cuit"] or not b["cuit"] or a["cuit"] == b["cuit"]


# Títulos del Cruce CRM definidos por O&G, en orden: (campo, título, tipo). Los usan el informe final y el Excel
# completo; la pantalla (Paso4.tsx) tiene los mismos.
COLUMNAS = [
    ("producto", "ARTÍCULO", ""), ("fecha", "FECHA", ""), ("concatenado", "COMPROBANTE", ""), ("cuit_cliente", "CUIT", ""),
    ("cantidad_gestion", "VOLUMEN SEGÚN FACTURACIÓN", "num"), ("cantidad_crm", "VOLUMEN SEGÚN REPORTE CRM", "num"),
    ("diferencia_cantidad", "DIFERENCIA", "num"),
    ("monto_gestion_usd", "MONTO EN USD SEGÚN FACTURACIÓN", "num"), ("monto_crm_usd", "MONTO EN USD SEGÚN CRM", "num"),
    ("diferencia_monto", "DIFERENCIA", "num"),
    ("justificacion", "JUSTIFICACIÓN", "texto"), ("aclaraciones", "DETALLES", "texto"), ("comentarios_ds", "COMENTARIOS DS", "texto"),
]


def _fila(g, c, justif, aclaracion="", estado=None) -> dict:
    base = g or c
    cant_g = round(g["cantidad"], 4) if g else 0.0
    cant_c = round(c["cantidad"], 4) if c else 0.0
    monto_g = round(g["monto"], 2) if g else 0.0
    monto_c = round(c["monto"], 2) if c else 0.0
    if estado is None:
        estado = "OK" if not justif else "DIFERENCIA"
    aclaraciones = [aclaracion] if aclaracion else []
    if g and g.get("sin_equivalencia"):
        aclaraciones.append("Sin descripción homogénea segura para el producto del ERP: revisar")
    return {
        "producto": base["producto"],
        "producto_erp": ", ".join(sorted(g["erp"])) if g else "",
        "fecha": str((g or {}).get("fecha") or (c or {}).get("fecha") or "")[:10],
        "tipo_comprobante": base["tipo"],
        "numero_comprobante": base["numero"],
        "concatenado": concatenado(base["tipo"], base["pv"], base["num8"]),
        "cuit_cliente": (g or {}).get("cuit") or (c or {}).get("cuit") or "",
        "cuit_crm": (c or {}).get("cuit") or "",
        "cliente": (c or {}).get("cliente") or (g or {}).get("cliente") or "",
        "cantidad_gestion": cant_g,
        "cantidad_crm": cant_c,
        "diferencia_cantidad": round(cant_g - cant_c, 4),
        "monto_gestion_usd": monto_g,
        "monto_crm_usd": monto_c,
        "diferencia_monto": round(monto_g - monto_c, 2),
        "justificacion": SEPARADOR.join(justif),
        "aclaraciones": " · ".join(aclaraciones),
        "comentarios_ds": "",          # lo que responde el distribuidor: se carga a mano
        "estado": estado,
        "equivalencia": (g or {}).get("origen_eq", ""),
    }


def _num_parecido(a, b) -> bool:
    """Números de factura que difieren en uno o dos dígitos (error de tipeo)."""
    if len(a) != len(b):
        return False
    return sum(1 for x, y in zip(a, b) if x != y) <= 2


def cruzar(gestion: list, crm: list, comprobantes_facturados: dict) -> list:
    """gestion / crm: filas con tipo, pv, num8, numero, cuit, producto (DH), cantidad,
    monto, fecha, cliente (+ erp, monto_bcra, origen_eq, sin_equivalencia en gestión).
    comprobantes_facturados: {(tipo, num8): {"monto": total USD, "con_detalle": bool}} de
    TODA la facturación (incluye lo no Syngenta y los comprobantes sin productos)."""
    G = _agrupar(gestion, "g")
    C = _agrupar(crm, "c")
    por_comp = {}
    for c in C:
        por_comp.setdefault((c["tipo"], c["num8"]), []).append(c)
    filas = []

    def libres(g):
        return [c for c in por_comp.get((g["tipo"], g["num8"]), []) if not c["usado"] and _pv_ok(g, c)]

    # 1. Mismo producto, comprobante y CUIT
    for g in G:
        c = next((c for c in libres(g) if c["producto"] == g["producto"] and _cuit_ok(g, c)), None)
        if c:
            g["usado"] = c["usado"] = True
            filas.append(_fila(g, c, *_comparar(g, c)))
    # 2. Mismo producto y comprobante, otro CUIT
    for g in G:
        if g["usado"]:
            continue
        c = next((c for c in libres(g) if c["producto"] == g["producto"]), None)
        if c:
            g["usado"] = c["usado"] = True
            just, acl = _comparar(g, c)
            filas.append(_fila(g, c, [J_CUIT] + just,
                               " · ".join(x for x in (f"CUIT facturado {g['cuit']} · CUIT reportado {c['cuit']}", acl) if x)))
    # 3. Mismo comprobante, otro producto: otra presentación de la misma familia
    #    o directamente otro producto. Cada lado queda en su fila.
    for g in G:
        if g["usado"]:
            continue
        cands = libres(g)
        c = next((c for c in cands if eqv.misma_familia(g["producto"], c["producto"])), None)
        just = J_PRESENTACION if c else J_REPORTE
        c = c or (cands[0] if cands else None)
        if c:
            g["usado"] = c["usado"] = True
            nota = f"Se facturó {g['producto']}, se reportó {c['producto']}"
            filas.append(_fila(g, None, [just], nota))
            filas.append(_fila(None, c, [just], nota))
    # 4. Mismo producto, cantidad y monto, con otro número de factura (tipeo en el CRM)
    for g in G:
        if g["usado"]:
            continue
        c = next((c for c in C if not c["usado"] and c["tipo"] == g["tipo"] and c["producto"] == g["producto"]
                  and _cuit_ok(g, c) and _num_parecido(g["num8"], c["num8"])
                  and _igual_cant(g["cantidad"], c["cantidad"])
                  and _monto_ok(g["monto"], c["monto"])), None)
        if c:
            g["usado"] = c["usado"] = True
            filas.append(_fila(g, c, [J_NUMERO],
                               f"En el CRM figura {concatenado(c['tipo'], c['pv'], c['num8'])}"))
    # 5. Lo que quedó de un solo lado
    for g in G:
        if not g["usado"]:
            filas.append(_fila(g, None, [SOLO_GESTION], estado="SOLO_GESTION"))
    # Comprobantes de la gestión SIN detalle de productos (típico de las NC/ND del
    # ERP): no se pueden cruzar por producto, se compara el total del comprobante.
    sin_detalle = {}
    for c in C:
        info = comprobantes_facturados.get((c["tipo"], c["num8"]))
        if not c["usado"] and info and not info["con_detalle"]:
            sin_detalle.setdefault((c["tipo"], c["num8"]), []).append(c)
    for comp, cs in sin_detalle.items():
        total_g = comprobantes_facturados[comp]["monto"]
        total_c = sum(c["monto"] for c in cs)
        if _monto_ok(total_g, total_c):
            just, nota, est = [], "Comprobante sin detalle de productos en la gestión: coincide el total", "OK"
        elif abs(total_g) > abs(total_c):
            just, nota, est = [], ("Comprobante sin detalle de productos en la gestión: su total "
                                   f"(USD {total_g:,.2f}) incluye otros productos además de los reportados"), "OK"
        else:
            just, nota, est = [J_MONTO], (f"Comprobante sin detalle de productos en la gestión: total facturado "
                                          f"USD {total_g:,.2f}, reportado USD {total_c:,.2f}"), None
        for c in cs:
            c["usado"] = True
            filas.append(_fila(None, c, just, nota, estado=est))
    for c in C:
        if not c["usado"]:
            if (c["tipo"], c["num8"]) in comprobantes_facturados:
                filas.append(_fila(None, c, [J_NO_CORRESPONDE_PRODUCTO],
                                   "La factura existe pero no tiene productos Syngenta"))
            else:
                filas.append(_fila(None, c, [SOLO_CRM], estado="SOLO_CRM"))
    filas.sort(key=lambda r: (r["producto"], r["fecha"], r["concatenado"]))
    return filas
