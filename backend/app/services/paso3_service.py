"""
Cruce CRM
Lee el reporte CRM de Syngenta (filtrado al distribuidor) y lo cruza por
producto contra lo facturado Syngenta SI (ver services/crm_cruce.py).
"""
import os
import pandas as pd
from typing import List, Dict

from . import crm_cruce, equivalencias as eqv
from ..ai.smart_parser import parsear_excel
from ..core.config import settings
from ..core.tabla import leer_tabla
from .paso1_service import (
    parse_fechas,
    normalizar_tipo_comprobante,
    normalizar_monto,
    normalizar_numero_comprobante,
    es_articulo_no_producto,
    cargar_conceptos_ia,
    es_sin_descripcion,
)


# Schema CRM Syngenta. ORDEN IMPORTANTE: los campos del DISTRIBUIDOR ("Cuenta:")
# van primero para que el parser "consuma" esas columnas antes que las del
# cliente ("Vendido a:") — así no las confunde.
CRM_SCHEMA = {
    # ── Distribuidor (la "Cuenta" de Syngenta que reporta) ──────────────────
    "cuit_distribuidor": [
        "cuenta: cuit", "cuenta cuit", "cuit cuenta",
        "cuit del distribuidor", "cuit distribuidor", "account cuit",
    ],
    "nombre_distribuidor": [
        "cuenta: nombre", "cuenta nombre", "nombre de la cuenta",
        "nombre cuenta", "razon social cuenta", "razón social cuenta",
        "nombre del distribuidor", "account name",
    ],
    # ── Cliente final del distribuidor ──────────────────────────────────────
    "cuit_cliente_crm": [
        "vendido a: cuit", "vendido a cuit",
        "cuit cliente", "cuit comprador", "cliente cuit",
    ],
    "cliente_crm": [
        "vendido a: nombre", "vendido a nombre",
        "nombre cliente", "razón social cliente",
        "cliente", "razón social", "razon social",
        "denominación", "denominacion", "comprador",
    ],
    # ── Datos del comprobante / línea ───────────────────────────────────────
    "fecha_crm": ["fecha de la factura", "fecha factura", "fecha venta", "fecha", "date"],
    "tipo_crm": ["tipo de documento", "tipo de comprobante", "tipo comprobante", "tipo"],
    "numero_crm": [
        "numero de factura", "número de factura",
        "numero factura", "número factura",
        "nro comprobante", "nro. comprobante",
        "número desde", "numero desde",
        "comprobante", "factura",
    ],
    "producto_crm": [
        "descripción homogénea", "descripcion homogenea",
        "nombre del producto", "producto de lealtad",
        "descripción producto", "descripcion producto",
        "producto", "artículo", "articulo",
        "descripción", "descripcion", "item",
    ],
    # Nombre comercial / marca Syngenta — se usa como GROUND TRUTH para
    # filtrar la gestión: si un producto del distribuidor contiene una marca
    # del CRM, es Syngenta. Más confiable que cualquier clasificación con IA.
    "marca_crm": [
        "nombre comercial", "producto de lealtad: nombre comercial",
        "marca", "brand", "trademark",
    ],
    "cantidad_crm": [
        "volume in normalized", "volumen normalizado", "volumen",
        "cantidad", "cant", "qty", "unidades",
    ],
    "monto_crm": [
        "monto de la factura", "monto factura",
        "monto usd", "importe usd", "total usd",
        "monto", "importe total", "total",
    ],
}

# Exclusiones para evitar colisiones de mapeo entre columnas "Cuenta:" vs
# "Vendido a:" (distribuidor vs cliente final), y para que el número de
# factura no se confunda con un número de cuenta interno de Syngenta.
CRM_EXCLUSIONES = {
    # Para distinguir "Cuenta:" (distribuidor) vs "Vendido a:" (cliente)
    # NO se usan exclusiones por "cuenta" porque "Vendido a: Nombre de la cuenta"
    # también la contiene. La separación viene dada por el ORDEN del schema
    # (distribuidor primero → consume sus columnas) y el used_cols del parser.
    # Las exclusiones acá son solo para evitar choques duros con CUIT/CUIL/PV.
    "cuit_cliente_crm":    ["distribuidor", "numero"],
    "cliente_crm":         ["distribuidor", "cuit", "cuil", "numero"],
    "numero_crm":          ["cuit", "cuil", "cuenta:", "vendido a"],
    "tipo_crm":            ["cuit", "cuil", "cuenta:", "vendido a"],
    "cantidad_crm":        ["monto", "importe", "precio", "price"],
    "producto_crm":        ["codigo", "código", "code"],
}


