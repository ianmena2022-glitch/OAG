"""
Análisis Producto Ventas
Ranking clientes, ranking productos, muestreo, clasificación agroquímicos,
tabla de apertura.
"""
import os
import random
import re
import unicodedata
import pandas as pd
import numpy as np
from typing import List, Dict, Optional

from ..ai.clasificador import clasificar_productos
from ..core.config import settings
from ..core.tabla import leer_tabla
from .paso1_service import (normalizar_tipo_comprobante, normalizar_monto, es_articulo_no_producto,
                            motivo_no_producto, parse_fechas, guardar_conceptos_ia, cargar_conceptos_ia,
                            es_sin_descripcion)

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
         "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


def ejecutar_tabla_apertura(
    path_bajada_norm: str,
    maestro_syngenta: List[str],
    expediente_id: int,
    anio_analisis: int,
    db=None,
) -> dict:
    """
    Paso Tabla de Apertura (va después del Cruce de Base de Datos): la IA
    clasifica los productos (agroquímico / Syngenta y conceptos que no son
    productos), se aplican las correcciones del auditor y se arma la tabla de
    apertura. Los conceptos quedan guardados para el Análisis Producto Ventas
    y el Cruce CRM.

    Si se pasa `db`, inyecta los aprendizajes activos de la clasificación
    (botón "Revisar con IA") como contexto de la IA.
    """
    df = leer_tabla(path_bajada_norm)
    df = _preparar_df(df, anio_analisis)

    # Filtrar ajustes financieros (AJUSTE DE PRECIO, INTERES, RECARGO, etc.)
    # de los análisis por producto. NO son productos vendidos — inflan los
    # rankings, la tabla de apertura y el cruce CRM.
    df_completo = df   # para que el muestreo muestre el total real del comprobante
    excluido_no_producto_usd = 0.0
    excluidos_detalle = []
    if not df.empty and "articulo" in df.columns:
        motivos = df["articulo"].apply(motivo_no_producto)
        es_no_prod = motivos != ""
        n_no_prod = int(es_no_prod.sum())
        excluido_no_producto_usd = round(float(df.loc[es_no_prod, "monto_usd"].sum()), 2)
        if n_no_prod:
            excluidos_detalle = (
                df[es_no_prod].assign(motivo=motivos[es_no_prod])
                .groupby(["articulo", "motivo"])["monto_usd"].sum().round(2)
                .reset_index().sort_values("monto_usd", key=abs, ascending=False)
                .to_dict("records")
            )
        if n_no_prod:
            print(f"[Análisis Producto Ventas] Excluidas {n_no_prod} líneas de ajustes financieros "
                  f"(AJUSTE/INTERES/RECARGO/etc) — no son productos")
            df = df[~es_no_prod].copy()

    upload_dir = os.path.join(settings.UPLOAD_DIR, str(expediente_id))
    os.makedirs(upload_dir, exist_ok=True)

    # Clasificación con IA ANTES de los rankings: la IA también marca los
    # renglones que son conceptos (ajustes financieros) aunque ninguna regla
    # fija los haya reconocido, y se excluyen igual que los de las reglas.
    productos_unicos = df["articulo"].dropna().unique().tolist()
    aprendizajes_texto = ""
    if db is not None:
        from ..models.expediente import AprendizajeIA
        items = db.query(AprendizajeIA).filter(
            AprendizajeIA.paso == 2, AprendizajeIA.activo == True
        ).order_by(AprendizajeIA.created_at.desc()).limit(20).all()
        if items:
            lineas = [f"- {a.titulo}: {a.descripcion}" for a in items]
            aprendizajes_texto = "\n".join(lineas)
            print(f"[Análisis Producto Ventas] Inyectando {len(items)} aprendizajes al clasificador IA")
    clasificaciones = clasificar_productos(productos_unicos, maestro_syngenta,
                                            aprendizajes_texto=aprendizajes_texto,
                                            contexto=_contexto_por_articulo(df))

    # Conceptos detectados por la IA → fuera del análisis por producto.
    # Se guardan por expediente para que el Cruce CRM los reconozca también.
    conceptos_ia = {c["producto"] for c in clasificaciones if c.get("concepto")}
    # Red de seguridad: un renglón "SIN DESCRIPCIÓN" (o vacío, "VARIOS", "S/D")
    # no dice qué se vendió → no se puede afirmar que sea un concepto.
    conceptos_ia = {p for p in conceptos_ia if not es_sin_descripcion(p)}
    # Red de seguridad: nada que coincida con una marca del maestro Syngenta
    # se excluye como concepto (perder una venta Syngenta es el peor error).
    if conceptos_ia and maestro_syngenta:
        conceptos_ia -= _productos_syngenta_por_marca(list(conceptos_ia), maestro_syngenta, [])
    excluidos_por_ia = []
    if conceptos_ia:
        es_concepto = df["articulo"].isin(conceptos_ia)
        excluidos_por_ia = (
            df[es_concepto].groupby("articulo")["monto_usd"].sum().round(2)
            .sort_values(key=abs, ascending=False)
            .reset_index()
            .to_dict("records")
        )
        excluido_no_producto_usd = round(
            excluido_no_producto_usd + float(df.loc[es_concepto, "monto_usd"].sum()), 2)
        print(f"[Análisis Producto Ventas] La IA marcó {len(conceptos_ia)} artículos como conceptos "
              f"(no productos): {int(es_concepto.sum())} líneas excluidas")
        df = df[~es_concepto].copy()
        clasificaciones = [c for c in clasificaciones if c["producto"] not in conceptos_ia]
        productos_unicos = [p for p in productos_unicos if p not in conceptos_ia]
    guardar_conceptos_ia(upload_dir, conceptos_ia)
    clasificacion_map = {c["producto"]: c for c in clasificaciones}

    # 6. Filtros
    #
    # AGROQUÍMICOS — usa la clasificación de la IA (es la mejor info que
    # tenemos sobre si un producto cualquiera es agro o no). Si la IA falla
    # y el producto es Syngenta (por marca), lo marcamos agro=SI igual.
    #
    # SYNGENTA — usa el MAESTRO Syngenta como ground truth, no la clasificación
    # IA. Razones:
    #   (a) El maestro es admin-curado y deterministico — la IA tiene falsos
    #       positivos y negativos.
    #   (b) Cruce CRM usa el mismo criterio (extrae marcas del CRM Syngenta) →
    #       así los totales de Análisis Producto Ventas y Cruce CRM coinciden.
    # Si el maestro está vacío caemos a la clasificación IA como fallback.
    productos_syngenta = _productos_syngenta_por_marca(
        productos_unicos, maestro_syngenta, clasificaciones
    )
    productos_agro = {c["producto"] for c in clasificaciones if c["agroquimico"] == "SI"}
    # Cualquier Syngenta es agroquímico por definición — override por si la
    # IA fallo o lo clasifico mal.
    productos_agro |= productos_syngenta

    # Correcciones manuales del auditor (tabla Clasificación editada): mandan
    # por sobre la IA y el maestro, y así llegan al Cruce CRM y al informe.
    if db is not None:
        from .tablas_service import overrides_clasificacion
        for prod, ov in overrides_clasificacion(db, expediente_id).items():
            if ov.get("syngenta") == "SI":
                productos_syngenta.add(prod); productos_agro.add(prod)
            elif ov.get("syngenta") == "NO":
                productos_syngenta.discard(prod)
            if ov.get("agroquimico") == "SI":
                productos_agro.add(prod)
            elif ov.get("agroquimico") == "NO" and prod not in productos_syngenta:
                productos_agro.discard(prod)

    df_agro = df[df["articulo"].isin(productos_agro)].copy()
    df_syngenta = df[df["articulo"].isin(productos_syngenta)].copy()

    # 5. Reporte de clasificación — la columna Syngenta refleja la decisión
    # determinística (match por marca del maestro), no la opinión de la IA.
    # La justificación textual sigue siendo la de la IA (informativa).
    reporte_clasificacion = []
    for c in clasificaciones:
        prod = c["producto"]
        es_syn = prod in productos_syngenta
        es_agro = prod in productos_agro
        reporte_clasificacion.append({
            "articulo": prod,
            "agroquimico": "SI" if es_agro else ("NO" if c["agroquimico"] in ("SI", "NO") else c["agroquimico"]),
            "syngenta": "SI" if es_syn else "NO",
            "justificacion": c.get("justificacion", ""),
        })

    # 7. Tabla de apertura: con la MISMA decisión de Syngenta que la clasificación y la hoja Syngenta
    tabla_apertura = _tabla_apertura(df_agro, {r["articulo"]: r for r in reporte_clasificacion}, anio_analisis)

    # Guardar archivos intermedios
    path_agro = os.path.join(upload_dir, "bajada_agroquimicos.xlsx")
    df_agro.to_excel(path_agro, index=False)
    # Subset Syngenta (lo que realmente usa el Cruce CRM para cruzar con el CRM)
    path_syngenta = os.path.join(upload_dir, "bajada_syngenta.xlsx")
    df_syngenta.to_excel(path_syngenta, index=False)

    totales = {
        "total_agro_usd": round(df_agro["monto_usd"].sum(), 2),
        "total_syngenta_usd": round(df_syngenta["monto_usd"].sum(), 2),
        "cant_productos_agro": len(productos_agro),
        "cant_productos_syngenta": len(productos_syngenta),
    }
    # Cuadre de punta a punta (lo que mira el auditor): Total ERP = no productos + no agroquímicos
    # + agroquímicos; agroquímicos = no Syngenta + Syngenta.
    total_erp = round(float(df_completo["monto_usd"].sum()), 2) if not df_completo.empty else 0.0
    total_productos = round(float(df["monto_usd"].sum()), 2) if not df.empty else 0.0
    totales["cuadre"] = {
        "total_erp_usd": total_erp,
        "no_productos_usd": round(total_erp - total_productos, 2),
        "no_agro_usd": round(total_productos - totales["total_agro_usd"], 2),
        "agro_usd": totales["total_agro_usd"],
        "no_syngenta_usd": round(totales["total_agro_usd"] - totales["total_syngenta_usd"], 2),
        "syngenta_usd": totales["total_syngenta_usd"],
    }
    return {
        "clasificacion": reporte_clasificacion,
        "tabla_apertura": tabla_apertura,
        "agroquimicos_path": path_agro,
        "syngenta_path": path_syngenta,
        "totales": totales,
        "guardas": _guarda_sin_clasificar(reporte_clasificacion)
                   + _guarda_sin_identificar(reporte_clasificacion, clasificaciones, df)
                   + _guarda_syngenta_a_confirmar(reporte_clasificacion, clasificaciones, maestro_syngenta) + _control_apertura(tabla_apertura, totales),
    }



