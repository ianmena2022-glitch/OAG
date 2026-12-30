"""
Match de marcas Syngenta dentro de descripciones de producto del ERP.

Antes se usaba `marca in texto` (substring suelto) y eso daba falsos
positivos con marcas cortas del maestro/CRM:
  - "BIGUA"  dentro de "BIFENTRIN 10% BIGUARD"     (genérico)
  - "COLOR"  dentro de "T-PANICUM COLORATUM NYASI"  (semilla de pastura)
  - "FLEX"   dentro de "FLEXTAR GT"
Ahora la marca tiene que aparecer como PALABRA completa (se admite una "S"
final: "BORJA" matchea "BORJAS PACK").
"""
import re
import unicodedata
from typing import Iterable, Optional


def compilar_marcas(marcas: Iterable[str]) -> Optional[re.Pattern]:
    """Una sola regex para todas las marcas (rápido sobre cientos de miles de filas)."""
    limpias = sorted({str(m).strip().upper() for m in marcas if m and str(m).strip()},
                     key=len, reverse=True)
    if not limpias:
        return None
    alternativas = "|".join(re.escape(m) for m in limpias)
    return re.compile(rf"(?<![A-Z0-9])(?:{alternativas})S?(?![A-Z0-9])")


# Criterio O&G: químicos que figuran en la DH pero NO cuentan como Syngenta (siempre
# agroquímico SI, Syngenta NO). Manda sobre el maestro y la IA; el auditor puede corregirlo a mano.
AGRO_NO_SYNGENTA = ("ACTELLIC", "ACTELIC")
NOTA_NO_SYNGENTA = "Criterio O&G: es agroquímico pero no cuenta como Syngenta, aunque figure en la DH"


def es_agro_no_syngenta(producto) -> bool:
    return contiene_marca(producto, compilar_marcas(AGRO_NO_SYNGENTA))


def _sin_tilde(t) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "").upper()) if not unicodedata.combining(c))


# Criterio O&G: productos que definieron como NO agroquímicos. Manda sobre la IA; el auditor puede corregirlo a mano.
NO_AGROQUIMICO = ("CARBON DRY SEED",)
NOTA_NO_AGROQUIMICO = "Criterio O&G: no es agroquímico"


def es_no_agroquimico(producto) -> bool:
    return contiene_marca(_sin_tilde(producto), compilar_marcas(NO_AGROQUIMICO))


def nombra_marca_de(producto, producto_maestro) -> bool:
    """El nombre facturado incluye la marca (primera palabra) del producto de la DH, también pegada
    a otra palabra o con un error de tipeo ("ONDUTTY" por "ONDUTY")."""
    from difflib import SequenceMatcher
    palabras = lambda t: re.findall(r"[A-Z0-9]+", str(t or "").upper())
    marca = (palabras(producto_maestro) or [""])[0]
    return (marca in "".join(palabras(producto))
            or any(len(marca) > 4 and SequenceMatcher(None, w, marca).ratio() >= 0.85 for w in palabras(producto)))


def marca_con_letras_cambiadas(producto, maestro) -> Optional[str]:
    """Producto de la DH cuya marca figura en el nombre con dos letras seguidas invertidas."""
    palabras = set(re.findall(r"[A-Z]+", str(producto or "").upper()))
    for n in maestro or []:
        marca = (str(n).strip().upper().split() or [""])[0]
        if len(marca) > 5 and marca.isalpha() and any(
                marca[:i] + marca[i + 1] + marca[i] + marca[i + 2:] in palabras - {marca} for i in range(len(marca) - 1)):
            return n
    return None


_CULTIVOS = re.compile(r"^\W*(?:SEMILLAS?|HIBRIDOS?|MAIZ|SOJA|TRIGO|GIRASOL|SORGO|CEBADA|CEBADILLA|AVENA|CENTENO|TRITICALE|"
                       r"ALFALFA|ALGODON|ARROZ|COLZA|CANOLA|CARINATA|CAMELINA|GARBANZO|ARVEJA|LENTEJA|POROTO|MANI|"
                       r"RAIGRAS|RYEGRASS|FESTUCA|TREBOL|LOTUS|MELILOTUS|VICIA|AGROPIRO|PASTO|MOHA|MIJO)S?\b")
_DICE_SEMILLA = re.compile(r"\bSEMILLAS?\b")
# "SOJA INOCULANTE X" es el inoculante; "ALFALFA WL 919 CON INSECTICIDA" es la semilla tratada
_PARA_APLICAR = re.compile(r"\W*(?:PARA\W+)?(?:HERBICID|FUNGICID|INSECTICID|INOCULANTE|CURASEMILLA|TERAPICO|FERTILIZ|"
                           r"COADYUVANTE|ADHERENTE|TRATAMIENTO)")


def es_semilla_por_nombre(producto) -> bool:
    """El nombre empieza con el cultivo o con "semilla" y no sigue con el tipo de producto que se le aplica."""
    n = _sin_tilde(producto)
    m = _CULTIVOS.match(n)
    return bool(m) and not _PARA_APLICAR.match(n, m.end())


