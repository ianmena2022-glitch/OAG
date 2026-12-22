"""Permisos, en un solo lugar.

Roles generales (los da el admin en Administración → Usuarios):
| Rol        | Ve                                   | Modifica                                       |
|------------|--------------------------------------|------------------------------------------------|
| ADMIN      | todo                                 | todo; asigna el equipo de cada distribuidor    |
| AUDITOR    | (se muestra como "Equipo O&G") los   | lo que le toca según su función en cada DS     |
|            | distribuidores donde tiene una       |                                                |
|            | función o colabora                   |                                                |
| SYNGENTA   | solo su dashboard                    | nada                                           |

Funciones por distribuidor (las asigna el admin en el panel del DS):
- front office: contacta al DS, le manda los mails (bajada, cierre, informe,
  muestreo) y publica el informe final para Syngenta;
- back office: ejecuta los pasos y manda a supervisión;
- supervisor: aprueba o devuelve, y al aprobar el IPSS lo publica para Syngenta.
Con el distribuidor en supervisión, solo el supervisor (o el admin) lo modifica.

Las reglas de escritura generales se aplican en `get_current_user` (todo lo
que no sea GET) y `_get_exp` (expediente en supervisión), así ningún endpoint
nuevo se las saltea.
"""
from typing import Optional

from fastapi import HTTPException

VEN_TODO = ("ADMIN", "SYNGENTA")
SOLO_LECTURA = ("SYNGENTA",)
# Syngenta (el cliente, con su cuenta) solo accede a su dashboard: estado de cada DS y lo publicado
PERMITIDO_SYNGENTA = ("/api/auth", "/api/portal/syngenta", "/api/portal/archivo")
REVISORES = ("ADMIN",)
ETAPAS_EN_REVISION = ("IPSS_EN_SUPERVISION", "IF_EN_SUPERVISION")
# Etapas que el auditor puede marcar a mano, y solo estando en una de ellas (el
# resto las mueve el sistema o el revisor). Información faltante va y vuelve de
# En proceso a mano.
ETAPAS_MANUALES_AUDITOR = ("NO_INICIADO", "CONTACTADO", "BAJADA_PENDIENTE", "BAJADA_PROGRAMADA",
                           "IPSS_EN_PROCESO", "IPSS_INFO_FALTANTE", "IF_EN_PROCESO", "IF_INFO_FALTANTE")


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
# Quien es solo front office de un DS consulta los pasos pero no los ejecuta ni los edita
_TECNICO = ("/pasos/", "/tablas/", "/archivos")
MOTIVO_FRONT = "Sos front office de este distribuidor: los pasos los ejecuta el back office"


def solo_front(u, exp) -> bool:
    """En este DS el usuario es únicamente front office (sin ser back, supervisor ni admin)."""
    return rol(u) == "AUDITOR" and funciones(u, exp) == {"front"}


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
    """Distribuidor en supervisión → solo lo modifica su supervisor (o el admin), salvo mails y chat."""
    metodo, ruta = pedido(u)
    if (es_escritura(metodo) and solo_front(u, exp) and "/api/expedientes/" in ruta
            and any(p in ruta for p in _TECNICO) and "/chat" not in ruta):
        raise HTTPException(403, MOTIVO_FRONT)
    if not es_escritura(metodo) or rol(u) != "AUDITOR" or exp.etapa not in ETAPAS_EN_REVISION:
        return
    if u.id in exp.supervisor_ids:
        return
    if any(p in ruta for p in _PERMITIDO_EN_REVISION):
        return
    raise HTTPException(403, "El distribuidor está en supervisión: lo puede corregir el supervisor o devolverlo")


def puede_editar(u, exp) -> tuple[bool, Optional[str]]:
    """Para la pantalla: si el usuario puede modificar este expediente y por qué no."""
    r = rol(u)
    if r in SOLO_LECTURA:
        return False, "Tu usuario es de solo lectura"
    if solo_front(u, exp):
        return False, MOTIVO_FRONT
    if r == "AUDITOR" and exp.etapa in ETAPAS_EN_REVISION and u.id not in exp.supervisor_ids:
        return False, "El distribuidor está en supervisión: lo puede corregir el supervisor o devolverlo"
    return True, None


def funciones(u, exp) -> set:
    """Funciones del usuario en el distribuidor: front, back, supervisor."""
    return {m.funcion for m in (getattr(exp, "equipo", None) or []) if m.user_id == u.id}


def tiene_funcion(u, exp, *nombres) -> bool:
    """El admin siempre; el resto, si tiene alguna de esas funciones en el DS."""
    return rol(u) == "ADMIN" or bool(funciones(u, exp) & set(nombres))


def anio_sel(u):
    """Año elegido en el selector de la app (None = todos)."""
    return getattr(u, "_anio", None)


def filtrar_anio(q, u):
    """Listados: solo los distribuidores del año elegido. Las fichas y los accesos directos no se filtran."""
    from sqlalchemy import or_
    from ..models.expediente import Expediente
    q = q.filter(or_(Expediente.es_prueba.is_(None), Expediente.es_prueba == False))  # noqa: E712 — casos de Testing: aparte
    a = anio_sel(u)
    return q.filter(Expediente.anio_analisis == a) if a else q


def filtro_visibles(db, u):
    """Condición SQL de los distribuidores que ve un usuario del equipo."""
    from sqlalchemy import or_
    from ..models.expediente import Expediente, ExpedienteEquipo, expediente_colaboradores
    colab = db.query(expediente_colaboradores.c.expediente_id).filter(expediente_colaboradores.c.user_id == u.id)
    equipo = db.query(ExpedienteEquipo.expediente_id).filter(ExpedienteEquipo.user_id == u.id)
    return or_(Expediente.user_id == u.id, Expediente.id.in_(colab), Expediente.id.in_(equipo))


def es_miembro(db, u, exp) -> bool:
    from ..models.expediente import expediente_colaboradores
    if exp.user_id == u.id or funciones(u, exp):
        return True
    return db.query(expediente_colaboradores).filter(
        expediente_colaboradores.c.expediente_id == exp.id,
        expediente_colaboradores.c.user_id == u.id).first() is not None
