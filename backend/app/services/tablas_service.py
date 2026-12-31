"""Tablas de resultados editables.

Las ediciones se guardan aparte (EdicionTabla) y además se escriben en
ResultadoPaso.datos, así TODO lo que lee esos datos (pantallas, exportaciones,
informe del Informe Ejecutivo, chat) ve la versión editada. Cuando un paso se vuelve a
correr, `reaplicar` vuelve a poner las ediciones activas sobre el resultado
nuevo (por clave de fila), para que no se pierdan.
"""
from copy import deepcopy
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from ..models.expediente import ResultadoPaso
from ..models.edicion import EdicionTabla, SnapshotTabla

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
         "Septiembre", "Octubre", "Noviembre", "Diciembre"]

# tabla → dónde vive, cómo se identifica cada fila, y qué pasos hay que volver
# a correr para que el cambio llegue a sus resultados.
TABLAS = {
    "p1_conciliacion": {"paso": 1, "subtipo": "conciliacion", "clave": ["key"],
                        "titulo": "Cruce de Base de Datos - Conciliacion por comprobante", "afecta": []},
    "p3_ranking_clientes": {"paso": 3, "subtipo": "ranking_clientes", "clave": ["cliente"],
                            "titulo": "Análisis Producto Ventas - Ranking clientes", "afecta": []},
    "p3_ranking_productos": {"paso": 3, "subtipo": "ranking_productos", "clave": ["articulo"],
                             "titulo": "Análisis Producto Ventas - Ranking productos", "afecta": []},
    "p3_muestreo": {"paso": 3, "subtipo": "muestreo", "clave": ["tipo_comprobante", "numero_comprobante"],
                    "titulo": "Análisis Producto Ventas - Muestreo", "afecta": []},
    "p2_clasificacion": {"paso": 2, "subtipo": "clasificacion", "clave": ["articulo"],
                         "titulo": "Tabla de Apertura - Clasificacion", "afecta": [2, 4, 5]},
    "p3_excluidos": {"paso": 3, "subtipo": "totales", "subclave": "excluidos_no_producto",
                     "clave": ["articulo", "motivo"], "titulo": "Análisis Producto Ventas - No productos", "afecta": []},
    "p2_tabla_apertura": {"paso": 2, "subtipo": "tabla_apertura", "clave": ["articulo"],
                          "titulo": "Tabla de Apertura - Tabla de apertura", "afecta": [5]},
    "p4_conciliacion": {"paso": 4, "subtipo": "conciliacion",
                        "clave": ["concatenado", "producto", "cuit_cliente", "cuit_crm"],
                        "titulo": "Cruce CRM - Conciliacion CRM", "afecta": [5]},
}

# Por subtipo de ResultadoPaso, qué tablas viven ahí (para reaplicar al guardar).
_POR_SUBTIPO: dict[tuple, list] = {}
for _t, _c in TABLAS.items():
    _POR_SUBTIPO.setdefault((_c["paso"], _c["subtipo"]), []).append(_t)


def claves_filas(filas: list, campos: list) -> list[str]:
    """Clave estable por fila: campos clave unidos por '|'; si se repite, '#n'.
    El frontend calcula exactamente lo mismo (lib/tablas.ts)."""
    def txt(v):
        if v is None:
            return ""
        if isinstance(v, float) and v.is_integer():
            return str(int(v))   # JSON → JS pierde el ".0": así coinciden
        return str(v)
    vistos: dict[str, int] = {}
    out = []
    for f in filas:
        base = "|".join(txt(f.get(c)) for c in campos)
        n = vistos.get(base, 0)
        vistos[base] = n + 1
        out.append(base if n == 0 else f"{base}#{n}")
    return out


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _hay(v) -> bool:
    return v not in (None, "") and _num(v) != 0


def _estado_por_montos(fila: dict, col_g: str, col_o: str, solo_otro: str, solo_g: str, ok) -> None:
    """Mismo criterio que el paso: con ambos montos → OK/DIFERENCIA según la
    tolerancia; con uno solo → SOLO_*. Estados especiales (INTERNO, PV no
    electrónico) no se tocan."""
    if fila.get("estado") in ("INTERNO", "PV_NO_ELECTRONICO"):
        return
    g, o = fila.get(col_g), fila.get(col_o)
    if _hay(g) and _hay(o):
        fila["estado"] = "OK" if ok(_num(g), _num(o)) else "DIFERENCIA"
    elif _hay(o):
        fila["estado"] = solo_otro
    elif _hay(g):
        fila["estado"] = solo_g


def _ok_p3(g: float, c: float) -> bool:
    from .crm_cruce import _monto_ok
    return _monto_ok(g, c)   # = tolerancia del Cruce CRM


