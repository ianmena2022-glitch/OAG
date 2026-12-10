"""Lectura de planillas subidas por el auditor: Excel (.xlsx/.xls) o texto
delimitado (.csv/.txt, como a veces exporta ARCA "Mis Comprobantes").

Se decide por el CONTENIDO, no por la extensión: hay ERPs que exportan texto
con extensión .xls. Todo el sistema lee las planillas por acá (leer_tabla),
con la misma firma que pd.read_excel.
"""
import csv
import io

import pandas as pd

_FIRMAS_EXCEL = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0")   # xlsx (zip) / xls (OLE)


def es_texto_delimitado(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            ini = f.read(2048)
    except OSError:
        return False
    if not ini or ini.startswith(_FIRMAS_EXCEL):
        return False
    if ini.lstrip().lower().startswith((b"<", b"\xef\xbb\xbf<")):   # HTML/XML: lo intenta read_excel
        return False
    return b"\x00" not in ini


def _texto(path: str) -> str:
    crudo = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return crudo.decode(enc)
        except UnicodeDecodeError:
            continue
    return crudo.decode("latin-1", errors="replace")


def _separador(texto: str) -> str:
    muestra = "\n".join(texto.splitlines()[:20])
    try:
        return csv.Sniffer().sniff(muestra, delimiters=";,\t|").delimiter
    except csv.Error:
        return max(";,\t|", key=muestra.count)


def leer_tabla(path: str, sheet_name=0, header=0, dtype=None, nrows=None, usecols=None, **kw):
    """Igual que pd.read_excel, pero también acepta CSV/TXT delimitado."""
    if not es_texto_delimitado(path):
        return pd.read_excel(path, sheet_name=sheet_name, header=header, dtype=dtype,
                             nrows=nrows, usecols=usecols, **kw)
    texto = _texto(path)
    df = pd.read_csv(io.StringIO(texto), sep=_separador(texto), header=header, dtype=dtype,
                     nrows=nrows, usecols=usecols, skip_blank_lines=False, engine="python")
    df = df.dropna(how="all", axis=1) if header is None else df
    return {"Hoja1": df} if sheet_name is None else df
