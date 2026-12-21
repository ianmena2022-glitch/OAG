"""Convierte a tabla un listado de ventas exportado en PDF (con texto, no escaneado).

Hay distribuidores que solo mandan el listado del sistema en PDF. Para no tener
que pasarlo a Excel a mano, se arma la tabla con la posición de cada palabra:
- La fila de títulos es el último renglón que se repite igual en casi todas las
  páginas antes de que empiecen los datos (arriba suelen ir la razón social, el
  domicilio y el título del listado, que también se repiten).
- Las columnas salen de los "ríos" de espacio en blanco: franjas verticales que
  ninguna palabra de los datos ocupa en ningún renglón.
- Un renglón sin dato en la primera columna es la continuación del anterior
  (texto que no entró en el ancho de la columna: "208,854." + "75", o el final del
  nombre de un producto) y se une a ese renglón.
Se guarda una copia en Excel al lado del PDF y el resto del sistema lee esa copia.
"""
import os
import re
from collections import Counter

_NUM = re.compile(r"^[\d.,\-]+$")


def _renglones(page, tol: float = 2.0) -> list[list[dict]]:
    """Palabras de la página agrupadas por renglón (misma altura), de izquierda a derecha.
    La tolerancia es chica: la última línea de una descripción larga puede quedar a 2-3
    puntos del renglón siguiente y no es parte de él."""
    palabras = page.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=1.5, y_tolerance=1,
                                  return_chars=True)
    palabras.sort(key=lambda w: (w["top"], w["x0"]))
    out: list[list[dict]] = []
    for w in palabras:
        if out and abs(out[-1][0]["top"] - w["top"]) <= tol:
            out[-1].append(w)
        else:
            out.append([w])
    for r in out:
        r.sort(key=lambda w: w["x0"])
    return out


def _texto(renglon: list[dict]) -> str:
    return " ".join(w["text"] for w in renglon).strip()


def _sin_numeros(t: str) -> str:
    return re.sub(r"\d+", "#", t)


def _fila_titulos(paginas: list[list[list[dict]]]) -> tuple[str, list[int]]:
    """Texto de la fila de títulos y su índice en cada página (-1 si no está)."""
    cuenta = Counter()
    for renglones in paginas:
        for t in {_sin_numeros(_texto(r)) for r in renglones[:15]}:
            cuenta[t] += 1
    con_texto = [p for p in paginas if p]
    minimo = max(2, int(0.6 * len(con_texto))) if len(con_texto) > 1 else 1
    repetidos = {t for t, n in cuenta.items() if n >= minimo and t}
    primera = next((p for p in paginas if p), [])
    titulos = None
    for r in primera[:15]:
        t = _sin_numeros(_texto(r))
        if t in repetidos and len(r) >= 3:
            titulos = t
        elif titulos:
            break            # empezaron los datos
    if not titulos:          # una sola página o sin repetidos: el primer renglón con varias palabras
        titulos = next((_sin_numeros(_texto(r)) for r in primera if len(r) >= 4), "")
    idx = []
    for renglones in paginas:
        idx.append(next((i for i, r in enumerate(renglones[:20]) if _sin_numeros(_texto(r)) == titulos), -1))
    return titulos, idx


def _columnas(datos: list[list[dict]], ancho: float, titulos: list[dict]) -> list[tuple[float, float]]:
    """Franjas [x0, x1] de cada columna, separadas por los ríos de espacio en blanco."""
    paso = 0.5
    n = int(ancho / paso) + 2
    ocupado = [0] * n
    for r in datos:
        for w in r:
            for i in range(int(w["x0"] / paso), min(n, int(w["x1"] / paso) + 1)):
                ocupado[i] += 1
    # Un río puede tener alguna palabra suelta (un total, un pie de página): se tolera muy poco
    tope = max(1, int(0.003 * len(datos)))
    franjas, ini = [], None
    for i, v in enumerate(ocupado):
        if v > tope and ini is None:
            ini = i
        elif v <= tope and ini is not None:
            franjas.append((ini * paso, i * paso))
            ini = None
    if ini is not None:
        franjas.append((ini * paso, n * paso))
    # Un espacio angosto es el que separa palabras de un mismo dato ("FC A 3-395",
    # "QUEMCOR S.A."): solo es río si es más ancho que eso.
    unidas: list[tuple[float, float]] = []
    for a, b in franjas:
        if unidas and a - unidas[-1][1] < 3.5:
            unidas[-1] = (unidas[-1][0], b)
        else:
            unidas.append((a, b))
    # Dos títulos separados sobre una misma franja son dos columnas pegadas (ej. un producto
    # largo que llega hasta la cantidad): se corta justo antes del segundo título.
    out = []
    for a, b in unidas:
        tit = sorted((w for w in titulos if a <= (w["x0"] + w["x1"]) / 2 <= b), key=lambda w: w["x0"])
        cortes = [t2["x0"] - 4 for t1, t2 in zip(tit, tit[1:]) if t2["x0"] - t1["x1"] > 10]
        for c in cortes:
            out.append((a, c))
            a = c
        out.append((a, b))
    return out


