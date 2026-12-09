"""Avisos del usuario (campanita)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.deps import get_current_user
from ...models.notificacion import Notificacion
from ...models.user import User

router = APIRouter(prefix="/notificaciones", tags=["notificaciones"])


@router.get("")
def mias(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    q = db.query(Notificacion).filter(Notificacion.user_id == u.id)
    rows = q.order_by(Notificacion.created_at.desc()).limit(40).all()
    return {"sin_leer": q.filter(Notificacion.leida == False).count(),  # noqa: E712
            "items": [{"id": n.id, "texto": n.texto, "expediente_id": n.expediente_id, "leida": n.leida,
                       "fecha": n.created_at} for n in rows]}


@router.post("/leidas")
def marcar_leidas(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    db.query(Notificacion).filter(Notificacion.user_id == u.id, Notificacion.leida == False) \
        .update({Notificacion.leida: True})  # noqa: E712
    db.commit()
    return {"ok": True}
