"""Permisos por rol, en un solo lugar.

| Rol      | Ve                         | Modifica                                                        |
|----------|----------------------------|-----------------------------------------------------------------|
| ADMIN    | todo                       | todo (también aprueba revisiones y envía a SYN)                 |
| REVISOR  | todo                       | cualquier expediente (corrige él mismo o devuelve); aprueba,    |
|          |                            | pide cierre, envía informe al DS y a SYN. No crea expedientes   |
|          |                            | ni aprueba los suyos (dueño o colaborador)                       |
| AUDITOR  | sus expedientes y donde    | sus expedientes, salvo mientras están EN REVISIÓN (los toca el  |
|          | colabora                   | revisor); etapas del CRM: solo las manuales                      |
| TECNICO  | todo + logs                | nada (solo herramientas de soporte: revisar con IA/aprendizajes) |
| LECTOR   | todo (CRM, informes, mails)| nada                                                             |

Las reglas de escritura generales se aplican en `get_current_user` (todo lo
que no sea GET) y `_get_exp` (expediente en revisión), así ningún endpoint
nuevo se las saltea.
"""
from typing import Optional

from fastapi import HTTPException

VEN_TODO = ("ADMIN", "REVISOR", "TECNICO", "LECTOR", "SYNGENTA")
SOLO_LECTURA = ("TECNICO", "LECTOR", "SYNGENTA")
# Syngenta (el cliente, con su cuenta) solo accede a su dashboard: estado de cada DS y lo publicado
PERMITIDO_SYNGENTA = ("/api/auth", "/api/portal/syngenta", "/api/portal/archivo")
REVISORES = ("REVISOR", "ADMIN")
ETAPAS_EN_REVISION = ("EN_SUPERVISION",)
# Etapas que el auditor puede marcar a mano, y solo estando en una de ellas (el
# resto las mueve el sistema o el revisor). Información faltante va y vuelve de
# En proceso a mano.
ETAPAS_MANUALES_AUDITOR = ("NO_INICIADO", "CONTACTADO", "BAJADA_PENDIENTE", "BAJADA_PROGRAMADA",
                           "EN_PROCESO", "INFO_FALTANTE")


def pedido(u) -> tuple[str, str]:
    """(método, ruta) del pedido en curso: get_current_user lo deja en el usuario."""
    return getattr(u, "_pedido", ("GET", ""))

# Escrituras que los roles de solo lectura igual pueden hacer
_PERMITIDO_SOLO_LECTURA = {
    "TECNICO": ("/revisar", "/aplicar-fix", "/aprendizajes"),   # herramientas de soporte
    "LECTOR": (),
}
# Escrituras que el auditor puede hacer con el expediente en revisión
# (comunicarse con el DS y hablar con la IA no cambian el contenido)
_PERMITIDO_EN_REVISION = ("/api/mail", "/chat")


def rol(u) -> str:
    return u.role.value if hasattr(u.role, "value") else str(u.role)


def ve_todos(u) -> bool:
    return rol(u) in VEN_TODO


def es_revisor(u) -> bool:
    return rol(u) in REVISORES


def es_escritura(metodo: str) -> bool:
    return metodo not in ("GET", "HEAD", "OPTIONS")


def controlar_solo_lectura(u, metodo: str, ruta: str) -> None:
    r = rol(u)
    if r == "SYNGENTA":
        # Solo listados del CRM y el dashboard (sin fichas internas, historial, mails ni pasos)
        base = ruta.rstrip("/")
        if not any(base == p or base.startswith(p + "/") for p in PERMITIDO_SYNGENTA):
            raise HTTPException(403, "Tu usuario solo puede ver el dashboard de Syngenta")
    if r in SOLO_LECTURA and es_escritura(metodo) and not ruta.startswith("/api/auth"):
        if not any(p in ruta for p in _PERMITIDO_SOLO_LECTURA.get(r, ())):
            raise HTTPException(403, "Tu usuario es de solo lectura")


def controlar_edicion_expediente(u, exp) -> None:
    """Auditor + expediente en revisión → no se modifica (salvo mails y chat)."""
    metodo, ruta = pedido(u)
    if not es_escritura(metodo) or rol(u) != "AUDITOR" or exp.etapa not in ETAPAS_EN_REVISION:
        return
    if any(p in ruta for p in _PERMITIDO_EN_REVISION):
        return
    raise HTTPException(403, "El distribuidor está en revisión: lo puede corregir el revisor o devolvértelo")


def puede_editar(u, exp) -> tuple[bool, Optional[str]]:
    """Para la pantalla: si el usuario puede modificar este expediente y por qué no."""
    r = rol(u)
    if r in SOLO_LECTURA:
        return False, "Tu usuario es de solo lectura"
    if r == "AUDITOR" and exp.etapa in ETAPAS_EN_REVISION:
        return False, "El distribuidor está en supervisión: lo puede corregir el revisor o devolvértelo"
    return True, None


def es_miembro(db, u, exp) -> bool:
    from ..models.expediente import expediente_colaboradores
    if exp.user_id == u.id:
        return True
    return db.query(expediente_colaboradores).filter(
        expediente_colaboradores.c.expediente_id == exp.id,
        expediente_colaboradores.c.user_id == u.id).first() is not None
