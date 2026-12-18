"""Avisos al auditor y al supervisor: en la plataforma y, si hay casilla, por mail."""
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
    # Mail (best effort): sale de la casilla de quien hace la acción
    try:
        from . import mail_service as ms
        from ..models.mail import EmailMensaje
        casilla = ms.casilla_para(db, exp, actor.id if actor else None)
        if not casilla:
            return
        for uid in ids:
            dest = db.get(User, uid)
            if not dest or not dest.email:
                continue
            m = EmailMensaje(direccion="out", estado="pendiente", expediente_id=exp.id,
                             distribuidor_id=exp.distribuidor_id, casilla_id=casilla.id, de=casilla.email,
                             para=dest.email, cc="", asunto=f"[O&G] {exp.nombre_distribuidor} {exp.anio_analisis}: aviso",
                             cuerpo=f"Hola {dest.nombre},\n\n{texto}\n\nO&G Auditorías", etapa=exp.etapa,
                             user_id=actor.id if actor else None, adjuntos=[])
            db.add(m)
            db.flush()
            ms.enviar(db, m)
    except Exception as e:
        print(f"[aviso] mail: {e}")
