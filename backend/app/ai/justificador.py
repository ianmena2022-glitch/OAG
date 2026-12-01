"""
Genera justificaciones automáticas para diferencias en el cruce CRM.
"""
import json
from typing import List, Dict
from .claude_client import chat
from ..core.config import settings

SYSTEM_JUSTIFICADOR = """Sos auditor de ventas de distribuidores agroquímicos argentinos.

Recibís diferencias entre lo facturado por el distribuidor (gestión) y lo
reportado al CRM de Syngenta. Asigná UNA categoría a cada una.

Categorías:
- "Diferencia de timing" — distinto período de reporte
- "Nota de crédito asociada" — NC reduce el monto
- "Error de carga CRM" — error humano en carga manual
- "Conversión de moneda" — diferencia por TC distinto
- "Cantidad parcial reportada" — solo parte fue reportada
- "Comprobante anulado" — anulado después
- "Sin diferencia significativa" — < 5% o < USD 100
- "Requiere respaldo" — sin justificación clara

Respondé ÚNICAMENTE un JSON array (sin nada más, sin ```):
[{"indice": N, "justificacion": "categoría: explicación breve (máx 100 chars)"}, ...]
"""


def generar_justificaciones(diferencias: List[Dict]) -> List[Dict]:
    """
    Genera justificaciones para una lista de diferencias del cruce CRM.
    Cada dict debe tener: producto, fecha, tipo_comprobante, numero,
    cuit_cliente, cant_gestion, cant_crm, monto_gestion, monto_crm.
    """
    if not diferencias:
        return []

    resultados = []
    batch_size = 30

    for i in range(0, len(diferencias), batch_size):
        batch = diferencias[i: i + batch_size]
        indexed = [{"indice": i + j, **row} for j, row in enumerate(batch)]

        user_msg = f"""Analizá las siguientes {len(batch)} diferencias del cruce CRM y generá una justificación para cada una:

{json.dumps(indexed, ensure_ascii=False, default=str)}"""

        try:
            # Sonnet alcanza para esta clasificación categórica (5x más barato).
            # Si el modelo cheap falla, fallback automático al modelo principal
            # — la visibilidad del error queda en stdout y los logs.
            # max_tokens=8192 con sobra para 30 items × ~150 tokens cada uno.
            # Subido desde 1500 que truncaba la respuesta a mitad del JSON.
            try:
                response = chat(SYSTEM_JUSTIFICADOR, user_msg,
                                max_tokens=8192, model=settings.CLAUDE_MODEL_CHEAP)
            except Exception as e_cheap:
                print(f"[JUSTIFICADOR] Modelo cheap '{settings.CLAUDE_MODEL_CHEAP}' "
                      f"fallo ({type(e_cheap).__name__}: {e_cheap}). "
                      f"Cayendo a '{settings.CLAUDE_MODEL}'.")
                response = chat(SYSTEM_JUSTIFICADOR, user_msg,
                                max_tokens=8192, model=settings.CLAUDE_MODEL)
            text = response.strip()
            if "```json" in text:
                text = text.split("```json")[1].split("```")[0].strip()
            elif "```" in text:
                text = text.split("```")[1].split("```")[0].strip()
            batch_results = json.loads(text)
            resultados.extend(batch_results)
        except Exception as e:
            # Cualquier falla de la IA (timeout, rate limit, JSON inválido, etc.)
            # NO debe bloquear el Paso 3 — se marca como pendiente y listo.
            print(f"[JUSTIFICADOR] Batch {i}-{i+len(batch)} falló: {e}")
            for j in range(len(batch)):
                resultados.append({
                    "indice": i + j,
                    "justificacion": "Pendiente — generación automática no disponible",
                })

    # Ordenar por índice y retornar solo justificaciones
    resultados.sort(key=lambda x: x.get("indice", 0))
    return [r.get("justificacion", "") for r in resultados]


def _norm_glosario(s) -> str:
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", t).strip()


