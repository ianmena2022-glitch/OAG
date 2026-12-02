"""Botones del flujo del expediente que mueven la etapa del CRM (y mandan su mail).

| acción              | quién    | desde → hasta                                  | mail                       |
|---------------------|----------|------------------------------------------------|----------------------------|
| enviar_revision     | auditor  | 5 → 6 (primera etapa) / 8 → 9 (antes del final) | —                          |
| devolver            | revisor  | 6 → 5 / 9 → 8 (con observaciones)              | —                          |
| aprobar             | revisor  | 6 → 7 (manda apertura a SYN) / 9 → 10          | apertura a SYN (solo 6→7)  |
| pedir_cierre        | revisor  | 10 → 11                                        | pedido de reunión al DS    |
| enviar_informe_ds   | revisor  | 10-13 → 14 (Paso 5 completo)                   | informe final al DS        |
| enviar_informe_syn  | revisor  | 15 → 16                                        | informe final a SYN        |

El texto de cada mail sale de la plantilla de la etapa destino (Mails → Plantillas);
si no hay, se usa un texto base. Antes de enviar, el usuario ve el mail y puede
editarlo: confirmar es la aprobación.
"""
import os
from typing import Optional

from sqlalchemy.orm import Session

from ..models.crm import ETAPA_CODIGOS, ETAPAS
from ..models.expediente import Expediente, ResultadoPaso
from ..models.mail import EmailMensaje, PlantillaMail
from ..models.user import User
from . import mail_service as ms
from .crm_service import cambiar_etapa

ETAPA_NOMBRE = dict(ETAPAS)

TEXTO_BASE = {
    "APERTURA_A_SYN": ("Tabla de apertura - {{ds}} {{anio}}",
                       "Hola,\n\nles enviamos la tabla de apertura de {{ds}} (CUIT {{cuit}}) correspondiente a {{anio}}.\n\nSaludos,\n{{auditor}}",
                       "fijo"),
    "CIERRE_SOLICITADO": ("Reunión de cierre - Auditoría {{anio}} {{ds}}",
                          "Hola {{contacto}},\n\nterminamos la auditoría {{anio}} de {{ds}} y queremos coordinar la reunión de cierre. "
                          "¿Qué día y horario les queda bien?\n\nSaludos,\n{{auditor}}",
                          "ds"),
    "INFORME_A_DS": ("Informe final - Auditoría {{anio}} {{ds}}",
                     "Hola {{contacto}},\n\nles adjuntamos el informe final de la auditoría {{anio}} de {{ds}}. "
                     "Les pedimos que nos confirmen su aprobación respondiendo este mail.\n\nSaludos,\n{{auditor}}",
                     "ds"),
    "INFORME_A_SYN": ("Informe final - {{ds}} {{anio}}",
                      "Hola,\n\nles enviamos el informe final de la auditoría {{anio}} de {{ds}} (CUIT {{cuit}}), aprobado por el distribuidor.\n\nSaludos,\n{{auditor}}",
                      "fijo"),
}

ES_REVISOR = ("REVISOR", "ADMIN")


class FlujoError(ValueError):
    pass


def _es_de_permiso(e: Exception) -> bool:
    t = str(e)
    return t.startswith("Solo un revisor") or t.startswith("Esto lo hace") or t.startswith("No podés revisar")


def _idx(etapa: Optional[str]) -> int:
    return ETAPA_CODIGOS.index(etapa) if etapa in ETAPA_CODIGOS else -1


