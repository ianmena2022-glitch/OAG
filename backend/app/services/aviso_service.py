"""Avisos al equipo: solo dentro de la plataforma. No se mandan mails internos a la gente de O&G:
eso se maneja por fuera del sistema."""
from sqlalchemy.orm import Session

from ..models.notificacion import Notificacion
from ..models.user import User
from ..models.expediente import Expediente


def destinatarios_revision(db: Session, exp: Expediente) -> list[int]:
    """El supervisor asignado; si no hay, los admins (para que lo asignen)."""
    if exp.supervisor_ids:
        return list(exp.supervisor_ids)
    return [u.id for u in db.query(User).filter(User.is_active == True).all()  # noqa: E712
            if (u.role.value if hasattr(u.role, "value") else u.role) == "ADMIN"]


def avisar(db: Session, user_ids: list[int], exp: Expediente, texto: str, actor: User | None = None) -> None:
    if getattr(exp, "es_prueba", False):
        return          # casos de Testing: sin avisos
    ids = [i for i in dict.fromkeys(user_ids) if i and (not actor or i != actor.id)]
    for uid in ids:
        db.add(Notificacion(user_id=uid, expediente_id=exp.id, texto=texto))
    db.flush()