def _palabras_clave(s: str) -> set:
    """Palabras significativas (marca/producto), sin presentaciones ni números."""
    import re
    ruido = {"X", "LT", "LTS", "L", "KG", "KGS", "G", "GR", "ML", "ARA", "ARB", "PACK", "BLS",
             "BIDON", "UN", "UNI", "DB", "PC", "S", "SC", "EC", "FS", "WG", "WDG", "CS", "SL"}
    return {w for w in re.findall(r"[A-Z]{3,}", _norm_glosario(s)) if w not in ruido}


def mapear_glosario(productos: List[str], glosario: List[Dict]) -> List[Dict]:
    """
    Mapea productos facturados al nombre estandarizado del glosario.

    Tres capas (antes la IA recibía solo los PRIMEROS 200 de 6.378 nombres
    estándar y no se usaba la tabla de equivalencias):
      1. Equivalencia directa del glosario (nombre_original → nombre_estandar),
         sin IA.
      2. Para el resto, candidatos del glosario que comparten la marca/palabra
         clave del producto.
      3. La IA elige entre esos candidatos; si ninguno corresponde, o si la IA
         no está disponible, queda el nombre original (nunca rompe el paso).
    Cada resultado dice su "origen": glosario | ia | sin_match.
    """
    if not productos or not glosario:
        return [{"producto": p, "nombre_glosario": p, "origen": "sin_match"} for p in productos]

    directo = {}
    indice = {}
    for g in glosario:
        est = g.get("nombre_estandar")
        # Filas con estándar vacío o "nan" (carga del glosario rota): se ignoran
        if not est or _norm_glosario(est) in ("", "NAN", "NONE"):
            continue
        orig = g.get("nombre_original")
        directo.setdefault(_norm_glosario(orig), est)
        directo.setdefault(_norm_glosario(est), est)
        # Candidatos por palabras del estándar Y del original: el glosario
        # asocia nombres comerciales a principios activos (ej. un original con
        # "NUVOXL" → estándar "GLIFOSATO").
        for w in _palabras_clave(est) | _palabras_clave(orig):
            indice.setdefault(w, set()).add(est)

    resultados, pendientes = {}, []
    for p in productos:
        est = directo.get(_norm_glosario(p))
        if est:
            resultados[p] = {"producto": p, "nombre_glosario": est, "origen": "glosario"}
            continue
        cands = set()
        for w in _palabras_clave(p):
            cands |= indice.get(w, set())
        if cands:
            # Más palabras en común primero; tope para no inflar el prompt
            pw = _palabras_clave(p)
            orden = sorted(cands, key=lambda c: -len(pw & _palabras_clave(c)))[:15]
            pendientes.append({"producto": p, "candidatos": orden})
        else:
            resultados[p] = {"producto": p, "nombre_glosario": p, "origen": "sin_match"}

    SYSTEM_GLOSARIO = """Sos experto en productos agroquímicos argentinos. Para cada producto
facturado elegí, de SU lista de candidatos, el nombre estandarizado que corresponde al MISMO
producto (ignorá presentación, envase, mayúsculas y abreviaturas). Si ningún candidato es el
mismo producto, devolvé null. No inventes nombres fuera de los candidatos.

Respondé ÚNICAMENTE un JSON array:
[{"producto": "nombre facturado", "nombre_glosario": "candidato elegido" | null}]"""

    for i in range(0, len(pendientes), 30):
        batch = pendientes[i: i + 30]
        elegidos = {}
        try:
            response = chat(SYSTEM_GLOSARIO, json.dumps(batch, ensure_ascii=False), max_tokens=4096)
            text = response.strip()
            ini, fin = text.find("["), text.rfind("]")
            for r in json.loads(text[ini:fin + 1]):
                elegidos[r.get("producto")] = r.get("nombre_glosario")
        except Exception as e:
            print(f"[GLOSARIO] Tanda {i}-{i + len(batch)} sin IA ({type(e).__name__}): quedan con el nombre original")
        for item in batch:
            p = item["producto"]
            est = elegidos.get(p)
            if est and est in item["candidatos"]:
                resultados[p] = {"producto": p, "nombre_glosario": est, "origen": "ia"}
            else:
                resultados[p] = {"producto": p, "nombre_glosario": p, "origen": "sin_match"}

    return [resultados[p] for p in productos]
