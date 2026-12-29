"""Control de totales del Testing: cuentas exactas, hechas por el código y no por la IA.

  1. Entre pasos (controles_internos): el mismo dato tiene que dar igual en todos los pasos.
     No necesita archivo del auditor ni IA.
  2. Contra el archivo resuelto: el sistema arma la lista de sumas y totales que hay en la planilla
     (candidatos), la IA solo dice cuál corresponde a cada total (ver ai/comparador_testing.py) y la
     diferencia la calcula contrastar(). Lo que nadie explica queda como problema (sin_explicar).
"""
import re

import pandas as pd

TOL = 1.0                 # USD: por debajo es redondeo
# Tope de totales por hoja y por tipo: una hoja con 150 columnas no puede dejar afuera a las demás
MAX_POR_HOJA = {"pie": 60, "columna": 60, "celda": 60, "categoria": 60, "filas": 30}


def tolerancia_problema(valor: float) -> float:
    """Lo que puede quedar sin explicar sin ser un problema: USD 1, o el redondeo de miles de renglones."""
    return max(TOL, abs(valor or 0) * 1e-6)


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _suma(filas, campo, si=None) -> float:
    return round(sum(_n(f.get(campo)) for f in filas or [] if si is None or si(f)), 2)


def leer_datos(db, exp_id: int) -> tuple[dict, dict]:
    """({(paso, subtipo): datos}, {paso: última vez que se calculó}) con lo que usan los controles."""
    from ..models.expediente import ResultadoPaso as R
    livianos = ("resumen", "totales", "validacion", "tabla_apertura", "ranking_clientes", "ranking_productos")
    filas = db.query(R.paso, R.subtipo, R.created_at, R.datos).filter(R.expediente_id == exp_id, R.subtipo.in_(livianos)).all()
    fechas = {p: c for p, s, c, _ in filas if s == ("totales" if p in (2, 3) else "resumen")}
    return {(p, s): d for p, s, _, d in filas}, fechas


# ── Totales del sistema ───────────────────────────────────────────────────────

def _total_gestion(datos: dict, paso: int):
    """Total de gestión que muestra cada paso, con las percepciones incluidas. None si el paso no lo guardó."""
    r1 = datos.get((1, "resumen")) or {}
    if paso == 1:
        return round(_n(r1.get("monto_total_gestion_usd")), 2) if r1 else None
    t = datos.get((paso, "totales")) or {}
    if paso == 2:
        venta = (t.get("cuadre") or {}).get("total_erp_usd")
    else:
        venta = _n(t.get("total_facturado_usd")) + _n(t.get("excluido_no_producto_usd")) if "total_facturado_usd" in t else None
    return None if venta is None else round(_n(venta) + _n(r1.get("percepciones_gestion_usd")), 2)


def totales_sistema(datos: dict, paso: int) -> list[dict]:
    """Totales del paso que se comparan contra el archivo del auditor. `ajustes`: diferencias de criterio
    ya definidas, con su importe exacto."""
    r1 = datos.get((1, "resumen")) or {}
    out = []

    def total(clave, nombre, valor, que_es, unidad="usd", percepciones=0):
        if valor is None:
            return
        ajustes = [{"motivo": "Percepciones: el sistema las suma en el total y el auditor las deja en 0", "monto": round(percepciones, 2)}] \
            if abs(percepciones) > TOL else []
        out.append({"clave": clave, "nombre": nombre, "sistema": round(_n(valor), 2), "unidad": unidad,
                    "que_es": que_es, "ajustes": ajustes})
    percep_g = _n(r1.get("percepciones_gestion_usd"))
    # Los resultados anteriores a la 1.5.97 no guardaban las de ARCA (son las mismas notas, de los dos lados)
    percep_a = _n(r1.get("percepciones_arca_usd", percep_g))
    if paso == 1 and r1:
        total("arca", "Total ARCA", r1.get("monto_total_arca_usd"),
              "total facturado según ARCA/AFIP en USD, neto sin IVA, con las NC restando, de todos los comprobantes", percepciones=percep_a)
        total("gestion", "Total gestión", _total_gestion(datos, 1),
              "total facturado según el ERP (gestión) en USD, neto, ya depurado, incluidos los comprobantes que no están en ARCA",
              percepciones=percep_g)
        total("comprobantes_arca", "Comprobantes de ARCA", r1.get("total_arca"), "cantidad de comprobantes de ARCA cruzados", "cant")
        total("solo_arca", "Comprobantes solo en ARCA", r1.get("solo_arca"), "cantidad de comprobantes de ARCA que no están en el ERP", "cant")
        total("solo_gestion", "Comprobantes solo en gestión", r1.get("solo_gestion"),
              "cantidad de comprobantes del ERP que no están en ARCA", "cant")
    elif paso in (2, 3) and datos.get((paso, "totales")):
        t = datos[(paso, "totales")]
        total("gestion", "Total gestión", _total_gestion(datos, paso),
              "venta total de la base del ERP en USD (todos los artículos y conceptos)", percepciones=percep_g)
        if paso == 3:
            total("productos", "Venta de productos (sin conceptos)", t.get("total_facturado_usd"),
                  "venta en USD de los productos, sin los conceptos que no son productos")
            total("clientes", "Total del ranking de clientes", _suma(datos.get((3, "ranking_clientes")), "total_usd"),
                  "suma en USD del ranking de clientes")
        total("agro", "Total agroquímicos", t.get("total_agro_usd"),
              "venta en USD de los productos agroquímicos SI (total de la tabla de apertura)")
        total("syngenta", "Total Syngenta", t.get("total_syngenta_usd"), "venta en USD de los productos Syngenta SI")
        if paso == 2:
            total("cant_agro", "Productos agroquímicos", t.get("cant_productos_agro"), "cantidad de productos en la tabla de apertura", "cant")
    elif paso == 4 and datos.get((4, "resumen")):
        t = datos[(4, "resumen")]
        total("facturado", "Facturado Syngenta (gestión)", t.get("monto_gestion_total_usd"),
              "total en USD facturado de productos Syngenta según el ERP")
        total("crm", "Reportado en el CRM", t.get("monto_crm_total_usd"), "total en USD reportado en el CRM de Syngenta")
    return out