def _col(w: dict, franjas: list[tuple[float, float]]) -> int:
    c = (w["x0"] + w["x1"]) / 2
    mejor, dist = 0, None
    for i, (a, b) in enumerate(franjas):
        d = 0 if a <= c <= b else min(abs(c - a), abs(c - b))
        if dist is None or d < dist:
            mejor, dist = i, d
    return mejor


_UN_NUMERO = re.compile(r"^-?(\d{1,3}(,\d{3})*(\.\d+)?|\d{1,3}(\.\d{3})*(,\d+)?|\d+([.,]\d+)?)$")


def _partir_pegadas(renglon: list[dict], franjas: list[tuple[float, float]]) -> list[dict]:
    """Una palabra que cruza el borde entre dos columnas son dos datos pegados (un producto
    largo pegado a la cantidad, "ARANGE50.00", o un importe grande que invade la columna de
    al lado): se separa letra por letra según la columna en la que cae cada letra."""
    out = []
    for w in renglon:
        chars = w.get("chars") or []
        # Solo se parte lo que tiene un número y no es UN número bien escrito: un importe
        # alineado a la derecha puede empezar un poco antes del borde ("300.00").
        if (not chars or not any(w["x0"] < a < w["x1"] for a, _b in franjas[1:])
                or not re.search(r"\d", w["text"]) or _UN_NUMERO.match(w["text"])):
            out.append(w)
            continue
        m = re.match(r"^(.*[^\d.,\-\s])(-?\d[\d.,]*)$", w["text"])
        if m:          # texto pegado a un número: se corta entre las letras y el número
            k = len(m.group(1))
            out.append({**w, "text": m.group(1), "x1": chars[k - 1]["x1"]})
            out.append({**w, "text": m.group(2), "x0": chars[k]["x0"]})
            continue
        partes: list[list[dict]] = []
        col_ant = None
        for ch in chars:
            c = _col({"x0": ch["x0"], "x1": ch["x1"]}, franjas)
            if c != col_ant:
                partes.append([])
                col_ant = c
            partes[-1].append(ch)
        # Dos importes pegados: el corte va donde empieza el segundo número (no deja un
        # "," o "." al principio de la parte derecha ni un "-" suelto al final de la izquierda)
        for i in range(len(partes) - 1):
            izq, der = partes[i], partes[i + 1]
            while len(izq) > 1 and (der[0]["text"] in ".," or izq[-1]["text"] == "-"):
                der.insert(0, izq.pop())
        for p in partes:
            out.append({**w, "text": "".join(ch["text"] for ch in p), "x0": p[0]["x0"], "x1": p[-1]["x1"]})
    return out


def _importe_completo(t: str) -> bool:
    """"271,561.50" o "1.234,56" o "0.00": termina en 2 decimales después de un separador
    distinto del de los miles. "4,764,95" o "26,949.0" están cortados."""
    t = t.strip()
    if not _NUM.match(t) or not re.search(r"[.,]\d{2}$", t):
        return False
    seps = re.findall(r"[.,]", t)
    return len(seps) == 1 or seps[-1] != seps[-2]


def _unir(previo: str, mas: str) -> str:
    if not previo:
        return mas
    if _NUM.match(mas) and re.search(r"[\d.,]$", previo):
        return previo + mas          # número partido en dos renglones: "208,854." + "75"
    return f"{previo} {mas}"