def _solo_digitos(s) -> str:
    """
    Devuelve solo los dígitos de una cadena. Para comparar CUITs sin formato.

    Maneja el caso openpyxl/read_only en el que un CUIT guardado como número
    en Excel viene como float 30708563311.0 → str sería "30708563311.0" y
    los dígitos darían "307085633110" (12 cifras). Convertir a int primero
    elimina el ".0" espurio.
    """
    if s is None:
        return ""
    if isinstance(s, float):
        s = str(int(s)) if s.is_integer() else str(s)
    return "".join(c for c in str(s) if c.isdigit())


def _norm_header(s) -> str:
    """Normaliza un nombre de columna a minúsculas sin acentos para matchear."""
    import unicodedata
    return "".join(
        c for c in unicodedata.normalize("NFKD", str(s or "").lower())
        if not unicodedata.combining(c)
    ).strip()


def _leer_crm_filtrado_streaming(path: str, cuit_distribuidor: str) -> tuple:
    """
    Lee el archivo CRM filtrando INLINE por el CUIT del distribuidor del
    expediente, en lugar de cargar las 200k+ filas en pandas. Solo quedan en
    memoria las filas del distribuidor actual (~unos miles).

    Usa python-calamine (Rust, ~5x más rápido que openpyxl) si está disponible.
    Cae a openpyxl read-only como fallback. Si ninguno aplica, devuelve
    (None, diag) y el caller usa el camino tradicional con pd.read_excel.
    """
    cuit_norm = _solo_digitos(cuit_distribuidor)
    if not cuit_norm:
        return None, {"motivo": "expediente sin CUIT configurado"}

    # ── Intento 1: calamine (rápido) ────────────────────────────────────────
    try:
        import python_calamine
        wb = python_calamine.CalamineWorkbook.from_path(path)
        sheet = wb.get_sheet_by_index(0)
        data = sheet.to_python()
        if not data:
            return None, {"motivo": "archivo vacío"}
        header = list(data[0])
        rows_iter = iter(data[1:])
        metodo = "streaming (calamine)"
    except Exception as e:
        # ── Intento 2: openpyxl como fallback ───────────────────────────────
        try:
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True, data_only=True)
            ws = wb.active
            r_iter = ws.iter_rows(values_only=True)
            try:
                header = list(next(r_iter))
            except StopIteration:
                wb.close()
                return None, {"motivo": "archivo vacío"}
            rows_iter = r_iter
            metodo = "streaming (openpyxl)"
            # cerramos wb al final, no lo cerramos acá porque iter es perezoso
        except Exception as e2:
            return None, {"motivo": f"no se pudo leer como xlsx (calamine: {e}; openpyxl: {e2})"}

    # ── Localizar columnas de CUIT y nombre del distribuidor ───────────────
    cuit_col_idx = None
    nombre_col_idx = None
    for i, col in enumerate(header):
        cn = _norm_header(col)
        if cuit_col_idx is None and (
            ("cuenta" in cn and "cuit" in cn) or
            ("distribuidor" in cn and "cuit" in cn)
        ):
            cuit_col_idx = i
        if nombre_col_idx is None and (
            ("cuenta" in cn and ("nombre" in cn or "razon" in cn)) or
            ("nombre" in cn and "distribuidor" in cn)
        ):
            nombre_col_idx = i
    if cuit_col_idx is None:
        return None, {"motivo": "no se encontró columna Cuenta: CUIT en el header"}

    # ── Iterar filas, filtrar + enumerar distribuidores en una pasada ──────
    filtradas = []
    total = 0
    distribuidores: dict = {}
    for row in rows_iter:
        total += 1
        if cuit_col_idx >= len(row):
            continue
        val = row[cuit_col_idx]
        if val is None:
            continue
        this_cuit = _solo_digitos(val)
        if not this_cuit:
            continue
        if this_cuit not in distribuidores:
            nombre = ""
            if nombre_col_idx is not None and nombre_col_idx < len(row):
                nombre = str(row[nombre_col_idx] or "")
            distribuidores[this_cuit] = [nombre, 0]
        distribuidores[this_cuit][1] += 1
        if this_cuit == cuit_norm:
            filtradas.append(row)

    diag = {
        "filas_archivo_total": total,
        "filas_distribuidor": len(filtradas),
        "metodo_lectura": metodo,
        "distribuidores_archivo": sorted(
            [{"cuit": c, "nombre": n, "filas": f} for c, (n, f) in distribuidores.items()],
            key=lambda x: -x["filas"],
        ),
    }

    if not filtradas:
        return pd.DataFrame(columns=header), diag

    df = pd.DataFrame(filtradas, columns=header)
    return df, diag


