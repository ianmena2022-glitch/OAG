"""Novedades en vivo y ejecuciones en curso (ver core/cambios.py y core/trabajos.py)."""
import asyncio
from datetime import datetime, timedelta

import orjson
from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ...core import cambios, sala
from ...core.auth import decode_token
from ...core.database import SessionLocal, get_db
from ...core.deps import get_current_user
from ...core.trabajos import json_de, marcar_vistas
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


def _quien(token: str):
    """(id, nombre, distribuidores que ve) de quien se conecta; None si no puede. None en los DS = todos."""
    from ...core.permisos import filtro_visibles, ve_todos
    p = decode_token(token) if isinstance(token, str) else None
    if not p or not p.get("sub"):
        return None
    db = SessionLocal()
    try:
        u = db.get(User, int(p["sub"]))
        if not u or not u.is_active or u.role.value == "SYNGENTA":     # el trabajo interno no lo ve el cliente
            return None
        return u.id, u.nombre or u.email, None if ve_todos(u) else {i for (i,) in db.query(Expediente.id).filter(filtro_visibles(db, u))}
    finally:
        db.close()


REVISAR_CADA = 60       # segundos: vuelve a mirar los permisos de quien está conectado


@router.websocket("/en-vivo/sala")
async def en_sala(ws: WebSocket):
    """Quién está en cada distribuidor, cursores y vista compartida (ver core/sala.py)."""
    await ws.accept()
    try:
        hola = orjson.loads(await asyncio.wait_for(ws.receive_text(), 10))
        token = hola.get("token")
    except (asyncio.TimeoutError, WebSocketDisconnect, ValueError, AttributeError):
        return await _cerrar(ws, 4400)
    quien = await run_in_threadpool(_quien, token)
    if not quien:
        return await _cerrar(ws, 4401)
    c = sala.Conexion(ws, *quien)
    c.mandar({"t": "hola", "yo": c.id, "color": c.color, "arranque": cambios.ARRANQUE})

    async def permisos() -> bool:
        q = await run_in_threadpool(_quien, token)
        if q:
            c.visibles = q[2]
        return bool(q)

    async def escuchar():
        while True:
            m = orjson.loads(await ws.receive_text())
            if not isinstance(m, dict):
                continue
            if m.get("t") == "estoy":
                exp = m.get("exp") if isinstance(m.get("exp"), int) else None
                if exp is not None and not c.ve(exp):       # quizás se lo acaban de asignar
                    await permisos()
                sala.ubicar(c, {**m, "exp": exp}, c.ve(exp))
            else:
                sala.recibir(c, m)

    async def vigilar():
        while await asyncio.sleep(REVISAR_CADA, True):
            if not await permisos():
                return
            if not c.ve(c.exp):
                sala.ubicar(c, {}, False)

    sala.entrar(c)
    tareas = [asyncio.create_task(f) for f in (escuchar(), sala.repartir(c), vigilar())]
    try:
        await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        sala.salir(c)
        for t in tareas:
            t.cancel()
        await asyncio.gather(*tareas, return_exceptions=True)
        await _cerrar(ws, 1000)


async def _cerrar(ws: WebSocket, codigo: int):
    try:
        await ws.close(codigo)
    except RuntimeError:
        pass            # ya se había cerrado del otro lado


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
    """Las que están corriendo, las que terminaron hace poco (para avisar el final) y las propias que
    terminaron y todavía no se vieron."""
    ahora = datetime.utcnow()
    q = _visibles(db, u).filter(or_(Ejecucion.estado == CORRIENDO,
                                    Ejecucion.fin >= ahora - timedelta(minutes=3),
                                    and_(Ejecucion.user_id == u.id, Ejecucion.visto.is_(False),
                                         Ejecucion.fin >= ahora - timedelta(days=7))))
    return json_de(db, q.order_by(Ejecucion.id.desc()).limit(30).all())


class Vista(BaseModel):
    expediente_id: int
    paso: int
    comparacion: bool = False


@router.post("/ejecuciones/vistas")
def ejecuciones_vistas(v: Vista, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    marcar_vistas(db, u.id, v.expediente_id, v.paso, v.comparacion)
    return {"ok": True}


@router.get("/ejecuciones/{ejec_id}")
def ejecucion(ejec_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    e = _visibles(db, u).filter(Ejecucion.id == ejec_id).first()
    if not e:
        raise HTTPException(404, "Ejecución no encontrada")
    return json_de(db, [e], con_resultado=True)[0]
