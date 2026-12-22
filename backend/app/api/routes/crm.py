"""CRM: tablero de expedientes por etapa, fichas de distribuidores y contactos.

Permisos: igual que expedientes. El admin ve todo; el resto ve los expedientes
propios o donde es colaborador, y los DS que tienen alguno de esos expedientes.
"""
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request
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
    from ...core.permisos import filtro_visibles
    return q.filter(filtro_visibles(db, u))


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
        "ipss_publicado": _ipss_pub(e), "ipss_fecha": (e.ipss or {}).get("fecha") if isinstance(e.ipss, dict) else None,
        "etapa_desde": e.etapa_desde, "etapa_comentario": e.etapa_comentario,
        "front_office_ids": e.front_office_ids, "back_office_ids": e.back_office_ids,
        "supervisor_ids": e.supervisor_ids,
        "supervisor": ", ".join(filter(None, (usuarios.get(i) for i in e.supervisor_ids))) or None,
        "atrasado": atrasado(e),
    }


def _ipss_pub(e: Expediente) -> bool:
    from ...services.crm_service import ipss_publicado
    return ipss_publicado(e)


def atrasado(e: Expediente) -> bool:
    from ...models.crm import AGING_DIAS
    d = _dias(e.etapa_desde)
    return bool(d is not None and d > AGING_DIAS and e.etapa != "PROCESO_FINALIZADO")


def _nombres_usuarios(db: Session) -> dict:
    return {u.id: u.nombre for u in db.query(User.id, User.nombre).all()}


# Lo que espera el front office en cada estado cuando no le toca a él (para "Mis distribuidores")
_ESPERA_FRONT = {
    "NO_INICIADO": "Mandar el mail de reunión inicial (Mails → Para aprobar)",
    "CONTACTADO": "Esperando que el DS responda la reunión inicial",
    "BAJADA_PENDIENTE": "Programar la reunión de bajada con el DS",
    "BAJADA_PROGRAMADA": "Reunión de bajada programada; después, que el DS mande la información",
    "IPSS_EN_PROCESO": "El back office trabaja en el informe preliminar",
    "IPSS_INFO_FALTANTE": "Pedirle al DS la información que falta",
    "IPSS_EN_SUPERVISION": "El IPSS está en supervisión",
    "IPSS_REPORTADO": "IPSS publicado; el back office arranca el informe final",
    "IF_EN_PROCESO": "El back office trabaja en el informe final",
    "IF_INFO_FALTANTE": "Pedirle al DS la información que falta",
    "IF_EN_SUPERVISION": "El informe final está en supervisión",
    "PENDIENTE_CIERRE": "Proponer la reunión de cierre al DS",
    "CIERRE_PROPUESTO": "Esperando que el DS confirme la reunión de cierre",
    "CIERRE_PROGRAMADO": "Reunión de cierre programada",
    "PENDIENTE_VALIDACION": "Esperando que el DS valide el informe",
    "IF_REPORTADO": "Informe final publicado",
    "MUESTREO_INICIADO": "Esperando los documentos de muestreo del DS",
    "MUESTREO_FINALIZADO": "Validar el muestreo y finalizar el proceso",
    "PROCESO_FINALIZADO": "Proceso finalizado",
}


