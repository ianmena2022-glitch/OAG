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
from ..services import controles_testing as ct
from ..core import reglas as rg

DESCRIPCION_PASO = {
    1: "Cruce de Base de Datos: cruza comprobante por comprobante la facturación del ERP del distribuidor contra "
       "Mis Comprobantes de ARCA, en USD (pesos ÷ cotización BCRA del día; lo que está en dólares queda en dólares), "
       "neto sin IVA. Estados: OK (diferencia ≤ USD 1), DIFERENCIA, DIF_CAMBIO, SOLO_ARCA, SOLO_GESTION, INTERNO.",
    2: "Tabla de Apertura: la IA clasifica cada producto facturado como agroquímico (SI/NO) y Syngenta (SI/NO), "
       "detecta conceptos que no son productos, y arma la tabla de apertura (facturación por producto agroquímico, "
       "Syngenta vs. competencia) más el stock de competencia.",
    3: "Análisis Producto Ventas: ranking de clientes y de productos (incluyen todos los conceptos del ERP y suman el total "
       "de gestión), muestreo de 70 comprobantes sorteados entre los principales clientes y productos, con todos los conceptos, "
       "lista de no productos y facturas a revisar (bonificaciones, comisiones, conceptos).",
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
   - "criterio": la regla NO está definida (no figura en CRITERIOS YA DEFINIDOS) y hay que definir cuál usar.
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
- Lo que está en CRITERIOS YA DEFINIDOS lo decidió O&G: no es "criterio" ni va en "diferencias". Si el sistema lo cumple y
  el auditor hizo otra cosa, va en "observaciones", con el impacto en USD y el criterio que lo explica. Si es el SISTEMA
  el que no lo cumple, es una diferencia "sistema".
- La muestra es un sorteo: no compares qué comprobantes eligió cada uno, solo de qué universo salen y cuántos son.
- Una diferencia por CAUSA, no una por síntoma: si una causa explica varios números (total, conteo, estados),
  es una sola diferencia con todos sus efectos.
- coincide = true cuando no queda ninguna diferencia con impacto en un resultado.

CONTROL DE TOTALES: te paso los totales principales ya comparados con una cuenta exacta (sistema − auditor). No los
recalcules ni los repitas en "totales". Si a un total le queda un importe "sin explicar", buscá de qué renglones sale y
ponelo en "puente", con la clave del total, el importe con su signo (sistema − auditor) y el motivo; esa misma causa va
además en "diferencias" (si es un problema) o en "observaciones" (si es un criterio definido del sistema). Poné SOLO
importes que hayas encontrado en los datos: si no sabés de dónde sale una parte, dejala sin explicar, nunca la completes
para que cierre. Los controles entre pasos que no cierran ya quedan registrados: no los repitas como diferencias.

Respondé SOLO un JSON:
{"entendimiento": "explicación extensa en castellano (podés usar listas con - y saltos de línea)",
 "coincide": true|false,
 "resumen": "2 a 4 frases con la conclusión",
 "totales": [{"concepto": str, "sistema": str, "resuelto": str, "diferencia": str}],
 "puente": [{"clave": str, "monto": number, "motivo": str}],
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


def leer_hojas(path: str) -> dict:
    """{hoja: (filas arriba de los títulos, tabla con títulos)}. Valores, no fórmulas."""
    hojas = None
    for motor in ("calamine", None):       # calamine es mucho más rápido; si no puede, openpyxl
        try:
            hojas = pd.read_excel(path, sheet_name=None, header=None, dtype=str, engine=motor)
            break
        except Exception:
            continue
    if hojas is None:
        hojas = {"archivo": leer_tabla(path, header=None, dtype=str)}
    out = {}
    for nombre in list(hojas):
        df = hojas.pop(nombre).dropna(how="all").dropna(axis=1, how="all")
        if df.empty:
            out[nombre] = ([], df)
            continue
        # Primera fila con varios textos = títulos
        h = 0
        for i in range(min(15, len(df))):
            fila = df.iloc[i].dropna()
            if len(fila) >= max(2, int(df.shape[1] * 0.5)) and sum(not re.fullmatch(r"[\d.,\-\s]+", str(v)) for v in fila) >= len(fila) * 0.6:
                h = i
                break
        arriba = df.iloc[:h].fillna("").astype(str).values.tolist() if h else []
        t = df.iloc[h + 1:].reset_index(drop=True)
        t.columns = _unicos(str(v) if pd.notna(v) else f"col{j}" for j, v in enumerate(df.iloc[h].tolist()))
        out[nombre] = (arriba, t)
    return out


def resumen_excel(path: str, lim_total: int = LIM_TOTAL, hojas: dict = None) -> str:
    """Todas las hojas del archivo, como texto para la IA."""
    salida = []
    hojas = hojas if hojas is not None else leer_hojas(path)
    lim = max(8000, lim_total // max(1, len(hojas)))
    for nombre, (arriba, t) in hojas.items():
        if t.empty and not arriba:
            salida.append(f"### Hoja «{nombre}»: vacía")
            continue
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


SYSTEM_TOTALES = """Sos auditor de O&G. Te paso (1) una lista de totales que hay que ubicar en la planilla que un auditor
resolvió a mano y (2) todos los totales que hay en esa planilla, cada uno con su id, su importe y dónde está.
Para cada clave elegí el id que representa EXACTAMENTE el mismo concepto que se describe. Si el auditor no lo tiene en
una sola celda, podés combinar hasta 6 ids sumando (signo 1) o restando (signo -1). Reglas:
- Elegí por el significado (hoja, título, filas), nunca porque el número te parezca razonable.
- Si hay varias versiones del mismo total, usá el resultado final del auditor: la base ya depurada y completa, no una
  bajada original sin depurar ni un subconjunto.
- Unidad "usd" son importes en dólares: no uses una suma en pesos. Unidad "cant" son cantidades.
- Si el concepto no está, o dudás de que sea el mismo, poné "ids": []. Es preferible no compararlo a comparar mal.
Respondé SOLO un JSON: {"elecciones": [{"clave": str, "ids": [{"id": "T1", "signo": 1}], "nota": "por qué es ese"}]}"""


def ubicar_totales(sistema: list, cands: list) -> dict:
    """La IA dice DÓNDE está cada total en la planilla del auditor; el importe lo lee el código."""
    if not sistema or not cands:
        return {}
    from .claude_client import chat
    pedidos = "\n".join(f"- {t['clave']} ({t['unidad']}): {t['que_es']}" for t in sistema)
    txt = chat(SYSTEM_TOTALES, f"TOTALES A UBICAR\n{pedidos}\n\nTOTALES DE LA PLANILLA\n{ct.texto_candidatos(cands)}",
               max_tokens=16000, effort="medium")
    from .json_ia import extraer_json
    return ct.resolver_elecciones(extraer_json(txt, "La IA no ubicó los totales").get("elecciones"), cands)


def comparar(db, exp, paso: int, resueltos: list) -> dict:
    datos, fechas = ct.leer_datos(db, exp.id)
    internos = ct.controles_internos(datos, fechas, paso)
    reglas_nuevas = rg.aviso_reejecutar(fechas, paso)
    if reglas_nuevas:
        que = "; ".join(f"en {nombre_paso(c['paso'])}, {', '.join(c['cambios'])}" for c in reglas_nuevas["cambios"])
        raise ValueError(f"El resultado es anterior a un cambio del sistema ({que}). Volvé a ejecutar, en este orden: "
                         f"{', '.join(nombre_paso(p) for p in reglas_nuevas['pasos'])}. Después compará.")
    viejo = next((c for c in internos if not c["ok"] and c["desactualizado"]), None)
    if viejo:
        raise ValueError(f"{nombre_paso(paso)} quedó desactualizado: {viejo['contra']} se ejecutó después y los totales ya no "
                         f"coinciden. Volvé a ejecutar {nombre_paso(paso)} y después compará.")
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
    textos, cands = [], {}
    for a in resueltos:
        hojas = leer_hojas(a.path)
        textos.append(f"## Archivo resuelto: {a.nombre}\n{resumen_excel(a.path, LIM_TOTAL // len(resueltos), hojas)}")
        cands.update({(a.nombre, h): v for h, v in hojas.items()})
    res_txt = "\n\n".join(textos)
    # Control de totales: la IA ubica cada total del auditor, la cuenta la hace el código
    tot_sis = ct.totales_sistema(datos, paso)
    lista = ct.candidatos({(h if len(resueltos) == 1 else f"{n} › {h}"): v for (n, h), v in cands.items()})
    cands.clear()
    error_control = None
    try:
        auditor = ubicar_totales(tot_sis, lista)
    except Exception as ex:                # sin esto la comparación sigue, pero se avisa
        auditor, error_control = {}, f"No se pudieron ubicar los totales en el archivo del auditor: {ex}"
    control = ct.contrastar(tot_sis, auditor)
    msg = (f"Distribuidor: {exp.nombre_distribuidor} · CUIT {exp.cuit_distribuidor} · año auditado {exp.anio_analisis}\n"
           f"Paso: {nombre_paso(paso)}\nQué hace el sistema en este paso: {DESCRIPCION_PASO.get(paso, '')}\n\n"
           f"CRITERIOS YA DEFINIDOS por O&G:\n" + "\n".join(f"- {c}" for c in rg.CRITERIOS_DEFINIDOS) + "\n\n"
           f"Reglas que sigue el sistema (parámetros de la IA de O&G):\n{reglas}\n\n"
           f"=== (A) ARCHIVO RESUELTO POR EL AUDITOR ===\n{res_txt}\n\n"
           f"=== (B) RESULTADO DEL SISTEMA ===\n{sistema}\n\n"
           f"=== CONTROL DE TOTALES (cuenta exacta, sistema − auditor) ===\n{json.dumps(control, ensure_ascii=False)}\n"
           f"Controles entre pasos que no cierran: {json.dumps([c for c in internos if not c['ok']], ensure_ascii=False)}")
    r = chat_opus(SYSTEM, msg, max_tokens=48000)
    out = _json(r["text"])
    out["_costo_usd"] = r.get("costo_usd_estimado")
    control = ct.aplicar_puente(control, out.pop("puente", None))
    out["control"] = {"totales": control, "internos": internos, "error": error_control}
    # Lo que no cierra o quedó sin explicar es un problema aunque la IA diga que coincide
    del_control = ct.diferencias_de_control(control, internos)
    out["diferencias"] = del_control + [d for d in (out.get("diferencias") or []) if isinstance(d, dict)]
    if del_control:
        out["coincide"] = False
    return out
