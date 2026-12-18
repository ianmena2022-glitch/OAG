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
from ..core.tabla import leer_tabla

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
- monto_neto: importe NETO GRAVADO, sin IVA (no el total). Si hay neto por renglón y total del comprobante, el neto por renglón.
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
             "monto_neto": str|null, "tipo_cambio": str|null, "moneda": str|null},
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
    m = re.search(r"\{[\s\S]*\}", txt or "")
    if not m:
        raise ValueError("La IA no devolvió una interpretación válida")
    return json.loads(m.group(0))


def _leer(path: str, header_row: int) -> pd.DataFrame:
    df = leer_tabla(path, header=header_row, dtype=str)
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [reparar_texto(c) for c in df.columns]
    return df


def _pedir(path: str, header_row: int) -> dict:
    crudo = leer_tabla(path, header=None, dtype=str).head(25).fillna("")
    filas_crudas = [[str(i)] + [str(v)[:40] for v in fila] for i, fila in zip(crudo.index, crudo.values.tolist())]
    df = _leer(path, header_row)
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
    h = detectar_header_row(path)
    out = _pedir(path, h)
    h2 = out.get("header_row")
    if isinstance(h2, int) and h2 != h and h2 >= 0:
        out = _pedir(path, h2)       # la IA vio otra fila de títulos: se vuelve a pedir con esa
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
    return out