# ── 1. Controles entre pasos ──────────────────────────────────────────────────

def controles_internos(datos: dict, fechas: dict, paso: int) -> list[dict]:
    from ..core.pasos import nombre_paso
    out = []

    def control(nombre, a, b, donde_a, donde_b, origen=None):
        """a = lo que da este paso; b = lo que tiene que dar. origen = paso del que sale b."""
        if a is None or b is None:
            return
        dif = round(_n(a) - _n(b), 2)
        out.append({"control": nombre, "valor": round(_n(a), 2), "esperado": round(_n(b), 2), "diferencia": dif,
                    "donde": donde_a, "contra": donde_b, "ok": abs(dif) <= TOL,
                    # El otro paso se ejecutó después: alcanza con volver a ejecutar este
                    "desactualizado": bool(origen and fechas.get(origen) and fechas.get(paso) and fechas[paso] < fechas[origen])})
    este = nombre_paso(paso)
    if paso == 1:
        for a in ((datos.get((1, "validacion")) or {}).get("alertas") or []):
            if a.get("control"):
                out.append({"control": a["titulo"], "detalle": a.get("detalle"), "ok": False, "desactualizado": False,
                            "valor": None, "esperado": None, "diferencia": None, "donde": este, "contra": ""})
        return out
    if paso in (2, 3) and datos.get((paso, "totales")):
        t = datos[(paso, "totales")]
        control("Total de gestión igual al del Cruce de Base de Datos", _total_gestion(datos, paso), _total_gestion(datos, 1),
                este, nombre_paso(1), 1)
        if paso == 2:
            c, tabla = t.get("cuadre") or {}, datos.get((2, "tabla_apertura")) or []
            if c:
                control("La venta se abre completa (conceptos + no agroquímicos + agroquímicos)",
                        _n(c.get("no_productos_usd")) + _n(c.get("no_agro_usd")) + _n(c.get("agro_usd")), c.get("total_erp_usd"),
                        "Suma de las partes", "Total de la base")
            if tabla:
                control("La tabla de apertura suma el total de agroquímicos", _suma(tabla, "Total"), t.get("total_agro_usd"),
                        "Suma de la tabla", "Total agroquímicos")
                control("Los Syngenta SI de la tabla suman el total Syngenta", _suma(tabla, "Total", lambda f: f.get("syngenta") == "SI"),
                        t.get("total_syngenta_usd"), "Suma de la tabla", "Total Syngenta")
        else:
            t2 = datos.get((2, "totales")) or {}
            for rk, nom in (("ranking_clientes", "clientes"), ("ranking_productos", "productos")):
                if datos.get((3, rk)):
                    con_conceptos = "total_ranking_usd" in t      # los resultados viejos eran solo de productos
                    control(f"El ranking de {nom} suma " + ("todos los conceptos de la gestión" if con_conceptos else "la venta de productos"),
                            _suma(datos[(3, rk)], "total_usd"), t["total_ranking_usd"] if con_conceptos else t.get("total_facturado_usd"),
                            f"Suma del ranking de {nom}", "Total de la gestión" if con_conceptos else "Venta de productos")
            for k, nom in (("total_agro_usd", "agroquímicos"), ("total_syngenta_usd", "Syngenta")):
                if k in t and k in t2:
                    control(f"Total de {nom} igual al de la Tabla de Apertura", t[k], t2[k], este, nombre_paso(2), 2)
    if paso == 4 and datos.get((4, "resumen")) and datos.get((2, "totales")):
        control("Lo facturado de Syngenta es el total Syngenta de la Tabla de Apertura", datos[(4, "resumen")].get("monto_gestion_total_usd"),
                datos[(2, "totales")].get("total_syngenta_usd"), este, nombre_paso(2), 2)
    return out


