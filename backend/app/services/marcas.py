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
from typing import Iterable, Optional


def compilar_marcas(marcas: Iterable[str]) -> Optional[re.Pattern]:
    """Una sola regex para todas las marcas (rápido sobre cientos de miles de filas)."""
    limpias = sorted({str(m).strip().upper() for m in marcas if m and str(m).strip()},
                     key=len, reverse=True)
    if not limpias:
        return None
    alternativas = "|".join(re.escape(m) for m in limpias)
    return re.compile(rf"(?<![A-Z0-9])(?:{alternativas})S?(?![A-Z0-9])")


def contiene_marca(texto, patron: Optional[re.Pattern]) -> bool:
    if patron is None or texto is None:
        return False
    return bool(patron.search(str(texto).upper()))
