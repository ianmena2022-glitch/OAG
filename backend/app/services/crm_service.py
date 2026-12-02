"""Lógica del CRM: vínculo expediente↔distribuidor y cambios de etapa."""
from datetime import datetime
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.expediente import Expediente
from ..models.crm import (
    Distribuidor, HistorialEtapa, ETAPA_CODIGOS, ETAPA_INICIAL, normalizar_cuit,
)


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
    if not exp.etapa or exp.etapa not in ETAPA_CODIGOS:
        exp.etapa = _etapa_segun_pasos(exp)
        exp.etapa_desde = exp.updated_at or exp.created_at or datetime.utcnow()


def _etapa_segun_pasos(exp: Expediente) -> str:
    p = exp.pasos_completados or []
    if any(x > 2 for x in p):
        return "EJECUCION_RESTO"
    return "EJECUCION_P1" if p else ETAPA_INICIAL


def cambiar_etapa(db: Session, exp: Expediente, etapa: str, user_id: int | None, nota: str | None = None) -> bool:
    if etapa not in ETAPA_CODIGOS:
        raise ValueError(f"Etapa inválida: {etapa}")
    if exp.etapa == etapa:
        return False
    db.add(HistorialEtapa(
        expediente_id=exp.id, etapa_anterior=exp.etapa, etapa_nueva=etapa,
        user_id=user_id, nota=nota,
    ))
    exp.etapa = etapa
    exp.etapa_desde = datetime.utcnow()
    # Si la etapa nueva tiene plantilla de mail, queda el borrador para aprobar
    try:
        from .mail_service import borrador_por_etapa
        borrador_por_etapa(db, exp, user_id)
    except Exception as e:
        print(f"[mail] no se pudo armar el borrador de la etapa {etapa}: {e}")
    return True


def avance_automatico_por_paso(db: Session, exp: Expediente) -> None:
    """Al completar un paso la etapa avanza sola hasta la que corresponde
    (paso 1-2 → etapa 5, paso 3+ → etapa 8). Nunca retrocede etapas."""
    actual = exp.etapa if exp.etapa in ETAPA_CODIGOS else ETAPA_INICIAL
    objetivo = _etapa_segun_pasos(exp)
    if ETAPA_CODIGOS.index(actual) < ETAPA_CODIGOS.index(objetivo):
        cambiar_etapa(db, exp, objetivo, None, "Automático: se completó un paso de la auditoría")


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
        db.commit()
        if pendientes:
            print(f"[crm] {len(pendientes)} expedientes vinculados a distribuidores")
    except Exception as e:
        db.rollback()
        print(f"[crm] sincronización falló: {e}")
    finally:
        db.close()
