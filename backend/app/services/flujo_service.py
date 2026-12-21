"""Botones del flujo del expediente que mueven el estado del CRM (y mandan su mail).

Circuito (planilla "STATUS PROCESO" de O&G): primero el IPSS (Cruce de Base de
Datos + Tabla de Apertura), que se supervisa y se publica a Syngenta; después se
rehacen los pasos hasta el informe final (IF), que se supervisa, se cierra con
el DS y se publica; por último el muestreo.

| acción              | quién (en el DS) | estado                                          | mail                    |
|---------------------|------------------|-------------------------------------------------|-------------------------|
| enviar_revision     | back office      | IPSS/IF en proceso → IPSS/IF en supervisión     | —                       |
| devolver            | supervisor       | en supervisión → en proceso (del mismo informe) | —                       |
| aprobar (IPSS)      | supervisor       | IPSS en supervisión → IPSS reportado (lo publica)| aviso a Syngenta        |
| aprobar (IF)        | supervisor       | IF en supervisión → pendiente reunión de cierre | —                       |
| pedir_cierre        | front office     | → reunión de cierre propuesta                   | propuesta de reunión    |
| programar_cierre    | front office     | → reunión de cierre programada                  | confirmación de reunión |
| enviar_informe_ds   | front office     | → pendiente de validación                       | informe y certificación |
| (publicar informe final en el dashboard de Syngenta: front office) → IF reportado — ver api/routes/portal.py |
| iniciar_muestreo    | front office     | IF reportado → muestreo iniciado                | mail std de muestreo    |
| finalizar_muestreo  | front o back     | muestreo iniciado → muestreo finalizado         | —                       |
| validar_muestreo    | front o back     | muestreo finalizado → proceso finalizado        | —                       |

El admin asigna el front office, el back office y el supervisor de cada
distribuidor, y puede hacer todas las acciones.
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

from .modelos_mail import MODELOS as _MODELOS

TEXTO_BASE = {
    **{k: (_MODELOS[k][1], _MODELOS[k][2], "ds") for k in ("MAIL_MUESTREO", "MAIL_CIERRE", "MAIL_CIERRE_PROGRAMADO", "MAIL_INFORME_DS", "MAIL_LIQUIDO")},
    # Aviso a la línea de reporte de Syngenta cuando se publica algo en su dashboard
    "MAIL_INFORME_SYN": ("{{ds}} {{anio}}: {{titulo_publicacion}}",
                      "Hola,\n\npublicamos en el dashboard de Syngenta una novedad de la auditoría {{anio}} de {{ds}} "
                      "(CUIT {{cuit}}): {{titulo_publicacion}}.\n\n{{detalle_publicacion}}\n\n"
                      "La pueden ver y descargar en {{link_dashboard}}\n\nSaludos,\n{{auditor}}",
                      "fijo"),
}



_CIERRE = ("PENDIENTE_CIERRE", "CIERRE_PROPUESTO", "CIERRE_PROGRAMADO")
_DESPUES_SUPERVISION_IF = ("PENDIENTE_CIERRE", "CIERRE_PROPUESTO", "CIERRE_PROGRAMADO", "PENDIENTE_VALIDACION", "IF_REPORTADO",
                           "MUESTREO_INICIADO", "MUESTREO_FINALIZADO", "PROCESO_FINALIZADO")


class FlujoError(ValueError):
    pass


def _es_de_permiso(e: Exception) -> bool:
    return str(e).startswith("Esto lo hace")


def _idx(etapa: Optional[str]) -> int:
    return ETAPA_CODIGOS.index(etapa) if etapa in ETAPA_CODIGOS else -1


def _destino(accion: str, exp: Expediente) -> tuple[str, Optional[str]]:
    """(estado destino, mail que se manda o None)."""
    from .crm_service import ipss_publicado
    e = exp.etapa
    pasos = set(exp.pasos_completados or [])
    final = ipss_publicado(exp)          # False: se trabaja el IPSS · True: el informe final
    if accion == "enviar_revision":
        if not final:
            if e not in ("IPSS_EN_PROCESO", "IPSS_INFO_FALTANTE"):
                raise FlujoError("El IPSS se manda a supervisión desde \"IPSS - En proceso\"")
            if not {1, 2} <= pasos:
                raise FlujoError("Para mandar el IPSS a supervisión tienen que estar completos el Cruce de Base de Datos "
                                 "y la Tabla de Apertura")
            return "IPSS_EN_SUPERVISION", None
        if e not in ("IF_EN_PROCESO", "IF_INFO_FALTANTE"):
            raise FlujoError("El informe final se manda a supervisión desde \"IF - En proceso\"")
        if not {1, 2, 3, 4} <= pasos:
            raise FlujoError("Para mandar el informe final a supervisión tienen que estar completos el Cruce de Base de "
                             "Datos, la Tabla de Apertura, el Análisis Producto Ventas y el Cruce CRM")
        return "IF_EN_SUPERVISION", None
    if accion == "devolver":
        if e == "IPSS_EN_SUPERVISION":
            return "IPSS_EN_PROCESO", None
        if e == "IF_EN_SUPERVISION":
            return "IF_EN_PROCESO", None
        raise FlujoError("El distribuidor no está en supervisión")
    if accion == "aprobar":
        if e == "IPSS_EN_SUPERVISION":
            return "IPSS_REPORTADO", None      # el supervisor aprueba y publica el IPSS
        if e == "IF_EN_SUPERVISION":
            return "PENDIENTE_CIERRE", None
        raise FlujoError("El distribuidor no está en supervisión")
    if accion == "pedir_cierre":
        if e not in ("PENDIENTE_CIERRE", "CIERRE_PROPUESTO"):
            raise FlujoError("La propuesta de reunión de cierre se manda con el distribuidor en \"Pendiente reunión de cierre\"")
        return "CIERRE_PROPUESTO", "MAIL_CIERRE"
    if accion == "programar_cierre":
        if e not in _CIERRE:
            raise FlujoError("La reunión de cierre se confirma después de la supervisión del informe final")
        return "CIERRE_PROGRAMADO", "MAIL_CIERRE_PROGRAMADO"
    if accion == "enviar_informe_ds":
        if 5 not in pasos:
            raise FlujoError("Primero hay que generar el informe (Informe Ejecutivo)")
        if e not in _CIERRE:
            raise FlujoError("El informe se manda al DS después de la supervisión del informe final (estado \"Pendiente reunión de cierre\")")
        return "PENDIENTE_VALIDACION", "MAIL_INFORME_DS"
    if accion == "mail_liquido":
        # Consulta formal de líquido producto: cuando haga falta, sin cambiar el estado
        if e == "NO_INICIADO" or e in _DESPUES_SUPERVISION_IF:
            raise FlujoError("El mail de líquido producto se manda durante el IPSS o el informe final")
        return e, "MAIL_LIQUIDO"
    if accion == "iniciar_muestreo":
        if e != "IF_REPORTADO":
            raise FlujoError("El muestreo se inicia con el informe final reportado")
        return "MUESTREO_INICIADO", "MAIL_MUESTREO"
    if accion == "finalizar_muestreo":
        if e != "MUESTREO_INICIADO":
            raise FlujoError("El muestreo no está iniciado")
        return "MUESTREO_FINALIZADO", None
    if accion == "validar_muestreo":
        if e != "MUESTREO_FINALIZADO":
            raise FlujoError("Primero se marca el muestreo como finalizado (se recibieron los documentos)")
        return "PROCESO_FINALIZADO", None
    raise FlujoError("Acción desconocida")


# Quién hace cada acción, según su función en el distribuidor (el admin, todas)
QUIEN = {
    "enviar_revision": ("back",),
    "devolver": ("supervisor",), "aprobar": ("supervisor",),
    "mail_liquido": ("front",), "pedir_cierre": ("front",), "programar_cierre": ("front",), "enviar_informe_ds": ("front",), "iniciar_muestreo": ("front",),
    "finalizar_muestreo": ("front", "back"), "validar_muestreo": ("front", "back"),
}
NOMBRE_FUNCION = {"front": "el front office", "back": "el back office", "supervisor": "el supervisor"}
ACCIONES = ("enviar_revision", "devolver", "aprobar", "mail_liquido", "pedir_cierre", "programar_cierre", "enviar_informe_ds",
            "iniciar_muestreo", "finalizar_muestreo", "validar_muestreo")


def _permiso(accion: str, u: User, db: Session = None, exp: Expediente = None) -> None:
    from ..core.permisos import tiene_funcion
    funcs = QUIEN.get(accion, ())
    if exp is None or tiene_funcion(u, exp, *funcs):
        return
    if "supervisor" in funcs and not exp.supervisor_ids:
        raise FlujoError("Esto lo hace el supervisor del distribuidor: el admin tiene que asignarlo")
    raise FlujoError("Esto lo hace " + " o ".join(NOMBRE_FUNCION[f] for f in funcs) + " del distribuidor")


def acciones_disponibles(exp: Expediente, u: User, db: Session = None) -> list[dict]:
    out = []
    from .crm_service import ipss_publicado
    for accion in ACCIONES:
        try:
            _permiso(accion, u, db, exp)
            destino, etapa_mail = _destino(accion, exp)
            out.append({"accion": accion, "destino": destino, "destino_nombre": ETAPA_NOMBRE[destino],
                        "manda_mail": bool(etapa_mail), "primera_revision": not ipss_publicado(exp)})
        except FlujoError as e:
            # Se informa por qué no se puede todavía (solo las del rol del usuario)
            avisa = (accion == "enviar_revision" and exp.etapa not in ("IPSS_REPORTADO",) + _DESPUES_SUPERVISION_IF) or \
                (accion in ("enviar_informe_ds", "pedir_cierre", "programar_cierre") and exp.etapa in _CIERRE)
            if not _es_de_permiso(e) and avisa:
                out.append({"accion": accion, "bloqueada": str(e), "primera_revision": not ipss_publicado(exp)})
    return out


def _adjuntos(db: Session, exp: Expediente, etapa_mail: str) -> list[tuple[str, bytes]]:
    if etapa_mail == "MAIL_MUESTREO":
        from ..api.routes.tablas import generar_excel
        try:
            return [generar_excel(db, exp, "p3_muestreo")]
        except Exception:
            return []
    if etapa_mail == "MAIL_INFORME_DS":
        r = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp.id, ResultadoPaso.paso == 5,
                                           ResultadoPaso.subtipo == "informe").first()
        if not r or not r.archivo_path or not os.path.exists(r.archivo_path):
            raise FlujoError("No se encontró el archivo del informe del Informe Ejecutivo: volvé a generarlo")
        from .declaracion import generar as declaracion
        with open(r.archivo_path, "rb") as f:
            return [(f"Informe final - {exp.nombre_distribuidor} {exp.anio_analisis}.xlsx", f.read()),
                    declaracion(exp)]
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


def _ipss(exp) -> bool:
    from .crm_service import ipss_publicado
    return ipss_publicado(exp)


def previsualizar(db: Session, exp: Expediente, accion: str, u: User) -> dict:
    _permiso(accion, u, db, exp)
    destino, etapa_mail = _destino(accion, exp)
    from ..models.crm import COMENTARIO_OBLIGATORIO
    out = {"accion": accion, "destino": destino, "destino_nombre": ETAPA_NOMBRE[destino], "mail": None,
           "primera_revision": not _ipss(exp),
           "comentario_obligatorio": destino in COMENTARIO_OBLIGATORIO and destino != exp.etapa}
    if etapa_mail:
        out["mail"] = borrador(db, exp, etapa_mail, u)
    return out


def ejecutar(db: Session, exp: Expediente, accion: str, u: User, nota: Optional[str] = None,
             mail: Optional[dict] = None, link_dashboard: str = "") -> dict:
    _permiso(accion, u, db, exp)
    destino, etapa_mail = _destino(accion, exp)
    if accion == "aprobar" and exp.etapa == "IPSS_EN_SUPERVISION":
        from . import ipss_service
        exp.revision1_aprobada = True
        r = ipss_service.publicar(db, exp, u, link_dashboard)
        try:
            from .aviso_service import avisar
            avisar(db, [*(exp.back_office_ids or [exp.user_id]), *exp.front_office_ids], exp,
                   f"{u.nombre} aprobó y publicó el IPSS de {exp.nombre_distribuidor} {exp.anio_analisis} para "
                   f"Syngenta. Sigue el informe final.", u)
            db.commit()
        except Exception as e:
            print(f"[aviso] {e}")
        return {"ok": True, "etapa": destino, "etapa_nombre": ETAPA_NOMBRE[destino], "mail_enviado_a": None,
                "aviso_mail": r.get("aviso_mail"), "revision1_aprobada": True}
    if accion == "devolver" and not (nota or "").strip():
        raise FlujoError("Escribí las observaciones para el back office")
    from ..models.crm import COMENTARIO_OBLIGATORIO
    if destino in COMENTARIO_OBLIGATORIO and destino != exp.etapa and not (nota or "").strip():
        raise FlujoError(f"El estado \"{ETAPA_NOMBRE[destino].split('. ', 1)[-1]}\" lleva un comentario obligatorio")
    enviado = None
    if etapa_mail:
        base = borrador(db, exp, etapa_mail, u)
        datos = {**base, **{k: v for k, v in (mail or {}).items() if v is not None}}
        casilla = ms.casilla_para(db, exp, u.id)
        if not casilla:
            raise FlujoError("No hay casillas de mail configuradas (Administración → Casillas de mail)")
        if not ms.emails_de(datos.get("para", "")):
            raise FlujoError("Falta el destinatario del mail")
        falta = ms.faltantes(datos.get("asunto"), datos.get("cuerpo"))
        if falta:
            raise FlujoError("Completá antes de enviar: " + ", ".join(f.replace("_", " ") for f in falta))
        m = EmailMensaje(direccion="out", estado="pendiente", expediente_id=exp.id, distribuidor_id=exp.distribuidor_id,
                         casilla_id=casilla.id, de=casilla.email, para=datos["para"], cc=datos.get("cc") or "",
                         asunto=datos["asunto"], cuerpo=datos["cuerpo"], etapa=destino, user_id=u.id,
                         adjuntos=[{"nombre": n, "size": None, "drive_id": None} for n in base["adjuntos"]],
                         reunion=datos.get("reunion") or None)
        db.add(m)
        db.flush()
        try:
            ms.enviar(db, m, _adjuntos(db, exp, etapa_mail))
        except Exception as e:
            db.rollback()
            raise FlujoError(f"No se pudo enviar el mail: {e}")
        enviado = m.para
    nota_hist = nota or (f"Mail enviado a {enviado}" if enviado else None)
    if not cambiar_etapa(db, exp, destino, u.id, nota_hist, armar_borrador=False, comentario=nota) and nota_hist:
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
            avisar(db, list(exp.back_office_ids or [exp.user_id]), exp, f"Supervisión devolvió {ds}: {nota}", u)
        elif accion == "aprobar":
            avisar(db, [*(exp.back_office_ids or [exp.user_id]), *exp.front_office_ids], exp,
                   f"Supervisión aprobó {ds}. Nuevo estado: {ETAPA_NOMBRE[destino]}.", u)
    except Exception as e:
        print(f"[aviso] {e}")
    db.commit()
    return {"ok": True, "etapa": destino, "etapa_nombre": ETAPA_NOMBRE[destino], "mail_enviado_a": enviado,
            "revision1_aprobada": bool(exp.revision1_aprobada)}
