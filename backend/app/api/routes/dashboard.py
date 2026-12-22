"""Dashboard por estado, por auditor y por DS (equipo y Syngenta)."""
from datetime import datetime
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.deps import get_current_user
from ...models.user import User
from ...models.expediente import Expediente, ResultadoPaso
from ...models.crm import ETAPAS, ETAPA_COLOR, AGING_DIAS, ETAPAS_SUPERVISION

# Informe final reportado (y lo que sigue: muestreo); en proceso = IPSS o IF trabajándose
REPORTADOS = ("IF_REPORTADO", "MUESTREO_INICIADO", "MUESTREO_FINALIZADO", "PROCESO_FINALIZADO")
EN_PROCESO = ("IPSS_EN_PROCESO", "IPSS_INFO_FALTANTE", "IPSS_EN_SUPERVISION",
              "IF_EN_PROCESO", "IF_INFO_FALTANTE", "IF_EN_SUPERVISION")
from .crm import _expedientes_visibles, _nombres_usuarios, atrasado
from ...core.pasos import PASOS_ACTIVOS

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    from ...core.permisos import filtrar_anio, rol
    if rol(u) != "ADMIN":
        from fastapi import HTTPException
        raise HTTPException(403, "El dashboard es solo para el administrador")
    exps = filtrar_anio(_expedientes_visibles(db, u), u).all()
    usuarios = _nombres_usuarios(db)
    ids = [e.id for e in exps] or [-1]
    res = {}
    for r in db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id.in_(ids),
                                            ResultadoPaso.subtipo.in_(["resumen", "totales"]),
                                            ResultadoPaso.paso.in_([1, 2, 3])).all():
        res[(r.expediente_id, r.paso, r.subtipo)] = r.datos or {}
    filas = []
    for e in exps:
        r1 = res.get((e.id, 1, "resumen"), {})
        t2 = res.get((e.id, 2, "totales"), {})   # Tabla de Apertura
        t3 = res.get((e.id, 3, "totales"), {})   # Análisis Producto Ventas
        total_arca = r1.get("total_arca") or 0
        filas.append({
            "id": e.id, "ds": e.nombre_distribuidor, "cuit": e.cuit_distribuidor, "anio": e.anio_analisis,
            "auditor": usuarios.get(e.user_id), "etapa": e.etapa,
            "front_office": ", ".join(filter(None, (usuarios.get(i) for i in e.front_office_ids))),
            "back_office": ", ".join(filter(None, (usuarios.get(i) for i in e.back_office_ids))),
            "supervisor": ", ".join(filter(None, (usuarios.get(i) for i in e.supervisor_ids))),
            "avance": round(100 * len(set(e.pasos_completados or []) & set(PASOS_ACTIVOS)) / len(PASOS_ACTIVOS)),
            "dias_en_etapa": (datetime.utcnow() - e.etapa_desde).days if e.etapa_desde else None,
            "observaciones": e.observaciones, "etapa_desde": e.etapa_desde,
            "etapa_comentario": e.etapa_comentario, "atrasado": atrasado(e),
            "total_gestion_usd": r1.get("monto_total_gestion_usd"),
            "total_arca_usd": r1.get("monto_total_arca_usd"),
            "diferencia_usd": (round((r1.get("monto_total_gestion_usd") or 0) - (r1.get("monto_total_arca_usd") or 0), 2)
                               if r1 else None),
            "match_pct": round(100 * (r1.get("ok") or 0) / total_arca, 1) if total_arca else None,
            "total_syngenta_usd": t2.get("total_syngenta_usd"),
            "alertas_exclusividad": (t3.get("alerta_exclusividad") or {}).get("renglones"),
        })
    por_estado = [{"codigo": c, "nombre": n, "color": ETAPA_COLOR.get(c),
                   "cantidad": sum(1 for f in filas if f["etapa"] == c)} for c, n in ETAPAS]
    por_auditor = {}
    for f in filas:
        a = por_auditor.setdefault(f["auditor"] or "—", {"auditor": f["auditor"] or "—", "total": 0, "avance_suma": 0,
                                                         "en_supervision": 0, "reportados": 0, "atrasados": 0,
                                                         "por_estado": {}})
        a["total"] += 1
        a["avance_suma"] += f["avance"]
        a["en_supervision"] += f["etapa"] in ETAPAS_SUPERVISION
        a["reportados"] += f["etapa"] in REPORTADOS
        a["atrasados"] += f["atrasado"]
        a["por_estado"][f["etapa"]] = a["por_estado"].get(f["etapa"], 0) + 1
    auditores = [{**{k: v for k, v in a.items() if k != "avance_suma"},
                  "avance_promedio": round(a["avance_suma"] / a["total"]) if a["total"] else 0}
                 for a in por_auditor.values()]
    return {
        "kpis": {
            "distribuidores": len(filas),
            "reportados": sum(1 for f in filas if f["etapa"] in REPORTADOS),
            "en_proceso": sum(1 for f in filas if f["etapa"] in EN_PROCESO),
            "avance_promedio": round(sum(f["avance"] for f in filas) / len(filas)) if filas else 0,
            "atrasados": sum(1 for f in filas if f["atrasado"]),
        },
        "aging_dias": AGING_DIAS,
        "por_estado": por_estado,
        "por_auditor": sorted(auditores, key=lambda a: -a["total"]),
        "por_ds": sorted(filas, key=lambda f: (f["ds"] or "", -(f["anio"] or 0))),
    }