def _recalcular_fila(tabla: str, fila: dict, columna: Optional[str] = None) -> None:
    """Campos derivados que tienen que seguir cerrando después de editar.
    Si se editó un monto, el estado de la fila se vuelve a calcular."""
    if tabla == "p1_conciliacion":
        if "monto_usd_gestion" in fila or "monto_usd_arca" in fila:
            fila["diferencia_usd"] = round(_num(fila.get("monto_usd_gestion")) - _num(fila.get("monto_usd_arca")), 2)
        if columna in ("monto_usd_gestion", "monto_usd_arca"):
            _estado_por_montos(fila, "monto_usd_gestion", "monto_usd_arca", "SOLO_ARCA", "SOLO_GESTION",
                               lambda g, a: abs(g - a) <= 1.0)   # = tolerancia del Cruce de Base de Datos
    elif tabla == "p4_conciliacion":
        fila["diferencia_cantidad"] = round(_num(fila.get("cantidad_gestion")) - _num(fila.get("cantidad_crm")), 4)
        fila["diferencia_monto"] = round(_num(fila.get("monto_gestion_usd")) - _num(fila.get("monto_crm_usd")), 2)
        if columna in ("monto_gestion_usd", "monto_crm_usd"):
            _estado_por_montos(fila, "monto_gestion_usd", "monto_crm_usd", "SOLO_CRM", "SOLO_GESTION", _ok_p3)
    elif tabla in ("p2_tabla_apertura", "p4_resumen"):
        fila["Total"] = round(sum(_num(fila.get(m)) for m in MESES), 2)
    elif tabla == "p2_clasificacion":
        # Syngenta es agroquímico por definición
        if str(fila.get("syngenta", "")).upper() in ("SI", "SÍ"):
            fila["agroquimico"] = "SI"


def _desc_fila(tabla: str, fila: dict) -> str:
    campos = TABLAS[tabla]["clave"]
    extra = [c for c in ("cliente", "articulo", "nombre_proveedor", "producto") if c not in campos]
    partes = [str(fila.get(c)) for c in campos + extra[:1] if fila.get(c) not in (None, "")]
    return " · ".join(partes)[:500]


def _get_resultado(db: Session, exp_id: int, tabla: str) -> Optional[ResultadoPaso]:
    c = TABLAS[tabla]
    return db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == c["paso"],
        ResultadoPaso.subtipo == c["subtipo"]).first()


def leer_filas(datos, tabla: str) -> list:
    sub = TABLAS[tabla].get("subclave")
    if sub:
        return list((datos or {}).get(sub) or [])
    return list(datos or [])


def _escribir_filas(datos, tabla: str, filas: list):
    sub = TABLAS[tabla].get("subclave")
    if sub:
        nuevo = dict(datos or {})
        nuevo[sub] = filas
        return nuevo
    return filas


def filas_actuales(db: Session, exp_id: int, tabla: str) -> list:
    r = _get_resultado(db, exp_id, tabla)
    return leer_filas(r.datos if r else None, tabla)


def guardar_cambios(db: Session, exp_id: int, tabla: str, cambios: list, user_id: int) -> dict:
    """cambios: [{fila_key, columna, valor}]. Saca la foto, aplica y registra."""
    r = _get_resultado(db, exp_id, tabla)
    if not r:
        raise ValueError("La tabla todavía no tiene resultados")
    filas = deepcopy(leer_filas(r.datos, tabla))
    claves = claves_filas(filas, TABLAS[tabla]["clave"])
    idx = {k: i for i, k in enumerate(claves)}

    reales, perdidos = [], 0
    for c in cambios:
        i = idx.get(c["fila_key"])
        if i is None:
            perdidos += 1
            continue
        actual = filas[i].get(c["columna"])
        if actual == c["valor"] or (actual in (None, "") and c["valor"] in (None, "")):
            continue
        reales.append((i, c))
    if perdidos:       # nunca descartar en silencio lo que escribió una persona
        raise ValueError(f"No se guardó: {perdidos} de {len(cambios)} cambios son de filas que ya no están en la tabla. "
                         "Actualizá la app y la pantalla, y volvé a cargarlos.")
    if not reales:
        return {"guardados": 0, "afecta": []}

    snap = SnapshotTabla(expediente_id=exp_id, paso=TABLAS[tabla]["paso"], tabla=tabla,
                         filas=leer_filas(r.datos, tabla), user_id=user_id)
    db.add(snap)
    db.flush()

    for i, c in reales:
        fila = filas[i]
        previa = db.query(EdicionTabla).filter(
            EdicionTabla.expediente_id == exp_id, EdicionTabla.tabla == tabla,
            EdicionTabla.fila_key == c["fila_key"], EdicionTabla.columna == c["columna"],
            EdicionTabla.activa == True).first()  # noqa: E712
        original = previa.valor_original if previa else fila.get(c["columna"])
        if previa:
            previa.activa = False
        db.add(EdicionTabla(
            expediente_id=exp_id, paso=TABLAS[tabla]["paso"], tabla=tabla,
            fila_key=c["fila_key"], fila_desc=_desc_fila(tabla, fila), columna=c["columna"],
            valor_original=original, valor_anterior=fila.get(c["columna"]), valor_nuevo=c["valor"],
            activa=(c["valor"] != original), snapshot_id=snap.id, user_id=user_id,
        ))
        fila[c["columna"]] = c["valor"]
        _recalcular_fila(tabla, fila, c["columna"])

    r.datos = _escribir_filas(r.datos, tabla, filas)
    r.updated_at = datetime.utcnow()
    db.commit()
    return {"guardados": len(reales), "afecta": TABLAS[tabla]["afecta"]}


