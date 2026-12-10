"""Botones del flujo del expediente que mueven el estado del CRM (y mandan su mail).

Estados: 1 contactado · 2 bajada programada · 3 bajada pendiente · 4 en proceso ·
5 en supervisión · 6 pendiente reunión de cierre · 7 pendiente de validación ·
8 reportado. La primera revisión aprobada (Cruce de Base de Datos y Análisis Producto Ventas) se guarda en
Expediente.revision1_aprobada: habilita el Cruce CRM y el Informe Ejecutivo.

| acción              | quién    | estado                                   | mail                      |
|---------------------|----------|------------------------------------------|---------------------------|
| enviar_revision     | auditor  | en proceso → en supervisión              | —                         |
| devolver            | revisor  | en supervisión → en proceso              | —                         |
| aprobar (1ª, P1-2)  | revisor  | en supervisión → en proceso (+ habilita) | tabla de apertura a SYN   |
| aprobar (final)     | revisor  | en supervisión → pendiente cierre        | —                         |
| pedir_cierre        | revisor  | pendiente cierre (se queda)              | pedido de reunión al DS   |
| enviar_informe_ds   | revisor  | pendiente cierre → pendiente validación  | informe y certificación   |
| (publicar informe final en el dashboard de Syngenta) → reportado — ver api/routes/portal.py |

El texto de cada mail sale de su plantilla (Mails → Plantillas, "botón: …");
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
    "MAIL_APERTURA_SYN": ("Tabla de apertura - {{ds}} {{anio}}",
                       "Hola,\n\nles enviamos la tabla de apertura de {{ds}} (CUIT {{cuit}}) correspondiente a {{anio}}.\n\nSaludos,\n{{auditor}}",
                       "fijo"),
    "MAIL_CIERRE": ("Reunión de cierre - Auditoría {{anio}} {{ds}}",
                          "Hola {{contacto}},\n\nterminamos la auditoría {{anio}} de {{ds}} y queremos coordinar la reunión de cierre. "
                          "¿Qué día y horario les queda bien?\n\nSaludos,\n{{auditor}}",
                          "ds"),
    "MAIL_INFORME_DS": ("Informe final - Auditoría {{anio}} {{ds}}",
                     "Hola {{contacto}},\n\nles adjuntamos el informe final de la auditoría {{anio}} de {{ds}}. "
                     "Les pedimos que nos confirmen su aprobación respondiendo este mail.\n\nSaludos,\n{{auditor}}",
                     "ds"),
    # Aviso a la línea de reporte de Syngenta cuando se publica algo en su dashboard
    "MAIL_INFORME_SYN": ("{{ds}} {{anio}}: {{titulo_publicacion}}",
                      "Hola,\n\npublicamos en el dashboard de Syngenta una novedad de la auditoría {{anio}} de {{ds}} "
                      "(CUIT {{cuit}}): {{titulo_publicacion}}.\n\n{{detalle_publicacion}}\n\n"
                      "La pueden ver y descargar en {{link_dashboard}}\n\nSaludos,\n{{auditor}}",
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
    """(estado destino, mail que se manda o None)."""
    e = exp.etapa
    pasos = set(exp.pasos_completados or [])
    primera = not exp.revision1_aprobada
    if accion == "enviar_revision":
        if e not in ("EN_PROCESO", "INFO_FALTANTE"):
            raise FlujoError("Se manda a revisión desde \"En proceso\"")
        if primera and not {1, 2, 7} <= pasos:
            raise FlujoError("Para mandar la primera etapa a revisión tienen que estar completos el Cruce de Base de Datos, "
                             "la Tabla de Apertura y el Análisis Producto Ventas")
        if not primera and 3 not in pasos:
            raise FlujoError("Para mandar a revisión antes del informe final tiene que estar completo el Cruce CRM")
        return "EN_SUPERVISION", None
    if accion == "devolver":
        if e != "EN_SUPERVISION":
            raise FlujoError("El distribuidor no está en supervisión")
        return "EN_PROCESO", None
    if accion == "aprobar":
        if e != "EN_SUPERVISION":
            raise FlujoError("El distribuidor no está en supervisión")
        return ("EN_PROCESO", "MAIL_APERTURA_SYN") if primera else ("PENDIENTE_CIERRE", None)
    if accion == "pedir_cierre":
        if e not in ("PENDIENTE_CIERRE", "CIERRE_PROGRAMADO"):
            raise FlujoError("El mail de reunión de cierre se manda con el distribuidor en \"Pendiente reunión de cierre\"")
        return "CIERRE_PROGRAMADO", "MAIL_CIERRE"
    if accion == "enviar_informe_ds":
        if 5 not in pasos:
            raise FlujoError("Primero hay que generar el informe (Informe Ejecutivo)")
        if e not in ("PENDIENTE_CIERRE", "CIERRE_PROGRAMADO"):
            raise FlujoError("El informe se manda al DS después de la revisión final (estado \"Pendiente reunión de cierre\")")
        return "PENDIENTE_VALIDACION", "MAIL_INFORME_DS"
    raise FlujoError("Acción desconocida")


DEL_REVISOR = ("devolver", "aprobar", "pedir_cierre", "enviar_informe_ds")


def _permiso(accion: str, u: User, db: Session = None, exp: Expediente = None) -> None:
    """enviar_revision → el auditor del expediente (o el admin).
    El resto → revisor o admin; el revisor no actúa sobre expedientes propios."""
    from ..core.permisos import rol, es_miembro
    r = rol(u)
    if accion == "enviar_revision":
        if r not in ("AUDITOR", "ADMIN"):
            raise FlujoError("Esto lo hace el auditor del distribuidor")
        return
    if accion in DEL_REVISOR:
        if r not in ES_REVISOR:
            raise FlujoError("Solo un revisor puede hacer esto")
        if r == "REVISOR" and db is not None and exp is not None and es_miembro(db, u, exp):
            raise FlujoError("No podés revisar un distribuidor donde sos auditor o colaborador")
        if r == "REVISOR" and exp is not None and exp.supervisor_id and exp.supervisor_id != u.id:
            sup = db.get(User, exp.supervisor_id) if db is not None else None
            raise FlujoError(f"Lo revisa el supervisor asignado{' (' + sup.nombre + ')' if sup else ''}")


def acciones_disponibles(exp: Expediente, u: User, db: Session = None) -> list[dict]:
    out = []
    for accion in ("enviar_revision", "devolver", "aprobar", "pedir_cierre", "enviar_informe_ds"):
        try:
            _permiso(accion, u, db, exp)
            destino, etapa_mail = _destino(accion, exp)
            out.append({"accion": accion, "destino": destino, "destino_nombre": ETAPA_NOMBRE[destino],
                        "manda_mail": bool(etapa_mail), "primera_revision": not exp.revision1_aprobada})
        except FlujoError as e:
            # Se informa por qué no se puede todavía (solo las del rol del usuario)
            if not _es_de_permiso(e) and accion in ("enviar_revision", "enviar_informe_ds", "pedir_cierre"):
                out.append({"accion": accion, "bloqueada": str(e)})
    return out


def _adjuntos(db: Session, exp: Expediente, etapa_mail: str) -> list[tuple[str, bytes]]:
    if etapa_mail == "MAIL_APERTURA_SYN":
        from ..api.routes.tablas import generar_excel
        return [generar_excel(db, exp, "p2_tabla_apertura")]
    if etapa_mail == "MAIL_INFORME_DS":
        r = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp.id, ResultadoPaso.paso == 5,
                                           ResultadoPaso.subtipo == "informe").first()
        if not r or not r.archivo_path or not os.path.exists(r.archivo_path):
            raise FlujoError("No se encontró el archivo del informe del Informe Ejecutivo: volvé a generarlo")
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
    out = {"accion": accion, "destino": destino, "destino_nombre": ETAPA_NOMBRE[destino], "mail": None,
           "primera_revision": not exp.revision1_aprobada}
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
    if accion == "aprobar" and not exp.revision1_aprobada:
        exp.revision1_aprobada = True     # primera revisión: habilita el Cruce CRM y el Informe Ejecutivo
        nota_hist = "Primera revisión aprobada (Cruce de Base de Datos, Tabla de Apertura y Análisis Producto Ventas)" + (f". {nota_hist}" if nota_hist else "")
    if not cambiar_etapa(db, exp, destino, u.id, nota_hist, armar_borrador=False) and nota_hist:
        # Mismo estado (ej. pedido de cierre): igual queda registrado en el historial
        from ..models.crm import HistorialEtapa
        db.add(HistorialEtapa(expediente_id=exp.id, etapa_anterior=exp.etapa, etapa_nueva=destino,
                              user_id=u.id, nota=nota_hist))
    # Avisos (plataforma + mail): al supervisor cuando le llega, al auditor cuando vuelve o se aprueba
    try:
        from .aviso_service import avisar, destinatarios_revision
        ds = f"{exp.nombre_distribuidor} {exp.anio_analisis}"
        if accion == "enviar_revision":
            avisar(db, destinatarios_revision(db, exp), exp, f"{u.nombre} mandó {ds} a supervisión.", u)
        elif accion == "devolver":
            avisar(db, [exp.user_id], exp, f"Supervisión devolvió {ds}: {nota}", u)
        elif accion == "aprobar":
            avisar(db, [exp.user_id], exp, f"Supervisión aprobó {ds}. Nuevo estado: {ETAPA_NOMBRE[destino]}.", u)
    except Exception as e:
        print(f"[aviso] {e}")
    db.commit()
    return {"ok": True, "etapa": destino, "etapa_nombre": ETAPA_NOMBRE[destino], "mail_enviado_a": enviado,
            "revision1_aprobada": bool(exp.revision1_aprobada)}