def es_semilla(producto, motivo_ia="") -> bool:
    """Una semilla no es agroquímico aunque venga curada con un producto Syngenta (criterio O&G): el nombre
    empieza con el cultivo o con "semilla", o es lo que dijo la IA al descartarla."""
    motivo = _sin_tilde(motivo_ia)
    return bool(es_semilla_por_nombre(producto)
                or (_DICE_SEMILLA.search(motivo) and not re.search(r"CURASEMILLA|TRATAMIENTO|TERAPICO", motivo)))


def es_la_misma_mal_escrita(otra_marca, producto_maestro) -> bool:
    """La "otra marca" que indicó la IA es la propia marca de la DH con dos letras invertidas."""
    palabras = re.findall(r"[A-Z]{3,}", str(otra_marca or "").upper())
    return bool(palabras) and all(marca_con_letras_cambiadas(p, [producto_maestro]) for p in palabras)


_VERSIONES = {"PLUS", "XTRA", "EXTRA", "TOP", "GOLD", "MAX", "MAXX", "DUO", "ULTRA", "PRO", "NEO", "ACE",
              "TRIPLE", "EVOLUTION", "INTEGRAL", "ADVANCED"}


_FORMULACION = re.compile(r"(?<![A-Z0-9.,])(\d+(?:[.,]\d+)?)\s*%?\s*"
                          r"(HC|SC|EC|EW|SL|WG|WDG|WP|CS|FS|ZC|SE|DC|OD|SG)(?![A-Z])")


def misma_formulacion(producto, producto_maestro) -> bool:
    """False si los dos dicen la concentración con el mismo tipo de formulación y no es la misma
    ("203 HC" y "420 HC"). 50 FS y 500 FS son iguales: una en %, la otra en g/L."""
    def leer(t):
        out: dict = {}
        for n, f in _FORMULACION.findall(str(t or "").upper()):
            out.setdefault(f, set()).add(float(n.replace(",", ".")))
        return out
    a, b = leer(producto), leer(producto_maestro)
    comunes = a.keys() & b.keys()
    return not comunes or any(abs(x * k - y) < 0.05 * y for f in comunes for x in a[f] for y in b[f] for k in (1, 10, 0.1))


def solo_otra_version(producto, producto_maestro, maestro) -> bool:
    """True si la DH solo tiene esa marca con un apellido (PLUS, XTRA, GOLD...) que el producto facturado
    no nombra: es otro producto. Un PACK sin el apellido sí es el pack de la DH ("BICEP PACK" por
    "BICEP PACK GOLD"); un kit o una caja de la marca sola, no."""
    palabras = lambda t: re.findall(r"[A-Z]+", str(t or "").upper().replace("MAXX", "MAX"))
    marca = (palabras(producto_maestro) or [""])[0]
    if not marca or "SYNG" in str(producto).upper():
        return False
    if "PACK" in palabras(producto) and any((palabras(m) or [""])[0] == marca and "PACK" in palabras(m) for m in maestro or []):
        return False
    versiones = [set(palabras(m)[1:]) & _VERSIONES for m in maestro or [] if (palabras(m) or [""])[0] == marca]
    return bool(versiones) and all(versiones) and not set().union(*versiones) & set(palabras(producto))


def match_maestro(productos: Iterable[str], maestro: Iterable[str]) -> dict:
    """{producto facturado: {"producto_maestro", "criterio"}} para los que matchean.

    Mismo criterio que la clasificación (palabra completa): primero el nombre
    completo del maestro; si no, la marca (primera palabra) y, entre los
    productos del maestro de esa marca, el que más palabras comparte."""
    nombres = sorted({str(m).strip().upper() for m in maestro if m and str(m).strip()}, key=len, reverse=True)
    GENERICAS = {"PRODUCTO", "ARTICULO", "ITEM", "DESC", "VARIOS", "OTROS"}
    por_marca: dict[str, list] = {}
    for n in nombres:
        p = n.split()[0]
        if len(p) > 2 and p.isalpha() and p not in GENERICAS:
            por_marca.setdefault(p, []).append(n)
    pat_nombres = compilar_marcas(nombres)
    pat_marcas = compilar_marcas(por_marca.keys())
    out = {}
    for prod in productos:
        if not prod:
            continue
        t = str(prod).upper()
        m = pat_nombres.search(t) if pat_nombres else None
        if m:
            nombre = m.group(0).rstrip("S") if m.group(0).rstrip("S") in nombres else m.group(0)
            out[prod] = {"producto_maestro": nombre, "criterio": "nombre completo"}
            continue
        m = pat_marcas.search(t) if pat_marcas else None
        if m:
            marca = m.group(0) if m.group(0) in por_marca else m.group(0)[:-1]
            candidatos = por_marca.get(marca, [])
            palabras = set(re.findall(r"[A-Z0-9]+", t))
            mejor = max(candidatos, key=lambda n: len(palabras & set(n.split()))) if candidatos else marca
            out[prod] = {"producto_maestro": mejor, "criterio": f"marca {marca}"}
    return out


def contiene_marca(texto, patron: Optional[re.Pattern]) -> bool:
    if patron is None or texto is None:
        return False
    return bool(patron.search(str(texto).upper()))