def ejecutar_paso2(
    path_bajada_norm: str,
    maestro_syngenta: List[str],
    clientes_especiales: List[str],
    expediente_id: int,
    anio_analisis: int,
    db=None,
) -> dict:
    """
    Análisis Producto Ventas: rankings, muestreo, no productos y facturas a
    revisar. No llama a la IA: los conceptos que no son productos los marcó la
    IA en la Tabla de Apertura (paso anterior) y acá se excluyen igual.
    """
    df = leer_tabla(path_bajada_norm)
    df = _preparar_df(df, anio_analisis)

    # Filtrar ajustes financieros (AJUSTE DE PRECIO, INTERES, RECARGO, etc.)
    # de los análisis por producto. NO son productos vendidos — inflan los
    # rankings, la tabla de apertura y el cruce CRM.
    df_completo = df   # para que el muestreo muestre el total real del comprobante
    excluido_no_producto_usd = 0.0
    excluidos_detalle = []
    if not df.empty and "articulo" in df.columns:
        motivos = df["articulo"].apply(motivo_no_producto)
        es_no_prod = motivos != ""
        n_no_prod = int(es_no_prod.sum())
        excluido_no_producto_usd = round(float(df.loc[es_no_prod, "monto_usd"].sum()), 2)
        if n_no_prod:
            excluidos_detalle = (
                df[es_no_prod].assign(motivo=motivos[es_no_prod])
                .groupby(["articulo", "motivo"])["monto_usd"].sum().round(2)
                .reset_index().sort_values("monto_usd", key=abs, ascending=False)
                .to_dict("records")
            )
        if n_no_prod:
            print(f"[Análisis Producto Ventas] Excluidas {n_no_prod} líneas de ajustes financieros "
                  f"(AJUSTE/INTERES/RECARGO/etc) — no son productos")
            df = df[~es_no_prod].copy()

    upload_dir = os.path.join(settings.UPLOAD_DIR, str(expediente_id))
    os.makedirs(upload_dir, exist_ok=True)

    # Conceptos que la IA marcó como no-producto en la Tabla de Apertura
    conceptos_ia = cargar_conceptos_ia(upload_dir)
    excluidos_por_ia = []
    if conceptos_ia and not df.empty:
        es_concepto = df["articulo"].astype(str).str.upper().str.strip().isin(conceptos_ia)
        if es_concepto.any():
            excluidos_por_ia = (
                df[es_concepto].groupby("articulo")["monto_usd"].sum().round(2)
                .sort_values(key=abs, ascending=False)
                .reset_index()
                .to_dict("records")
            )
            excluido_no_producto_usd = round(
                excluido_no_producto_usd + float(df.loc[es_concepto, "monto_usd"].sum()), 2)
            df = df[~es_concepto].copy()
    productos_unicos = df["articulo"].dropna().unique().tolist()

    # Criterio O&G: los rankings y el muestreo llevan todos los conceptos de la bajada depurada
    # (diferencias de cambio, fletes, percepciones...), no solo los productos. Suman el total de gestión.
    df_todo = df_completo.copy()
    if "percepcion_usd" in df_todo.columns:
        df_todo["monto_usd"] = df_todo["monto_usd"] + pd.to_numeric(df_todo["percepcion_usd"], errors="coerce").fillna(0)

    # 1. Ranking clientes
    ranking_clientes = _ranking_clientes(df_todo)

    # 2. Ranking productos
    ranking_productos = _ranking_productos(df_todo)
    de_producto = set(productos_unicos)
    if "percepcion_usd" in df_todo.columns:     # renglones que solo traen una percepción
        de_producto -= set(df_todo.loc[pd.to_numeric(df_todo["percepcion_usd"], errors="coerce").fillna(0) != 0, "articulo"]) \
            - set(df.loc[df["monto_usd"] != 0, "articulo"])
    for r in ranking_productos:
        r["concepto"] = "" if r["articulo"] in de_producto else "Concepto"

    # 3. Muestreo
    muestreo = _generar_muestreo(df_todo, ranking_clientes, ranking_productos, clientes_especiales)

    # Exclusividad con Syngenta: bonificaciones/comisiones y conceptos
    # similares pueden indicar que el DS trabaja con otras marcas → alerta.
    from .paso1_service import es_concepto_comercial, nota_concepto_comercial
    excluidos_todos = excluidos_detalle + [
        {"articulo": e["articulo"], "monto_usd": e["monto_usd"], "motivo": "marcado por la IA"}
        for e in excluidos_por_ia
    ]
    for e in excluidos_todos:
        e["alerta_exclusividad"] = es_concepto_comercial(e.get("articulo"))
        e["nota_alerta"] = nota_concepto_comercial(e.get("articulo"))
    comerciales = [e for e in excluidos_todos if e["alerta_exclusividad"]]

    facturas_revisar = []
    if db is not None:
        from ..models.competidor import Competidor
        competidores = [c.nombre for c in db.query(Competidor).all()]
        facturas_revisar = facturas_a_revisar(df_completo, competidores)

    totales = {
        "facturas_revisar": facturas_revisar,
        "total_facturado_usd": round(df["monto_usd"].sum(), 2),
        "total_ranking_usd": round(float(df_todo["monto_usd"].sum()), 2),
        # Intereses, diferencias de cambio, servicios, etc. (no son productos).
        # Análisis Producto Ventas + esto = total de gestión del Cruce de Base de Datos.
        "excluido_no_producto_usd": excluido_no_producto_usd,
        # Qué se excluyó y por qué, para que el auditor lo pueda revisar
        # (las reglas y la IA pueden equivocarse: tiene que estar a la vista).
        "excluidos_no_producto": excluidos_todos,
        "alerta_exclusividad": {
            "renglones": len(comerciales),
            "probables_descuentos": sum(1 for e in comerciales if e["nota_alerta"]),
            "monto_usd": round(sum(float(e.get("monto_usd") or 0) for e in comerciales), 2),
        },
        "cant_productos": len(productos_unicos),
        "diagnostico": df.attrs.get("diagnostico", {}),
    }

    return {
        "ranking_clientes": ranking_clientes,
        "ranking_productos": ranking_productos,
        "muestreo": muestreo,
        "totales": totales,
        # Guardas determinísticas (no dependen de IA) para mostrar como alertas
        "guardas": _guardas_paso2(df, totales) + ([{
            "nivel": "warning",
            "titulo": "No se buscaron facturas a la competencia",
            "detalle": "La lista de proveedores de la competencia está vacía.",
            "sugerencia": "Un administrador la carga en Administración → Competencia. Después volvé a ejecutar este paso.",
        }] if db is not None and not competidores else []),
    }