@router.get("/mis-funciones")
def mis_funciones(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """En cuántos distribuidores (de todos los años) el usuario es front, back o supervisor: arma el menú."""
    from sqlalchemy import func, or_ as _or
    from ...models.expediente import ExpedienteEquipo
    filas = db.query(ExpedienteEquipo.funcion, func.count()).join(Expediente, Expediente.id == ExpedienteEquipo.expediente_id).filter(
        ExpedienteEquipo.user_id == u.id, _or(Expediente.es_prueba.is_(None), Expediente.es_prueba == False)  # noqa: E712
    ).group_by(ExpedienteEquipo.funcion).all()
    d = {"front": 0, "back": 0, "supervisor": 0}
    d.update({f: n for f, n in filas})
    return d


@router.get("/mis-distribuidores")
def mis_distribuidores(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Distribuidores donde el usuario es front office, con lo que le toca hacer, ordenados por urgencia."""
    from ...models.expediente import ExpedienteEquipo
    from ...models.mail import EmailMensaje
    from ...models.reunion import Reunion
    from ...core.permisos import filtrar_anio
    from ...services.flujo_service import acciones_disponibles, QUIEN
    ids = [r.expediente_id for r in db.query(ExpedienteEquipo.expediente_id).filter(
        ExpedienteEquipo.user_id == u.id, ExpedienteEquipo.funcion == "front")]
    exps = filtrar_anio(db.query(Expediente).filter(Expediente.id.in_(ids or [-1])), u).all()
    if not exps:
        return []
    eids = [e.id for e in exps]
    para_aprobar, ult_out, ult_in = {}, {}, {}
    for m in db.query(EmailMensaje.expediente_id, EmailMensaje.direccion, EmailMensaje.estado, EmailMensaje.fecha).filter(
            EmailMensaje.expediente_id.in_(eids)):
        if m.estado == "pendiente" and m.direccion == "out":
            para_aprobar[m.expediente_id] = para_aprobar.get(m.expediente_id, 0) + 1
        elif m.direccion == "out" and m.estado == "enviado" and m.fecha:
            ult_out[m.expediente_id] = max(ult_out.get(m.expediente_id, m.fecha), m.fecha)
        elif m.direccion == "in" and m.fecha:
            ult_in[m.expediente_id] = max(ult_in.get(m.expediente_id, m.fecha), m.fecha)
    from datetime import timedelta
    ahora = datetime.utcnow() - timedelta(hours=3)   # las reuniones se guardan en hora de Argentina
    reuniones = {}
    for r in db.query(Reunion).filter(Reunion.expediente_id.in_(eids), Reunion.inicio >= ahora).order_by(Reunion.inicio):
        reuniones.setdefault(r.expediente_id, {"tipo": r.tipo, "inicio": r.inicio.isoformat(), "link": r.link})
    out = []
    for e in exps:
        acciones = [a["accion"] for a in acciones_disponibles(e, u, db)
                    if not a.get("bloqueada") and "front" in QUIEN.get(a["accion"], ()) and a["accion"] != "mail_liquido"][:1]
        o, i = ult_out.get(e.id), ult_in.get(e.id)
        esperando = bool(o and (not i or o > i))
        dias_sin_respuesta = (datetime.utcnow() - o).days if esperando else None
        reu = reuniones.get(e.id)
        horas_reu = (datetime.fromisoformat(reu["inicio"]) - ahora).total_seconds() / 3600 if reu else None
        reu_pronto = horas_reu is not None and horas_reu < 48
        dias = _dias(e.etapa_desde) or 0
        urgencia = 0 if (acciones or para_aprobar.get(e.id)) else 1 if reu_pronto else \
            2 if (dias_sin_respuesta or 0) >= 3 else 3
        # Puntaje para ordenar (más alto = más urgente): lo que le toca hacer, una reunión que se viene,
        # el atraso en el estado y los días sin respuesta del DS
        puntaje = (1000 if urgencia == 0 else 0) + (max(0, 600 - horas_reu * 10) if reu_pronto else 0) \
            + min(dias, 90) * 5 + (200 if atrasado(e) else 0) \
            + ((100 + dias_sin_respuesta * 3) if (dias_sin_respuesta or 0) >= 3 else 0)
        out.append({
            "id": e.id, "nombre_distribuidor": e.nombre_distribuidor, "cuit_distribuidor": e.cuit_distribuidor,
            "anio_analisis": e.anio_analisis, "etapa": e.etapa, "etapa_nombre": ETAPA_NOMBRE.get(e.etapa or "", ""),
            "dias_en_etapa": _dias(e.etapa_desde), "atrasado": atrasado(e), "etapa_comentario": e.etapa_comentario,
            "acciones": acciones, "mails_para_aprobar": para_aprobar.get(e.id, 0),
            "proxima_reunion": reu, "esperando_respuesta": esperando, "dias_sin_respuesta": dias_sin_respuesta,
            "ultimo_mail_recibido": i.isoformat() if i else None,
            "en_que_esta": _ESPERA_FRONT.get(e.etapa or "", ""), "urgencia": urgencia, "puntaje": round(puntaje),
        })
    out.sort(key=lambda x: -x["puntaje"])
    return out


@router.get("/etapas")
def etapas():
    from ...models.crm import ETAPA_COLOR, COMENTARIO_OBLIGATORIO
    return [{"codigo": c, "nombre": n, "color": ETAPA_COLOR.get(c), "comentario_obligatorio": c in COMENTARIO_OBLIGATORIO}
            for c, n in ETAPAS]


@router.get("/expedientes")
def tablero(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    usuarios = _nombres_usuarios(db)
    from ...core.permisos import filtrar_anio
    exps = filtrar_anio(_expedientes_visibles(db, u), u).order_by(Expediente.updated_at.desc()).all()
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
    if rol(u) == "AUDITOR":
        from ...services.crm_service import ipss_publicado
        if data.etapa.startswith("IF_") and not ipss_publicado(exp):
            raise HTTPException(400, "El informe final empieza cuando el IPSS se publicó para Syngenta")
        if data.etapa.startswith("IPSS_") and ipss_publicado(exp):
            raise HTTPException(400, "El IPSS ya se publicó: se trabaja el informe final (IF)")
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
    """Usuarios que se pueden asignar al equipo de un DS (front, back o supervisor): equipo O&G y admin."""
    return [{"id": x.id, "nombre": x.nombre} for x in db.query(User).filter(User.is_active == True).all()  # noqa: E712
            if (x.role.value if hasattr(x.role, "value") else x.role) in ("AUDITOR", "ADMIN")]


class EquipoDS(BaseModel):
    front_office_ids: List[int] = []
    back_office_ids: List[int] = []
    supervisor_ids: List[int] = []


@router.put("/expedientes/{exp_id}/equipo")
def cambiar_equipo(exp_id: int, data: EquipoDS, db: Session = Depends(get_db),
                   u: User = Depends(get_current_user)):
    """El admin asigna el equipo del distribuidor: cualquier cantidad de front office, back office y supervisores."""
    from ...core.permisos import rol
    if rol(u) != "ADMIN":
        raise HTTPException(403, "El equipo del distribuidor lo asigna el admin")
    exp = _get_exp(exp_id, db, u)
    nuevos_sup = set(data.supervisor_ids) - set(exp.supervisor_ids)
    exp.asignar_equipo("front", data.front_office_ids)
    exp.asignar_equipo("back", data.back_office_ids)
    exp.asignar_equipo("supervisor", data.supervisor_ids)
    if nuevos_sup and exp.etapa in ("IPSS_EN_SUPERVISION", "IF_EN_SUPERVISION"):
        from ...services.aviso_service import avisar
        avisar(db, list(nuevos_sup), exp, f"Te asignaron la supervisión de {exp.nombre_distribuidor} "
                                          f"{exp.anio_analisis}, que está esperando supervisión.", u)
    db.commit()
    db.refresh(exp)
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
    if txt != exp.etapa_comentario:
        db.add(HistorialEtapa(expediente_id=exp.id, etapa_anterior=exp.etapa, etapa_nueva=exp.etapa, user_id=u.id,
                              nota=f"Comentario del estado: {txt}" if txt else "Se borró el comentario del estado"))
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
    from ...core.permisos import filtrar_anio
    exps = filtrar_anio(_expedientes_visibles(db, u), u).all()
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
def ejecutar_accion(exp_id: int, accion: str, data: AccionIn, request: Request, db: Session = Depends(get_db),
                    u: User = Depends(get_current_user)):
    from ...services import flujo_service as fl
    try:
        return fl.ejecutar(db, _get_exp(exp_id, db, u), accion, u, data.nota, data.mail,
                           link_dashboard=str(request.base_url).rstrip("/") + "/syngenta")
    except fl.FlujoError as e:
        raise HTTPException(400, str(e))


@router.get("/expedientes/{exp_id}/ipss/{paso}")
def ipss_congelado(exp_id: int, paso: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Resultado del Cruce de Base de Datos (1) o de la Tabla de Apertura (2) tal como se publicó en el IPSS."""
    exp = _get_exp(exp_id, db, u)
    ipss = exp.ipss if isinstance(exp.ipss, dict) else None
    if not ipss or str(paso) not in (ipss.get("pasos") or {}):
        raise HTTPException(404, "Este distribuidor no tiene IPSS publicado")
    return {"fecha": ipss.get("fecha"), "user": ipss.get("user"), "publicacion_id": ipss.get("publicacion_id"),
            "resultado": ipss["pasos"][str(paso)]}


@router.get("/revisiones")
def revisiones(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Bandeja del revisor: expedientes esperando revisión o el envío final a SYN."""
    if u.role.value not in ("AUDITOR", "ADMIN"):
        raise HTTPException(403, "Sin acceso")
    usuarios = _nombres_usuarios(db)
    from ...core.permisos import filtrar_anio
    q = filtrar_anio(db.query(Expediente).filter(
        Expediente.etapa.in_(["IPSS_EN_SUPERVISION", "IF_EN_SUPERVISION", "PENDIENTE_VALIDACION"])), u)
    if u.role.value != "ADMIN":   # cada uno ve lo que le toca: supervisión (supervisor) y validación (front office)
        from ...models.expediente import ExpedienteEquipo
        def con(funcion):
            return Expediente.id.in_(db.query(ExpedienteEquipo.expediente_id).filter(
                ExpedienteEquipo.user_id == u.id, ExpedienteEquipo.funcion == funcion))
        q = q.filter(((Expediente.etapa != "PENDIENTE_VALIDACION") & con("supervisor"))
                     | ((Expediente.etapa == "PENDIENTE_VALIDACION") & con("front")))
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


# ── Agenda: reuniones con los DS (se agendan al mandar el mail de programación) ──

@router.get("/reuniones")
def listar_reuniones(desde: Optional[str] = None, hasta: Optional[str] = None, expediente_id: Optional[int] = None,
                     db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...models.reunion import Reunion
    from ...core.permisos import filtrar_anio
    if u.role.value == "SYNGENTA":
        raise HTTPException(403, "Sin acceso")
    if expediente_id:   # las de un distribuidor (su ficha): sin filtro de año
        from .expedientes import _get_exp_acceso
        e = _get_exp_acceso(expediente_id, db, u)
        exps = {e.id: e}
    else:
        exps = {e.id: e for e in filtrar_anio(_expedientes_visibles(db, u), u).all()}
    q = db.query(Reunion).filter(Reunion.expediente_id.in_(list(exps) or [0]))
    if desde:
        q = q.filter(Reunion.inicio >= datetime.fromisoformat(desde))
    if hasta:
        q = q.filter(Reunion.inicio < datetime.fromisoformat(hasta))
    nombres = {x.id: x.nombre for x in db.query(User).all()}
    return [{"id": r.id, "expediente_id": r.expediente_id, "ds": exps[r.expediente_id].nombre_distribuidor,
             "anio": exps[r.expediente_id].anio_analisis, "tipo": r.tipo, "inicio": r.inicio.isoformat(),
             "duracion_min": r.duracion_min, "link": r.link, "creado_por": nombres.get(r.creado_por),
             "estado": ETAPA_NOMBRE.get(exps[r.expediente_id].etapa or "", "")}
            for r in q.order_by(Reunion.inicio).limit(2000).all()]


@router.delete("/reuniones/{rid}")
def borrar_reunion(rid: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Saca una reunión de la Agenda (ej. se reprogramó). No avisa al DS."""
    from ...models.reunion import Reunion
    from ...core.permisos import tiene_funcion
    r = db.get(Reunion, rid)
    if not r:
        raise HTTPException(404, "Reunión no encontrada")
    exp = db.get(Expediente, r.expediente_id)
    if not tiene_funcion(u, exp, "front", "back", "supervisor"):
        raise HTTPException(403, "La saca el equipo del distribuidor")
    db.delete(r)
    db.commit()
    return {"ok": True}
