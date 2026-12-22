"""Drive: carpetas por año analizado / DS / paso, con archivos en Cloudflare R2.

Permisos: igual que expedientes (admin ve todo; el resto, sus expedientes y
los que colabora).
"""
import os
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.deps import get_current_user
from ...models.user import User
from ...models.expediente import Expediente, Archivo
from ...models.drive import DriveArchivo
from ...services import drive_service as drive
from .crm import _expedientes_visibles, _nombres_usuarios
from .expedientes import _get_exp

router = APIRouter(prefix="/drive", tags=["drive"])

# Primero General (puntos de interés, ABM de puntos de venta, walkthrough...) y Bases de datos (lo que manda el DS,
# de donde se importa al proceso); después los pasos en el orden del proceso
CARPETAS_FIJAS = ["General", "Bases de datos"] + [f"Paso {n}" for n in (1, 2, 3, 4, 5)]


def _requiere_drive():
    if not drive.drive_configurado():
        raise HTTPException(503, "El Drive no está configurado (faltan las variables R2_* en el servidor)")


def _fila(db: Session, u: User, archivo_id: int) -> DriveArchivo:
    f = db.query(DriveArchivo).get(archivo_id)
    if not f:
        raise HTTPException(404, "Archivo no encontrado")
    if f.expediente_id:
        _get_exp(f.expediente_id, db, u)
    else:
        from ...core.permisos import ve_todos
        if not ve_todos(u):
            raise HTTPException(403, "Sin acceso a este archivo")
    return f


def _item(f: DriveArchivo, usuarios: dict) -> dict:
    return {"id": f.id, "nombre": f.nombre, "carpeta": f.carpeta, "anio": f.anio,
            "expediente_id": f.expediente_id, "paso": f.paso, "size_bytes": f.size_bytes,
            "subido_por": usuarios.get(f.subido_por), "updated_at": f.updated_at or f.created_at}


@router.get("/estado")
def estado(u: User = Depends(get_current_user)):
    return {"configurado": drive.drive_configurado()}


@router.get("/arbol")
def arbol(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Años → DS/expediente → carpetas, con cantidad de archivos en cada una."""
    from ...core.permisos import filtrar_anio
    exps = filtrar_anio(_expedientes_visibles(db, u), u).order_by(
        Expediente.anio_analisis.desc(), Expediente.nombre_distribuidor).all()
    ids = [e.id for e in exps] or [-1]
    conteo = {(eid, c): n for eid, c, n in db.query(
        DriveArchivo.expediente_id, DriveArchivo.carpeta, func.count(DriveArchivo.id)
    ).filter(DriveArchivo.expediente_id.in_(ids)).group_by(
        DriveArchivo.expediente_id, DriveArchivo.carpeta).all()}
    anios: dict[int, list] = {}
    for e in exps:
        base = drive.carpeta_ds(e)
        extra = sorted({c.split("/", 2)[-1] for (eid, c) in conteo if eid == e.id}
                       - set(CARPETAS_FIJAS))
        carpetas = [{"nombre": n, "ruta": f"{base}/{n}",
                     "paso": int(n.split()[1]) if n.startswith("Paso ") else None,
                     "archivos": conteo.get((e.id, f"{base}/{n}"), 0)}
                    for n in CARPETAS_FIJAS + extra]
        anios.setdefault(e.anio_analisis, []).append({
            "expediente_id": e.id, "distribuidor_id": e.distribuidor_id,
            "nombre": e.nombre_distribuidor, "cuit": e.cuit_distribuidor,
            "ruta": base, "carpetas": carpetas,
            "total": sum(c["archivos"] for c in carpetas),
        })
    return [{"anio": a, "expedientes": anios[a]} for a in sorted(anios, reverse=True)]


@router.get("/archivos")
def listar(expediente_id: Optional[int] = None, carpeta: Optional[str] = None,
           q: Optional[str] = None, db: Session = Depends(get_db),
           u: User = Depends(get_current_user)):
    query = db.query(DriveArchivo)
    if expediente_id:
        _get_exp(expediente_id, db, u)
        query = query.filter(DriveArchivo.expediente_id == expediente_id)
    else:
        from ...core.permisos import filtrar_anio
        visibles = [e.id for e in filtrar_anio(_expedientes_visibles(db, u), u).all()] or [-1]
        query = query.filter(DriveArchivo.expediente_id.in_(visibles))
    if carpeta:
        query = query.filter(DriveArchivo.carpeta == carpeta)
    if q:
        query = query.filter(DriveArchivo.nombre.ilike(f"%{q}%"))
    usuarios = _nombres_usuarios(db)
    return [_item(f, usuarios) for f in
            query.order_by(DriveArchivo.carpeta, DriveArchivo.nombre).limit(1000).all()]


@router.post("/archivos")
def subir(expediente_id: int = Form(...), paso: Optional[int] = Form(None),
          subcarpeta: Optional[str] = Form(None), file: UploadFile = File(...),
          db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _requiere_drive()
    exp = _get_exp(expediente_id, db, u)
    if paso is not None and not 1 <= paso <= 5:
        raise HTTPException(400, "Paso inválido")
    contenido = file.file.read()
    f = drive.subir(db, exp, file.filename, contenido, u.id, paso=paso,
                    subcarpeta=subcarpeta, content_type=file.content_type)
    from ...services.crm_service import info_recibida
    info_recibida(db, exp, f.nombre, u.id)
    db.commit()
    return _item(f, _nombres_usuarios(db))


@router.get("/archivos/{archivo_id}/descargar")
def descargar(archivo_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _requiere_drive()
    f = _fila(db, u, archivo_id)
    return Response(
        content=drive.leer(f),
        media_type=f.content_type or "application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.nombre)}"},
    )


@router.delete("/archivos/{archivo_id}")
def eliminar(archivo_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _requiere_drive()
    f = _fila(db, u, archivo_id)
    from ...core.permisos import rol
    if rol(u) == "AUDITOR" and f.subido_por not in (None, u.id):
        raise HTTPException(403, "Solo podés borrar archivos que subiste vos (pedíselo al revisor)")
    drive.borrar(db, f)
    db.commit()
    return {"ok": True}


@router.post("/migrar")
def migrar(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Solo admin: copia al Drive los insumos ya cargados en los expedientes.
    Se puede correr varias veces: reemplaza por nombre, no duplica."""
    if u.role.value != "ADMIN":
        raise HTTPException(403, "Solo administradores")
    _requiere_drive()
    subidos, faltantes, errores = 0, 0, []
    for a in db.query(Archivo).all():
        if not os.path.exists(a.path):
            faltantes += 1
            continue
        exp = db.query(Expediente).get(a.expediente_id)
        try:
            with open(a.path, "rb") as fh:
                drive.subir(db, exp, a.nombre_original, fh.read(), exp.user_id,
                            paso=drive.PASO_POR_TIPO.get(a.tipo))
            db.commit()
            subidos += 1
        except Exception as e:
            db.rollback()
            errores.append(f"{a.nombre_original}: {e}")
    return {"subidos": subidos, "sin_archivo_local": faltantes, "errores": errores}