_FORMA_JURIDICA = re.compile(r"\b(?:S\.?\s*A\.?\s*S|S\.?\s*R\.?\s*L|S\.?\s*A(?:\.?\s*[CI])*|LTDA|COOP|SOC(?:IEDAD)?|ANONIMA|"
                             r"EN COMANDITA(?: POR ACCIONES)?|ARGENTINA)\b\.?")


def _nombre_corto(empresa) -> str:
    """"CORTEVA AGRISCIENCE ARGENTINA SRL" → "CORTEVA AGRISCIENCE": cada ERP escribe distinto el
    tipo de sociedad y el resto del nombre es lo que identifica a la empresa."""
    t = unicodedata.normalize("NFD", str(empresa or "").upper())
    t = "".join(c for c in t if not unicodedata.combining(c))
    corto = re.sub(r"[^A-Z0-9]+", " ", _FORMA_JURIDICA.sub(" ", t)).strip()
    return corto if len(corto) > 2 else re.sub(r"[^A-Z0-9]+", " ", t).strip()


def facturas_a_revisar(df: pd.DataFrame, competidores: list) -> list:
    """Comprobantes a revisar por la exclusividad con Syngenta:
      - los que tienen renglones de bonificaciones/comisiones o similares,
      - los facturados a un proveedor de la competencia, o los conceptos que lo mencionan (un
        producto que trae la marca en el nombre es una venta común, no una señal).
    Una fila por comprobante, con los renglones que lo marcaron."""
    from .paso1_service import es_concepto_comercial, motivo_no_producto, nota_concepto_comercial
    from .marcas import compilar_marcas
    if df is None or df.empty:
        return []
    pat = compilar_marcas([_nombre_corto(c) for c in competidores if c and len(str(c).strip()) > 2])
    vistos: dict = {}

    def competidor_en(texto):
        if pat is None or texto is None:
            return None
        if texto not in vistos:
            m = pat.search(_nombre_corto(texto))
            vistos[texto] = m.group(0) if m else None
        return vistos[texto]

    col = lambda n: n if n in df.columns else None
    grupos: dict = {}
    for _, r in df.iterrows():
        art = r.get("articulo")
        comercial = es_concepto_comercial(art)
        comp = competidor_en(r.get(col("cliente"))) or (
            competidor_en(art) if comercial or motivo_no_producto(art) else None)
        if not comercial and not comp:
            continue
        clave = (str(r.get(col("tipo")) or ""), str(r.get(col("numero")) or ""), str(r.get(col("cliente")) or ""))
        g = grupos.setdefault(clave, {
            "tipo": clave[0], "numero": clave[1], "cliente": clave[2],
            "fecha": str(r.get(col("fecha")) or "")[:10], "renglones": [], "monto_usd": 0.0,
            "bonificacion": False, "competidor": None, "nota": "",
        })
        g["renglones"].append(str(art or ""))
        g["monto_usd"] += float(r.get("monto_usd") or 0)
        g["bonificacion"] = g["bonificacion"] or comercial
        g["competidor"] = g["competidor"] or comp
        if comercial and not g["nota"]:
            g["nota"] = nota_concepto_comercial(art)
    out = []
    for g in grupos.values():
        motivos = (["bonificación / comisión"] if g["bonificacion"] else []) + \
                  ([f"competencia: {g['competidor']}"] if g["competidor"] else [])
        out.append({"tipo": g["tipo"], "numero": g["numero"], "fecha": g["fecha"], "cliente": g["cliente"],
                    "renglones": " | ".join(sorted(set(g["renglones"])))[:500], "monto_usd": round(g["monto_usd"], 2),
                    "motivo": " + ".join(motivos), "competidor": g["competidor"] or "", "nota": g["nota"]})
    # Primero los que cruzan las dos señales, después por monto
    return sorted(out, key=lambda x: (-(("+" in x["motivo"]) * 1), -abs(x["monto_usd"])))


