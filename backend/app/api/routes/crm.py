"""CRM: tablero de expedientes por etapa, fichas de distribuidores y contactos.

Permisos: igual que expedientes. El admin ve todo; el resto ve los expedientes
propios o donde es colaborador, y los DS que tienen alguno de esos expedientes.
"""
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.deps import get_current_user
from ...models.user import User
from ...models.expediente import Expediente, expediente_colaboradores
from ...models.crm import Distribuidor, ContactoDS, HistorialEtapa, ETAPAS
from ...services.crm_service import cambiar_etapa
from ...models.crm import ETAPAS as _ET
ETAPA_NOMBRE = dict(_ET)
from .expedientes import _get_exp
from ...core.pasos import PASOS_ACTIVOS

router = APIRouter(prefix="/crm", tags=["crm"])


def _es_admin(u: User) -> bool:
    return u.role.value == "ADMIN"


def _expedientes_visibles(db: Session, u: User):
    from .expedientes import ve_todos
    q = db.query(Expediente)
    if ve_todos(u):
        return q
    colab = db.query(expediente_colaboradores.c.expediente_id).filter(
        expediente_colaboradores.c.user_id == u.id)
    return q.filter(or_(Expediente.user_id == u.id, Expediente.id.in_(colab)))


def _get_ds(db: Session, u: User, ds_id: int) -> Distribuidor:
    ds = db.query(Distribuidor).get(ds_id)
    if not ds:
        raise HTTPException(404, "Distribuidor no encontrado")
    if not _es_admin(u) and not _expedientes_visibles(db, u).filter(
            Expediente.distribuidor_id == ds_id).first():
        raise HTTPException(403, "Sin acceso a este distribuidor")
    return ds


def _dias(desde: Optional[datetime]) -> Optional[int]:
    return (datetime.utcnow() - desde).days if desde else None


def _exp_item(e: Expediente, usuarios: dict) -> dict:
    return {
        "id": e.id, "distribuidor_id": e.distribuidor_id,
        "nombre_distribuidor": e.nombre_distribuidor, "cuit_distribuidor": e.cuit_distribuidor,
        "anio_analisis": e.anio_analisis, "estado": e.estado.value if e.estado else None,
        "etapa": e.etapa, "dias_en_etapa": _dias(e.etapa_desde),
        "paso_actual": e.paso_actual, "pasos_completados": e.pasos_completados or [],
        "auditor": usuarios.get(e.user_id), "updated_at": e.updated_at,
        "avance": round(100 * len(set(e.pasos_completados or []) & set(PASOS_ACTIVOS)) / len(PASOS_ACTIVOS)),
        "revision1_aprobada": bool(e.revision1_aprobada), "observaciones": e.observaciones,
        "etapa_desde": e.etapa_desde, "etapa_comentario": e.etapa_comentario,
        "supervisor_id": e.supervisor_id, "supervisor": usuarios.get(e.supervisor_id),
        "atrasado": atrasado(e),
    }


def atrasado(e: Expediente) -> bool:
    from ...models.crm import AGING_DIAS
    d = _dias(e.etapa_desde)
    return bool(d is not None and d > AGING_DIAS and e.etapa != "REPORTADO")


def _nombres_usuarios(db: Session) -> dict:
    return {u.id: u.nombre for u in db.query(User.id, User.nombre).all()}


@router.get("/etapas")
def etapas():
    from ...models.crm import ETAPA_COLOR, COMENTARIO_OBLIGATORIO
    return [{"codigo": c, "nombre": n, "color": ETAPA_COLOR.get(c), "comentario_obligatorio": c in COMENTARIO_OBLIGATORIO}
            for c, n in ETAPAS]


