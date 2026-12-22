"""Comparación con IA (Opus) entre el archivo que un auditor resolvió a mano y lo que
hizo el sistema en el mismo paso.

La IA primero entiende a fondo el archivo resuelto (estructura, qué es cada hoja y
columna, criterios, totales) y después lo compara con el resultado del sistema: cada
diferencia queda explicada (por qué pasa, con ejemplos) y clasificada:
  sistema           el sistema hace algo mal o distinto a la metodología → corregir el sistema
  criterio          regla no definida o dos criterios razonables → definir la regla
  archivo_resuelto  error del auditor en el archivo resuelto
  informacion       datos de entrada distintos o faltantes
"""
import json
import os
import re

import pandas as pd

from .claude_client import chat_opus
from ..core.pasos import nombre_paso
from ..core.tabla import leer_tabla

DESCRIPCION_PASO = {
    1: "Cruce de Base de Datos: cruza comprobante por comprobante la facturación del ERP del distribuidor contra "
       "Mis Comprobantes de ARCA, en USD (pesos ÷ cotización BCRA del día; lo que está en dólares queda en dólares), "
       "neto sin IVA. Estados: OK (diferencia ≤ USD 1), DIFERENCIA, DIF_CAMBIO, SOLO_ARCA, SOLO_GESTION, INTERNO.",
    2: "Tabla de Apertura: la IA clasifica cada producto facturado como agroquímico (SI/NO) y Syngenta (SI/NO), "
       "detecta conceptos que no son productos, y arma la tabla de apertura (facturación por producto agroquímico, "
       "Syngenta vs. competencia) más el stock de competencia.",
    3: "Análisis Producto Ventas: ranking de clientes y de productos, muestreo de 70 comprobantes, no productos "
       "y facturas a revisar (bonificaciones, comisiones, conceptos). Excluye los conceptos que no son productos.",
    4: "Cruce CRM: cruza la facturación Syngenta SI (de la Tabla de Apertura) contra el reporte del CRM de Syngenta, "
       "por artículo (descripción homogénea) + comprobante + CUIT, con tolerancia del 5% sobre lo facturado, y "
       "asigna justificaciones estándar (error de reporte en monto, diferencia T/C, diferencia UM, no reportado, etc.).",
    5: "Informe Ejecutivo: Excel con Portada, Anexo I (agroquímicos / apertura) y Anexo II (Cruce CRM).",
}

SYSTEM = """Sos un auditor senior de O&G (Outsourcing y Gestión SA), experto en auditorías de facturación de
distribuidores de Syngenta Argentina. Estamos probando un sistema que automatiza la auditoría. Un auditor resolvió
a mano un paso de una auditoría real del año pasado (su archivo es la referencia de cómo trabaja O&G) y el sistema
procesó los mismos datos de entrada. Tu trabajo:

1. ENTENDER A FONDO EL ARCHIVO RESUELTO: qué hay en cada hoja, qué significa cada columna, qué criterios y fórmulas
   aplicó el auditor (aunque no estén escritos: deducilos de los datos), cuáles son los totales y las claves.
   Escribilo de forma extensa y ordenada: es la base para entender las diferencias.
2. COMPARAR con el resultado del sistema: totales, cantidades, clasificaciones, filas que están en uno y no en el otro,
   montos que no coinciden. Buscá la explicación concreta de cada diferencia (con ejemplos de filas, comprobantes,
   productos y montos de los dos lados). No te quedes en "los totales difieren": encontrá de dónde sale.
3. CLASIFICAR cada diferencia:
   - "sistema": el sistema hace algo mal o distinto a la metodología del auditor (hay que corregir el sistema).
   - "criterio": la regla no está definida o los dos criterios son razonables (hay que definir cuál usar).
   - "archivo_resuelto": el error está en el archivo del auditor.
   - "informacion": la diferencia viene de datos de entrada distintos o faltantes, no de la lógica.
   Si no hay diferencias relevantes, decilo (coincide = true).
   En "diferencias" van SOLO las diferencias reales entre (A) y (B). Lo que coincide pero vale la pena comentar
   (hallazgos de la auditoría, datos que no se pueden validar, aclaraciones) va en "observaciones", no en diferencias.

QUÉ ES UNA DIFERENCIA (cada diferencia se guarda como un problema a corregir: no generes ruido):
- Solo es diferencia lo que cambia un RESULTADO: un comprobante o renglón que está en un lado y no en el otro, un monto
  distinto por encima de la tolerancia del paso, un producto clasificado distinto que cambia la tabla, una
  justificación del Cruce CRM distinta. Cuantificá siempre el impacto (USD y cantidad de comprobantes o renglones).
- NO son diferencias (van en "observaciones" o se omiten):
  · Lo que se llama o se presenta distinto con el mismo resultado. Ej.: el auditor escribe una justificación
    ("EN GESTION EL IMPORTE ES 0", "ND por percepciones") y el sistema deja el estado DIFERENCIA explicado por la
    misma causa y con el mismo monto: COINCIDEN. Que el sistema no tenga un estado o grupo con ese nombre no es error.
  · Lo que queda dentro de la tolerancia del sistema (USD 1 por comprobante en el Cruce de Base de Datos, 5% en el
    Cruce CRM) o es redondeo. Ej.: comprobantes de centavos que el auditor etiqueta y el sistema da OK.
  · Conteos distintos que no cambian montos, cuando la causa es la tolerancia, el redondeo o filas de totales.
  · Pedidos de mejora de presentación (agrupar, etiquetar, mostrar más datos): observaciones.
  · Hallazgos de la auditoría que los dos lados tratan igual: observaciones.
- Los criterios ya definidos del sistema (las reglas de más abajo y la descripción del paso) no son errores del
  sistema. Si el auditor aplicó otro criterio, clasificalo "criterio" y decí cuál regla del sistema difiere.
- Una diferencia por CAUSA, no una por síntoma: si una causa explica varios números (total, conteo, estados),
  es una sola diferencia con todos sus efectos.
- coincide = true cuando no queda ninguna diferencia con impacto en un resultado.

Respondé SOLO un JSON:
{"entendimiento": "explicación extensa en castellano (podés usar listas con - y saltos de línea)",
 "coincide": true|false,
 "resumen": "2 a 4 frases con la conclusión",
 "totales": [{"concepto": str, "sistema": str, "resuelto": str, "diferencia": str}],
 "observaciones": [str],
 "diferencias": [{"titulo": str, "detalle": str, "clasificacion": "sistema"|"criterio"|"archivo_resuelto"|"informacion",
                  "causa_probable": str, "evidencia": str, "impacto": str, "ejemplos": [str], "sugerencia": str}]}"""

