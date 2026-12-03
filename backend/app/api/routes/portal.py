"""Dashboard de Syngenta.

Los auditores, revisores y el admin publican por distribuidor actualizaciones o
el informe final. Syngenta entra con su cuenta (rol SYNGENTA, usuario y
contraseña) y solo ve el estado de cada DS y lo publicado.
"""
import os
import shutil
from datetime import datetime
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy.orm import Session

from ...core.config import settings
from ...core.database import get_db
from ...core.deps import get_current_user
from ...models.crm import ETAPAS
from ...models.expediente import Expediente, ResultadoPaso
from ...models.portal import PublicacionSyngenta
from ...models.user import User
from .expedientes import _get_exp

router = APIRouter(tags=["portal"])
ETAPA_NOMBRE = dict(ETAPAS)


def _dir(pub_id: int) -> str:
    d = os.path.join(settings.UPLOAD_DIR, "_portal_syngenta", str(pub_id))
    os.makedirs(d, exist_ok=True)
    return d


def _pub_json(p: PublicacionSyngenta, usuarios: dict) -> dict:
    return {"id": p.id, "expediente_id": p.expediente_id, "tipo": p.tipo, "titulo": p.titulo, "texto": p.texto,
            "fecha": p.created_at, "autor": usuarios.get(p.user_id),
            "archivos": [{"nombre": a["nombre"], "size": a.get("size"),
                          "url": f"/api/portal/archivo/{p.id}/{i}"}
                         for i, a in enumerate(p.archivos or [])]}


def _usuarios(db: Session) -> dict:
    return {u.id: u.nombre for u in db.query(User.id, User.nombre).all()}


@router.get("/portal/publicaciones")
def publicaciones(expediente_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _get_exp(expediente_id, db, u)
    us = _usuarios(db)
    rows = db.query(PublicacionSyngenta).filter(PublicacionSyngenta.expediente_id == expediente_id) \
        .order_by(PublicacionSyngenta.created_at.desc()).all()
    return [_pub_json(p, us) for p in rows]


@router.post("/portal/publicaciones")
def publicar(expediente_id: int = Form(...), tipo: str = Form("actualizacion"), titulo: str = Form(...),
             texto: str = Form(""), adjuntar_informe: bool = Form(False), files: List[UploadFile] = File(default=[]),
             db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Publica para Syngenta una actualización o el informe final del distribuidor."""
    from ...core.permisos import rol, es_miembro
    exp = _get_exp(expediente_id, db, u)
    if rol(u) == "AUDITOR" and not es_miembro(db, u, exp):
        raise HTTPException(403, "Solo el auditor del distribuidor puede publicarle a Syngenta")
    if tipo not in ("actualizacion", "informe_final"):
        raise HTTPException(400, "Tipo inválido")
    if not titulo.strip():
        raise HTTPException(400, "Falta el título")
    p = PublicacionSyngenta(expediente_id=exp.id, tipo=tipo, titulo=titulo.strip(), texto=texto.strip() or None,
                            user_id=u.id, archivos=[])
    db.add(p)
    db.flush()
    archivos = []
    d = _dir(p.id)
    if adjuntar_informe:
        r = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp.id, ResultadoPaso.paso == 5,
                                           ResultadoPaso.subtipo == "informe").first()
        if not r or not r.archivo_path or not os.path.exists(r.archivo_path):
            db.rollback()
            raise HTTPException(400, "No hay informe del Paso 5 para adjuntar: generalo primero")
        nombre = f"Informe final - {exp.nombre_distribuidor} {exp.anio_analisis}.xlsx"
        shutil.copyfile(r.archivo_path, os.path.join(d, nombre))
        archivos.append({"nombre": nombre, "ruta": os.path.join(d, nombre), "size": os.path.getsize(r.archivo_path)})
    for f in files or []:
        if not f.filename:
            continue
        nombre = os.path.basename(f.filename)
        ruta = os.path.join(d, nombre)
        with open(ruta, "wb") as fh:
            fh.write(f.file.read())
        archivos.append({"nombre": nombre, "ruta": ruta, "size": os.path.getsize(ruta)})
    p.archivos = archivos
    db.commit()
    return _pub_json(p, _usuarios(db))


@router.delete("/portal/publicaciones/{pub_id}")
def borrar(pub_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...core.permisos import es_revisor
    p = db.get(PublicacionSyngenta, pub_id)
    if not p:
        raise HTTPException(404, "Publicación no encontrada")
    _get_exp(p.expediente_id, db, u)
    if p.user_id != u.id and not es_revisor(u):
        raise HTTPException(403, "Solo quien la publicó (o un revisor) puede retirarla")
    shutil.rmtree(_dir(p.id), ignore_errors=True)
    db.delete(p)
    db.commit()
    return {"ok": True}


# ── Dashboard (cuenta de Syngenta y equipo) ──────────────────────────────────

@router.get("/portal/syngenta")
def dashboard_syngenta(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...core.permisos import ve_todos
    if not ve_todos(u):
        raise HTTPException(403, "Sin acceso")
    us = _usuarios(db)
    pubs: dict = {}
    for p in db.query(PublicacionSyngenta).order_by(PublicacionSyngenta.created_at.desc()).all():
        pubs.setdefault(p.expediente_id, []).append(_pub_json(p, us))
    distribuidores = []
    for e in db.query(Expediente).order_by(Expediente.nombre_distribuidor, Expediente.anio_analisis.desc()).all():
        distribuidores.append({
            "id": e.id, "ds": e.nombre_distribuidor, "cuit": e.cuit_distribuidor, "anio": e.anio_analisis,
            "estado": e.etapa, "estado_nombre": ETAPA_NOMBRE.get(e.etapa, e.etapa),
            "avance": round(100 * len(set(e.pasos_completados or []) & {1, 2, 3, 4, 5}) / 5),
            "observaciones": e.observaciones, "publicaciones": pubs.get(e.id, []),
        })
    return {"actualizado": datetime.utcnow(), "estados": [{"codigo": c, "nombre": n} for c, n in ETAPAS],
            "distribuidores": distribuidores}


@router.get("/portal/archivo/{pub_id}/{idx}")
def archivo_publicado(pub_id: int, idx: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...core.permisos import ve_todos
    p = db.get(PublicacionSyngenta, pub_id)
    if not p or idx < 0 or idx >= len(p.archivos or []):
        raise HTTPException(404, "Archivo no encontrado")
    if not ve_todos(u):
        _get_exp(p.expediente_id, db, u)
    a = (p.archivos or [])[idx]
    if not os.path.exists(a["ruta"]):
        raise HTTPException(404, "El archivo ya no está disponible")
    return FileResponse(a["ruta"], filename=a["nombre"],
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(a['nombre'])}"})