def _numero_crm_a_estandar(valor: str) -> str:
    """
    El CRM de Syngenta usa un formato compuesto en 'Numero de factura':
        'A002226061|FC|A000600020954'
        (cuenta) | (tipo) | (numero fiscal compuesto)

    Esta función extrae la parte fiscal y la normaliza al mismo formato que
    usa Cruce de Base de Datos ("PPPPP-NNNNNNNN") para que el cruce matchee.
    """
    if not valor or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    s = str(valor).strip()
    # Si tiene '|', tomar la última parte (el número fiscal compuesto)
    if "|" in s:
        s = s.split("|")[-1]
    # Extraer solo dígitos y normalizar usando la misma función de Cruce de Base de Datos
    digitos = _solo_digitos(s)
    if not digitos:
        return ""
    return normalizar_numero_comprobante(valor_combinado=digitos)


def leer_crm(path: str):
    """Lee reporte CRM usando smart_parser. Retorna (df_renombrado, info_parser)."""
    resultado = parsear_excel(
        path=path,
        task_id="crm",
        schema=CRM_SCHEMA,
        excluir_si_contiene=CRM_EXCLUSIONES,
        # cuit_distribuidor es crítico — sin él no podemos filtrar al distribuidor
        # del expediente cuando el CRM contiene reportes de varios distribuidores.
        columnas_criticas=["fecha_crm", "numero_crm", "producto_crm", "monto_crm",
                          "cuit_distribuidor"],
    )
    df = resultado["df"]
    mapping = resultado["mapping"]

    rename_map = {orig: std for std, orig in mapping.items() if orig}
    df = df.rename(columns=rename_map)

    print(f"[CRM] método={resultado['metodo']} conf={resultado['confianza']:.2f} "
          f"mapping={mapping} warnings={resultado['warnings']}")
    return df, resultado


