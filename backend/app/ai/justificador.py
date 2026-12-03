"""
Genera justificaciones automáticas para diferencias en el cruce CRM.
"""
import json
from typing import List, Dict
from .claude_client import chat
from ..core.config import settings
from ..core.justificaciones import JUSTIFICACIONES_P3, PENDIENTE, SEPARADOR

_LISTA = "\n".join(f"- {j}" for j in JUSTIFICACIONES_P3)
SYSTEM_JUSTIFICADOR = f"""Sos auditor de ventas de distribuidores agroquímicos argentinos.

Recibís diferencias entre lo facturado por el distribuidor (gestión) y lo
reportado al CRM de Syngenta. Asigná a cada una la justificación que
corresponda de esta lista estándar, copiada textual:
{_LISTA}

Puede haber casos donde apliquen dos (o más) a la vez: poné todas las que
apliquen, unidas con "{SEPARADOR}" (ej. "ERROR DE REPORTE EN MONTO{SEPARADOR}DIFERENCIA UM").
No agregues una si no tenés el dato que la respalda.
Si ninguna aplica con certeza, usá "{PENDIENTE}". Después de la justificación
agregá una explicación breve con el dato que la respalda.

Respondé ÚNICAMENTE un JSON array (sin nada más, sin ```):
[{{"indice": N, "justificacion": "JUSTIFICACIÓN[{SEPARADOR}OTRA]: explicación breve (máx 120 chars)"}}, ...]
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