def _productos_syngenta_por_marca(productos_unicos: list, maestro: list,
                                  clasificaciones_ia: list) -> set:
    """
    Decide qué productos de la gestión son Syngenta combinando dos señales:

      A) MAESTRO (ground truth determinístico): substring match de marca
         contra el maestro Syngenta cargado. Mismo criterio que Cruce CRM contra
         el CRM.
      B) IA (cobertura de productos no incluidos en el maestro): la IA tiene
         conocimiento del portfolio Syngenta más allá del maestro cargado, y
         puede reconocer productos como NUVOXL, TRASPECT, VOLERIS, VIBRANCE,
         MIRAVIS, MEGAFOL, RAINBOW, etc., aunque el admin no haya subido un
         maestro 100% completo.

    Estrategia: UNIÓN de las dos señales — un producto es Syngenta si A o B
    lo marca. Esto evita que productos Syngenta válidos queden afuera por un
    maestro incompleto (que era el bug histórico).

    Si el maestro está vacío, solo se usa la IA.
    """
    # Señal B: IA dice Syngenta
    desde_ia = {c["producto"] for c in (clasificaciones_ia or [])
                if c.get("syngenta") == "SI"}

    if not maestro:
        return desde_ia

    # Señal A: maestro matching por marca
    marcas = set()
    for nombre in maestro:
        if not nombre:
            continue
        s = str(nombre).strip().upper()
        if not s:
            continue
        marcas.add(s)
        primera = s.split()[0]
        if len(primera) > 2 and primera.isalpha():
            marcas.add(primera)
    GENERICAS = {"PRODUCTO", "ARTICULO", "ITEM", "DESC", "VARIOS", "OTROS"}
    marcas -= GENERICAS

    # Palabra completa, no substring (ver services/marcas.py)
    from .marcas import compilar_marcas, contiene_marca
    patron = compilar_marcas(marcas)
    desde_maestro = {prod for prod in productos_unicos
                     if prod and contiene_marca(prod, patron)}

    # Criterio O&G: Syngenta = corresponde a un producto del maestro (DH). La coincidencia de marca es una
    # pista, no la decisión: cuando la IA ya revisó el producto contra el maestro completo y dijo que no
    # (semilla peleteada "con Cruiser", pack con un producto de otra marca "con Apron Max"), manda la IA.
    # Si la IA no respondió para ese producto, queda la coincidencia de marca (no perder una venta Syngenta).
    ia = {c["producto"]: c for c in (clasificaciones_ia or [])}
    descartados = {p for p in desde_maestro
                   if p in ia and (ia[p].get("agroquimico") == "NO" or ia[p].get("syngenta") == "NO")}
    if descartados:
        print(f"[Tabla de Apertura] Marca Syngenta en el nombre pero NO Syngenta según el maestro: "
              f"{sorted(descartados)[:10]}")
    desde_maestro -= descartados
    union = desde_maestro | desde_ia
    print(f"[Análisis Producto Ventas] Syngenta: maestro={len(desde_maestro)} + ia={len(desde_ia)} = "
          f"union {len(union)} productos. Solo IA aportó: "
          f"{len(desde_ia - desde_maestro)} adicionales.")
    return union


