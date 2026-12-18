import os
import shutil
import uuid
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session
from sqlalchemy import or_
from typing import List
from pydantic import BaseModel, EmailStr

from ...core.database import get_db
from ...core.deps import get_current_user
from ...core.config import settings
from ...models.user import User
from ...models.expediente import (
    Expediente, Archivo, TipoCambio, TipoArchivo, EstadoExpediente,
    expediente_colaboradores,
)
from ...schemas.expediente import (
    ExpedienteCreate, ExpedienteResponse, ExpedienteListItem, ExpedienteUpdate
)


class ColaboradorInvite(BaseModel):
    email: EmailStr

router = APIRouter(prefix="/expedientes", tags=["expedientes"])


def ve_todos(u: User) -> bool:
    """Admin, revisor, técnico y lector ven todos (ver core/permisos.py)."""
    from ...core.permisos import ve_todos as _vt
    return _vt(u)


@router.get("", response_model=List[ExpedienteListItem])
def listar_expedientes(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Expedientes propios + aquellos en los que es colaborador (Admin ve todos)
    from ...core.permisos import filtro_visibles, filtrar_anio
    if ve_todos(current_user):
        q = db.query(Expediente)
    else:
        q = db.query(Expediente).filter(filtro_visibles(db, current_user))
    q = filtrar_anio(q, current_user)
    return q.order_by(Expediente.created_at.desc()).all()


@router.get("/anios")
def anios(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Años con distribuidores que el usuario puede ver (para el selector de año), sin filtrar por año."""
    from ...core.permisos import filtro_visibles
    q = db.query(Expediente.anio_analisis).distinct()
    if not ve_todos(current_user):
        q = q.filter(filtro_visibles(db, current_user))
    return sorted({a for (a,) in q.all() if a}, reverse=True)


@router.post("", response_model=ExpedienteResponse)
def crear_expediente(
    data: ExpedienteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role.value not in ("AUDITOR", "ADMIN"):
        raise HTTPException(403, "Los distribuidores los crea el equipo de O&G")
    exp = Expediente(
        nombre_distribuidor=data.nombre_distribuidor,
        cuit_distribuidor=data.cuit_distribuidor,
        anio_analisis=data.anio_analisis,
        user_id=current_user.id,
        pasos_completados=[],
    )
    # Equipo inicial (después lo asigna el admin): quien lo crea es front y back; su supervisor predeterminado
    exp.asignar_equipo("front", [current_user.id])
    exp.asignar_equipo("back", [current_user.id])
    exp.asignar_equipo("supervisor", [current_user.supervisor_id])
    db.add(exp)
    db.flush()
    from ...services.crm_service import vincular_expediente
    vincular_expediente(db, exp)
    # Queda listo el mail de contacto inicial (si hay plantilla): al enviarlo, el
    # expediente pasa solo a la etapa 2
    try:
        from ...services.mail_service import borrador_por_etapa
        borrador_por_etapa(db, exp, current_user.id, etapa="CONTACTADO")
    except Exception as e:
        print(f"[mail] borrador de contacto inicial: {e}")
    db.commit()
    db.refresh(exp)
    return exp


@router.get("/{exp_id}", response_model=ExpedienteResponse)
def obtener_expediente(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    # Para la pantalla: si este usuario puede modificarlo (y por qué no)
    from ...core.permisos import puede_editar, es_miembro, rol
    exp.puede_editar, exp.motivo_solo_lectura = puede_editar(current_user, exp)
    exp.soy_miembro = es_miembro(db, current_user, exp)
    exp.mi_rol = rol(current_user)
    return exp


@router.put("/{exp_id}", response_model=ExpedienteResponse)
def actualizar_expediente(
    exp_id: int,
    data: ExpedienteUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(exp, field, value)
    if data.cuit_distribuidor is not None:
        from ...services.crm_service import vincular_expediente
        vincular_expediente(db, exp)
    db.commit()
    db.refresh(exp)
    return exp


@router.delete("/{exp_id}")
def eliminar_expediente(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    if not _es_owner_o_admin(exp, current_user):
        raise HTTPException(status_code=403, detail="Solo el dueño del distribuidor puede eliminarlo")
    # Eliminar archivos físicos
    upload_dir = os.path.join(settings.UPLOAD_DIR, str(exp_id))
    if os.path.exists(upload_dir):
        shutil.rmtree(upload_dir)
    db.delete(exp)
    db.commit()
    return {"message": "Expediente eliminado"}


@router.post("/{exp_id}/archivos")
def subir_archivo(
    exp_id: int,
    tipo: TipoArchivo = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)

    upload_dir = os.path.join(settings.UPLOAD_DIR, str(exp_id))
    os.makedirs(upload_dir, exist_ok=True)

    # BAJADA_GESTION admite múltiples archivos → nombre único con UUID
    # El resto de tipos reemplaza el archivo anterior
    if tipo == TipoArchivo.BAJADA_GESTION:
        unique_prefix = uuid.uuid4().hex[:8]
        filename = f"{tipo.value}_{unique_prefix}_{file.filename}"
    else:
        filename = f"{tipo.value}_{file.filename}"
        # Eliminar archivo anterior del mismo tipo si existe
        old = db.query(Archivo).filter(
            Archivo.expediente_id == exp_id,
            Archivo.tipo == tipo,
        ).first()
        if old:
            if os.path.exists(old.path):
                os.remove(old.path)
            db.delete(old)

    path = os.path.join(upload_dir, filename)
    with open(path, "wb") as f:
        content = file.file.read()
        f.write(content)
        size = len(content)

    archivo = Archivo(
        expediente_id=exp_id,
        tipo=tipo,
        nombre_original=file.filename,
        path=path,
        size_bytes=size,
    )
    db.add(archivo)
    # Copia automática al Drive, en la carpeta año/DS/Paso N del expediente
    from ...services.drive_service import respaldar_insumo
    respaldar_insumo(db, exp, tipo, file.filename, content, current_user.id)
    db.commit()
    db.refresh(archivo)
    return {"id": archivo.id, "tipo": tipo, "nombre": file.filename, "size": size}


@router.get("/{exp_id}/archivos")
def listar_archivos(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_exp(exp_id, db, current_user)
    archivos = db.query(Archivo).filter(Archivo.expediente_id == exp_id).all()
    return [
        {
            "id": a.id,
            "tipo": a.tipo,
            "nombre_original": a.nombre_original,
            "size_bytes": a.size_bytes,
            "created_at": a.created_at,
            "lectura_confirmada": bool((a.config_lectura or {}).get("confirmado_en")),
        }
        for a in archivos
    ]


@router.delete("/{exp_id}/archivos/{archivo_id}")
def eliminar_archivo(
    exp_id: int,
    archivo_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Elimina un archivo específico por ID. Útil para quitar uno de varios ERP subidos."""
    _get_exp(exp_id, db, current_user)
    archivo = db.query(Archivo).filter(
        Archivo.id == archivo_id,
        Archivo.expediente_id == exp_id,
    ).first()
    if not archivo:
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    if os.path.exists(archivo.path):
        os.remove(archivo.path)
    db.delete(archivo)
    db.commit()
    return {"message": "Archivo eliminado"}


def _get_exp(exp_id: int, db: Session, user: User) -> Expediente:
    exp = _get_exp_acceso(exp_id, db, user)
    # Escrituras: con el expediente en revisión, el auditor no lo modifica
    from ...core.permisos import controlar_edicion_expediente
    controlar_edicion_expediente(user, exp)
    return exp


def _get_exp_acceso(exp_id: int, db: Session, user: User) -> Expediente:
    exp = db.query(Expediente).filter(Expediente.id == exp_id).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Distribuidor no encontrado")
    if exp.user_id == user.id:
        return exp
    if ve_todos(user):
        return exp
    from ...core.permisos import funciones
    if funciones(user, exp):
        return exp
    # Verificar si es colaborador
    es_colab = db.query(expediente_colaboradores).filter(
        expediente_colaboradores.c.expediente_id == exp_id,
        expediente_colaboradores.c.user_id == user.id,
    ).first()
    if es_colab:
        return exp
    raise HTTPException(status_code=403, detail="Sin acceso a este distribuidor")


def _es_owner_o_admin(exp: Expediente, user: User) -> bool:
    """Solo el dueño o un admin pueden invitar/remover colaboradores y eliminar el expediente."""
    return exp.user_id == user.id or user.role.value == "ADMIN"


# ── Colaboradores ────────────────────────────────────────────────────────────

@router.get("/{exp_id}/colaboradores")
def listar_colaboradores(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    # Info del dueño
    owner = db.query(User).filter(User.id == exp.user_id).first()
    # Lista de colaboradores con metadata
    rows = db.query(
        User, expediente_colaboradores.c.invited_at, expediente_colaboradores.c.invited_by
    ).join(
        expediente_colaboradores, User.id == expediente_colaboradores.c.user_id
    ).filter(
        expediente_colaboradores.c.expediente_id == exp_id
    ).all()

    return {
        "owner": {
            "id": owner.id,
            "email": owner.email,
            "nombre": owner.nombre,
        } if owner else None,
        "soy_owner": exp.user_id == current_user.id,
        "soy_admin": current_user.role.value == "ADMIN",
        "colaboradores": [
            {
                "id": u.id,
                "email": u.email,
                "nombre": u.nombre,
                "role": u.role.value,
                "invited_at": invited_at.isoformat() if invited_at else None,
            }
            for (u, invited_at, _invited_by) in rows
        ],
    }


@router.post("/{exp_id}/colaboradores")
def invitar_colaborador(
    exp_id: int,
    data: ColaboradorInvite,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    if not _es_owner_o_admin(exp, current_user):
        raise HTTPException(status_code=403, detail="Solo el dueño puede invitar colaboradores")

    from sqlalchemy import func
    email_norm = (data.email or "").strip().lower()
    target = db.query(User).filter(func.lower(User.email) == email_norm).first()
    if not target:
        raise HTTPException(status_code=404, detail=f"No existe un usuario con email {data.email}")
    if not target.is_active:
        raise HTTPException(status_code=400, detail="El usuario está deshabilitado")
    if target.id == exp.user_id:
        raise HTTPException(status_code=400, detail="El usuario ya es dueño de este distribuidor")

    # Verificar si ya es colaborador
    ya_existe = db.query(expediente_colaboradores).filter(
        expediente_colaboradores.c.expediente_id == exp_id,
        expediente_colaboradores.c.user_id == target.id,
    ).first()
    if ya_existe:
        raise HTTPException(status_code=400, detail=f"{data.email} ya es colaborador de este distribuidor")

    db.execute(
        expediente_colaboradores.insert().values(
            expediente_id=exp_id,
            user_id=target.id,
            invited_by=current_user.id,
        )
    )
    db.commit()

    return {
        "message": f"{target.nombre} ({target.email}) agregado como colaborador",
        "colaborador": {
            "id": target.id,
            "email": target.email,
            "nombre": target.nombre,
            "role": target.role.value,
        },
    }


@router.delete("/{exp_id}/colaboradores/{user_id}")
def remover_colaborador(
    exp_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    # Permitir: el dueño / un admin / el propio colaborador (auto-removerse)
    if not (_es_owner_o_admin(exp, current_user) or current_user.id == user_id):
        raise HTTPException(status_code=403, detail="Sin permiso para remover este colaborador")

    result = db.execute(
        expediente_colaboradores.delete().where(
            expediente_colaboradores.c.expediente_id == exp_id,
            expediente_colaboradores.c.user_id == user_id,
        )
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="El usuario no era colaborador")
    db.commit()
    return {"message": "Colaborador removido"}


# ── Vista previa y lectura confirmada de la bajada de gestión (Cruce de Base de Datos) ───────

def _archivo_gestion(exp_id: int, archivo_id: int, db: Session) -> Archivo:
    a = db.query(Archivo).filter(Archivo.id == archivo_id, Archivo.expediente_id == exp_id).first()
    if not a:
        raise HTTPException(404, "Archivo no encontrado")
    if a.tipo != TipoArchivo.BAJADA_GESTION:
        raise HTTPException(400, "La vista previa con selección de columnas es para la bajada de gestión")
    if not os.path.exists(a.path):
        raise HTTPException(400, f"El archivo '{a.nombre_original}' no está en el servidor: volvé a subirlo")
    return a


@router.get("/{exp_id}/archivos/{archivo_id}/vista-previa")
def vista_previa_archivo(exp_id: int, archivo_id: int, header_row: int | None = None, reinterpretar: bool = False,
                         filas: int = 100,
                         db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """La IA (Opus) interpreta el archivo la primera vez (o al pedir "volver a interpretar");
    el auditor revisa, corrige si hace falta y aprueba."""
    from ...services import lectura_service as ls
    from ...ai.interprete_erp import interpretar
    _get_exp(exp_id, db, current_user)
    a = _archivo_gestion(exp_id, archivo_id, db)
    conf = dict(a.config_lectura or {})
    aprobada = ls.aprobada(conf) and not reinterpretar
    if aprobada:
        base, ia = conf, conf.get("ia") or {}
    else:
        ia = conf.get("propuesta_ia")
        if not ia or reinterpretar:
            try:
                ia = interpretar(a.path)
            except Exception as e:
                raise HTTPException(400, f"La IA no pudo interpretar el archivo: {e}")
            a.config_lectura = {"propuesta_ia": ia, "ia_v": ls.IA_V}
            db.commit()
        base = {k: ia.get(k) for k in ("header_row", "mapping", "moneda_modo", "valores_usd")}
    try:
        out = ls.vista_previa(a.path, base, None, header_row, filas=max(30, min(int(filas or 100), 2000)))
    except Exception as e:
        raise HTTPException(400, f"No se pudo leer el archivo: {e}")
    out.update({"origen": "archivo" if aprobada else "ia", "confirmado": aprobada,
                "ia": {k: ia.get(k) for k in ("explicacion_moneda", "explicaciones", "advertencias", "confianza")}})
    return {**out, "archivo_id": a.id, "nombre": a.nombre_original}


@router.get("/{exp_id}/archivos/{archivo_id}/valores")
def valores_columna(exp_id: int, archivo_id: int, columna: str, header_row: int = 0,
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from ...services import lectura_service as ls
    _get_exp(exp_id, db, current_user)
    a = _archivo_gestion(exp_id, archivo_id, db)
    return ls.valores_de_columna(a.path, header_row, columna)


class ConfigLectura(BaseModel):
    header_row: int = 0
    mapping: dict
    moneda_modo: str = "ARS"
    valores_usd: List[str] = []


@router.put("/{exp_id}/archivos/{archivo_id}/lectura")
def confirmar_lectura(exp_id: int, archivo_id: int, data: ConfigLectura,
                      db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from ...services import lectura_service as ls
    from ...models.crm import Distribuidor
    exp = _get_exp(exp_id, db, current_user)
    a = _archivo_gestion(exp_id, archivo_id, db)
    ds = db.get(Distribuidor, exp.distribuidor_id) if exp.distribuidor_id else None
    try:
        conf = ls.confirmar(db, a, ds, data.model_dump(), current_user.id, current_user.nombre)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "config": conf}
