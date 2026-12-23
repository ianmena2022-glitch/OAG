"""Mails: casillas (admin), plantillas, bandeja, envío con aprobación y lectura con IA."""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.deps import get_current_user, require_admin
from ...models.user import User
from ...models.expediente import Expediente
from ...models.drive import DriveArchivo
from ...models.mail import CasillaMail, PlantillaMail, EmailMensaje, ResumenComunicacion
from ...services import mail_service as ms
from ...services.crm_service import cambiar_etapa
from .crm import _expedientes_visibles, _es_admin
from .expedientes import _get_exp

router = APIRouter(prefix="/mail", tags=["mail"])


# ── Casillas (solo admin) ─────────────────────────────────────────────────────

class CasillaIn(BaseModel):
    nombre: str
    email: str
    usuario: str
    password: Optional[str] = None        # solo al crear o cambiarla
    smtp_host: str
    smtp_port: int = 465
    smtp_seguridad: str = "ssl"
    imap_host: str
    imap_port: int = 993
    firma: Optional[str] = None
    user_id: Optional[int] = None
    es_default: bool = False
    activa: bool = True


def _casilla_json(c: CasillaMail, usuarios: dict) -> dict:
    return {"id": c.id, "nombre": c.nombre, "email": c.email, "usuario": c.usuario,
            "smtp_host": c.smtp_host, "smtp_port": c.smtp_port, "smtp_seguridad": c.smtp_seguridad,
            "imap_host": c.imap_host, "imap_port": c.imap_port, "firma": c.firma,
            "user_id": c.user_id, "usuario_asignado": usuarios.get(c.user_id),
            "es_default": c.es_default, "activa": c.activa, "ultima_lectura": c.ultima_lectura,
            "ultimo_error": c.ultimo_error}


def _usuarios(db: Session) -> dict:
    return {u.id: u.nombre for u in db.query(User.id, User.nombre).all()}


# ── Mi correo: cada persona conecta su casilla para que sus mails salgan desde ahí ──────────
def _rol(u: User) -> str:
    return u.role.value if hasattr(u.role, "value") else str(u.role)


_SIN_CASILLA = ("SYNGENTA", "LECTOR")   # no mandan mails: no se les pide


def _mia(db: Session, u: User) -> Optional[CasillaMail]:
    return db.query(CasillaMail).filter(CasillaMail.activa == True,  # noqa: E712
                                        CasillaMail.user_id == u.id).first()


class MiCasillaIn(BaseModel):
    email: str
    password: str