def _control_apertura(tabla: list, totales: dict) -> list:
    """Mismo control que hace el auditor ("Check ok"): el total de la tabla de apertura es el total de
    agroquímicos, y la suma de los productos Syngenta SI es el total Syngenta."""
    alertas = []
    suma_agro = round(sum(float(f.get("Total") or 0) for f in tabla), 2)
    suma_syn = round(sum(float(f.get("Total") or 0) for f in tabla if f.get("syngenta") == "SI"), 2)
    for nombre, tabla_v, total_v in (("agroquímicos", suma_agro, totales.get("total_agro_usd") or 0),
                                     ("Syngenta", suma_syn, totales.get("total_syngenta_usd") or 0)):
        if abs(tabla_v - total_v) > 1:
            alertas.append({
                "nivel": "error",
                "titulo": f"La tabla de apertura no cuadra con el total de {nombre}",
                "detalle": (f"La tabla suma USD {tabla_v:,.2f} y el total de {nombre} es USD {total_v:,.2f} "
                            f"(diferencia USD {tabla_v - total_v:,.2f})."),
                "sugerencia": "Volvé a ejecutar la Tabla de Apertura. Si sigue sin cuadrar, avisá a soporte.",
            })
    return alertas


def _rubros_por_articulo(df: pd.DataFrame) -> dict:
    """{articulo: rubro del ERP más frecuente}. Vacío si el ERP no trae rubro o la bajada
    normalizada es anterior a que se guardara."""
    if df.empty or "rubro" not in df.columns:
        return {}
    r = df.loc[df["rubro"].notna() & (df["rubro"].astype(str).str.strip() != ""), ["articulo", "rubro"]]
    return r.groupby("articulo")["rubro"].agg(lambda s: s.value_counts().index[0]).to_dict()


def _contexto_por_articulo(df: pd.DataFrame) -> dict:
    """Lo que la facturación dice de cada producto, para la IA: el rubro del ERP y si se vende
    en fracciones de unidad (1,5): eso descarta que sea una máquina o herramienta."""
    ctx = {p: {"rubro_erp": r} for p, r in _rubros_por_articulo(df).items()}
    if not df.empty and "cantidad" in df.columns:
        cant = pd.to_numeric(df["cantidad"], errors="coerce").fillna(0).abs()
        for p in df.loc[(cant % 1).between(0.01, 0.99), "articulo"].dropna().unique():
            ctx.setdefault(p, {})["se_vende_en_fracciones"] = True
    return ctx


def _guarda_syngenta_a_confirmar(reporte: list, clasificaciones: list, maestro: list) -> list:
    """Productos en los que el nombre no alcanza para asegurar si son Syngenta: a la vista, para que
    los confirme el auditor. No cambia la clasificación."""
    from .marcas import es_agro_no_syngenta, match_maestro, solo_otra_version
    syn = {r["articulo"]: r.get("syngenta") for r in reporte if r.get("agroquimico") == "SI"}
    no = match_maestro([p for p, v in syn.items() if v == "NO" and not es_agro_no_syngenta(p)], maestro or [])
    otra = {c["producto"]: c["maestro"] for c in clasificaciones
            if syn.get(c["producto"]) == "SI" and c.get("maestro") and solo_otra_version(c["producto"], c["maestro"], maestro)}
    alertas = []
    for casos, titulo, sugerencia in (
        ({**{p: m["producto_maestro"] for p, m in no.items()},
          **{c["producto"]: c["a_confirmar"] for c in clasificaciones
             if c.get("a_confirmar") and syn.get(c["producto"]) == "NO"}},
         "nombran una marca de la DH o se parecen a uno, y quedaron Syngenta NO",
         "Suelen ser packs con otra marca o productos con nombre parecido. Si alguno es Syngenta, corregilo en la Clasificación."),
        (otra, "quedaron Syngenta SI, pero en la DH esa marca solo figura con otra versión",
         "Puede ser el nombre abreviado o un producto distinto. Si no es Syngenta, corregilo en la Clasificación."),
    ):
        if casos:
            alertas.append({
                "nivel": "info",
                "titulo": f"Para confirmar: {len(casos)} producto(s) {titulo}",
                "detalle": "; ".join(f"{p} (en la DH: {m})" for p, m in list(casos.items())[:8])
                           + ("…" if len(casos) > 8 else "."),
                "sugerencia": sugerencia,
            })
    return alertas