def convertir(path_pdf: str) -> tuple[list[list[str]], list[str]]:
    """(filas de la tabla, con los títulos primero; renglones que no son comprobantes).
    Lanza ValueError si no se puede."""
    import pdfplumber
    with pdfplumber.open(path_pdf) as pdf:
        ancho = max((float(p.width) for p in pdf.pages), default=600)
        paginas = [_renglones(p) for p in pdf.pages]
    if not any(paginas):
        raise ValueError("El PDF no tiene texto (es una imagen escaneada): pedile al distribuidor el listado "
                         "en Excel, o un PDF exportado del sistema")
    titulos_txt, idx = _fila_titulos(paginas)
    titulos = []
    datos: list[list[dict]] = []
    primeros: set[int] = set()          # primer renglón de datos de cada página
    for renglones, i in zip(paginas, idx):
        if i >= 0 and not titulos:
            titulos = renglones[i]
        nuevos = renglones[i + 1:] if i >= 0 else [r for r in renglones if titulos]
        if nuevos:
            primeros.add(id(nuevos[0]))
        datos.extend(nuevos)
    if not titulos or not datos:
        raise ValueError("No se encontró la fila de títulos del listado en el PDF")
    franjas = _columnas(datos, ancho, titulos)
    if len(franjas) < 3:
        raise ValueError("No se pudieron separar las columnas del PDF")

    # Nombre de cada columna: los títulos que caen sobre ella
    nombres = [""] * len(franjas)
    for w in titulos:
        i = _col(w, franjas)
        nombres[i] = _unir(nombres[i], w["text"]) if nombres[i] else w["text"]
    vistos = Counter()
    for i, nm in enumerate(nombres):
        nm = nm or f"Columna {i + 1}"
        vistos[nm] += 1
        nombres[i] = nm if vistos[nm] == 1 else f"{nm} ({vistos[nm]})"

    filas: list[list[str]] = []
    otros: list[list[str]] = []          # renglones del PDF que no son comprobantes (pie, totales)
    ultimo_top = None
    for r in datos:
        celdas = [""] * len(franjas)
        for w in _partir_pegadas(r, franjas):
            i = _col(w, franjas)
            celdas[i] = _unir(celdas[i], w["text"]) if celdas[i] else w["text"]
        top = r[0]["top"]
        # El final de un renglón puede pasar a la página siguiente (justo debajo de los títulos)
        cerca = (id(r) in primeros or
                 (ultimo_top is not None and 0 < top - ultimo_top < 2.2 * (r[0]["bottom"] - r[0]["top"] + 2)))
        continua = not celdas[0] and filas and cerca
        if continua:
            # Cada celda completa la del renglón anterior, salvo que esa ya sea un importe
            # completo (hay sistemas que repiten abajo el final del importe): eso no se suma.
            sobra = []
            for i, v in enumerate(celdas):
                if not v:
                    continue
                if _importe_completo(filas[-1][i]):
                    sobra.append(v)
                else:
                    filas[-1][i] = _unir(filas[-1][i], v)
            if sobra:
                otros.append(f"{filas[-1][0]}: " + " | ".join(sobra))
        elif celdas[0]:
            filas.append(celdas)
        else:
            # Sin la primera columna y sin poder continuar al anterior: pie de página, número de
            # página o totales. No es un comprobante, pero no se descarta: va a otra hoja.
            otros.append(_texto(r))
        ultimo_top = top
    return [nombres] + filas, otros


def a_excel(path_pdf: str) -> str:
    """Ruta de la copia en Excel del PDF (la arma la primera vez)."""
    destino = path_pdf + ".tabla.xlsx"
    if os.path.exists(destino) and os.path.getmtime(destino) >= os.path.getmtime(path_pdf):
        return destino
    import openpyxl
    tabla, otros = convertir(path_pdf)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Listado (desde PDF)"
    for fila in tabla:
        ws.append(fila)
    if otros:
        ws2 = wb.create_sheet("Otros renglones del PDF")
        ws2.append(["Renglones del PDF que no son comprobantes (pie de página, totales)"])
        for t in otros:
            ws2.append([t])
    tmp = destino + ".tmp"
    wb.save(tmp)
    os.replace(tmp, destino)
    return destino
