"""Tablas de resultados: edición en pantalla completa, log de ediciones con
snapshots y exportación a Excel."""
import io
import json
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.deps import get_current_user
from ...models.user import User
from ...models.expediente import Expediente
from ...models.edicion import EdicionTabla, SnapshotTabla
from ...services import tablas_service as ts
from .expedientes import _get_exp

router = APIRouter(prefix="/expedientes/{exp_id}/tablas", tags=["tablas"])


def _tabla(tabla: str) -> dict:
    if tabla not in ts.TABLAS:
        raise HTTPException(404, "Tabla desconocida")
    return ts.TABLAS[tabla]


def _usuarios(db: Session) -> dict:
    return {u.id: u.nombre for u in db.query(User.id, User.nombre).all()}


def _edicion_json(e: EdicionTabla, usuarios: dict) -> dict:
    return {"id": e.id, "paso": e.paso, "tabla": e.tabla,
            "tabla_titulo": ts.TABLAS.get(e.tabla, {}).get("titulo", e.tabla),
            "fila_key": e.fila_key, "fila_desc": e.fila_desc, "columna": e.columna,
            "valor_original": e.valor_original, "valor_anterior": e.valor_anterior,
            "valor_nuevo": e.valor_nuevo, "activa": e.activa, "revertida": e.revertida,
            "snapshot_id": e.snapshot_id, "usuario": usuarios.get(e.user_id),
            "created_at": e.created_at}