def _filtrar_crm_por_distribuidor(df: pd.DataFrame, cuit_exp: str,
                                  nombre_exp: str = "") -> tuple:
    """
    Filtra el CRM dejando SOLO las filas del distribuidor del expediente.

    Estrategia:
      1. Match exacto por CUIT (dígitos puros) — determinístico, sin IA, infalible.
      2. Si no hay match por CUIT, intenta fuzzy match por nombre (substring
         insensible a mayúsculas / acentos) como fallback de seguridad.
      3. Si tampoco así, levanta un error claro listando los distribuidores
         que SÍ están en el archivo para que el auditor verifique.

    Devuelve (df_filtrado, diag) con info de qué pasó.
    """
    diag = {
        "filas_archivo_total": int(len(df)),
        "filas_distribuidor": 0,
        "metodo_filtro": None,
        "distribuidores_archivo": [],   # primeros N para el mensaje de error
    }
    if "cuit_distribuidor" not in df.columns:
        raise ValueError(
            "El archivo CRM no tiene una columna que identifique al distribuidor "
            "(se esperaba 'Cuenta: CUIT' o similar). Sin esa columna no se puede "
            "filtrar al distribuidor del expediente del CRM consolidado."
        )

    cuit_norm = _solo_digitos(cuit_exp or "")

    # ── 1. Match exacto por CUIT ─────────────────────────────────────────────
    df = df.copy()
    df["__cuit_dist_norm__"] = df["cuit_distribuidor"].astype(str).apply(_solo_digitos)

    if cuit_norm:
        sel = df[df["__cuit_dist_norm__"] == cuit_norm]
        if len(sel) > 0:
            diag["filas_distribuidor"] = int(len(sel))
            diag["metodo_filtro"] = f"CUIT exacto ({cuit_exp})"
            return sel.drop(columns=["__cuit_dist_norm__"]), diag

    # ── 2. Fallback fuzzy por nombre ─────────────────────────────────────────
    if nombre_exp and "nombre_distribuidor" in df.columns:
        import unicodedata
        def _norm(s):
            return "".join(c for c in unicodedata.normalize("NFKD", str(s).lower())
                          if not unicodedata.combining(c)).strip()
        nombre_norm = _norm(nombre_exp)
        if nombre_norm:
            df["__nom_norm__"] = df["nombre_distribuidor"].astype(str).apply(_norm)
            # Match si el nombre del expediente está contenido en el nombre del CRM
            # o viceversa (atajamos diferencias tipo "X SA" vs "X").
            sel = df[df["__nom_norm__"].str.contains(nombre_norm, na=False, regex=False)]
            if len(sel) == 0:
                # Intentar al revés: nombre del CRM contenido en el del expediente
                sel = df[df["__nom_norm__"].apply(
                    lambda v: bool(v) and v in nombre_norm
                )]
            if len(sel) > 0:
                diag["filas_distribuidor"] = int(len(sel))
                diag["metodo_filtro"] = f"nombre similar ({nombre_exp})"
                return sel.drop(columns=["__cuit_dist_norm__", "__nom_norm__"]), diag

    # ── 3. Ningún match: levantar error con la lista de distribuidores ──────
    distrib_disponibles = (
        df.groupby(["__cuit_dist_norm__", "nombre_distribuidor"], dropna=False)
          .size().reset_index(name="filas")
          .sort_values("filas", ascending=False)
          .head(15)
    ) if "nombre_distribuidor" in df.columns else (
        df.groupby("__cuit_dist_norm__").size().reset_index(name="filas")
        .sort_values("filas", ascending=False).head(15)
    )

    ejemplos = []
    for _, r in distrib_disponibles.iterrows():
        nombre = r.get("nombre_distribuidor", "(s/n)") if "nombre_distribuidor" in r.index else ""
        ejemplos.append(f"  - CUIT {r['__cuit_dist_norm__']}: {nombre} ({int(r['filas'])} filas)")
    diag["distribuidores_archivo"] = ejemplos

    raise ValueError(
        f"En el archivo CRM no hay datos del distribuidor con CUIT '{cuit_exp}' "
        f"({nombre_exp or 'sin nombre'}). El archivo contiene "
        f"{df['__cuit_dist_norm__'].nunique()} distribuidores distintos. "
        f"Los principales son:\n" + "\n".join(ejemplos[:10]) +
        "\n\nVerificá que el CUIT del expediente esté bien escrito y que el CRM "
        "incluya el período del distribuidor que estás auditando."
    )


def _tipo_simple(t) -> str:
    t = str(t or "").upper().strip()
    if "NC" in t or t.startswith("N/C") or "CREDITO" in t:
        return "NC"
    if "ND" in t or t.startswith("N/D") or "DEBITO" in t:
        return "ND"
    return "FC"


def _dh_del_archivo(path_crm: str) -> set:
    """Descripciones homogéneas de la hoja DH del reporte CRM (si la trae)."""
    out = set()
    if not str(path_crm).lower().endswith((".xlsx", ".xlsm")):
        return out
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path_crm, read_only=True, data_only=True)
        for ws in wb.worksheets:
            filas = ws.iter_rows(values_only=True)
            hdr = [_norm_header(h) for h in (next(filas, None) or [])]
            col = next((i for i, h in enumerate(hdr) if "homogenea" in h), None)
            if col is None or ws.title.upper() not in ("DH",) and len(hdr) > 6:
                continue
            for r in filas:
                if col < len(r) and r[col]:
                    out.add(str(r[col]).strip())
        wb.close()
    except Exception as e:
        print(f"[CRUCE CRM] No se pudo leer la hoja DH: {e}")
    return out


def _find_col(cols_lower: dict, keywords: list):
    for kw in keywords:
        for col_l, col_orig in cols_lower.items():
            if kw in col_l:
                return col_orig
    return None


