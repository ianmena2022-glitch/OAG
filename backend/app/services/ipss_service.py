"""IPSS: Informe Preliminar de Shelf Share.

Es el primer entregable a Syngenta: Cruce de Base de Datos + Tabla de Apertura.
Lo publica el supervisor del DS al aprobarlo (o el admin). Al publicarlo:
  - se congela el resultado de esos dos pasos (Expediente.ipss): queda siempre
    visible en los pasos, arriba, y abajo se rehace todo para el informe final;
  - se arma el Excel del IPSS (resumen + tabla de apertura + stock de competencia)
    y se publica para Syngenta;
  - el DS pasa a "IPSS - Reportado" (y al ejecutar un paso, a "IF - En proceso").
"""
import io
import os
from datetime import datetime

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from ..models.expediente import Expediente
from ..models.user import User


def _resultados(db: Session, exp: Expediente, u: User) -> dict:
    from ..api.routes.pasos import resultado_paso1, resultado_paso2
    r1 = resultado_paso1(exp.id, db, u)
    r2 = resultado_paso2(exp.id, db, u)
    return {"1": jsonable_encoder(r1), "2": jsonable_encoder(r2)}


def excel_ipss(db: Session, exp: Expediente, pasos: dict) -> tuple[str, bytes]:
    """Excel del IPSS: hoja de resumen + tabla de apertura + stock de competencia."""
    from openpyxl import load_workbook
    from openpyxl.styles import Font, PatternFill
    from ..api.routes.tablas import generar_excel
    _, data = generar_excel(db, exp, "p2_tabla_apertura")
    wb = load_workbook(io.BytesIO(data))
    ws = wb.create_sheet("Resumen IPSS", 0)
    r1 = (pasos.get("1") or {}).get("resumen") or {}
    t2 = (pasos.get("2") or {}).get("totales") or {}
    agro, syn = float(t2.get("total_agro_usd") or 0), float(t2.get("total_syngenta_usd") or 0)
    filas = [
        ("IPSS - Informe Preliminar de Shelf Share", None),
        ("Distribuidor", exp.nombre_distribuidor), ("CUIT", exp.cuit_distribuidor),
        ("Año analizado", exp.anio_analisis), ("Fecha", datetime.now().strftime("%d/%m/%Y")),
        (None, None),
        ("Cruce de Base de Datos (gestión contra ARCA)", None),
        ("Comprobantes en ARCA", r1.get("total_arca")), ("Comprobantes en gestión", r1.get("total_gestion")),
        ("Coinciden (OK)", r1.get("ok")), ("Con diferencia", r1.get("con_diferencia")),
        ("  de ellas, diferencia de tipo de cambio", r1.get("dif_cambio")),
        ("Solo en ARCA", r1.get("solo_arca")), ("Solo en gestión", r1.get("solo_gestion")),
        ("Total facturado ARCA (USD)", r1.get("monto_total_arca_usd")),
        ("Total facturado gestión (USD)", r1.get("monto_total_gestion_usd")),
        (None, None),
        ("Tabla de Apertura", None),
        ("Total agroquímicos (USD)", round(agro, 2)), ("Total Syngenta (USD)", round(syn, 2)),
        ("Participación Syngenta (shelf share)", (syn / agro) if agro else None),
        (None, None),
        ("Informe preliminar: el informe final puede cambiar con la información que complete el distribuidor.", None),
    ]
    titulo = Font(bold=True, color="FFFFFF")
    fondo = PatternFill("solid", fgColor="0F2A44")
    for i, (k, v) in enumerate(filas, 1):
        if k is None:
            continue
        c = ws.cell(row=i, column=1, value=k)
        if v is None and i in (1, 7, 18):
            c.font, c.fill = titulo, fondo
            ws.cell(row=i, column=2).fill = fondo
            continue
        if v is not None:
            cv = ws.cell(row=i, column=2, value=v)
            if isinstance(v, float) and "shelf share" in k:
                cv.number_format = "0.0%"
            elif isinstance(v, (int, float)) and "USD" in k:
                cv.number_format = "#,##0.00"
    ws.column_dimensions["A"].width = 48
    ws.column_dimensions["B"].width = 26
    buf = io.BytesIO()
    wb.save(buf)
    return f"IPSS - {exp.nombre_distribuidor} {exp.anio_analisis}.xlsx", buf.getvalue()


def publicar(db: Session, exp: Expediente, u: User, link_dashboard: str = "") -> dict:
    """Congela el IPSS, lo publica para Syngenta y pasa el DS a "IPSS - Reportado".
    Devuelve {publicacion_id, aviso_mail}."""
    from ..api.routes.portal import _dir, _avisar_syngenta
    from ..models.portal import PublicacionSyngenta
    from .crm_service import cambiar_etapa
    pasos = _resultados(db, exp, u)
    nombre, data = excel_ipss(db, exp, pasos)
    p = PublicacionSyngenta(expediente_id=exp.id, tipo="ipss", titulo="IPSS - Informe preliminar de shelf share",
                            texto="Cruce de Base de Datos y Tabla de Apertura. Es un informe preliminar: el informe "
                                  "final puede cambiar con la información que complete el distribuidor.",
                            user_id=u.id, archivos=[])
    db.add(p)
    db.flush()
    ruta = os.path.join(_dir(p.id), nombre)
    with open(ruta, "wb") as f:
        f.write(data)
    p.archivos = [{"nombre": nombre, "ruta": ruta, "size": len(data)}]
    exp.ipss = {"fecha": datetime.utcnow().isoformat(), "user_id": u.id, "user": u.nombre,
                "publicacion_id": p.id, "pasos": pasos}
    cambiar_etapa(db, exp, "IPSS_REPORTADO", u.id,
                  "IPSS publicado y liberado en el dashboard de Syngenta (queda congelado en los pasos)",
                  armar_borrador=False)
    db.commit()
    try:
        aviso = _avisar_syngenta(db, exp, p, u, link_dashboard)
    except Exception as e:
        aviso = f"No se pudo mandar el aviso por mail: {e}"
    return {"publicacion_id": p.id, "aviso_mail": aviso}
