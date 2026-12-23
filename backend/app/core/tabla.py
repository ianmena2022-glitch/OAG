"""Lectura de planillas subidas por el auditor: Excel (.xlsx/.xls) o texto
delimitado (.csv/.txt, como a veces exporta ARCA "Mis Comprobantes").

Se decide por el CONTENIDO, no por la extensión: hay ERPs que exportan texto
con extensión .xls. Todo el sistema lee las planillas por acá (leer_tabla),
con la misma firma que pd.read_excel.
"""
import csv
import io
import re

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


def _comillas_literales(texto: str, sep: str) -> str:
    """Comillas que son parte del dato y no delimitan un campo, como el cliente
    `"OCHO ROBLES" S.R.L` de ARCA: se escapan para que se lean tal cual. Sin esto la
    lectura se corta, o una comilla sin cerrar absorbe los renglones siguientes.
    Los campos bien entrecomillados (con separador o saltos de línea adentro) no se tocan."""
    if '"' not in texto:
        return texto
    campo = re.compile(r'"(?:[^"]|"")*"(?=' + re.escape(sep) + r'|\r?\n|\r?\Z)')
    columnas = texto[:texto.find("\n")].count(sep) if "\n" in texto else 0
    salida, pos, largo = [], 0, len(texto)
    while pos < largo:
        fin = texto.find("\n", pos)
        fin = largo if fin < 0 else fin
        if texto.find('"', pos, fin) < 0:
            salida.append(texto[pos:fin + 1])
            pos = fin + 1
            continue
        inicio_renglon = pos
        while True:                                   # campo por campo
            m = campo.match(texto, pos) if texto.startswith('"', pos) else None
            if m and m.end() > fin:
                # cruza a otro renglón: solo es un campo de varias líneas si este renglón solo no está completo
                if columnas and texto.count(sep, inicio_renglon, fin) >= columnas:
                    m = None
                else:
                    fin = texto.find("\n", m.end())
                    fin = largo if fin < 0 else fin
            if m:
                salida.append(m.group())
                pos = m.end()
            else:
                hasta = texto.find(sep, pos, fin)
                hasta = fin if hasta < 0 else hasta
                dato = texto[pos:hasta]
                if dato.startswith('"'):
                    cola = "\r" if dato.endswith("\r") else ""
                    dato = dato[:len(dato) - len(cola)]
                    if len(dato) > 2 and dato.endswith('"'):
                        dato = dato[1:-1]             # "a "b" c": las de los extremos sí delimitan
                    dato = '"' + dato.replace('"', '""') + '"' + cola
                salida.append(dato)
                pos = hasta
            if pos < fin and texto.startswith(sep, pos):
                salida.append(sep)
                pos += len(sep)
                continue
            break
        salida.append(texto[pos:fin + 1])
        pos = fin + 1
    return "".join(salida)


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


def _unificar_saltos(df) -> None:
    """Saltos de línea dentro de una celda: siempre "\n", como los lee openpyxl."""
    for i in range(df.shape[1]):
        col = df.iloc[:, i]
        if col.dtype == object:
            vals = col.tolist()
            if any(type(v) is str and "\r" in v for v in vals):
                df.isetitem(i, pd.Series([v.replace("\r\n", "\n") if type(v) is str else v for v in vals],
                                         index=df.index, dtype=object))


def _es_xlsx(path: str) -> bool:
    with open(path, "rb") as f:
        return f.read(4) == b"PK\x03\x04"


def leer_tabla(path: str, sheet_name=0, header=0, dtype=None, nrows=None, usecols=None, **kw):
    """Igual que pd.read_excel, pero también acepta CSV/TXT delimitado y PDF con texto."""
    path = legible(path)
    if not es_texto_delimitado(path):
        verificar_excel(path)
        if nrows is None and "engine" not in kw and _es_xlsx(path):
            # calamine (Rust) lee la hoja entera ~10 veces más rápido que openpyxl, con los mismos valores
            try:
                leido = pd.read_excel(path, sheet_name=sheet_name, header=header, dtype=dtype,
                                      usecols=usecols, engine="calamine", **kw)
                for df in (leido.values() if isinstance(leido, dict) else [leido]):
                    _unificar_saltos(df)
                return leido
            except Exception as e:
                print(f"[tabla] calamine no pudo leer el archivo ({e}); se usa openpyxl")
        return pd.read_excel(path, sheet_name=sheet_name, header=header, dtype=dtype,
                             nrows=nrows, usecols=usecols, **kw)
    texto = _texto(path)
    sep = _separador(texto)
    df = pd.read_csv(io.StringIO(_comillas_literales(texto, sep)), sep=sep, header=header, dtype=dtype,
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


def filas(df):
    """Las filas de una planilla como diccionarios {columna: valor}: igual que df.iterrows(), que
    para leer valores con .get() es unas diez veces más lento."""
    cols = list(df.columns)
    if len(set(cols)) != len(cols):         # títulos repetidos: como iterrows
        for _, fila in df.iterrows():
            yield fila
        return
    for valores in zip(*(df.iloc[:, i].tolist() for i in range(len(cols)))):
        yield dict(zip(cols, valores))


def escribir_excel(df, path: str) -> None:
    """df.to_excel(path, index=False) para tablas grandes: mismos valores, en menos tiempo."""
    import xlsxwriter
    simples = (str, bool, int, float, type(None))
    columnas = [df.iloc[:, i].tolist() for i in range(df.shape[1])]
    if len(df) > 1_048_575 or any(type(v) not in simples for c in columnas for v in c):
        df.to_excel(path, index=False)      # fechas u otros tipos: los resuelve pandas
        return
    with xlsxwriter.Workbook(path, {"constant_memory": True}) as wb:
        ws = wb.add_worksheet("Sheet1")
        for j, c in enumerate(df.columns):
            ws.write_string(0, j, str(c))
        for i, fila in enumerate(zip(*columnas), 1):
            for j, v in enumerate(fila):
                if type(v) is str:
                    if v:
                        ws.write_string(i, j, v[:32767])
                elif type(v) is bool:
                    ws.write_boolean(i, j, v)
                elif v is not None and v == v:
                    ws.write_number(i, j, v)