def _guarda_sin_identificar(reporte: list, clasificaciones: list, df: pd.DataFrame) -> list:
    """Productos cuyo nombre no dice qué son ("CUBO"): la IA supuso si son agroquímicos. Van a la
    vista con su importe, de mayor a menor, para que el auditor los confirme."""
    quedo = {r["articulo"]: r.get("agroquimico") for r in reporte}
    montos = df.groupby("articulo")["monto_usd"].sum()
    casos = sorted(((c["producto"], float(montos.get(c["producto"], 0))) for c in clasificaciones
                    if c.get("sin_identificar") and quedo.get(c["producto"]) in ("SI", "NO")), key=lambda x: -abs(x[1]))
    if not casos:
        return []
    return [{
        "nivel": "warning",
        "titulo": f"Para confirmar: {len(casos)} producto(s) que el nombre no alcanza para identificar",
        "detalle": ("La IA supuso si son agroquímicos: "
                    + "; ".join(f"{p}: {quedo[p]} (US$ {m:,.0f})" for p, m in casos[:10]) + ("…" if len(casos) > 10 else ".")),
        "sugerencia": "Si alguno está mal, corregilo en la Clasificación: cambia el total de agroquímicos.",
    }]


def _guarda_sin_clasificar(reporte: list) -> list:
    """Productos que la IA no pudo clasificar quedan FUERA de agroquímicos: avisarlo."""
    revisar = [r["articulo"] for r in reporte if r.get("agroquimico") == "REVISAR"]
    if not revisar:
        return []
    return [{
        "nivel": "warning",
        "titulo": f"{len(revisar)} producto(s) quedaron sin clasificar",
        "detalle": ("La clasificación automática no respondió para estos productos, así que "
                    "NO se cuentan como agroquímicos: el total de agroquímicos puede estar "
                    f"subestimado. Ejemplos: {', '.join(map(str, revisar[:5]))}."),
        "sugerencia": "Volvé a ejecutar el Análisis Producto Ventas más tarde. Si persiste, avisá a soporte.",
    }]


def _guardas_paso2(df: pd.DataFrame, totales: dict) -> list:
    """
    Controles determinísticos del Análisis Producto Ventas. Mensajes simples y con la ubicación
    del problema (qué archivo / qué columna mirar). Devuelve lista de alertas.
    """
    alertas = []
    total = sum(abs(x) for x in df["monto_usd"]) or 0.0

    def _archivos_de(mask) -> str:
        if "archivo" not in df.columns:
            return ""
        vals = [a for a in df.loc[mask, "archivo"].dropna().unique().tolist() if str(a).strip()]
        return ", ".join(map(str, vals))

    # 1. Ventas sin cliente identificado
    mask_sn = df["cliente"] == "SIN NOMBRE"
    monto_sn = df.loc[mask_sn, "monto_usd"].abs().sum()
    if total and monto_sn / total > 0.20:
        arch = _archivos_de(mask_sn)
        alertas.append({
            "nivel": "warning",
            "titulo": "Hay ventas sin cliente identificado",
            "detalle": (
                f"El {monto_sn / total * 100:.0f}% de lo facturado (US$ {monto_sn:,.0f}) está en filas "
                f"sin nombre de cliente." + (f" Archivo(s): {arch}." if arch else "")
            ),
            "sugerencia": "Revisá la columna de cliente en ese archivo: puede faltar o estar vacía en algunas filas.",
        })

    # 2. Ventas sin producto identificado
    mask_sd = df["articulo"] == "SIN DESCRIPCIÓN"
    monto_sd = df.loc[mask_sd, "monto_usd"].abs().sum()
    if total and monto_sd / total > 0.30:
        arch = _archivos_de(mask_sd)
        alertas.append({
            "nivel": "warning",
            "titulo": "Hay ventas sin producto identificado",
            "detalle": (
                f"El {monto_sd / total * 100:.0f}% de lo facturado (US$ {monto_sd:,.0f}) no tiene producto "
                f"asignado." + (f" Archivo(s): {arch}." if arch else "")
                + " (Las notas de crédito/débito no tienen detalle de producto y caen acá; eso es normal.)"
            ),
            "sugerencia": "Si el porcentaje es alto por facturas de venta, revisá la columna de producto en ese archivo.",
        })

    # 3. Año pedido distinto al de los datos
    diag = totales.get("diagnostico") or {}
    if str(diag.get("filtro_aplicado", "")).startswith("SIN FILTRO"):
        anios = diag.get("anios_presentes") or []
        pedido = diag.get("anio_pedido")
        alertas.append({
            "nivel": "info",
            "titulo": "El año pedido no coincide con los datos",
            "detalle": (
                f"Pediste analizar el año {pedido}, pero los archivos tienen datos de "
                f"{', '.join(map(str, anios)) or 'otro año'}. Se analizaron todos los datos disponibles."
            ),
            "sugerencia": f"Si el período correcto es {', '.join(map(str, anios)) or 'otro'}, cambiá el año del distribuidor.",
        })

    return alertas


