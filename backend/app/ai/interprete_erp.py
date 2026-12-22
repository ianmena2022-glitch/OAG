"""Interpretación con IA (Opus, el modelo más potente) de la bajada de gestión (ERP).

Cada ERP exporta distinto. La IA mira las primeras filas crudas y el perfil de
cada columna (valores distintos, si son números, rangos) y propone:
- la fila de títulos,
- qué columna es cada dato clave,
- cómo viene la moneda del importe (todo pesos / todo dólares / según una columna),
  incluidos los casos difíciles, por ejemplo una columna de cotización donde
  1 = pesos y mayor a 1 = dólares a esa cotización,
- y una explicación en castellano de cada decisión, para que el auditor la apruebe.
El auditor revisa, corrige si hace falta y aprueba (lectura_service.confirmar).
"""
import json
import re

import pandas as pd

from .claude_client import chat_opus
from .smart_parser import detectar_header_row, reparar_texto
from ..core.tabla import leer_tabla, hojas, fila_de_titulos

SYSTEM_HOJA = """Sos un auditor contable argentino experto en sistemas de gestión (ERP).
Te paso el resumen de cada hoja de un Excel exportado del ERP de un distribuidor de agroquímicos.
Para auditar la facturación hay que leer UNA hoja: el listado de comprobantes de venta (facturas, notas de crédito
y débito) con el mayor detalle posible, idealmente un renglón por producto con cantidad e importe neto.
Muchos ERP exportan una hoja "principal" con un renglón por comprobante y otras con el detalle (artículos,
percepciones, impuestos). Elegí la hoja con el renglón por producto (artículo, cantidad, importe neto) si existe;
si no, la que tenga los comprobantes con su importe neto. Las hojas de percepciones o impuestos no sirven.
Respondé SOLO un JSON: {"hoja": "nombre exacto de la hoja", "explicacion_hoja": "una o dos frases en castellano con la
evidencia (qué tiene cada hoja y por qué elegiste esa)"}"""

SYSTEM = """Sos un auditor contable argentino experto en sistemas de gestión (ERP) y en facturación electrónica de ARCA.
Te paso un archivo exportado del ERP de un distribuidor de agroquímicos: un listado de facturación (facturas,
notas de crédito y débito), a veces con un renglón por producto. Tenés que interpretar cómo leerlo.

Datos clave (claves del JSON):
- fecha: fecha del comprobante.
- tipo_comprobante: tipo (FC/FA/Factura, NC, ND, letra A/B/C...).
- numero_comprobante: número del comprobante (puede venir solo o junto con tipo y punto de venta, ej. "FC A 3-395";
  en ese caso tipo_comprobante, numero_comprobante y punto_venta pueden ser LA MISMA columna).
- punto_venta: solo si viene en una columna aparte del número.
- cliente: nombre o razón social del cliente.
- cuit_cliente: CUIT del cliente (opcional).
- articulo: producto/artículo (opcional; las notas de ajuste pueden no tenerlo).
- cantidad: unidades (opcional).
- monto_neto: importe NETO sin IVA (no el total con IVA). Si hay neto por renglón y total del comprobante, el neto por renglón.
  Si el ERP separa "Gravado" y "No gravado"/"Exento" y trae una columna con la suma de los dos (ej. "Importe",
  "Neto", "Subtotal"), usá ESA: el neto sin IVA completo. Del lado de ARCA los comprobantes sin neto gravado
  (exentos, percepciones) se toman con su importe, así que si se usa solo "Gravado" esos quedan en 0 y aparecen
  diferencias que no existen. Si no hay columna con la suma, poné "Gravado" en monto_neto y la columna de no
  gravado/exento en monto_no_gravado (el sistema las suma). Nunca pongas en monto_no_gravado el IVA, las
  percepciones ni el total.
- monto_no_gravado: importe no gravado / exento SOLO si viene en una columna aparte del neto (opcional).
- tipo_cambio: cotización del comprobante, si el archivo la trae (opcional).
- moneda: columna que dice la moneda del importe (solo si el importe viene mezclado).

Moneda del importe (lo más delicado; mirá los números, no solo los títulos):
- "ARS": todo en pesos. OJO: hay ERP con una columna "Moneda" que solo dice en qué moneda se PACTÓ la venta,
  pero el importe está igual en pesos. Si los importes son claramente pesos, es ARS.
- "USD": todo en dólares.
- "COLUMNA": mezclado; una columna indica la moneda de cada fila. Dos casos:
  a) columna con pocos valores tipo "$", "ARS", "U$S", "USD", "DOL": poné en valores_usd EXACTAMENTE los valores que
     significan dólares, tal como aparecen.
  b) columna de COTIZACIÓN (números): 1 = la fila está en pesos; mayor a 1 = la fila está en dólares y ese número es la
     cotización. En ese caso moneda = esa columna, valores_usd = [] y explicalo claro. Esto pasa seguido: no lo confundas
     con un importe ni lo marques valor por valor.
  Los importes en dólares quedan en dólares; los en pesos se pasan a dólares con la cotización del BCRA del día.

Reglas:
- Usá los nombres de columna EXACTOS de la lista que te paso (de la fila de títulos indicada). Si un dato no está, null.
- Si la fila de títulos correcta no es la que te indico, devolvé la correcta en header_row (número de fila del archivo,
  empezando en 0, como en las filas crudas) y armá el mapeo con los nombres de esa fila.
- Explicá cada decisión en una frase corta en castellano, mencionando la evidencia (ej. "los valores son 1 y 1.050-1.480").
- Si algo es dudoso, decilo en advertencias. No inventes.

Respondé SOLO un JSON:
{"header_row": int,
 "mapping": {"fecha": str|null, "tipo_comprobante": str|null, "numero_comprobante": str|null, "punto_venta": str|null,
             "cliente": str|null, "cuit_cliente": str|null, "articulo": str|null, "cantidad": str|null,
             "monto_neto": str|null, "monto_no_gravado": str|null, "tipo_cambio": str|null, "moneda": str|null},
 "moneda_modo": "ARS"|"USD"|"COLUMNA",
 "valores_usd": [str],
 "explicacion_moneda": str,
 "explicaciones": {clave: str},
 "advertencias": [str],
 "confianza": número entre 0 y 1}"""