# ── 2. Contra el archivo del auditor ──────────────────────────────────────────

_NO_SUMA = re.compile(r"fecha|cuit|cuil|cae|n[uú]mero|nro|n°|c[oó]d|id\b|cotiz|tipo de cambio|\btc\b|t/?c\b|precio|unitario|p\.?u\b|%|porc|a[ñn]o|\bmes\b|tel"
                      r"|\bpto|punto de venta|cpte|comprob|tipo|autoriz|\bdoc", re.I)
_USD = re.compile(r"usd|u\$s|us\$|d[oó]lar", re.I)
_MONTO = re.compile(r"usd|u\$s|d[oó]lar|importe|neto|total|monto|factur|venta|dif", re.I)


def _numeros(s: pd.Series) -> pd.Series:
    """Solo lo que es un número de punta a punta ("X 5 LTS" no lo es)."""
    directo = pd.to_numeric(s, errors="coerce")            # casi siempre ya vienen como número
    falta = s[directo.isna()]
    if len(falta):
        directo = directo.astype(float)
        directo.loc[falta.index] = _numeros_texto(falta)
    return directo


def _numeros_texto(s: pd.Series) -> pd.Series:
    t = s.astype(str).str.strip().str.replace(r"^(?:U\$S|USD|US\$|\$)\s*|\s", "", regex=True)
    neg = t.str.fullmatch(r"\(.+\)")
    t = t.str.strip("()")
    t = t.where(~t.str.contains(",", regex=False), t.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    n = pd.to_numeric(t, errors="coerce")
    return n.where(~neg.fillna(False), -n)


def _numero(v):
    """Un solo valor; None si no es un número."""
    t = re.sub(r"^(?:U\$S|USD|US\$|\$)\s*|\s", "", str(v).strip()) if v is not None and not pd.isna(v) else ""
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", t):
        return None
    return -float(t) if neg else float(t)


def _etiqueta(fila) -> str:
    return next((re.sub(r"\s+", " ", str(v)).strip() for v in fila if v is not None and not pd.isna(v) and str(v).strip() and _numero(v) is None), "")


def _sin_fila_total(n: pd.Series) -> float:
    """Suma de una columna. Si una fila es el total de las demás, no se cuenta dos veces."""
    s = float(n.sum())
    if len(n) > 3 and s:
        if ((2 * n - s).abs() <= max(0.5, abs(s) * 1e-7)).any():
            return s / 2
    return s


def candidatos(hojas: dict) -> list[dict]:
    """Todos los totales que hay en la planilla: sumas de columnas (también por categoría), filas de total,
    celdas de resumen y cantidades. hojas = {nombre: (encabezado, tabla)}; la IA elige por id y el valor sale de acá."""
    vistos, out, usados = {}, [], {}

    def agregar(valor, unidad, texto, tipo):
        if valor is None or pd.isna(valor) or abs(valor) < 0.005:
            return
        k = (unidad, round(float(valor), 2))
        if k in vistos:
            if len(vistos[k]["donde"]) < 3:
                vistos[k]["donde"].append(texto)
            return
        if usados.get((h, tipo), 0) >= MAX_POR_HOJA[tipo]:
            return
        usados[(h, tipo)] = usados.get((h, tipo), 0) + 1
        vistos[k] = {"valor": k[1], "unidad": unidad, "donde": [texto]}
        out.append(vistos[k])

    for hoja, (arriba, t) in hojas.items():
        h = f"hoja «{hoja}»"
        if len(t):
            t = t.set_axis([re.sub(r"\s+", " ", str(c)).strip() or f"col{j}" for j, c in enumerate(t.columns)], axis=1)
            t = t.loc[:, ~t.columns.duplicated()]
        cols = list(t.columns)
        # Filas de pie: casi vacías, con los totales que el auditor pone debajo (o entre medio) de los datos.
        # No se suman con la columna: cada celda es un total en sí mismo.
        pie = t.iloc[0:0]
        if len(t) > 10:
            llenas = t.notna().sum(axis=1)
            es_pie = llenas <= llenas.median() / 2
            if es_pie.mean() <= 0.1:
                pie, t = t[es_pie], t[~es_pie]
        nums = {}
        for c in cols:
            s = t[c].dropna()
            muestra = s.iloc[:: max(1, len(s) // 200)]           # columna de texto: no se convierte entera
            nums[c] = _numeros(s).dropna() if len(s) and _numeros(muestra).notna().mean() >= 0.5 else pd.Series(dtype=float)
        for i, fila in enumerate(arriba):
            texto = ""
            for j, v in enumerate(fila):
                n = _numero(v)
                if n is None:
                    texto = str(v).strip() or texto
                else:
                    agregar(n, "usd", f"{h}, fila {i + 1} arriba de los títulos, celda «{texto or (cols[j] if j < len(cols) else '')}»", "pie")
        if not len(t):
            continue
        agregar(len(t), "cant", f"{h}: cantidad de filas", "filas")
        filas_pie = list(pie.iterrows())
        celdas = [(not (_USD.search(c) or _etiqueta(fila)), i, c, _numero(fila[c]), _etiqueta(fila)[:40])
                  for i, fila in filas_pie[:5] + filas_pie[5:][-15:] for c in cols]
        for _, i, c, n, et in sorted((x for x in celdas if x[3] is not None), key=lambda x: x[0]):   # primero dólares y filas con nombre
            agregar(n, "usd", f"{h}, total al pie (fila {i + 1}{': ' + et if et else ''}), columna «{c}»", "pie")
        saltear = {c for c in cols if _NO_SUMA.search(c) and not _MONTO.search(c)}
        suman = [c for c in cols if len(nums[c]) and len(nums[c]) >= 0.8 * t[c].notna().sum() and c not in saltear]
        for c in sorted(suman, key=lambda c: not _USD.search(c)):
            agregar(_sin_fila_total(nums[c]), "usd", f"{h}, suma de la columna «{c}» ({len(nums[c])} filas)", "columna")
        montos = sorted((c for c in suman if _MONTO.search(c)), key=lambda c: not _USD.search(c))[:8]
        for c in cols:
            if c in suman:
                continue
            s = t[c].dropna()
            if s.iloc[:2000].nunique() > 15:
                continue
            s = s.astype(str).str.strip()
            vc = s[s != ""].value_counts()
            if not 1 <= len(vc) <= 12 or vc.sum() < 2:
                continue
            for val, q in vc.items():
                agregar(q, "cant", f"{h}: filas con «{c}» = «{str(val)[:60]}»", "filas")
            if 2 <= len(vc) <= 6:
                for m in montos:
                    for val, x in nums[m].groupby(s.reindex(nums[m].index)).sum().items():
                        agregar(float(x), "usd", f"{h}, suma de «{m}» donde «{c}» = «{str(val)[:60]}»", "categoria")
        # Hojas chicas (resúmenes): celda por celda
        if len(t) <= 40:
            for i, fila in t.iterrows():
                for c in cols:
                    if c not in saltear and i in nums[c].index:
                        agregar(float(nums[c][i]), "usd", f"{h}, fila «{_etiqueta(fila)[:60]}», columna «{c}»", "celda")
    for i, c in enumerate(out):
        c["id"] = f"T{i + 1}"
    return out


def texto_candidatos(cands: list[dict]) -> str:
    return "\n".join(f"{c['id']} | {c['unidad']} | {c['valor']:,.2f} | {' // '.join(c['donde'])}" for c in cands)


def resolver_elecciones(elecciones, cands: list[dict]) -> dict:
    """{clave: {valor, fuente, nota}} con lo que eligió la IA. El valor sale de la planilla, nunca de la IA."""
    por_id = {c["id"]: c for c in cands}
    out = {}
    for e in elecciones or []:
        if not isinstance(e, dict) or not e.get("clave"):
            continue
        partes = [(por_id.get(str(x.get("id"))), -1 if x.get("signo") in (-1, "-1", "-") else 1)
                  for x in (e.get("ids") or []) if isinstance(x, dict)]
        if not partes or len(partes) > 6 or any(p is None for p, _ in partes):
            continue
        out[e["clave"]] = {"valor": round(sum(p["valor"] * s for p, s in partes), 2),
                           "fuente": " ".join(("− " if s < 0 else "+ " if i else "") + p["donde"][0] for i, (p, s) in enumerate(partes)),
                           "nota": str(e.get("nota") or "")[:300]}
    return out


def contrastar(sistema: list[dict], auditor: dict) -> list[dict]:
    """Diferencia exacta de cada total (sistema − auditor), descontando los criterios ya definidos."""
    out = []
    for t in sistema:
        a = auditor.get(t["clave"])
        f = {"clave": t["clave"], "nombre": t["nombre"], "unidad": t["unidad"], "sistema": t["sistema"],
             "auditor": a["valor"] if a else None, "fuente": a["fuente"] if a else None, "nota": a["nota"] if a else None,
             "diferencia": None, "explicado": [], "sin_explicar": None}
        if a:
            dif = round(t["sistema"] - a["valor"], 2)
            f["diferencia"] = resto = dif
            for aj in t["ajustes"]:
                if abs(resto - aj["monto"]) < abs(resto) * 0.5:     # el auditor siguió el otro criterio
                    f["explicado"].append(dict(aj))
                    resto = round(resto - aj["monto"], 2)
            f["sin_explicar"] = resto
        out.append(_estado(f))
    return out


def _estado(f: dict) -> dict:
    r = f["sin_explicar"]
    lim = tolerancia_problema(f["sistema"]) if f["unidad"] == "usd" else 0
    f["estado"] = ("sin_dato" if r is None else "igual" if abs(f["diferencia"]) <= (TOL if f["unidad"] == "usd" else 0)
                   else "explicado" if abs(r) <= lim else "distinto")
    return f


def aplicar_puente(control: list[dict], puente) -> list[dict]:
    """Suma las explicaciones con importe que dio la IA y recalcula lo que queda sin explicar."""
    por_clave = {f["clave"]: f for f in control}
    for p in puente or []:
        f = por_clave.get(p.get("clave")) if isinstance(p, dict) else None
        try:
            monto = round(float(p.get("monto")), 2)
        except (TypeError, ValueError, AttributeError):
            continue
        if f and f["sin_explicar"] is not None and monto:
            f["explicado"].append({"motivo": str(p.get("motivo") or "Sin motivo")[:300], "monto": monto, "ia": True})
            f["sin_explicar"] = round(f["sin_explicar"] - monto, 2)
    return [_estado(f) for f in control]


def _fmt(v, unidad="usd") -> str:
    s = f"{_n(v):,.2f}" if unidad == "usd" else f"{_n(v):,.0f}"
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"US$ {s}" if unidad == "usd" else s


def diferencias_de_control(control: list[dict], internos: list[dict]) -> list[dict]:
    """Los controles que no cierran, como diferencias para la base de problemas. El título no lleva importes:
    así, al repetir la comparación, se actualiza el mismo problema en vez de crear otro."""
    out = []
    for c in internos:
        if c["ok"] or c["desactualizado"]:
            continue
        out.append({"titulo": f"No cierra el control: {c['control']}", "clasificacion": "sistema", "control": True,
                    "detalle": c.get("detalle") or f"{c['donde']}: {_fmt(c['valor'])}. {c['contra']}: {_fmt(c['esperado'])}. Diferencia: {_fmt(c['diferencia'])}.",
                    "causa_probable": "El mismo dato da distinto en dos lugares del sistema: es un error de cálculo, no del archivo del auditor.",
                    "evidencia": "Cuenta exacta del control de totales, sin IA.", "impacto": "", "ejemplos": [],
                    "sugerencia": "Revisar por qué los dos totales no salen de los mismos renglones."})
    for f in control:
        if f["estado"] != "distinto":
            continue
        u = f["unidad"]
        out.append({"titulo": f"{f['nombre']}: diferencia con el auditor sin explicar", "clasificacion": "sistema", "control": True,
                    "detalle": f"Sistema: {_fmt(f['sistema'], u)}. Auditor: {_fmt(f['auditor'], u)} ({f['fuente']}). "
                               f"Diferencia: {_fmt(f['diferencia'], u)}. Queda sin explicar: {_fmt(f['sin_explicar'], u)}.",
                    "causa_probable": "La comparación no encontró de dónde sale este importe.",
                    "evidencia": "Cuenta exacta del control de totales.", "impacto": "", "sugerencia": "Buscar los renglones que suman ese importe.",
                    "ejemplos": [f"Explicado: {x['motivo']} ({_fmt(x['monto'], u)})" for x in f["explicado"]]})
    return out