def revertir(db: Session, exp_id: int, edicion_id: int, user_id: int) -> None:
    e = db.query(EdicionTabla).filter(EdicionTabla.id == edicion_id,
                                      EdicionTabla.expediente_id == exp_id).first()
    if not e or not e.activa:
        raise ValueError("Esa edición ya no está activa")
    guardar_cambios(db, exp_id, e.tabla, [{"fila_key": e.fila_key, "columna": e.columna,
                                           "valor": e.valor_original}], user_id)
    # El registro nuevo (vuelta al original) queda inactivo; marcamos la revertida.
    e = db.get(EdicionTabla, edicion_id)
    e.revertida = True
    db.commit()


def ediciones_activas(db: Session, exp_id: int, tabla: str) -> list:
    return db.query(EdicionTabla).filter(
        EdicionTabla.expediente_id == exp_id, EdicionTabla.tabla == tabla,
        EdicionTabla.activa == True).all()  # noqa: E712


def reaplicar(db: Session, exp_id: int, paso: int, subtipo: str, datos):
    """Se llama al guardar un resultado recién calculado: vuelve a poner encima
    las ediciones manuales activas. Las filas que ya no existen se ignoran."""
    for tabla in _POR_SUBTIPO.get((paso, subtipo), []):
        eds = ediciones_activas(db, exp_id, tabla)
        if not eds:
            continue
        filas = deepcopy(leer_filas(datos, tabla))
        idx = {k: i for i, k in enumerate(claves_filas(filas, TABLAS[tabla]["clave"]))}
        for e in eds:
            i = idx.get(e.fila_key)
            if i is not None:
                filas[i][e.columna] = e.valor_nuevo
                _recalcular_fila(tabla, filas[i], e.columna)
        datos = _escribir_filas(datos, tabla, filas)
    return datos


def overrides_clasificacion(db: Session, exp_id: int) -> dict:
    """{articulo: {agroquimico, syngenta}} editados a mano en la clasificación
    del Análisis Producto Ventas. El Análisis Producto Ventas los respeta al volver a correrse."""
    out: dict[str, dict] = {}
    for e in ediciones_activas(db, exp_id, "p2_clasificacion"):
        if e.columna in ("agroquimico", "syngenta"):
            articulo = e.fila_key.split("#")[0]
            out.setdefault(articulo, {})[e.columna] = str(e.valor_nuevo or "").upper().replace("SÍ", "SI")
    return out


def pasos_desactualizados(db: Session, exp_id: int, pasos_completados: list) -> list[dict]:
    """Pasos que se calcularon ANTES de una edición que los afecta."""
    avisos = {}
    for tabla, c in TABLAS.items():
        if not c["afecta"]:
            continue
        ult = db.query(EdicionTabla).filter(
            EdicionTabla.expediente_id == exp_id, EdicionTabla.tabla == tabla
        ).order_by(EdicionTabla.created_at.desc()).first()
        if not ult:
            continue
        for p in c["afecta"]:
            if p not in (pasos_completados or []):
                continue
            calc = db.query(ResultadoPaso).filter(
                ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == p,
                ResultadoPaso.subtipo != "validacion",
            ).order_by(ResultadoPaso.created_at.desc()).first()
            # created_at del resultado = cuándo se corrió ese paso por última vez
            if calc and calc.created_at and calc.created_at < ult.created_at:
                avisos.setdefault(p, set()).add(c["titulo"])
    return [{"paso": p, "por": sorted(t)} for p, t in sorted(avisos.items())]


def sincronizar_ediciones() -> None:
    """Al arrancar el servidor: vuelve a aplicar las ediciones vigentes con las
    reglas actuales (estado, diferencias, totales) y guarda si algo cambió.
    Así una regla nueva o corregida llega sola a lo que ya estaba editado."""
    from ..core.database import SessionLocal
    db = SessionLocal()
    try:
        pares = {(e.expediente_id, e.tabla) for e in
                 db.query(EdicionTabla.expediente_id, EdicionTabla.tabla)
                 .filter(EdicionTabla.activa == True).distinct()}  # noqa: E712
        cambiados = 0
        for exp_id, tabla in pares:
            if tabla not in TABLAS:
                continue
            r = _get_resultado(db, exp_id, tabla)
            if not r or r.datos is None:
                continue
            nuevo = reaplicar(db, exp_id, TABLAS[tabla]["paso"], TABLAS[tabla]["subtipo"], r.datos)
            if nuevo != r.datos:
                r.datos = nuevo
                cambiados += 1
        db.commit()
        if cambiados:
            print(f"[tablas] {cambiados} tablas editadas actualizadas con las reglas vigentes")
    except Exception as e:
        db.rollback()
        print(f"[tablas] sincronización de ediciones falló: {e}")
    finally:
        db.close()