def _es_num(v: str) -> bool:
    try:
        float(str(v).replace(".", "").replace(",", ".") if "," in str(v) else str(v))
        return True
    except ValueError:
        return False


def _perfil_columnas(df: pd.DataFrame) -> list[dict]:
    out = []
    for c in df.columns:
        s = df[c].dropna().astype(str).str.strip()
        s = s[s != ""]
        distintos = s.unique().tolist()
        nums = [v for v in distintos if _es_num(v)]
        info = {"columna": str(c), "con_dato": int(len(s)), "distintos": len(distintos),
                "ejemplos": [v[:30] for v in distintos[:8]]}
        if distintos and len(nums) / len(distintos) > 0.9:
            vals = []
            for v in nums[:5000]:
                try:
                    vals.append(float(v.replace(".", "").replace(",", ".") if "," in v else v))
                except ValueError:
                    pass
            if vals:
                info.update({"numerica": True, "min": min(vals), "max": max(vals),
                             "cuantos_igual_a_1": sum(1 for x in vals if x == 1)})
        out.append(info)
    return out


def _json(txt: str) -> dict:
    from .json_ia import extraer_json
    return extraer_json(txt, "La IA no devolvió una interpretación válida")


def _leer(path: str, header_row: int, hoja=0) -> pd.DataFrame:
    df = leer_tabla(path, sheet_name=hoja, header=header_row, dtype=str)
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [reparar_texto(c) for c in df.columns]
    return df


