"""Lógica del CRM: vínculo expediente↔distribuidor y cambios de etapa."""
from datetime import datetime
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.expediente import Expediente
from ..core.pasos import nombre_paso
from ..models.crm import (
    Distribuidor, HistorialEtapa, ETAPA_CODIGOS, ETAPA_INICIAL, ETAPAS_VIEJAS, ETAPAS_PARTIDAS, ETAPAS_IPSS,
    normalizar_cuit,
)


def ipss_publicado(exp: Expediente) -> bool:
    """El IPSS ya se publicó a Syngenta: de acá en más se trabaja el informe final.
    (Los DS del circuito anterior que ya tenían aprobada la primera revisión cuentan como publicados.)"""
    if getattr(exp, "ipss", None):
        return True
    return bool(exp.revision1_aprobada) and exp.etapa not in ETAPAS_IPSS


def obtener_o_crear_distribuidor(db: Session, nombre: str, cuit: str) -> Distribuidor | None:
    c = normalizar_cuit(cuit)
    if not c:
        return None
    ds = db.query(Distribuidor).filter(Distribuidor.cuit == c).first()
    if not ds:
        ds = Distribuidor(nombre=(nombre or "").strip() or c, cuit=c)
        db.add(ds)
        db.flush()
    return ds


def vincular_expediente(db: Session, exp: Expediente) -> None:
    """Asocia el expediente a su DS (por CUIT) y le pone etapa inicial si no tiene."""
    ds = obtener_o_crear_distribuidor(db, exp.nombre_distribuidor, exp.cuit_distribuidor)
    if ds:
        exp.distribuidor_id = ds.id
    if exp.etapa in ETAPAS_PARTIDAS:    # en proceso / info faltante / supervisión → IPSS o IF
        exp.etapa = ETAPAS_PARTIDAS[exp.etapa][1 if exp.revision1_aprobada else 0]
    if exp.etapa in ETAPAS_VIEJAS:      # estados del circuito anterior → los nuevos
        nueva, r1 = ETAPAS_VIEJAS[exp.etapa]
        exp.etapa = nueva
        exp.revision1_aprobada = bool(exp.revision1_aprobada or r1)
    if not exp.etapa or exp.etapa not in ETAPA_CODIGOS:
        exp.etapa = _etapa_segun_pasos(exp)
        exp.etapa_desde = exp.updated_at or exp.created_at or datetime.utcnow()


def _etapa_segun_pasos(exp: Expediente) -> str:
    if not exp.pasos_completados:
        return ETAPA_INICIAL
    return "IF_EN_PROCESO" if ipss_publicado(exp) else "IPSS_EN_PROCESO"


def cambiar_etapa(db: Session, exp: Expediente, etapa: str, user_id: int | None, nota: str | None = None,
                  armar_borrador: bool = True, comentario: str | None = None) -> bool:
    if etapa not in ETAPA_CODIGOS:
        raise ValueError(f"Etapa inválida: {etapa}")
    if exp.etapa == etapa:
        return False
    # El comentario del estado queda en el historial (después se puede cambiar, pero no se pierde)
    com = (comentario or "").strip()
    if com and com not in (nota or ""):
        nota = (f"{nota}\n" if nota else "") + f"Comentario: {com}"
    db.add(HistorialEtapa(
        expediente_id=exp.id, etapa_anterior=exp.etapa, etapa_nueva=etapa,
        user_id=user_id, nota=nota,
    ))
    exp.etapa = etapa
    exp.etapa_desde = datetime.utcnow()
    exp.etapa_comentario = (comentario or "").strip() or None
    # Si la etapa nueva tiene plantilla de mail, queda el borrador para aprobar
    # (salvo que la acción que cambió la etapa ya haya mandado su mail). Las
    # plantillas de ETAPAS_POR_MAIL son el mail que lleva a ese estado: se
    # arman al entrar al estado previo (MAIL_AL_ENTRAR), no al llegar.
    from ..models.crm import ETAPAS_POR_MAIL, MAIL_AL_ENTRAR
    plantilla = MAIL_AL_ENTRAR.get(etapa) or (None if etapa in ETAPAS_POR_MAIL else etapa)
    if not armar_borrador or not plantilla:
        return True
    try:
        from .mail_service import borrador_por_etapa
        borrador_por_etapa(db, exp, user_id, etapa=plantilla)
    except Exception as e:
        print(f"[mail] no se pudo armar el borrador de la etapa {etapa}: {e}")
    return True