@router.get("/estado")
def estado(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    exp = _get_exp(exp_id, db, u)
    return {"desactualizados": ts.pasos_desactualizados(db, exp_id, exp.pasos_completados or [])}


@router.get("/ediciones")
def log_ediciones(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _get_exp(exp_id, db, u)
    usuarios = _usuarios(db)
    rows = db.query(EdicionTabla).filter(EdicionTabla.expediente_id == exp_id) \
        .order_by(EdicionTabla.created_at.desc(), EdicionTabla.id.desc()).all()
    return [_edicion_json(e, usuarios) for e in rows]


@router.get("/snapshots/{snap_id}")
def snapshot(exp_id: int, snap_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _get_exp(exp_id, db, u)
    s = db.query(SnapshotTabla).filter(SnapshotTabla.id == snap_id,
                                       SnapshotTabla.expediente_id == exp_id).first()
    if not s:
        raise HTTPException(404, "Snapshot no encontrado")
    return {"id": s.id, "tabla": s.tabla, "paso": s.paso, "filas": s.filas,
            "clave": ts.TABLAS.get(s.tabla, {}).get("clave", []),
            "usuario": _usuarios(db).get(s.user_id), "created_at": s.created_at}


@router.post("/ediciones/{edicion_id}/revertir")
def revertir(exp_id: int, edicion_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _get_exp(exp_id, db, u)
    from ...core.permisos import rol
    e = db.get(EdicionTabla, edicion_id)
    exp = db.get(Expediente, exp_id)
    if e and rol(u) == "AUDITOR" and e.user_id != u.id and not (exp and u.id in exp.supervisor_ids):
        raise HTTPException(403, "Solo podés revertir tus propias ediciones (las de otros, el supervisor)")
    try:
        ts.revertir(db, exp_id, edicion_id, u.id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/{tabla}/ediciones")
def ediciones_tabla(exp_id: int, tabla: str, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _get_exp(exp_id, db, u)
    _tabla(tabla)
    usuarios = _usuarios(db)
    return [_edicion_json(e, usuarios) for e in ts.ediciones_activas(db, exp_id, tabla)]


class Cambio(BaseModel):
    fila_key: str
    columna: str
    valor: Any = None


class Guardar(BaseModel):
    cambios: List[Cambio]


@router.post("/{tabla}/guardar")
def guardar(exp_id: int, tabla: str, data: Guardar, db: Session = Depends(get_db),
            u: User = Depends(get_current_user)):
    _get_exp(exp_id, db, u)
    _tabla(tabla)
    try:
        return ts.guardar_cambios(db, exp_id, tabla, [c.model_dump() for c in data.cambios], u.id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{tabla}/excel")
def excel(exp_id: int, tabla: str, columnas: Optional[str] = Query(None),
          db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Excel de la tabla tal como está (con ediciones). `columnas` = JSON
    [{key,label,type}] para usar los mismos títulos y formatos de la pantalla."""
    exp = _get_exp(exp_id, db, u)
    _tabla(tabla)
    nombre, data = generar_excel(db, exp, tabla, json.loads(columnas) if columnas else None)
    from urllib.parse import quote
    return StreamingResponse(
        io.BytesIO(data), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nombre)}"})


def generar_excel(db: Session, exp, tabla: str, cols: Optional[list] = None) -> tuple[str, bytes]:
    """(nombre, bytes) del Excel de una tabla de resultados, con autofiltro y
    las celdas editadas a mano resaltadas. Lo usan el botón y los mails."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    exp_id = exp.id
    conf = ts.TABLAS[tabla]
    filas = ts.filas_actuales(db, exp_id, tabla)
    if tabla == "p2_tabla_apertura":
        # Artículo, Syngenta, Total y los meses; de mayor a menor por total
        filas = sorted(filas, key=lambda f: -ts._num(f.get("Total")))
        if not cols:
            extra = [k for k in (filas[0].keys() if filas else []) if not k.startswith("_")
                     and k not in ("articulo", "syngenta", "Total") and k not in ts.MESES]
            cols = ([{"key": "articulo", "label": "Artículo"}, {"key": "syngenta", "label": "Syngenta"},
                     {"key": "Total", "label": "Total", "type": "usd"}]
                    + [{"key": m, "label": m, "type": "usd"} for m in ts.MESES]
                    + [{"key": k, "label": k} for k in extra])
    cols = cols if cols else [
        {"key": k, "label": k} for k in (filas[0].keys() if filas else []) if not k.startswith("_")]
    editadas = {(e.fila_key, e.columna) for e in ts.ediciones_activas(db, exp_id, tabla)}
    claves = ts.claves_filas(filas, conf["clave"])

    wb = Workbook()
    ws = wb.active
    ws.title = conf["titulo"].split(" - ", 1)[-1][:31].replace("/", "-")
    head_fill = PatternFill("solid", fgColor="1E1665")
    edit_fill = PatternFill("solid", fgColor="FFF3B0")
    for j, c in enumerate(cols, 1):
        cell = ws.cell(row=1, column=j, value=str(c.get("label") or c["key"]).replace("_", " ").upper())
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, f in enumerate(filas, 2):
        for j, c in enumerate(cols, 1):
            v = f.get(c["key"])
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            cell = ws.cell(row=i, column=j, value=v)
            t = c.get("type")
            if t == "usd":
                cell.number_format = '#,##0.00'
            elif t == "percent":
                cell.number_format = '0.00%' if isinstance(v, (int, float)) and abs(v) <= 1 else '0.00'
            elif isinstance(v, float):
                cell.number_format = '#,##0.00'      # números con separador de miles
            if isinstance(v, str) and v.strip().upper() in ("SI", "SÍ", "NO"):
                cell.alignment = Alignment(horizontal="center")
            if (claves[i - 2], c["key"]) in editadas:
                cell.fill = edit_fill
    for j, c in enumerate(cols, 1):
        largo = max([len(str(c.get("label") or c["key"]))] +
                    [len(str(f.get(c["key"]) or "")) for f in filas[:500]])
        ws.column_dimensions[get_column_letter(j)].width = min(max(10, largo + 2), 50)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    if tabla == "p2_tabla_apertura":
        from .pasos import stock_del_ds
        stock = stock_del_ds(db, exp.id)
        if stock:
            ws2 = wb.create_sheet("Stock competencia")
            cab = ["Empresa", "Producto", "Principio activo", "Activo", "Volumen", "Presentación", "Fecha"]
            for j, c in enumerate(cab, 1):
                cell = ws2.cell(row=1, column=j, value=c)
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = head_fill
            for i, f in enumerate(stock, 2):
                for j, k in enumerate(["empresa", "producto", "principio_activo", "activo", "volumen", "presentacion", "fecha"], 1):
                    ws2.cell(row=i, column=j, value=f.get(k))
            for j in range(1, 8):
                ws2.column_dimensions[get_column_letter(j)].width = 22
            ws2.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return f"{conf['titulo']} - {exp.nombre_distribuidor} {exp.anio_analisis}.xlsx", buf.getvalue()
