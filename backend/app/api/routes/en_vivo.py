"""Novedades en vivo y ejecuciones en curso (ver core/cambios.py y core/trabajos.py)."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import or_
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ...core import cambios
from ...core.auth import decode_token
from ...core.database import SessionLocal, get_db
from ...core.deps import get_current_user
from ...core.trabajos import json_de
from ...models.ejecucion import CORRIENDO, Ejecucion
from ...models.expediente import Expediente
from ...models.user import User

router = APIRouter(tags=["en-vivo"])
ESPERA = 25     # segundos que queda abierto el pedido si no pasa nada
_PORTAL = {"expedientes", "publicaciones_syngenta", "historial_etapas", "resultados_pasos"}


def _rol(token: str):
    """Valida el usuario con una sesión corta: el pedido queda abierto y no puede retener una conexión."""
    p = decode_token(token) if token else None
    if not p or not p.get("sub"):
        return None
    db = SessionLocal()
    try:
        u = db.get(User, int(p["sub"]))
        return u.role.value if u and u.is_active else None
    finally:
        db.close()


@router.get("/en-vivo")
async def en_vivo(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    # Por encabezado y no en la dirección: así el navegador no repite el permiso (OPTIONS) en cada pedido
    d = request.headers.get("x-desde") or ""
    desde, arranque = (int(d) if d.isdigit() else -1), request.headers.get("x-arranque") or ""
    rol = await run_in_threadpool(_rol, (request.headers.get("authorization") or "").removeprefix("Bearer ").strip())
    if not rol:
        raise HTTPException(401, "Credenciales inválidas")
    if desde < 0 or arranque != cambios.ARRANQUE:
        n, lista, completo = cambios.desde(0)[0], [], desde < 0    # primera vez, o el servidor se reinició
    else:
        n, lista, completo = await cambios.esperar(desde, ESPERA)
    if rol == "SYNGENTA":           # el cliente solo necesita saber que su portal cambió
        lista = [("portal", None)] if any(t in _PORTAL for t, _ in lista) else []
    return {"arranque": cambios.ARRANQUE, "n": n, "cambios": lista, "completo": completo}


def _visibles(db: Session, u: User):
    from ...core.permisos import ve_todos
    q = db.query(Ejecucion)
    if ve_todos(u):
        return q
    from ...models.expediente import ExpedienteEquipo as Eq, expediente_colaboradores as col
    propios = db.query(Expediente.id).filter(or_(
        Expediente.user_id == u.id,
        Expediente.id.in_(db.query(Eq.expediente_id).filter(Eq.user_id == u.id)),
        Expediente.id.in_(db.query(col.c.expediente_id).filter(col.c.user_id == u.id))))
    return q.filter(or_(Ejecucion.user_id == u.id, Ejecucion.expediente_id.in_(propios)))


@router.get("/ejecuciones")
def ejecuciones(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Las que están corriendo y las que terminaron hace poco (para avisar el final)."""
    q = _visibles(db, u).filter(or_(Ejecucion.estado == CORRIENDO,
                                    Ejecucion.fin >= datetime.utcnow() - timedelta(minutes=3)))
    return json_de(db, q.order_by(Ejecucion.id.desc()).limit(30).all())


@router.get("/ejecuciones/{ejec_id}")
def ejecucion(ejec_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    e = _visibles(db, u).filter(Ejecucion.id == ejec_id).first()
    if not e:
        raise HTTPException(404, "Ejecución no encontrada")
    return json_de(db, [e], con_resultado=True)[0]
