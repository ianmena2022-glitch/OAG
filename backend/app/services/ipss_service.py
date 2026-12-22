"""IPSS: Informe Preliminar de Shelf Share.

Es el primer entregable a Syngenta: Cruce de Base de Datos + Tabla de Apertura.
Lo publica el supervisor del DS al aprobarlo (o el admin). Al publicarlo:
  - se congela el resultado de esos dos pasos (Expediente.ipss): queda siempre
    visible en los pasos, arriba, y abajo se rehace todo para el informe final;
  - se arma el Excel del IPSS (tabla de apertura + stock de competencia)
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
    """Excel del IPSS: la tabla de apertura (de mayor a menor por total) y el stock de competencia."""
    from ..api.routes.tablas import generar_excel
    _, data = generar_excel(db, exp, "p2_tabla_apertura")
    return f"{exp.nombre_distribuidor} - IPSS.xlsx", data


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