def ejecutar_paso3(
    path_agroquimicos_syngenta: str,
    path_crm: str,
    expediente_id: int,
    cuit_distribuidor: str = "",
    nombre_distribuidor: str = "",
    anotaciones_manuales: list = None,
    path_bajada_completa: str = None,
    candidatos_dh: list = None,
    equivalencias_guardadas: dict = None,
    tc_bcra: dict = None,
) -> dict:
    """
    Cruza agroquímicos Syngenta (Análisis Producto Ventas) vs CRM.

    El archivo CRM de Syngenta contiene reportes de TODOS los distribuidores;
    se filtra al distribuidor del expediente por CUIT antes de cruzar.

    anotaciones_manuales: list de dicts con anotaciones manuales del Cruce de Base de Datos
    (comprobantes ARCA que el auditor completó a mano porque la gestión
    auto-detectada no los tenía). Se agregan al lado gestión del cruce para
    que aparezcan como matches en lugar de SOLO_CRM erróneos.
    """
    # Cargar datos
    df_agro = leer_tabla(path_agroquimicos_syngenta, dtype=str)

    # ── Lectura del CRM con FILTRO INLINE (streaming) ───────────────────────
    # El CRM puede tener 200k+ filas (todos los distribuidores). Leer todo
    # con pd.read_excel y filtrar después tumba el worker por memoria/tiempo.
    # Estrategia: openpyxl read_only + iter_rows, descartando inline las filas
    # que no son del distribuidor del expediente. Solo cargamos en memoria las
    # filas relevantes (~6k de 188k en el caso real).
    df_crm_stream, stream_diag = _leer_crm_filtrado_streaming(path_crm, cuit_distribuidor)

    # Si streaming corrió OK pero no encontró filas para este CUIT, levantar
    # error claro con la lista de distribuidores presentes (todo desde la
    # MISMA pasada de streaming, sin volver a leer el archivo).
    if df_crm_stream is not None and df_crm_stream.empty:
        ejemplos = stream_diag.get("distribuidores_archivo", [])[:10]
        lista = "\n".join(
            f"  - CUIT {d['cuit']}: {d['nombre'] or '(sin nombre)'} ({d['filas']:,} filas)"
            for d in ejemplos
        )
        raise ValueError(
            f"En el archivo CRM no hay datos del distribuidor con CUIT "
            f"'{cuit_distribuidor}' ({nombre_distribuidor or 'sin nombre'}). "
            f"El archivo tiene {len(stream_diag.get('distribuidores_archivo', []))} "
            f"distribuidores distintos en {stream_diag.get('filas_archivo_total', 0):,} "
            f"filas. Los principales son:\n" + lista +
            "\n\nVerificá que el CUIT del expediente esté bien escrito (editalo "
            "con el botón ✏️ del Dashboard) y que el CRM incluya el período del "
            "distribuidor que estás auditando."
        )

    if df_crm_stream is not None and not df_crm_stream.empty:
        # Streaming OK y encontró filas → seguir con el df filtrado.
        # Aplicamos detección de columnas con keywords sobre el df ya pequeño.
        from ..ai.smart_parser import detectar_por_keywords
        mapping = detectar_por_keywords(
            [str(c) for c in df_crm_stream.columns], CRM_SCHEMA, CRM_EXCLUSIONES,
        )
        rename_map = {orig: std for std, orig in mapping.items() if orig}
        df_crm = df_crm_stream.rename(columns=rename_map)
        crm_info = {
            "metodo": "streaming",
            "confianza": 1.0,
            "mapping": mapping,
            "columnas_archivo": [str(c) for c in df_crm_stream.columns],
            "columnas_faltantes": [c for c in CRM_SCHEMA if not mapping.get(c)],
            "columnas_no_mapeadas": [c for c in df_crm_stream.columns if c not in mapping.values()],
            "warnings": [],
        }
        filtro_diag = {
            "filas_archivo_total": stream_diag["filas_archivo_total"],
            "filas_distribuidor": stream_diag["filas_distribuidor"],
            "metodo_filtro": f"CUIT exacto streaming ({cuit_distribuidor})",
            "distribuidores_archivo": [],
        }
        print(f"[CRM] Streaming → {filtro_diag['filas_distribuidor']:,} de "
              f"{filtro_diag['filas_archivo_total']:,} filas (sin cargar el resto en memoria)")
    else:
        # Fallback: streaming no aplica (no es xlsx, header sin 'Cuenta: CUIT',
        # etc.) — caer al camino tradicional que carga todo y filtra después.
        # Este camino también es el que dispara el mensaje de error útil
        # listando los distribuidores presentes si el CUIT no matchea.
        motivo = (stream_diag or {}).get("motivo", "desconocido")
        print(f"[CRM] Streaming no aplicable ({motivo}) — fallback a lectura completa")
        df_crm_full, crm_info = leer_crm(path_crm)
        df_crm, filtro_diag = _filtrar_crm_por_distribuidor(
            df_crm_full, cuit_distribuidor, nombre_distribuidor,
        )
        print(f"[CRM] Filtro distribuidor: {filtro_diag['metodo_filtro']} → "
              f"{filtro_diag['filas_distribuidor']:,} de "
              f"{filtro_diag['filas_archivo_total']:,} filas")

    # ── Lado gestión: lo facturado Agroquímico SI / Syngenta SI (Tabla de Apertura) ──
    df_gestion = _preparar_gestion(df_agro)
    if anotaciones_manuales:
        completas = [
            a for a in anotaciones_manuales
            if (a.get("monto_usd") or 0) != 0 and str(a.get("articulo") or "").strip()
        ]
        if completas:
            df_gestion = pd.concat([df_gestion, _preparar_gestion(pd.DataFrame(completas))], ignore_index=True)
    df_crm = _preparar_crm(df_crm)

    # Toda la facturación (también lo no Syngenta): para saber si una factura del
    # CRM existe aunque no tenga productos Syngenta.
    df_full = (_preparar_gestion(leer_tabla(path_bajada_completa, dtype=str))
               if path_bajada_completa and os.path.exists(path_bajada_completa) else df_gestion)
    facturados = {}
    for t, n, art, m in zip(df_full["tipo_comprobante"], df_full["numero_comprobante"],
                            df_full["articulo"], df_full["monto_usd"]):
        k = (_tipo_simple(t), crm_cruce._comprobante(n)[1])
        f = facturados.setdefault(k, {"monto": 0.0, "con_detalle": False})
        f["monto"] += float(m or 0)
        if str(art or "").strip() and not es_sin_descripcion(art):
            f["con_detalle"] = True

    # ── Equivalencias ERP → descripción homogénea (maestro, reglas, IA si hay duda) ──
    col_codigo = next((c for c in df_crm.columns
                       if "codigo" in _norm_header(c) and "producto" in _norm_header(c)), None)
    codigo_a_dh = {}
    if col_codigo:
        for cod, dh in zip(df_crm[col_codigo], df_crm["producto_crm"]):
            if str(cod or "").strip() and str(dh or "").strip():
                codigo_a_dh[str(cod).strip()] = str(dh).strip()
    candidatos = set(candidatos_dh or []) | set(df_crm["producto_crm"]) | _dh_del_archivo(path_crm)
    erps = [a for a in df_gestion["articulo"].unique() if str(a).strip()]
    equiv = eqv.resolver(erps, candidatos, {eqv.normalizar(k): v for k, v in (equivalencias_guardadas or {}).items()},
                         codigo_a_dh)
    origenes = {}
    for v in equiv.values():
        origenes[v["origen"]] = origenes.get(v["origen"], 0) + 1
    print(f"[CRUCE CRM] Equivalencias: {origenes}")

    gestion = []
    for _, r in df_gestion.iterrows():
        erp = str(r["articulo"] or "").strip()
        e = equiv.get(erp) or {"dh": None, "origen": "sin equivalencia"}
        pv, num8 = crm_cruce._comprobante(r["numero_comprobante"])
        if not num8:
            continue
        monto_bcra = None
        if str(r.get("moneda") or "").upper() == "ARS":
            tc = crm_cruce.tc_en_fecha(tc_bcra, r.get("fecha"))
            orig = pd.to_numeric(r.get("monto_original"), errors="coerce")
            if tc and pd.notna(orig):
                monto_bcra = float(orig) / tc
        gestion.append({
            "tipo": _tipo_simple(r["tipo_comprobante"]), "pv": pv, "num8": num8,
            "numero": str(r["numero_comprobante"]), "cuit": _solo_digitos(r.get("cuit_cliente")),
            "producto": (e["dh"] or erp).upper().strip(), "erp": erp, "origen_eq": e["origen"],
            "sin_equivalencia": not e["dh"],
            "cantidad": float(r["cantidad"] or 0), "monto": float(r["monto_usd"] or 0),
            "monto_bcra": monto_bcra, "fecha": r.get("fecha"), "cliente": str(r.get("cliente") or ""),
        })
    crm = []
    for _, r in df_crm.iterrows():
        pv, num8 = crm_cruce._comprobante(r["numero_crm"])
        if not num8:
            continue
        crm.append({
            "tipo": _tipo_simple(r["tipo_crm"]), "pv": pv, "num8": num8, "numero": str(r["numero_crm"]),
            "cuit": r["cuit_cliente_crm"], "producto": str(r["producto_crm"] or "").upper().strip(),
            "cantidad": float(r["cantidad_crm"] or 0), "monto": float(r["monto_crm"] or 0),
            "fecha": r.get("fecha_crm"), "cliente": str(r.get("cliente_crm") or ""),
        })

    conciliacion = crm_cruce.cruzar(gestion, crm, facturados)
    por_justificacion = {}
    for r in conciliacion:
        for j in filter(None, (r.get("justificacion") or "").split(" + ")):
            por_justificacion[j] = por_justificacion.get(j, 0) + 1

    resumen = {
        "total_lineas": len(conciliacion),
        "sin_diferencia": sum(1 for r in conciliacion if r.get("estado") == "OK"),
        "con_diferencia": sum(1 for r in conciliacion if r.get("estado") == "DIFERENCIA"),
        "solo_gestion": sum(1 for r in conciliacion if r.get("estado") == "SOLO_GESTION"),
        "solo_crm": sum(1 for r in conciliacion if r.get("estado") == "SOLO_CRM"),
        # Alias que leen la pantalla de Testing, tests/ogsa_test.py y el Excel
        # de exportación completa
        "total": len(conciliacion),
        "ok": sum(1 for r in conciliacion if r.get("estado") == "OK"),
        # Totales en USD (los usan el chequeo cruzado Cruce CRM vs Análisis Producto Ventas y el
        # Excel de exportación completa)
        "monto_gestion_total_usd": round(sum(r.get("monto_gestion_usd") or 0 for r in conciliacion), 2),
        "monto_crm_total_usd": round(sum(r.get("monto_crm_usd") or 0 for r in conciliacion), 2),
        "diferencia_total_usd": round(sum(r.get("diferencia_monto") or 0 for r in conciliacion), 2),
        "por_justificacion": por_justificacion,
        "equivalencias": origenes,
        "sin_equivalencia": sorted(k for k, v in equiv.items() if not v["dh"]),
    }

    # Sumar el diagnóstico del filtro de distribuidor a los warnings del parser
    warnings_crm = list(crm_info.get("warnings", []))
    warnings_crm.insert(0,
        f"Filtro distribuidor: {filtro_diag['metodo_filtro']} — "
        f"{filtro_diag['filas_distribuidor']:,} de "
        f"{filtro_diag['filas_archivo_total']:,} filas del archivo CRM"
    )

    # Diagnóstico estructurado
    parser_diagnostico = []
    if crm_info:
        parser_diagnostico.append({
            "archivo": "CRM Syngenta",
            "metodo": crm_info["metodo"],
            "confianza": crm_info["confianza"],
            "mapping": crm_info["mapping"],
            "columnas_archivo": crm_info.get("columnas_archivo", []),
            "columnas_faltantes": crm_info.get("columnas_faltantes", []),
            "columnas_no_mapeadas": crm_info.get("columnas_no_mapeadas", []),
            "warnings": warnings_crm,
        })

    return {
        "conciliacion": conciliacion,
        "resumen": resumen,
        "parser_diagnostico": parser_diagnostico,
        "filtro_distribuidor": filtro_diag,
    }