def _preparar_df(df: pd.DataFrame, anio: int) -> pd.DataFrame:
    """Normaliza tipos y filtra por año. Tolera nombres de columna variables.

    Adjunta diagnóstico en df.attrs["diagnostico"] para surface en los totales:
      filas_archivo, filas_anio, anios_presentes, anio_pedido, filtro_aplicado.
    """
    df = df.copy()
    diag = {"filas_archivo": int(len(df))}

    # ── fecha ── buscar columna con nombre estándar o variantes (exacto → parcial)
    col_fecha = next(
        (c for c in df.columns if str(c).strip().lower() in (
            "fecha", "date", "fecha_emision", "fecha emision", "fecha_comprobante",
            "fecha comprobante", "fecha de emision", "fecha de emisión",
        )),
        None
    )
    if col_fecha is None:
        col_fecha = next(
            (c for c in df.columns
             if "fecha" in str(c).strip().lower() or str(c).strip().lower() == "date"),
            None
        )
    if col_fecha is None:
        raise KeyError(
            f"No se encontró columna 'fecha' en la bajada normalizada. "
            f"Columnas disponibles: {list(df.columns)}. "
            "Re-ejecutá el Cruce de Base de Datos para regenerar el archivo normalizado."
        )
    df["fecha"] = parse_fechas(df[col_fecha])

    # Años efectivamente presentes (descarta NaT)
    anios_presentes = sorted(
        int(a) for a in df["fecha"].dt.year.dropna().unique().tolist()
    )
    diag["anios_presentes"] = anios_presentes
    diag["anio_pedido"] = int(anio) if anio else None

    # ── filtro por año NO destructivo ──
    # Solo se filtra cuando el año pedido EXISTE en los datos. En cualquier otro
    # caso (año no presente, o fechas que no parsean) se conservan TODAS las filas
    # para que los rankings de clientes/productos siempre tengan datos. La tabla
    # de apertura mensual igual se arma solo con las filas que tengan fecha válida.
    if anio and anio in anios_presentes:
        df = df[df["fecha"].dt.year == anio]
        diag["filtro_aplicado"] = f"año {anio}"
    elif anio and anios_presentes:
        diag["filtro_aplicado"] = (
            f"SIN FILTRO — no hay datos del año {anio}; "
            f"se usan todos los años presentes: {anios_presentes}"
        )
    elif anio:
        diag["filtro_aplicado"] = (
            f"SIN FILTRO — ninguna fecha del archivo se pudo interpretar "
            f"(revisar columna de fecha en la bajada). Año pedido: {anio}"
        )
    else:
        diag["filtro_aplicado"] = "sin año configurado — se usan todas las filas"

    diag["filas_anio"] = int(len(df))
    df.attrs["diagnostico"] = diag
    df["mes"] = df["fecha"].dt.month

    # ── monto_usd ──
    if "monto_usd" in df.columns:
        df["monto_usd"] = pd.to_numeric(df["monto_usd"], errors="coerce").fillna(0)
    elif "monto_total" in df.columns:
        df["monto_usd"] = pd.to_numeric(df["monto_total"], errors="coerce").fillna(0)
    else:
        df["monto_usd"] = 0.0

    # ── articulo ── buscar variantes (match exacto primero, luego parcial)
    _ART_EXACT = {
        "articulo", "artículo", "producto", "descripcion", "descripción",
        "description", "item", "detalle", "concepto",
    }
    _ART_SUBSTR = (
        "articulo", "artículo", "producto", "descripcion", "descripción",
        "detalle", "item", "concepto", "description", "product",
    )
    _ART_EXCL = (
        "cliente", "razon", "cuit", "cuil", "numero", "número", "nro",
        "comprobante", "tipo", "fecha", "moneda", "total", "importe", "monto",
        "subtotal", "iva",
    )
    col_art = next(
        (c for c in df.columns if str(c).strip().lower() in _ART_EXACT),
        None
    )
    if col_art is None:
        col_art = next(
            (c for c in df.columns
             if any(k in str(c).strip().lower() for k in _ART_SUBSTR)
             and not any(excl in str(c).strip().lower() for excl in _ART_EXCL)),
            None
        )
    df["articulo"] = (
        df[col_art].fillna("SIN DESCRIPCIÓN").astype(str).str.strip().str.upper()
        if col_art else "SIN DESCRIPCIÓN"
    )

    # ── cliente ──
    _CLI_EXACT = {
        "cliente", "razon_social", "razon social", "client", "nombre_cliente",
        "nombre cliente", "denominacion", "denominación",
    }
    _CLI_SUBSTR = ("cliente", "razon", "receptor", "comprador", "denominacion", "denominación")
    _CLI_EXCL = (
        "cuit", "cuil", "numero", "número", "nro", "comprobante",
        "tipo", "fecha", "moneda", "total", "importe", "monto", "articulo",
    )
    col_cli = next(
        (c for c in df.columns if str(c).strip().lower() in _CLI_EXACT),
        None
    )
    if col_cli is None:
        col_cli = next(
            (c for c in df.columns
             if any(k in str(c).strip().lower() for k in _CLI_SUBSTR)
             and not any(excl in str(c).strip().lower() for excl in _CLI_EXCL)),
            None
        )
    df["cliente"] = (
        df[col_cli].fillna("SIN NOMBRE").astype(str).str.strip().str.upper()
        if col_cli else "SIN NOMBRE"
    )

    # ── numero/tipo comprobante ── (opcionales, usados en muestreo)
    col_nro = next(
        (c for c in df.columns if str(c).strip().lower() in (
            "numero_comprobante", "numero comprobante", "nro", "nro.", "numero", "número"
        )), None
    )
    col_tipo = next(
        (c for c in df.columns if str(c).strip().lower() in (
            "tipo_comprobante", "tipo comprobante", "tipo", "type"
        )), None
    )
    if col_nro and "numero_comprobante" not in df.columns:
        df["numero_comprobante"] = df[col_nro].astype(str)
    if col_tipo and "tipo_comprobante" not in df.columns:
        df["tipo_comprobante"] = df[col_tipo].astype(str)

    return df


