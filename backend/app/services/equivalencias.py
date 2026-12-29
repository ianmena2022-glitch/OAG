"""Equivalencias: descripción del ERP del distribuidor → descripción homogénea (DH) de Syngenta.

Híbrido, en este orden (el primero que resuelve gana):
  1. Maestro: equivalencias guardadas (cargadas del maestro de productos o
     corregidas por el auditor) para esa descripción exacta.
  2. Coincidencia segura por nombre: la marca de un solo producto del maestro
     aparece entera en la descripción y la presentación coincide.
  3. Código de producto Syngenta escrito en la descripción del ERP
     (ej. "NUVOXL X 20 LT -- 66186") y presente en el CRM del distribuidor. Va
     después del nombre: a veces el DS carga el código de otra presentación.
  4. Única del maestro: la descripción nombra una sola marca de Syngenta y esa marca
     tiene un solo producto posible, aunque la presentación esté escrita distinto.
  5. IA: elige entre los candidatos más parecidos. Solo se usa si responde que
     está segura; si no, la descripción queda sin equivalencia (a revisar).
"""
import json
from ..ai.json_ia import cargar
import re
import unicodedata

from ..ai.claude_client import chat
from ..core.config import settings
from .marcas import _VERSIONES

# Palabras que no identifican al producto (origen, envase, etc.)
_RUIDO = {"ARA", "ARD", "DB", "X", "PC", "LT", "LTS", "L", "KG", "G", "GR", "ML", "CC",
          "BIDON", "BIDONES", "CAJA", "BOLSA", "DE", "EN", "POR", "UN", "UNID"}
_UNIDAD = {"L": ("L", 1.0), "LT": ("L", 1.0), "LTS": ("L", 1.0), "LITRO": ("L", 1.0), "LITROS": ("L", 1.0),
           "ML": ("L", 0.001), "CC": ("L", 0.001), "KG": ("KG", 1.0), "KGS": ("KG", 1.0),
           "G": ("KG", 0.001), "GR": ("KG", 0.001), "GRS": ("KG", 0.001)}