@router.get("/expedientes")
def tablero(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    usuarios = _nombres_usuarios(db)
    exps = _expedientes_visibles(db, u).order_by(Expediente.updated_at.desc()).all()
    return [_exp_item(e, usuarios) for e in exps]


class CambioEtapa(BaseModel):
    etapa: str
    nota: Optional[str] = None


@router.put("/expedientes/{exp_id}/etapa")
def mover_etapa(exp_id: int, data: CambioEtapa, db: Session = Depends(get_db),
                u: User = Depends(get_current_user)):
    exp = _get_exp(exp_id, db, u)
    from ...core.permisos import rol, ETAPAS_MANUALES_AUDITOR
    from ...models.crm import COMENTARIO_OBLIGATORIO
    if rol(u) == "AUDITOR" and (data.etapa not in ETAPAS_MANUALES_AUDITOR
                                or (exp.etapa or "NO_INICIADO") not in ETAPAS_MANUALES_AUDITOR):
        raise HTTPException(403, "Esa etapa la mueve el sistema o el revisor (con los botones del flujo)")
    if data.etapa in COMENTARIO_OBLIGATORIO and not (data.nota or "").strip():
        raise HTTPException(400, f"Para pasar a \"{ETAPA_NOMBRE.get(data.etapa, data.etapa)}\" el comentario es obligatorio")
    try:
        cambiar_etapa(db, exp, data.etapa, u.id, data.nota, comentario=data.nota)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.commit()
    return _exp_item(exp, _nombres_usuarios(db))


@router.get("/supervisores")
def supervisores(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Quienes pueden supervisar (revisores y admin)."""
    return [{"id": x.id, "nombre": x.nombre} for x in db.query(User).filter(User.is_active == True).all()  # noqa: E712
            if (x.role.value if hasattr(x.role, "value") else x.role) in ("REVISOR", "ADMIN")]


class SupervisorDS(BaseModel):
    supervisor_id: Optional[int] = None


@router.put("/expedientes/{exp_id}/supervisor")
def cambiar_supervisor(exp_id: int, data: SupervisorDS, db: Session = Depends(get_db),
                       u: User = Depends(get_current_user)):
    """Cambia el supervisor del DS (revisor o admin)."""
    from ...core.permisos import es_revisor
    if not es_revisor(u):
        raise HTTPException(403, "El supervisor lo cambia un revisor o el admin")
    exp = _get_exp(exp_id, db, u)
    exp.supervisor_id = data.supervisor_id or None
    if exp.supervisor_id and exp.etapa == "EN_SUPERVISION":
        from ...services.aviso_service import avisar
        avisar(db, [exp.supervisor_id], exp, f"Te asignaron la supervisión de {exp.nombre_distribuidor} {exp.anio_analisis}, que está esperando revisión.", u)
    db.commit()
    return _exp_item(exp, _nombres_usuarios(db))


class ComentarioEstado(BaseModel):
    comentario: Optional[str] = None


@router.put("/expedientes/{exp_id}/comentario-estado")
def comentario_estado(exp_id: int, data: ComentarioEstado, db: Session = Depends(get_db),
                      u: User = Depends(get_current_user)):
    """Comentario del estado actual (se puede cargar o cambiar en cualquier estado)."""
    from ...models.crm import COMENTARIO_OBLIGATORIO
    exp = _get_exp(exp_id, db, u)
    txt = (data.comentario or "").strip() or None
    if not txt and exp.etapa in COMENTARIO_OBLIGATORIO:
        raise HTTPException(400, "En este estado el comentario es obligatorio")
    exp.etapa_comentario = txt
    db.commit()
    return _exp_item(exp, _nombres_usuarios(db))


@router.get("/expedientes/{exp_id}/historial")
def historial(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _get_exp(exp_id, db, u)
    usuarios = _nombres_usuarios(db)
    rows = db.query(HistorialEtapa).filter(HistorialEtapa.expediente_id == exp_id) \
        .order_by(HistorialEtapa.created_at.desc()).all()
    return [{"id": h.id, "etapa_anterior": h.etapa_anterior, "etapa_nueva": h.etapa_nueva,
             "usuario": usuarios.get(h.user_id) if h.user_id else "Automático",
             "nota": h.nota, "created_at": h.created_at} for h in rows]


@router.get("/distribuidores")
def listar_ds(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    usuarios = _nombres_usuarios(db)
    exps = _expedientes_visibles(db, u).all()
    por_ds: dict[int, list] = {}
    for e in exps:
        if e.distribuidor_id:
            por_ds.setdefault(e.distribuidor_id, []).append(e)
    q = db.query(Distribuidor)
    if not _es_admin(u):
        q = q.filter(Distribuidor.id.in_(list(por_ds) or [-1]))
    out = []
    for ds in q.order_by(Distribuidor.nombre).all():
        lista = sorted(por_ds.get(ds.id, []), key=lambda e: e.anio_analisis, reverse=True)
        ult = lista[0] if lista else None
        out.append({
            "id": ds.id, "nombre": ds.nombre, "cuit": ds.cuit, "localidad": ds.localidad,
            "email": ds.email, "telefono": ds.telefono,
            "cantidad_expedientes": len(lista),
            "anios": sorted({e.anio_analisis for e in lista}, reverse=True),
            "ultimo_expediente": _exp_item(ult, usuarios) if ult else None,
            "auditores": sorted({usuarios.get(e.user_id) for e in lista if usuarios.get(e.user_id)}),
        })
    return out


@router.get("/distribuidores/{ds_id}")
def ficha_ds(ds_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    ds = _get_ds(db, u, ds_id)
    usuarios = _nombres_usuarios(db)
    exps = _expedientes_visibles(db, u).filter(Expediente.distribuidor_id == ds_id) \
        .order_by(Expediente.anio_analisis.desc()).all()
    ids = [e.id for e in exps]
    hist = db.query(HistorialEtapa).filter(HistorialEtapa.expediente_id.in_(ids or [-1])) \
        .order_by(HistorialEtapa.created_at.desc()).limit(100).all()
    anio = {e.id: e.anio_analisis for e in exps}
    return {
        "id": ds.id, "nombre": ds.nombre, "cuit": ds.cuit, "email": ds.email,
        "telefono": ds.telefono, "localidad": ds.localidad, "notas": ds.notas,
        "contactos": [{"id": c.id, "nombre": c.nombre, "rol": c.rol, "email": c.email,
                       "telefono": c.telefono} for c in ds.contactos],
        "expedientes": [_exp_item(e, usuarios) for e in exps],
        "historial": [{"expediente_id": h.expediente_id, "anio": anio.get(h.expediente_id),
                       "etapa_anterior": h.etapa_anterior, "etapa_nueva": h.etapa_nueva,
                       "usuario": usuarios.get(h.user_id) if h.user_id else "Automático",
                       "nota": h.nota, "created_at": h.created_at} for h in hist],
    }


class DSUpdate(BaseModel):
    nombre: Optional[str] = None
    email: Optional[str] = None
    telefono: Optional[str] = None
    localidad: Optional[str] = None
    notas: Optional[str] = None


@router.put("/distribuidores/{ds_id}")
def editar_ds(ds_id: int, data: DSUpdate, db: Session = Depends(get_db),
              u: User = Depends(get_current_user)):
    ds = _get_ds(db, u, ds_id)
    for k, v in data.model_dump(exclude_none=True).items():
        setattr(ds, k, v)
    db.commit()
    return {"ok": True}


class ContactoIn(BaseModel):
    nombre: str
    rol: Optional[str] = None
    email: Optional[str] = None
    telefono: Optional[str] = None


@router.post("/distribuidores/{ds_id}/contactos")
def agregar_contacto(ds_id: int, data: ContactoIn, db: Session = Depends(get_db),
                     u: User = Depends(get_current_user)):
    _get_ds(db, u, ds_id)
    c = ContactoDS(distribuidor_id=ds_id, **data.model_dump())
    db.add(c)
    db.commit()
    return {"id": c.id}


@router.put("/contactos/{c_id}")
def editar_contacto(c_id: int, data: ContactoIn, db: Session = Depends(get_db),
                    u: User = Depends(get_current_user)):
    c = db.query(ContactoDS).get(c_id)
    if not c:
        raise HTTPException(404, "Contacto no encontrado")
    _get_ds(db, u, c.distribuidor_id)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    db.commit()
    return {"ok": True}


@router.delete("/contactos/{c_id}")
def borrar_contacto(c_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    c = db.query(ContactoDS).get(c_id)
    if not c:
        raise HTTPException(404, "Contacto no encontrado")
    _get_ds(db, u, c.distribuidor_id)
    db.delete(c)
    db.commit()
    return {"ok": True}


# ── Botones del flujo (revisión, envíos a SYN y al DS) ───────────────────────

@router.get("/expedientes/{exp_id}/acciones")
def acciones(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...services import flujo_service as fl
    return fl.acciones_disponibles(_get_exp(exp_id, db, u), u, db)


@router.get("/expedientes/{exp_id}/acciones/{accion}")
def previsualizar_accion(exp_id: int, accion: str, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...services import flujo_service as fl
    try:
        return fl.previsualizar(db, _get_exp(exp_id, db, u), accion, u)
    except fl.FlujoError as e:
        raise HTTPException(400, str(e))


class AccionIn(BaseModel):
    nota: Optional[str] = None
    mail: Optional[dict] = None     # {para, cc, asunto, cuerpo} editados en la confirmación


@router.post("/expedientes/{exp_id}/acciones/{accion}")
def ejecutar_accion(exp_id: int, accion: str, data: AccionIn, db: Session = Depends(get_db),
                    u: User = Depends(get_current_user)):
    from ...services import flujo_service as fl
    try:
        return fl.ejecutar(db, _get_exp(exp_id, db, u), accion, u, data.nota, data.mail)
    except fl.FlujoError as e:
        raise HTTPException(400, str(e))


@router.get("/revisiones")
def revisiones(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Bandeja del revisor: expedientes esperando revisión o el envío final a SYN."""
    if u.role.value not in ("REVISOR", "ADMIN"):
        raise HTTPException(403, "Solo revisores")
    usuarios = _nombres_usuarios(db)
    q = db.query(Expediente).filter(Expediente.etapa.in_(["EN_SUPERVISION", "PENDIENTE_VALIDACION"]))
    if u.role.value == "REVISOR":   # el revisor ve los suyos y los que no tienen supervisor
        q = q.filter((Expediente.supervisor_id == u.id) | (Expediente.supervisor_id.is_(None)))
    exps = q.order_by(Expediente.etapa_desde.asc()).all()
    return [_exp_item(e, usuarios) for e in exps]



class ObservacionesIn(BaseModel):
    observaciones: Optional[str] = None


@router.put("/expedientes/{exp_id}/observaciones")
def guardar_observaciones(exp_id: int, data: ObservacionesIn, db: Session = Depends(get_db),
                          u: User = Depends(get_current_user)):
    exp = _get_exp(exp_id, db, u)
    exp.observaciones = (data.observaciones or "").strip() or None
    db.commit()
    return {"ok": True}