def _destino(accion: str, exp: Expediente) -> tuple[str, Optional[str]]:
    """(etapa destino, etapa cuyo mail se manda o None)."""
    e = exp.etapa
    pasos = set(exp.pasos_completados or [])
    if accion == "enviar_revision":
        if e == "EJECUCION_P1":
            if not {1, 2} <= pasos:
                raise FlujoError("Para mandar la primera etapa a revisión tienen que estar completos los Pasos 1 y 2")
            return "REVISION_P1", None
        if e == "EJECUCION_RESTO":
            if not {3, 4} <= pasos:
                raise FlujoError("Para mandar a revisión antes del informe final tienen que estar completos los Pasos 3 y 4")
            return "ENVIADO_REVISION", None
        raise FlujoError("El expediente no está en una etapa que se pueda mandar a revisión (5 u 8)")
    if accion == "devolver":
        if e == "REVISION_P1":
            return "EJECUCION_P1", None
        if e == "ENVIADO_REVISION":
            return "EJECUCION_RESTO", None
        raise FlujoError("El expediente no está en revisión")
    if accion == "aprobar":
        if e == "REVISION_P1":
            return "APERTURA_A_SYN", "APERTURA_A_SYN"
        if e == "ENVIADO_REVISION":
            return "REVISION_EJECUTADA", None
        raise FlujoError("El expediente no está en revisión")
    if accion == "pedir_cierre":
        if e != "REVISION_EJECUTADA":
            raise FlujoError("El pedido de reunión de cierre se manda después de la revisión final (etapa 10)")
        return "CIERRE_SOLICITADO", "CIERRE_SOLICITADO"
    if accion == "enviar_informe_ds":
        if 5 not in pasos:
            raise FlujoError("Primero hay que generar el informe (Paso 5)")
        if not (_idx("REVISION_EJECUTADA") <= _idx(e) <= _idx("CIERRE_REALIZADO")):
            raise FlujoError("El informe se manda al DS después de la revisión final y antes de su aprobación (etapas 10 a 13)")
        return "INFORME_A_DS", "INFORME_A_DS"
    if accion == "enviar_informe_syn":
        if e != "DS_APROBO":
            raise FlujoError("El informe final se manda a SYN cuando el DS ya lo aprobó (etapa 15)")
        return "INFORME_A_SYN", "INFORME_A_SYN"
    raise FlujoError("Acción desconocida")


DEL_REVISOR = ("devolver", "aprobar", "pedir_cierre", "enviar_informe_ds", "enviar_informe_syn")


def _permiso(accion: str, u: User, db: Session = None, exp: Expediente = None) -> None:
    """enviar_revision → el auditor del expediente (o el admin).
    El resto → revisor o admin; el revisor no actúa sobre expedientes propios."""
    from ..core.permisos import rol, es_miembro
    r = rol(u)
    if accion == "enviar_revision":
        if r not in ("AUDITOR", "ADMIN"):
            raise FlujoError("Esto lo hace el auditor del expediente")
        return
    if accion in DEL_REVISOR:
        if r not in ES_REVISOR:
            raise FlujoError("Solo un revisor puede hacer esto")
        if r == "REVISOR" and db is not None and exp is not None and es_miembro(db, u, exp):
            raise FlujoError("No podés revisar un expediente donde sos auditor o colaborador")


def acciones_disponibles(exp: Expediente, u: User, db: Session = None) -> list[dict]:
    out = []
    for accion in ("enviar_revision", "devolver", "aprobar", "pedir_cierre", "enviar_informe_ds", "enviar_informe_syn"):
        try:
            _permiso(accion, u, db, exp)
            destino, etapa_mail = _destino(accion, exp)
            out.append({"accion": accion, "destino": destino, "destino_nombre": ETAPA_NOMBRE[destino],
                        "manda_mail": bool(etapa_mail)})
        except FlujoError as e:
            # Se informa por qué no se puede todavía (solo las del rol del usuario)
            if not _es_de_permiso(e) and accion in ("enviar_revision", "enviar_informe_ds", "pedir_cierre"):
                out.append({"accion": accion, "bloqueada": str(e)})
    return out


def _adjuntos(db: Session, exp: Expediente, etapa_mail: str) -> list[tuple[str, bytes]]:
    if etapa_mail == "APERTURA_A_SYN":
        from ..api.routes.tablas import generar_excel
        return [generar_excel(db, exp, "p2_tabla_apertura")]
    if etapa_mail in ("INFORME_A_DS", "INFORME_A_SYN"):
        r = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp.id, ResultadoPaso.paso == 5,
                                           ResultadoPaso.subtipo == "informe").first()
        if not r or not r.archivo_path or not os.path.exists(r.archivo_path):
            raise FlujoError("No se encontró el archivo del informe del Paso 5: volvé a generarlo")
        with open(r.archivo_path, "rb") as f:
            return [(f"Informe final - {exp.nombre_distribuidor} {exp.anio_analisis}.xlsx", f.read())]
    return []