def _resumen_hojas(path: str) -> list[dict]:
    """Nombre, tamaño, fila de títulos, columnas y un renglón de ejemplo de cada hoja."""
    import openpyxl
    from ..core.tabla import legible
    try:
        wb = openpyxl.load_workbook(legible(path), read_only=True)
        tam = {ws.title: (ws.max_row or 0, ws.max_column or 0) for ws in wb.worksheets}
        wb.close()
    except Exception:
        tam = {}
    out = []
    for h in hojas(path):
        filas, cols = tam.get(h, (None, None))
        info = {"hoja": h, "filas": filas, "columnas_totales": cols}
        try:
            hr = fila_de_titulos(path, h)
            df = leer_tabla(path, sheet_name=h, header=hr, dtype=str, nrows=6).dropna(axis=1, how="all")
            info.update({"fila_titulos": hr, "columnas": [reparar_texto(str(c))[:40] for c in df.columns],
                         "ejemplo": [str(v)[:30] for v in (df.iloc[0].fillna("").tolist() if len(df) else [])]})
        except Exception as e:
            info["error"] = str(e)[:200]
        if filas == 0 or (not info.get("columnas") and "error" not in info):
            continue
        out.append(info)
    return out


def _elegir_hoja(path: str) -> tuple:
    """(hoja, explicación, resumen de hojas). Con una sola hoja no hace falta la IA."""
    resumen = _resumen_hojas(path)
    if len(resumen) <= 1:
        return (resumen[0]["hoja"] if resumen else None), None, resumen
    r = chat_opus(SYSTEM_HOJA, json.dumps(resumen, ensure_ascii=False, default=str)[:60000], max_tokens=4000)
    elegida = _json(r["text"])
    nombres = [x["hoja"] for x in resumen]
    hoja = elegida.get("hoja") if elegida.get("hoja") in nombres else nombres[0]
    return hoja, elegida.get("explicacion_hoja"), resumen


def _pedir(path: str, header_row: int, hoja=0) -> dict:
    crudo = leer_tabla(path, sheet_name=hoja, header=None, dtype=str, nrows=25).fillna("")
    filas_crudas = [[str(i)] + [str(v)[:40] for v in fila] for i, fila in zip(crudo.index, crudo.values.tolist())]
    df = _leer(path, header_row, hoja)
    msg = (f"Filas crudas del archivo (primera columna = número de fila):\n"
           f"{json.dumps(filas_crudas, ensure_ascii=False)[:12000]}\n\n"
           f"Fila de títulos detectada: {header_row}. Columnas de esa fila: {json.dumps([str(c) for c in df.columns], ensure_ascii=False)}\n"
           f"Total de filas de datos: {len(df)}\n\n"
           f"Perfil de cada columna:\n{json.dumps(_perfil_columnas(df), ensure_ascii=False, default=str)[:45000]}\n\n"
           f"Primeras 15 filas con títulos:\n{json.dumps(df.head(15).fillna('').values.tolist(), ensure_ascii=False)[:8000]}")
    r = chat_opus(SYSTEM, msg, max_tokens=32000)
    out = _json(r["text"])
    out["_columnas"] = [str(c) for c in df.columns]
    out["_costo_usd"] = r.get("costo_usd_estimado")
    return out


def interpretar(path: str) -> dict:
    """Propuesta de lectura del archivo, con explicaciones. Lanza ValueError si la IA no responde bien."""
    hoja, explicacion_hoja, resumen = _elegir_hoja(path)
    primera = not resumen or hoja == resumen[0]["hoja"]
    h = detectar_header_row(path) if primera else fila_de_titulos(path, hoja)
    out = _pedir(path, h, hoja if hoja else 0)
    h2 = out.get("header_row")
    if isinstance(h2, int) and h2 != h and h2 >= 0:
        out = _pedir(path, h2, hoja if hoja else 0)   # la IA vio otra fila de títulos: se vuelve a pedir con esa
        out["header_row"] = h2
    else:
        out["header_row"] = h
    cols = set(out.pop("_columnas"))
    mapping = {k: (v if v in cols else None) for k, v in (out.get("mapping") or {}).items()}
    if out.get("moneda_modo") not in ("ARS", "USD", "COLUMNA"):
        out["moneda_modo"] = "ARS"
    if out["moneda_modo"] != "COLUMNA":
        mapping["moneda"] = None
    out["mapping"] = mapping
    out["valores_usd"] = [str(v) for v in (out.get("valores_usd") or [])]
    out["hoja"] = hoja
    out["explicacion_hoja"] = explicacion_hoja
    out["hojas_resumen"] = [{"hoja": x["hoja"], "filas": x.get("filas"), "columnas": len(x.get("columnas") or [])}
                            for x in resumen]
    return out