def normalizar(texto) -> str:
    s = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"\([^)]*\)", " ", s)                           # principio activo / otra marca entre paréntesis
    s = re.sub(r"(\d),(\d)", r"\1.\2", s)
    s = re.sub(r"(\d)\s*X\s*(\d)", r"\1X\2", s)               # "4 x 5" → "4X5"
    s = re.sub(r"(\d)(?!X\d)([A-Z])", r"\1 \2", s)              # "20LT" → "20 LT" (sin partir "2X600")
    s = re.sub(r"[^A-Z0-9.X ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def presentacion(texto) -> tuple:
    """(contenido de cada envase, unidad) ej. '2X600 G' → (0.6, 'KG'); '20 L' → (20.0, 'L')."""
    p = _pres(texto)
    return (p[0], p[2]) if p else (None, None)


def _pres(texto):
    """(contenido por envase, contenido total de la caja, unidad) o None."""
    s = normalizar(texto)
    for m in re.finditer(r"(?:(\d+)X)?(\d+(?:\.\d+)?) ?(LITROS|LITRO|LTS|LT|L|ML|CC|KGS|KG|GRS|GR|G)\b", s):
        base, factor = _UNIDAD[m.group(3)]
        envase = round(float(m.group(2)) * factor, 6)
        return envase, round(envase * int(m.group(1) or 1), 6), base
    return None


def _misma_presentacion(desc, cand) -> bool:
    """La del ERP suele indicar el envase ("X 5 LTS" = 4X5 L) o el total ("X 20 LTS" = 2X10 L)."""
    pd_, pc = _pres(desc), _pres(cand)
    # Sin litros/kilos de un lado (packs "1 PC", o "CONCEP III - X LT") vale; si la
    # marca tiene varias presentaciones queda ambigua y la decide la IA.
    if pc is None or pd_ is None:
        return True
    return bool(pd_) and pd_[2] == pc[2] and pd_[0] in (pc[0], pc[1])


def marca(texto) -> list:
    """Palabras que identifican al producto (sin números, unidades ni origen)."""
    pal = []
    for t in normalizar(texto).split():
        if re.fullmatch(r"[\d.X]+", t) or t in _RUIDO:
            if pal and re.fullmatch(r"[\d.X]+", t):
                break                                           # la marca termina en la presentación
            continue
        pal.append(t)
    return pal


def _tramos(texto) -> list:
    """Palabras del producto separadas por los números de la descripción. La marca puede estar después
    de un número: "CLETODIM 24 - TRASPECT X 20" → [[CLETODIM], [TRASPECT]]."""
    out = [[]]
    for t in normalizar(texto).split():
        if re.fullmatch(r"[\d.X]*\d[\d.X]*", t):
            out.append([])
        elif t not in _RUIDO:
            out[-1].append(t)
    return [t for t in out if t]


def _ubicar(tramos, palabras_marca):
    """(tramo, posición) donde aparece la marca completa, o None."""
    for i, t in enumerate(tramos):
        p = _contiene(t, palabras_marca)
        if p is not None:
            return i, p
    return None


def _unica_del_maestro(desc, candidatos):
    """El único producto del maestro que puede ser: la descripción nombra una sola marca Syngenta y
    solo una DH de esa marca es compatible. No decide si la versión (PLUS, XTRA, GOLD...) o el
    formato pack no coinciden: puede ser otro producto."""
    palabras = {p for t in _tramos(desc) for p in t}
    por_marca = {}
    for c in candidatos:
        m = marca(c)
        if m and len(m[0]) > 3 and m[0] in palabras:
            por_marca.setdefault(m[0], []).append(c)
    if len(por_marca) != 1:
        return None
    de_la_marca = next(iter(por_marca.values()))

    def compatible(c):
        pc = {p for t in _tramos(c) for p in t}
        return (pc & _VERSIONES) == (palabras & _VERSIONES) and ("PACK" in pc) == ("PACK" in palabras)
    if len(de_la_marca) == 1:
        return de_la_marca[0] if compatible(de_la_marca[0]) else None
    # Packs: "X 20 DOSIS" no tiene litros ni kilos, igual que la DH "1 PC"
    posibles = [c for c in de_la_marca if compatible(c) and "PACK" in palabras and _pres(c) is None and _pres(desc) is None]
    return posibles[0] if len(posibles) == 1 else None


def misma_familia(a, b) -> bool:
    """Mismo producto con otra presentación (ENGEO / ENGEO S, AMISTAR 12x1 / AMISTAR 4x5):
    la marca empieza con la misma palabra."""
    ma, mb = marca(a), marca(b)
    return bool(ma and mb and ma[0] == mb[0])


def _parecido(desc, cand) -> float:
    md, mc = set(marca(desc)), set(marca(cand))
    if not md or not mc:
        return 0.0
    score = len(md & mc) / len(mc | md)
    pd_, pc = presentacion(desc), presentacion(cand)
    if pd_[0] and pc[0] and pd_ == pc:
        score += 0.5
    return score


def resolver(descripciones, candidatos, guardadas: dict, codigo_a_dh: dict) -> dict:
    """descripciones: textos del ERP. candidatos: lista de DH válidas.
    guardadas: {normalizar(desc_erp): dh} del maestro / auditor.
    codigo_a_dh: {codigo Syngenta: dh} sacado del CRM.
    Devuelve {desc: {"dh": str|None, "origen": str}}."""
    # Una sola por descripción (el maestro y el CRM pueden traer la misma con otra
    # capitalización: "RAINBOW 2x10 L ARA" / "RAINBOW 2X10 L ARA")
    por_norm = {}
    for c in candidatos:
        c = str(c or "").strip()
        if c:
            por_norm.setdefault(normalizar(c), c)
    candidatos = sorted(por_norm.values())
    out, dudosas = {}, []
    for d in {str(x).strip() for x in descripciones if str(x or "").strip()}:
        n = normalizar(d)
        if n in guardadas:
            out[d] = {"dh": guardadas[n], "origen": "maestro"}
            continue
        if n in por_norm:
            out[d] = {"dh": por_norm[n], "origen": "exacta"}
            continue
        md, tramos = marca(d), _tramos(d)
        segura = [c for c in candidatos
                  if marca(c) and _ubicar(tramos, marca(c)) is not None and _misma_presentacion(d, c)]
        if segura:
            # La marca que aparece primero (FLONTUS SYNGENTA (DUAL GOLD) → FLONTUS) y,
            # entre esas, la más larga (ENGEO S antes que ENGEO, si la S está escrita).
            pos = min(_ubicar(tramos, marca(c)) for c in segura)
            segura = [c for c in segura if _ubicar(tramos, marca(c)) == pos]
            largo = max(len(marca(c)) for c in segura)
            segura = [c for c in segura if len(marca(c)) == largo]
            # Si después de la marca vienen palabras que la candidata no tiene
            # (DIVIDEND EXTRA vs DIVIDEND) no es segura: la decide la IA.
            resto = tramos[pos[0]][pos[1] + largo:]
            if resto and resto[0] not in {"SYNGENTA"}:
                segura = []
            # Si siguen varias es la misma marca con dos presentaciones válidas: preferir
            # la que tiene litros/kilos iguales al envase.
            if len(segura) > 1:
                exactas = [c for c in segura if _pres(c) and _pres(d) and _pres(c)[0] == _pres(d)[0]]
                segura = exactas or segura
        if len(segura) == 1:
            out[d] = {"dh": segura[0], "origen": "nombre"}
            continue
        cod = next((c for c in re.findall(r"\b\d{5}\b", n) if c in codigo_a_dh), None)
        # El código vale si es de este producto. Si la descripción nombra otra
        # presentación de la misma marca (ENGEO … código de ENGEO S), el código
        # está mal cargado: no se usa.
        if cod and (_contiene(md, marca(codigo_a_dh[cod])) is not None
                    or not (md and marca(codigo_a_dh[cod]) and md[0] == marca(codigo_a_dh[cod])[0])):
            out[d] = {"dh": codigo_a_dh[cod], "origen": "codigo"}
            continue
        unica = _unica_del_maestro(d, candidatos)
        if unica:
            out[d] = {"dh": unica, "origen": "única del maestro"}
            continue
        dudosas.append(d)
    if dudosas:
        out.update(_resolver_ia(dudosas, candidatos))
    return out


def _contiene(palabras_desc, palabras_marca):
    """Posición donde la marca completa aparece seguida en la descripción, o None."""
    k = len(palabras_marca)
    return next((i for i in range(len(palabras_desc) - k + 1) if palabras_desc[i:i + k] == palabras_marca), None)


_SYSTEM = """Sos auditor de distribuidores de agroquímicos de Syngenta en Argentina.
Para cada descripción de producto del sistema del distribuidor, elegí cuál de las
descripciones homogéneas candidatas es EL MISMO producto y presentación (o
presentación equivalente). Copiá la candidata textual.
Si no estás seguro, o ninguna es el mismo producto, devolvé null. Es preferible
null a una equivalencia dudosa.
Respondé ÚNICAMENTE un JSON object {"descripcion del distribuidor": "candidata elegida" | null}."""


def _resolver_ia(dudosas, candidatos) -> dict:
    out = {d: {"dh": None, "origen": "sin equivalencia"} for d in dudosas}
    validas = set(candidatos)
    for i in range(0, len(dudosas), 40):
        lote = dudosas[i:i + 40]
        pedido = {d: sorted(candidatos, key=lambda c: -_parecido(d, c))[:8] for d in lote}
        try:
            txt = chat(_SYSTEM, json.dumps(pedido, ensure_ascii=False), max_tokens=4000,
                       model=settings.CLAUDE_MODEL_CHEAP)
            txt = txt[txt.find("{"): txt.rfind("}") + 1]
            resp = cargar(txt) if txt else {}
        except Exception as e:
            print(f"[EQUIVALENCIAS] IA falló: {e}")
            continue
        for d in lote:
            dh = resp.get(d)
            if dh and dh in validas:
                out[d] = {"dh": dh, "origen": "ia"}
    return out