LIM_TABLA = 60000      # caracteres por tabla
LIM_TOTAL = 160000     # caracteres por lado (resuelto / sistema)


def _num(s: pd.Series) -> pd.Series:
    t = s.astype(str).str.strip().str.replace(r"[^\d,.\-]", "", regex=True)
    t = t.where(~t.str.contains(","), t.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    return pd.to_numeric(t, errors="coerce")


def _unicos(cols) -> list[str]:
    """Títulos de columna sin repetir: el segundo "Total" pasa a "Total (2)" (las planillas a mano los repiten)."""
    vistos, out = {}, []
    for c in (str(x) for x in cols):
        vistos[c] = vistos.get(c, 0) + 1
        out.append(c if vistos[c] == 1 else f"{c} ({vistos[c]})")
    return out


def resumen_tabla(df: pd.DataFrame, nombre: str, lim: int = LIM_TABLA) -> str:
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = _unicos(df.columns)
    partes = [f"### {nombre} — {len(df)} filas × {len(df.columns)} columnas", f"Columnas: {list(df.columns)}"]
    tot, cats = [], []
    for c in df.columns:
        s = df[c].dropna()
        if s.empty:
            continue
        n = _num(s) if s.dtype == object else pd.to_numeric(s, errors="coerce")
        if n.notna().mean() > 0.8:
            tot.append(f"{c}: suma {n.sum():,.2f} · mín {n.min():,.2f} · máx {n.max():,.2f}")
        elif s.astype(str).nunique() <= 30:
            vc = s.astype(str).value_counts().head(15)
            cats.append(f"{c}: " + ", ".join(f"{k} ({v})" for k, v in vc.items()))
    if tot:
        partes.append("Totales numéricos:\n" + "\n".join(tot))
    if cats:
        partes.append("Valores por columna:\n" + "\n".join(cats))
    csv = df.to_csv(index=False, sep=";")
    if len(csv) > lim:
        cabeza = df.head(max(40, int(len(df) * 0.6))).to_csv(index=False, sep=";")[: int(lim * 0.75)]
        cola = df.tail(30).to_csv(index=False, sep=";", header=False)[: int(lim * 0.25)]
        csv = cabeza + f"\n[… {len(df)} filas en total, se muestran las primeras y las últimas …]\n" + cola
    partes.append("Filas:\n" + csv)
    return "\n".join(partes)


def resumen_excel(path: str, lim_total: int = LIM_TOTAL) -> str:
    """Todas las hojas del archivo (valores, no fórmulas)."""
    salida = []
    try:
        hojas = pd.read_excel(path, sheet_name=None, header=None, dtype=str)
    except Exception:
        hojas = {"archivo": leer_tabla(path, header=None, dtype=str)}
    lim = max(8000, lim_total // max(1, len(hojas)))
    for nombre, df in hojas.items():
        df = df.dropna(how="all").dropna(axis=1, how="all")
        if df.empty:
            salida.append(f"### Hoja «{nombre}»: vacía")
            continue
        # Primera fila con varios textos = títulos
        h = 0
        for i in range(min(15, len(df))):
            fila = df.iloc[i].dropna()
            if len(fila) >= max(2, int(df.shape[1] * 0.5)) and sum(not re.fullmatch(r"[\d.,\-\s]+", str(v)) for v in fila) >= len(fila) * 0.6:
                h = i
                break
        arriba = df.iloc[:h].fillna("").astype(str).values.tolist() if h else []
        t = df.iloc[h + 1:].copy()
        t.columns = [str(v) if pd.notna(v) else f"col{j}" for j, v in enumerate(df.iloc[h].tolist())]
        txt = resumen_tabla(t, f"Hoja «{nombre}»", lim)
        if arriba:
            txt = f"(Encabezado de la hoja: {json.dumps(arriba, ensure_ascii=False)[:2000]})\n" + txt
        salida.append(txt)
    return "\n\n".join(salida)[:lim_total]


def resumen_sistema(db, exp, paso: int) -> str:
    from ..models.expediente import ResultadoPaso
    filas = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp.id, ResultadoPaso.paso == paso).all()
    if not filas:
        return ""
    partes = []
    for r in filas:
        if r.subtipo in ("evidencia_ia", "parser_diagnostico"):
            continue
        d = r.datos
        if isinstance(d, list) and d and isinstance(d[0], dict):
            partes.append(resumen_tabla(pd.DataFrame(d), f"Sistema · {r.subtipo}", 45000))
        elif isinstance(d, dict):
            planos = {k: v for k, v in d.items() if not isinstance(v, (list, dict))}
            partes.append(f"### Sistema · {r.subtipo}\n{json.dumps(planos, ensure_ascii=False, default=str)[:6000]}")
            for k, v in d.items():
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    partes.append(resumen_tabla(pd.DataFrame(v), f"Sistema · {r.subtipo}.{k}", 20000))
                elif isinstance(v, (list, dict)):
                    partes.append(f"{r.subtipo}.{k}: {json.dumps(v, ensure_ascii=False, default=str)[:6000]}")
        if r.archivo_path and os.path.exists(r.archivo_path) and r.archivo_path.lower().endswith((".xlsx", ".xls")):
            partes.append(f"## Archivo generado por el sistema ({r.subtipo})\n" + resumen_excel(r.archivo_path, 50000))
    return "\n\n".join(partes)[:LIM_TOTAL]


def _json(txt: str) -> dict:
    from .json_ia import extraer_json
    return extraer_json(txt, "La IA no devolvió una comparación válida")


def comparar(db, exp, paso: int, resueltos: list) -> dict:
    sistema = resumen_sistema(db, exp, paso)
    if not sistema:
        raise ValueError(f"El sistema todavía no ejecutó {nombre_paso(paso)} en este caso")
    if not resueltos:
        raise ValueError("Subí primero el archivo resuelto de este paso")
    try:
        from .hipotesis import PARAMETROS_IA
        reglas = "\n".join(f"- {r}" for r in PARAMETROS_IA)[:15000]
    except Exception:
        reglas = ""
    res_txt = "\n\n".join(f"## Archivo resuelto: {a.nombre}\n{resumen_excel(a.path, LIM_TOTAL // len(resueltos))}"
                          for a in resueltos)
    msg = (f"Distribuidor: {exp.nombre_distribuidor} · CUIT {exp.cuit_distribuidor} · año auditado {exp.anio_analisis}\n"
           f"Paso: {nombre_paso(paso)}\nQué hace el sistema en este paso: {DESCRIPCION_PASO.get(paso, '')}\n\n"
           f"Reglas que sigue el sistema (parámetros de la IA de O&G):\n{reglas}\n\n"
           f"=== (A) ARCHIVO RESUELTO POR EL AUDITOR ===\n{res_txt}\n\n"
           f"=== (B) RESULTADO DEL SISTEMA ===\n{sistema}")
    r = chat_opus(SYSTEM, msg, max_tokens=48000)
    out = _json(r["text"])
    out["_costo_usd"] = r.get("costo_usd_estimado")
    out["diferencias"] = [d for d in (out.get("diferencias") or []) if isinstance(d, dict)]
    return out