def _preparar_gestion(df: pd.DataFrame) -> pd.DataFrame:
    """
    Normaliza el DataFrame de gestión Syngenta para el cruce con CRM.

    Es tolerante a los dos esquemas en los que puede venir el archivo:
      - Esquema nuevo (Cruce de Base de Datos line-item): tipo, numero, fecha, cliente,
        cuit_cliente, articulo, monto_usd, ...
      - Esquema viejo: tipo_comprobante, numero_comprobante, ...
    Y también a columnas faltantes (ej: 'cantidad' puede no existir todavía).
    """
    df = df.copy()
    cols = set(df.columns)

    def _col_or_default(*names, default=""):
        """Devuelve la primera columna que exista como Series, sino una Serie con default."""
        for n in names:
            if n in cols:
                return df[n]
        return pd.Series([default] * len(df), index=df.index)

    df["fecha"] = parse_fechas(_col_or_default("fecha", default=""))

    # tipo_comprobante: nuevo "tipo" o viejo "tipo_comprobante"
    tipo_series = _col_or_default("tipo_comprobante", "tipo", default="FC")
    df["tipo_comprobante"] = tipo_series.astype(str).apply(normalizar_tipo_comprobante)

    df["numero_comprobante"] = _col_or_default(
        "numero_comprobante", "numero", default=""
    ).fillna("").astype(str).str.strip()
    # cuit normalizado a dígitos puros para que matchee con el cuit del CRM
    df["cuit_cliente"] = _col_or_default("cuit_cliente", default="").fillna("").astype(str).apply(_solo_digitos)
    # IMPORTANTE: fillna("") ANTES de astype(str). Sino NaN → "nan" → "NAN"
    # tras upper(), y aparece "NAN" como producto en filas NC/ND sin detalle.
    df["articulo"] = _col_or_default("articulo", default="").fillna("").astype(str).str.strip().str.upper()

    # cantidad puede no existir si la bajada se generó con la versión vieja
    # de Cruce de Base de Datos (que no la capturaba) — default 0.
    df["cantidad"] = pd.to_numeric(
        _col_or_default("cantidad", default=0), errors="coerce"
    ).fillna(0)

    df["monto_usd"] = pd.to_numeric(
        _col_or_default("monto_usd", "monto_total", default=0), errors="coerce"
    ).fillna(0)
    return df