def avanzar_a(db: Session, exp: Expediente, etapa: str, nota: str, user_id: int | None = None,
              armar_borrador: bool = True) -> bool:
    """Avance automático: solo si el expediente está en una etapa ANTERIOR.
    Nunca retrocede ni repite."""
    actual = exp.etapa if exp.etapa in ETAPA_CODIGOS else ETAPA_INICIAL
    if ETAPA_CODIGOS.index(actual) < ETAPA_CODIGOS.index(etapa):
        return cambiar_etapa(db, exp, etapa, user_id, nota, armar_borrador=armar_borrador)
    return False


def info_recibida(db: Session, exp: Expediente, detalle: str, actor_id: int | None = None) -> None:
    """Planilla de estados: la información del DS que llega al Drive (subida o adjunto de un
    mail) avisa al back office asignado y, si el DS todavía no arrancó, lo pasa a "IPSS - En proceso"."""
    if getattr(exp, "es_prueba", False):
        return
    try:
        if exp.etapa in ("NO_INICIADO", "CONTACTADO", "BAJADA_PENDIENTE", "BAJADA_PROGRAMADA"):
            cambiar_etapa(db, exp, "IPSS_EN_PROCESO", actor_id,
                          f"Automático: se recibió información del DS en el Drive ({detalle})", armar_borrador=False)
        from .aviso_service import avisar
        from ..models.user import User
        actor = db.get(User, actor_id) if actor_id else None
        avisar(db, list(exp.back_office_ids or [exp.user_id]), exp,
               f"Llegó información de {exp.nombre_distribuidor} {exp.anio_analisis} al Drive: {detalle}", actor)
    except Exception as e:
        print(f"[crm] info recibida: {e}")


# Al EJECUTAR cualquier paso: "En proceso"
ETAPA_AL_EJECUTAR = {p: "EN_PROCESO" for p in (1, 2, 3, 4, 5)}


def _etapa_al_ejecutar(exp: Expediente) -> str:
    """Ejecutar un paso pone el DS en proceso: del IPSS mientras no se publicó,
    del informe final después (el IPSS reportado pasa solo a "IF - En proceso")."""
    return "IF_EN_PROCESO" if ipss_publicado(exp) else "IPSS_EN_PROCESO"


def avance_al_ejecutar(db: Session, exp: Expediente, paso: int, user_id: int | None) -> None:
    etapa = _etapa_al_ejecutar(exp) if paso in ETAPA_AL_EJECUTAR else None
    if etapa:
        avanzar_a(db, exp, etapa, f"Automático: se ejecutó el {nombre_paso(paso)}", user_id)
        db.commit()


def avance_automatico_por_paso(db: Session, exp: Expediente) -> None:
    """Respaldo: si un paso quedó completo, la etapa no puede estar antes que la
    que le corresponde por haberlo ejecutado."""
    p = exp.pasos_completados or []
    for paso in sorted(p, reverse=True):
        if paso in ETAPA_AL_EJECUTAR:
            avanzar_a(db, exp, _etapa_al_ejecutar(exp), "Automático: se completó un paso de la auditoría")
            break


def sincronizar_distribuidores() -> None:
    """Al arrancar: vincula expedientes viejos que todavía no tienen DS/etapa."""
    db = SessionLocal()
    try:
        pendientes = db.query(Expediente).filter(
            (Expediente.distribuidor_id.is_(None)) | (Expediente.etapa.is_(None))
            | (Expediente.etapa.notin_(ETAPA_CODIGOS))
        ).all()
        for exp in pendientes:
            vincular_expediente(db, exp)
        # Plantillas de mail atadas a etapas del circuito anterior
        from ..models.mail import PlantillaMail
        from ..models.crm import PLANTILLAS_VIEJAS
        for pl in db.query(PlantillaMail).filter(PlantillaMail.etapa.in_(list(PLANTILLAS_VIEJAS) + list(ETAPAS_VIEJAS))).all():
            pl.etapa = PLANTILLAS_VIEJAS.get(pl.etapa) or ETAPAS_VIEJAS[pl.etapa][0]
        db.commit()
        if pendientes:
            print(f"[crm] {len(pendientes)} expedientes vinculados a distribuidores")
    except Exception as e:
        db.rollback()
        print(f"[crm] sincronización falló: {e}")
    finally:
        db.close()
