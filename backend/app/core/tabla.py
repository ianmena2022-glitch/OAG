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


def es_pdf(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def legible(path: str) -> str:
    """Ruta a leer: un PDF se lee desde su copia en Excel (se arma la primera vez)."""
    if es_pdf(path):
        from .pdf_tabla import a_excel
        return a_excel(path)
    return path


def verificar_excel(path: str) -> None:
    """Lanza ValueError con un mensaje claro si el Excel está dañado o incompleto
    (por ejemplo, un archivo que no terminó de sincronizarse antes de subirlo)."""
    import zipfile
    with open(path, "rb") as f:
        ini = f.read(4)
    if ini == b"PK\x03\x04" and not zipfile.is_zipfile(path):
        raise ValueError("El archivo Excel está dañado o incompleto (no se puede abrir). Suele pasar cuando el "
                         "archivo no terminó de descargarse o sincronizarse antes de subirlo: abrilo en tu "
                         "computadora para confirmar que está bien, guardalo de nuevo y volvé a subirlo.")


def leer_tabla(path: str, sheet_name=0, header=0, dtype=None, nrows=None, usecols=None, **kw):
    """Igual que pd.read_excel, pero también acepta CSV/TXT delimitado y PDF con texto."""
    path = legible(path)
    if not es_texto_delimitado(path):
        verificar_excel(path)
        return pd.read_excel(path, sheet_name=sheet_name, header=header, dtype=dtype,
                             nrows=nrows, usecols=usecols, **kw)
    texto = _texto(path)
    df = pd.read_csv(io.StringIO(texto), sep=_separador(texto), header=header, dtype=dtype,
                     nrows=nrows, usecols=usecols, skip_blank_lines=False, engine="python")
    df = df.dropna(how="all", axis=1) if header is None else df
    return {"Hoja1": df} if sheet_name is None else df


def hojas(path: str) -> list[str]:
    """Nombres de las hojas de un Excel (lista vacía si es texto delimitado)."""
    try:
        path = legible(path)
    except Exception:
        return []
    if es_texto_delimitado(path):
        return []
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()
    except Exception:
        try:
            return list(pd.ExcelFile(path).sheet_names)
        except Exception:
            return []


def fila_de_titulos(path: str, hoja=0, max_filas: int = 30) -> int:
    """Primera fila (desde 0) con casi tantas celdas completas como la más completa de
    las primeras filas: la fila de títulos de una hoja exportada por un ERP, que suele
    tener renglones de título arriba ("Exportación de datos...", "Listado de...")."""
    crudo = leer_tabla(path, sheet_name=hoja, header=None, dtype=str, nrows=max_filas)
    llenas = [int(crudo.iloc[i].notna().sum()) for i in range(len(crudo))]
    if not llenas or max(llenas) == 0:
        return 0
    tope = max(llenas)
    return next(i for i, n in enumerate(llenas) if n >= 0.8 * tope)
