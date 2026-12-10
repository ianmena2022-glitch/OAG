"""Lectura del archivo de stock de terceros (Syngenta): todas sus hojas de base,
encabezado detectado por las columnas CUIT + EMPRESA; la fecha puede estar en
una columna o arriba de la hoja ("Fecha a Considerar")."""
import re
import unicodedata
from datetime import date, datetime

import pandas as pd
from ..core.tabla import leer_tabla


def _n(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


COLUMNAS = {
    "cuit": ["cuit"], "nombre_ds": ["nombre ds", "distribuidor"], "empresa": ["empresa"],
    "producto": ["nombre comercial", "producto"], "principio_activo": ["principio activo"],
    "activo": ["activo"], "volumen": ["volumen", "cantidad"], "presentacion": ["presentacion"],
    "fecha": ["fecha"],
}


def _a_fecha(v):
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == "":
        return None
    if isinstance(v, (datetime, pd.Timestamp)):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return pd.to_datetime(str(v), dayfirst=True).date()
    except Exception:
        return None


def _num(v):
    try:
        t = str(v).replace(".", "").replace(",", ".") if isinstance(v, str) else v
        return float(t)
    except Exception:
        return None


def leer_stock(path: str) -> list[dict]:
    filas = []
    for hoja, crudo in leer_tabla(path, sheet_name=None, header=None).items():
        # fila de encabezado: la que tiene CUIT y EMPRESA
        h = next((i for i in range(min(15, len(crudo)))
                  if any(_n(x) == "cuit" for x in crudo.iloc[i]) and any("empresa" in _n(x) for x in crudo.iloc[i])), None)
        if h is None:
            continue
        # fecha "a considerar" arriba de la tabla
        fecha_hoja = None
        for i in range(h):
            fila = list(crudo.iloc[i])
            for j, x in enumerate(fila):
                if "fecha" in _n(x):
                    fecha_hoja = next((_a_fecha(y) for y in fila[j + 1:] if _a_fecha(y)), None)
        cab = [_n(x) for x in crudo.iloc[h]]
        col = {}
        for clave, claves in COLUMNAS.items():
            for j, c in enumerate(cab):
                if j in col.values():
                    continue
                # "activo" exacto para no tomar "principio activo"
                if (clave == "activo" and c == "activo") or (clave != "activo" and any(k in c for k in claves)):
                    col[clave] = j
                    break
        for _, r in crudo.iloc[h + 1:].iterrows():
            v = lambda k: r.iloc[col[k]] if k in col else None
            cuit = re.sub(r"\D", "", str(v("cuit") or "").split(".")[0])
            if len(cuit) < 8:
                continue
            txt = lambda k: (None if v(k) is None or (isinstance(v(k), float) and pd.isna(v(k))) else str(v(k)).strip())
            filas.append({"cuit": cuit, "nombre_ds": txt("nombre_ds"), "empresa": txt("empresa"),
                          "producto": txt("producto"), "principio_activo": txt("principio_activo"),
                          "activo": txt("activo"), "volumen": _num(v("volumen")), "presentacion": txt("presentacion"),
                          "fecha": _a_fecha(v("fecha")) or fecha_hoja, "hoja": hoja})
    return filas