def _preparar_crm(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    cols = set(df.columns)

    def _serie(*names, default=""):
        for n in names:
            if n in cols:
                return df[n]
        return pd.Series([default] * len(df), index=df.index)

    df["fecha_crm"] = parse_fechas(_serie("fecha_crm", default=""))
    # Normalizar el "Numero de factura" del CRM (formato "AXXX|FC|A000600020954")
    # al mismo formato que usa Cruce de Base de Datos (PPPPP-NNNNNNNN), sino el cruce nunca matchea.
    df["numero_crm"] = _serie("numero_crm", default="").astype(str).apply(_numero_crm_a_estandar)
    df["cuit_cliente_crm"] = _serie("cuit_cliente_crm", default="").astype(str).apply(_solo_digitos)
    df["producto_crm"] = _serie("producto_crm", default="").astype(str).str.strip().str.upper()
    df["cliente_crm"] = _serie("cliente_crm", default="").astype(str).str.strip()
    df["cantidad_crm"] = pd.to_numeric(_serie("cantidad_crm", default=0), errors="coerce").fillna(0)
    df["monto_crm"] = pd.to_numeric(_serie("monto_crm", default=0), errors="coerce").fillna(0)
    # tipo_crm: el CRM Syngenta usa "FC"/"NC"/"RM" en "Tipo de documento".
    df["tipo_crm"] = _serie("tipo_crm", default="").astype(str).apply(normalizar_tipo_comprobante)

    # Excluir REMITOS — son entregas de mercadería de Syngenta al distribuidor,
    # NO facturas que él emite. El distribuidor nunca va a tener estos números
    # en su sistema de facturación → matchearlos genera 100+ SOLO_CRM falsos.
    n_total = len(df)
    df = df[df["tipo_crm"].isin(["FC", "NC", "ND"])].copy()
    descartados = n_total - len(df)
    if descartados:
        print(f"[CRM] Excluidos {descartados} comprobantes que no son facturas "
              f"(remitos / movimientos internos)")
    return df