def _ranking_clientes(df: pd.DataFrame) -> List[Dict]:
    grouped = (
        df.groupby("cliente")["monto_usd"]
        .sum()
        .reset_index()
        .rename(columns={"monto_usd": "total_usd"})
        .sort_values("total_usd", ascending=False)
    )
    total = grouped["total_usd"].sum()
    grouped["porcentaje"] = (grouped["total_usd"] / total * 100).round(2) if total else 0
    grouped["total_usd"] = grouped["total_usd"].round(2)
    return grouped.to_dict(orient="records")


def _ranking_productos(df: pd.DataFrame) -> List[Dict]:
    grouped = (
        df.groupby("articulo")["monto_usd"]
        .sum()
        .reset_index()
        .rename(columns={"monto_usd": "total_usd"})
        .sort_values("total_usd", ascending=False)
    )
    total = grouped["total_usd"].sum()
    grouped["porcentaje"] = (grouped["total_usd"] / total * 100).round(2) if total else 0
    grouped["total_usd"] = grouped["total_usd"].round(2)
    return grouped.to_dict(orient="records")


def _generar_muestreo(
    df: pd.DataFrame,
    ranking_clientes: List[Dict],
    ranking_productos: List[Dict],
    clientes_especiales: List[str],
    n_muestras: int = 70,
    df_totales: pd.DataFrame = None,
) -> List[Dict]:
    """
    Selecciona 70 comprobantes de forma aleatoria ponderada entre
    principales clientes y productos. Incluye forzados de clientes_especiales.
    """
    # Top 10 clientes y top 10 productos (80% de la selección)
    top_clientes = {r["cliente"] for r in ranking_clientes[:10]}
    top_productos = {r["articulo"] for r in ranking_productos[:10]}

    # Normalizar clientes especiales
    especiales = {c.upper().strip() for c in clientes_especiales}

    # Pool principal: registros de top clientes o top productos
    mask_principal = (
        df["cliente"].isin(top_clientes) |
        df["articulo"].isin(top_productos) |
        df["cliente"].isin(especiales)
    )
    df_pool = df[mask_principal].copy()

    if len(df_pool) == 0:
        df_pool = df.copy()

    # Comprobantes únicos del pool (agrupar por número de comprobante)
    comp_cols = ["numero_comprobante", "tipo_comprobante", "fecha", "cliente", "monto_usd"]
    available_cols = [c for c in comp_cols if c in df_pool.columns]
    claves = [c for c in ["numero_comprobante", "tipo_comprobante"] if c in available_cols]
    df_comp = df_pool[available_cols].drop_duplicates(subset=claves)
    # Monto del COMPROBANTE (suma de sus renglones), no el del primer renglón:
    # en bajadas por renglón el auditor compara la muestra contra la factura.
    if "monto_usd" in df_pool.columns and claves:
        base = df_totales if df_totales is not None else df
        totales = base[base.set_index(claves).index.isin(df_comp.set_index(claves).index)]             .groupby(claves)["monto_usd"].sum()
        df_comp = df_comp.drop(columns=["monto_usd"]).merge(
            totales.reset_index(), on=claves, how="left")

    # Forzar clientes especiales
    df_especiales = df_comp[df_comp.get("cliente", pd.Series(dtype=str)).isin(especiales)]
    df_resto = df_comp[~df_comp.index.isin(df_especiales.index)]

    # Muestra aleatoria del resto
    n_resto = max(0, n_muestras - len(df_especiales))
    if len(df_resto) > n_resto:
        df_muestra = pd.concat([df_especiales, df_resto.sample(n=n_resto, random_state=42)])
    else:
        df_muestra = pd.concat([df_especiales, df_resto])

    df_muestra = df_muestra.head(n_muestras)

    result = []
    for _, row in df_muestra.iterrows():
        result.append({
            "fecha": str(row.get("fecha", ""))[:10],
            "tipo_comprobante": str(row.get("tipo_comprobante", "")),
            "numero_comprobante": str(row.get("numero_comprobante", "")),
            "cliente": str(row.get("cliente", "")),
            "monto_usd": round(float(row.get("monto_usd", 0)), 2),
            "es_especial": str(row.get("cliente", "")) in especiales,
        })

    return result


def _tabla_apertura(df_agro: pd.DataFrame, clasificacion_map: dict, anio: int) -> List[Dict]:
    """
    Genera tabla de apertura: producto | Syngenta SI/NO | 12 meses | Total
    Solo agroquímicos, montos netos en USD.
    """
    if df_agro.empty:
        return []

    # monto_usd ya es el neto convertido a USD (lo calcula el Cruce de Base de Datos al construir
    # la bajada normalizada). No usar monto_neto crudo: ese estaría en ARS.
    df_agro = df_agro.copy()
    df_agro["monto_apertura"] = pd.to_numeric(df_agro["monto_usd"], errors="coerce").fillna(0)

    pivot = df_agro.pivot_table(
        index="articulo",
        columns="mes",
        values="monto_apertura",
        aggfunc="sum",
        fill_value=0,
    ).reset_index()

    result = []
    for _, row in pivot.iterrows():
        producto = str(row["articulo"])
        clasif = clasificacion_map.get(producto, {})
        es_syngenta = clasif.get("syngenta", "NO")

        meses_vals = {}
        for m in range(1, 13):
            meses_vals[MESES[m - 1]] = round(float(row.get(m, 0)), 2)

        total = round(sum(meses_vals.values()), 2)

        result.append({
            "articulo": producto,
            "syngenta": es_syngenta,
            **meses_vals,
            "Total": total,
        })

    # Ordenar por Total descendente
    result.sort(key=lambda x: x["Total"], reverse=True)
    return result