@router.get("/mi-casilla")
def mi_casilla(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    base = ms.casilla_general(db)
    if _rol(u) in _SIN_CASILLA or not base:
        return {"falta": False}
    c = _mia(db, u)
    rota = bool(c and c.ultimo_error and "auth" in c.ultimo_error.lower())   # cambió la contraseña
    dominio = base.email.split("@")[-1].lower()
    email = c.email if c else (u.email if u.email.lower().endswith("@" + dominio) else "")
    return {"falta": not c or rota, "rota": rota, "dominio": dominio, "email": email}


@router.post("/mi-casilla")
def conectar_mi_casilla(data: MiCasillaIn, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    base = ms.casilla_general(db)
    if _rol(u) in _SIN_CASILLA or not base:
        raise HTTPException(400, "No hay una casilla general configurada")
    email, dominio = data.email.strip().lower(), base.email.split("@")[-1].lower()
    if not email.endswith("@" + dominio):
        raise HTTPException(400, f"Tiene que ser tu correo @{dominio}")
    if not data.password:
        raise HTTPException(400, "Falta la contraseña de tu correo")
    c = db.query(CasillaMail).filter(func.lower(CasillaMail.email) == email) \
        .order_by(CasillaMail.activa.desc(), CasillaMail.id).first()
    es_general = bool(c and c.id == base.id)
    if c and c.user_id and c.user_id != u.id:
        raise HTTPException(400, "Ese correo ya lo conectó otra persona")
    if es_general and _rol(u) not in ("ADMIN", "TECNICO"):
        raise HTTPException(400, "Ese es el correo general del sistema: lo conecta el administrador")
    # Se prueba antes de guardar: mismos servidores que la casilla general, solo cambia usuario y contraseña
    prueba = CasillaMail(nombre=u.nombre, email=email, usuario=email, password_enc=ms.cifrar(data.password),
                         smtp_host=base.smtp_host, smtp_port=base.smtp_port, smtp_seguridad=base.smtp_seguridad,
                         imap_host=base.imap_host, imap_port=base.imap_port, firma=u.nombre,
                         user_id=u.id, es_default=False, activa=True)
    r = ms.probar_casilla(prueba)
    if r.get("smtp") != "ok" or r.get("imap") != "ok":
        fallo = next(v for v in (r.get("smtp"), r.get("imap")) if v != "ok")
        motivo = "la contraseña o el correo no son correctos" if "auth" in fallo.lower() else fallo[:200]
        raise HTTPException(400, f"No se pudo conectar: {motivo}")
    db.query(CasillaMail).filter(CasillaMail.user_id == u.id, func.lower(CasillaMail.email) != email) \
        .update({"activa": False}, synchronize_session=False)
    if c:
        c.usuario, c.password_enc, c.user_id, c.activa, c.ultimo_error = email, prueba.password_enc, u.id, True, None
        c.es_default = c.es_default or es_general   # la general sigue siendo la general
    else:
        db.add(prueba)
    db.commit()
    return {"ok": True, "email": email}


@router.get("/casillas")
def casillas(db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    us = _usuarios(db)
    return [_casilla_json(c, us) for c in db.query(CasillaMail).order_by(CasillaMail.id).all()]


@router.post("/casillas")
def crear_casilla(data: CasillaIn, db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    if not data.password:
        raise HTTPException(400, "Falta la contraseña de la casilla")
    d = data.model_dump(exclude={"password"})
    if data.es_default:
        db.query(CasillaMail).update({"es_default": False})
    c = CasillaMail(**d, password_enc=ms.cifrar(data.password))
    db.add(c)
    db.commit()
    return _casilla_json(c, _usuarios(db))


@router.put("/casillas/{cid}")
def editar_casilla(cid: int, data: CasillaIn, db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    c = db.get(CasillaMail, cid)
    if not c:
        raise HTTPException(404, "Casilla no encontrada")
    if data.es_default:
        db.query(CasillaMail).filter(CasillaMail.id != cid).update({"es_default": False})
    for k, v in data.model_dump(exclude={"password"}).items():
        setattr(c, k, v)
    if data.password:
        c.password_enc = ms.cifrar(data.password)
    db.commit()
    return _casilla_json(c, _usuarios(db))


@router.delete("/casillas/{cid}")
def borrar_casilla(cid: int, db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    c = db.get(CasillaMail, cid)
    if c:
        c.activa = False   # se desactiva: los mails enviados/recibidos la siguen referenciando
        db.commit()
    return {"ok": True}


@router.post("/casillas/{cid}/probar")
def probar(cid: int, db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    c = db.get(CasillaMail, cid)
    if not c:
        raise HTTPException(404, "Casilla no encontrada")
    return ms.probar_casilla(c)


# ── Plantillas ────────────────────────────────────────────────────────────────

class PlantillaIn(BaseModel):
    nombre: str
    etapa: Optional[str] = None
    destinatario: str = "ds"
    para_fijo: Optional[str] = None
    cc: Optional[str] = None
    asunto: str
    cuerpo: str
    activa: bool = True


def _pl_json(p: PlantillaMail) -> dict:
    return {k: getattr(p, k) for k in ("id", "nombre", "etapa", "destinatario", "para_fijo", "cc",
                                       "asunto", "cuerpo", "activa", "updated_at")}


@router.get("/plantillas")
def plantillas(db: Session = Depends(get_db), _u: User = Depends(get_current_user)):
    return [_pl_json(p) for p in db.query(PlantillaMail).order_by(PlantillaMail.etapa, PlantillaMail.nombre).all()]


@router.post("/plantillas")
def crear_plantilla(data: PlantillaIn, db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    p = PlantillaMail(**data.model_dump())
    db.add(p)
    db.commit()
    return _pl_json(p)


@router.put("/plantillas/{pid}")
def editar_plantilla(pid: int, data: PlantillaIn, db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    p = db.get(PlantillaMail, pid)
    if not p:
        raise HTTPException(404, "Plantilla no encontrada")
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return _pl_json(p)


@router.delete("/plantillas/{pid}")
def borrar_plantilla(pid: int, db: Session = Depends(get_db), _a: User = Depends(require_admin)):
    p = db.get(PlantillaMail, pid)
    if p:
        p.activa = False
        db.commit()
    return {"ok": True}


# ── Mensajes ──────────────────────────────────────────────────────────────────

def _visibles_ids(db: Session, u: User) -> list[int]:
    from ...core.permisos import filtrar_anio
    return [e.id for e in filtrar_anio(_expedientes_visibles(db, u), u).all()]


def _msg(db: Session, u: User, mid: int) -> EmailMensaje:
    m = db.get(EmailMensaje, mid)
    if not m:
        raise HTTPException(404, "Mail no encontrado")
    if m.expediente_id:
        _get_exp(m.expediente_id, db, u)
    else:
        from ...core.permisos import es_revisor, ve_todos
        if not (es_revisor(u) or ve_todos(u)):
            raise HTTPException(403, "Sin acceso a este mail")
    return m


def _msg_json(m: EmailMensaje, exps: dict, completo: bool = False) -> dict:
    e = exps.get(m.expediente_id)
    d = {"id": m.id, "direccion": m.direccion, "estado": m.estado, "expediente_id": m.expediente_id,
         "distribuidor_id": m.distribuidor_id, "ds": e.nombre_distribuidor if e else None,
         "anio": e.anio_analisis if e else None, "etapa": m.etapa, "de": m.de, "para": m.para, "cc": m.cc,
         "asunto": m.asunto, "fecha": m.fecha, "adjuntos": m.adjuntos or [], "ia": m.ia, "error": m.error,
         "casilla_id": m.casilla_id, "plantilla_id": m.plantilla_id,
         "extracto": (m.cuerpo or "")[:160]}
    if completo:
        d["cuerpo"] = m.cuerpo
    return d


@router.get("/estado")
def estado(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    ids = _visibles_ids(db, u) or [-1]
    return {
        "casillas": db.query(CasillaMail).filter(CasillaMail.activa == True).count(),  # noqa: E712
        "pendientes": db.query(EmailMensaje).filter(EmailMensaje.estado == "pendiente",
                                                    EmailMensaje.expediente_id.in_(ids)).count(),
    }


@router.get("/mensajes")
def mensajes(carpeta: str = "entrada", expediente_id: Optional[int] = None, q: Optional[str] = None,
             db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    query = db.query(EmailMensaje)
    if expediente_id:
        _get_exp(expediente_id, db, u)
        query = query.filter(EmailMensaje.expediente_id == expediente_id)
    elif carpeta == "sin_asignar":
        from ...core.permisos import es_revisor, ve_todos
        from ...core.permisos import anio_sel
        if not (es_revisor(u) or ve_todos(u)) or anio_sel(u):   # sin distribuidor: solo con "Todos los años"
            return []
        query = query.filter(EmailMensaje.expediente_id.is_(None))
    else:
        query = query.filter(EmailMensaje.expediente_id.in_(_visibles_ids(db, u) or [-1]))
    if carpeta == "entrada":
        query = query.filter(EmailMensaje.direccion == "in")
    elif carpeta == "enviados":
        query = query.filter(EmailMensaje.direccion == "out", EmailMensaje.estado.in_(["enviado", "error"]))
    elif carpeta == "pendientes":
        query = query.filter(EmailMensaje.estado == "pendiente")
    if q:
        like = f"%{q}%"
        query = query.filter(or_(EmailMensaje.asunto.ilike(like), EmailMensaje.de.ilike(like),
                                 EmailMensaje.para.ilike(like), EmailMensaje.cuerpo.ilike(like)))
    rows = query.order_by(EmailMensaje.fecha.desc(), EmailMensaje.id.desc()).limit(500).all()
    exps = {e.id: e for e in db.query(Expediente).filter(Expediente.id.in_({m.expediente_id for m in rows} or {-1}))}
    return [_msg_json(m, exps) for m in rows]


@router.get("/mensajes/{mid}")
def mensaje(mid: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    m = _msg(db, u, mid)
    # contactos cargados después de armar el borrador, y remitente = quien lo está revisando
    if any([ms.completar_destinatario(db, m), ms.asignar_remitente(db, m, u.id)]):
        db.commit()
    exps = {m.expediente_id: db.get(Expediente, m.expediente_id)} if m.expediente_id else {}
    return _msg_json(m, exps, completo=True)


class Redactar(BaseModel):
    expediente_id: int
    para: str = ""
    cc: str = ""
    asunto: str = ""
    cuerpo: str = ""
    plantilla_id: Optional[int] = None
    responde_a: Optional[int] = None          # id de un mail recibido
    adjuntos_drive: List[int] = []
    casilla_id: Optional[int] = None


def _adjuntos_drive(db: Session, exp_id: int, ids: list[int]) -> list:
    out = []
    for f in db.query(DriveArchivo).filter(DriveArchivo.id.in_(ids or [-1])).all():
        if f.expediente_id == exp_id:
            out.append({"nombre": f.nombre, "size": f.size_bytes, "drive_id": f.id})
    return out


@router.post("/mensajes")
def redactar(data: Redactar, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Crea el mail como pendiente (después se envía con /enviar)."""
    exp = _get_exp(data.expediente_id, db, u)
    if data.plantilla_id:
        pl = db.get(PlantillaMail, data.plantilla_id)
        if not pl:
            raise HTTPException(404, "Plantilla no encontrada")
        m = ms.armar_desde_plantilla(db, exp, pl, u.id)
    else:
        c = db.get(CasillaMail, data.casilla_id) if data.casilla_id else ms.casilla_para(db, exp, u.id)
        m = EmailMensaje(direccion="out", estado="pendiente", expediente_id=exp.id,
                         distribuidor_id=exp.distribuidor_id, casilla_id=c.id if c else None,
                         de=c.email if c else "", user_id=u.id, etapa=exp.etapa,
                         cuerpo=data.cuerpo + (("\n\n" + c.firma) if c and c.firma and c.firma not in data.cuerpo else ""))
        db.add(m)
    for campo in ("para", "cc", "asunto"):
        if getattr(data, campo):
            setattr(m, campo, getattr(data, campo))
    if data.cuerpo and data.plantilla_id:
        m.cuerpo = data.cuerpo
    if data.responde_a:
        orig = _msg(db, u, data.responde_a)
        m.in_reply_to = orig.message_id
        m.referencias = f"{orig.referencias or ''} {orig.message_id or ''}".strip()
        m.para = m.para or ", ".join(ms.emails_de(orig.de))
        if not m.asunto:
            m.asunto = orig.asunto if (orig.asunto or "").lower().startswith("re:") else f"Re: {orig.asunto}"
    m.asunto = ms.con_referencia(m.asunto or "", exp.id)
    m.adjuntos = _adjuntos_drive(db, exp.id, data.adjuntos_drive)
    db.commit()
    return _msg_json(m, {exp.id: exp}, completo=True)


class Editar(BaseModel):
    para: Optional[str] = None
    cc: Optional[str] = None
    asunto: Optional[str] = None
    cuerpo: Optional[str] = None
    casilla_id: Optional[int] = None
    adjuntos_drive: Optional[List[int]] = None
    reunion: Optional[dict] = None     # {inicio, link}: mail de programación de reunión


@router.put("/mensajes/{mid}")
def editar(mid: int, data: Editar, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    m = _msg(db, u, mid)
    if m.estado not in ("pendiente", "error"):
        raise HTTPException(400, "Solo se editan mails sin enviar")
    for k in ("para", "cc", "asunto", "cuerpo", "casilla_id"):
        v = getattr(data, k)
        if v is not None:
            setattr(m, k, v)
    if data.casilla_id:
        c = db.get(CasillaMail, data.casilla_id)
        m.de = c.email if c else m.de
    if data.adjuntos_drive is not None:
        m.adjuntos = _adjuntos_drive(db, m.expediente_id, data.adjuntos_drive)
    if data.reunion is not None:
        m.reunion = data.reunion if data.reunion.get("inicio") else None
    db.commit()
    return _msg_json(m, {m.expediente_id: db.get(Expediente, m.expediente_id)}, completo=True)


@router.post("/mensajes/{mid}/enviar")
def enviar(mid: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    m = _msg(db, u, mid)
    if m.estado not in ("pendiente", "error"):
        raise HTTPException(400, "Este mail ya se envió")
    archivos = []
    if m.adjuntos:
        from ...services import drive_service as drive
        for a in m.adjuntos:
            f = db.get(DriveArchivo, a.get("drive_id")) if a.get("drive_id") else None
            if f:
                archivos.append((f.nombre, drive.leer(f)))
    try:
        ms.asignar_remitente(db, m, u.id)
        ms.enviar(db, m, archivos)
        m.user_id = m.user_id or u.id
        db.commit()
    except Exception as e:
        db.rollback()
        m = db.get(EmailMensaje, mid)
        m.estado, m.error = "error", str(e)[:2000]
        db.commit()
        raise HTTPException(502, f"No se pudo enviar: {e}")
    return {"ok": True}


@router.post("/mensajes/{mid}/descartar")
def descartar(mid: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    m = _msg(db, u, mid)
    if m.estado not in ("pendiente", "error"):
        raise HTTPException(400, "Solo se descartan mails sin enviar")
    m.estado = "descartado"
    db.commit()
    return {"ok": True}


class Asignar(BaseModel):
    expediente_id: int


@router.post("/mensajes/{mid}/asignar")
def asignar(mid: int, data: Asignar, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    m = _msg(db, u, mid)
    exp = _get_exp(data.expediente_id, db, u)
    m.expediente_id, m.distribuidor_id = exp.id, exp.distribuidor_id
    db.commit()
    if m.direccion == "in":
        try:
            ms.interpretar(db, m)
        except Exception as e:
            print(f"[mail] IA: {e}")
    return {"ok": True}


@router.post("/mensajes/{mid}/interpretar")
def reinterpretar(mid: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    m = _msg(db, u, mid)
    try:
        ms.interpretar(db, m)
    except Exception as e:
        raise HTTPException(502, f"La IA no pudo interpretar el mail: {e}")
    return {"ok": True, "ia": m.ia}


@router.post("/leer-ahora")
def leer_ahora(_u: User = Depends(get_current_user)):
    from ...core.permisos import es_revisor
    if not es_revisor(_u):
        raise HTTPException(403, "Las casillas las lee el sistema solo; forzarlo es para revisores o el admin")
    return {"nuevos": ms.leer_todas()}


@router.get("/previsualizar")
def previsualizar(plantilla_id: int, expediente_id: int, db: Session = Depends(get_db),
                  u: User = Depends(get_current_user)):
    exp = _get_exp(expediente_id, db, u)
    pl = db.get(PlantillaMail, plantilla_id)
    if not pl:
        raise HTTPException(404, "Plantilla no encontrada")
    v = ms.variables(db, exp, u.id)
    para = ", ".join(ms.emails_ds(db, exp.distribuidor_id)) if pl.destinatario == "ds" else (pl.para_fijo or "")
    return {"para": para, "cc": pl.cc or "", "asunto": ms.con_referencia(ms.render(pl.asunto, v), exp.id),
            "cuerpo": ms.render(pl.cuerpo, v), "variables": v}


# ── Conversaciones por DS (hilo completo, para tener todo el contexto) ──────

def _mensajes_visibles(db: Session, u: User):
    from ...core.permisos import ve_todos
    q = db.query(EmailMensaje).filter(EmailMensaje.estado != "descartado")
    from ...core.permisos import anio_sel
    if ve_todos(u) and not anio_sel(u):
        return q
    return q.filter(EmailMensaje.expediente_id.in_(_visibles_ids(db, u) or [-1]))


@router.get("/conversaciones")
def conversaciones(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...models.crm import Distribuidor
    por_ds: dict[int, dict] = {}
    for m in _mensajes_visibles(db, u).filter(EmailMensaje.distribuidor_id.isnot(None)).all():
        c = por_ds.setdefault(m.distribuidor_id, {"distribuidor_id": m.distribuidor_id, "mensajes": 0,
                                                  "recibidos": 0, "enviados": 0, "ultimo": None, "ultimo_asunto": ""})
        c["mensajes"] += 1
        c["recibidos" if m.direccion == "in" else "enviados"] += 1
        if m.fecha and (c["ultimo"] is None or m.fecha > c["ultimo"]):
            c["ultimo"], c["ultimo_asunto"] = m.fecha, m.asunto
    nombres = {d.id: (d.nombre, d.cuit) for d in db.query(Distribuidor).filter(Distribuidor.id.in_(list(por_ds) or [-1]))}
    out = [dict(c, nombre=nombres.get(k, ("?", ""))[0], cuit=nombres.get(k, ("?", ""))[1]) for k, c in por_ds.items()]
    return sorted(out, key=lambda c: c["ultimo"] or datetime.min, reverse=True)


@router.get("/conversaciones/{ds_id}")
def conversacion(ds_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Todos los mails con el DS (enviados, recibidos y pendientes), en orden."""
    rows = _mensajes_visibles(db, u).filter(EmailMensaje.distribuidor_id == ds_id)         .order_by(EmailMensaje.fecha.asc(), EmailMensaje.id.asc()).all()
    exps = {e.id: e for e in db.query(Expediente).filter(Expediente.id.in_({m.expediente_id for m in rows} or {-1}))}
    r = [_msg_json(m, exps, completo=True) for m in rows]
    resumenes = {x.expediente_id: x.resumen for x in db.query(ResumenComunicacion)
                 .filter(ResumenComunicacion.expediente_id.in_(list(exps) or [-1]))}
    return {"mensajes": r, "resumenes": {k: v for k, v in resumenes.items() if v}}


# ── Resumen de la comunicación (CRM) ──────────────────────────────────────────

@router.get("/resumenes")
def resumenes(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    ids = _visibles_ids(db, u) or [-1]
    out = {}
    for r in db.query(ResumenComunicacion).filter(ResumenComunicacion.expediente_id.in_(ids)).all():
        out[r.expediente_id] = {"resumen": r.resumen, "pendientes": r.pendientes or [],
                                "etapa_sugerida": r.etapa_sugerida, "motivo_etapa": r.motivo_etapa,
                                "actualizado": r.actualizado}
    no_leidos = {}
    for m in db.query(EmailMensaje).filter(EmailMensaje.expediente_id.in_(ids), EmailMensaje.direccion == "in").all():
        no_leidos[m.expediente_id] = no_leidos.get(m.expediente_id, 0) + 1
    return {"resumenes": out, "recibidos": no_leidos}


@router.post("/resumenes/{exp_id}/aplicar-etapa")
def aplicar_etapa(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    exp = _get_exp(exp_id, db, u)
    r = db.get(ResumenComunicacion, exp_id)
    if not r or not r.etapa_sugerida:
        raise HTTPException(400, "No hay etapa sugerida")
    from ...core.permisos import rol, ETAPAS_MANUALES_AUDITOR
    if rol(u) == "AUDITOR" and r.etapa_sugerida not in ETAPAS_MANUALES_AUDITOR:
        raise HTTPException(403, "Esa etapa la mueve el sistema o el revisor (con los botones del flujo)")
    from ...models.crm import ETAPA_CODIGOS
    if exp.etapa in ETAPA_CODIGOS and ETAPA_CODIGOS.index(r.etapa_sugerida) <= ETAPA_CODIGOS.index(exp.etapa):
        r.etapa_sugerida, r.motivo_etapa = None, None
        db.commit()
        raise HTTPException(400, "El distribuidor ya está en esa etapa o más adelante")
    cambiar_etapa(db, exp, r.etapa_sugerida, u.id, f"Sugerida por la IA a partir de los mails: {r.motivo_etapa or ''}")
    r.etapa_sugerida, r.motivo_etapa = None, None
    db.commit()
    return {"ok": True, "etapa": exp.etapa}


@router.post("/resumenes/{exp_id}/descartar-sugerencia")
def descartar_sugerencia(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _get_exp(exp_id, db, u)
    r = db.get(ResumenComunicacion, exp_id)
    if r:
        r.etapa_sugerida, r.motivo_etapa = None, None
        db.commit()
    return {"ok": True}