def borrador(db: Session, exp: Expediente, etapa_mail: str, u: User) -> dict:
    """Mail armado (para mostrarlo antes de enviar)."""
    pl = db.query(PlantillaMail).filter(PlantillaMail.etapa == etapa_mail, PlantillaMail.activa == True).first()  # noqa: E712
    v = ms.variables(db, exp, u.id)
    if pl:
        asunto, cuerpo, dest, para_fijo, cc = pl.asunto, pl.cuerpo, pl.destinatario, pl.para_fijo, pl.cc
    else:
        asunto, cuerpo, dest = TEXTO_BASE[etapa_mail]
        para_fijo, cc = "", ""
    para = ", ".join(ms.emails_ds(db, exp.distribuidor_id)) if dest == "ds" else (para_fijo or "")
    casilla = ms.casilla_para(db, exp, u.id)
    return {"para": para, "cc": cc or "", "asunto": ms.con_referencia(ms.render(asunto, v), exp.id),
            "cuerpo": ms.render(cuerpo, v) + (("\n\n" + casilla.firma) if casilla and casilla.firma else ""),
            "de": casilla.email if casilla else None, "plantilla": pl.nombre if pl else None,
            "adjuntos": [n for n, _ in _adjuntos(db, exp, etapa_mail)]}


def previsualizar(db: Session, exp: Expediente, accion: str, u: User) -> dict:
    _permiso(accion, u, db, exp)
    destino, etapa_mail = _destino(accion, exp)
    out = {"accion": accion, "destino": destino, "destino_nombre": ETAPA_NOMBRE[destino], "mail": None}
    if etapa_mail:
        out["mail"] = borrador(db, exp, etapa_mail, u)
    return out


def ejecutar(db: Session, exp: Expediente, accion: str, u: User, nota: Optional[str] = None,
             mail: Optional[dict] = None) -> dict:
    _permiso(accion, u, db, exp)
    destino, etapa_mail = _destino(accion, exp)
    if accion == "devolver" and not (nota or "").strip():
        raise FlujoError("Escribí las observaciones para el auditor")
    enviado = None
    if etapa_mail:
        base = borrador(db, exp, etapa_mail, u)
        datos = {**base, **{k: v for k, v in (mail or {}).items() if v is not None}}
        casilla = ms.casilla_para(db, exp, u.id)
        if not casilla:
            raise FlujoError("No hay casillas de mail configuradas (Administración → Casillas de mail)")
        if not ms.emails_de(datos.get("para", "")):
            raise FlujoError("Falta el destinatario del mail")
        m = EmailMensaje(direccion="out", estado="pendiente", expediente_id=exp.id, distribuidor_id=exp.distribuidor_id,
                         casilla_id=casilla.id, de=casilla.email, para=datos["para"], cc=datos.get("cc") or "",
                         asunto=datos["asunto"], cuerpo=datos["cuerpo"], etapa=destino, user_id=u.id,
                         adjuntos=[{"nombre": n, "size": None, "drive_id": None} for n in base["adjuntos"]])
        db.add(m)
        db.flush()
        try:
            ms.enviar(db, m, _adjuntos(db, exp, etapa_mail))
        except Exception as e:
            db.rollback()
            raise FlujoError(f"No se pudo enviar el mail: {e}")
        enviado = m.para
    nota_hist = nota or (f"Mail enviado a {enviado}" if enviado else None)
    cambiar_etapa(db, exp, destino, u.id, nota_hist, armar_borrador=False)
    db.commit()
    return {"ok": True, "etapa": destino, "etapa_nombre": ETAPA_NOMBRE[destino], "mail_enviado_a": enviado}
