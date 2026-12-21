from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session
from typing import List
from pydantic import BaseModel
import pandas as pd
import io
import os
import tempfile
import unicodedata


def _norm(s: str) -> str:
    """Elimina acentos y pasa a minúsculas para comparación flexible."""
    return unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode('ascii').lower().strip()

from ...core.database import get_db
from ...core.deps import get_current_user, require_admin
from ...core.auth import get_password_hash
from ...models.user import User
from ...models.expediente import MaestroSyngenta, TipoCambioMaestro
from ...schemas.auth import UserCreate, UserResponse, UserUpdate
from ...ai.smart_parser import parsear_excel
from ...services.paso1_service import normalizar_monto, parse_fecha


MAESTRO_SCHEMA = {
    "nombre_estandar": ["nombre estandar", "nombre estándar", "descripción homogénea",
                        "descripcion homogenea", "nombre producto", "producto",
                        "descripción producto", "descripcion producto",
                        "descripción", "descripcion", "nombre", "articulo", "artículo"],
    "codigo": ["código", "codigo", "cod", "sku", "id"],
    "principio_activo": ["principio activo", "principio", "activo"],
    "categoria": ["categoría", "categoria", "categ", "tipo"],
}

TC_SCHEMA = {
    "fecha": ["fecha", "día", "dia", "date", "periodo", "período"],
    "cotizacion": ["cotizacion", "cotización", "cambio", "tc", "t/c", "dolar",
                   "dólar", "usd", "valor", "precio", "venta", "tipo de cambio"],
}


def _guardar_temp(content: bytes, suffix: str = ".xlsx") -> str:
    """Guarda bytes a un archivo temporal, retorna el path."""
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "wb") as f:
        f.write(content)
    return path

router = APIRouter(prefix="/admin", tags=["admin"])


# ── Usuarios ────────────────────────────────────────────────────────────────

@router.get("/usuarios", response_model=list[UserResponse])
def listar_usuarios(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    return db.query(User).all()


@router.post("/usuarios", response_model=UserResponse)
def crear_usuario(
    data: UserCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    from sqlalchemy import func
    email_norm = (data.email or "").strip().lower()
    if db.query(User).filter(func.lower(User.email) == email_norm).first():
        raise HTTPException(status_code=400, detail="El email ya está registrado")
    user = User(
        email=email_norm,
        nombre=data.nombre,
        hashed_password=get_password_hash(data.password),
        role=data.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put("/usuarios/{user_id}", response_model=UserResponse)
def editar_usuario(
    user_id: int,
    data: UserUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Modifica nombre, email, rol o contraseña de una cuenta (lo que no se manda queda igual)."""
    from sqlalchemy import func
    from ...models.user import UserRole
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if data.nombre is not None:
        if not data.nombre.strip():
            raise HTTPException(status_code=400, detail="El nombre no puede quedar vacío")
        user.nombre = data.nombre.strip()
    if data.email is not None:
        email_norm = data.email.strip().lower()
        otro = db.query(User).filter(func.lower(User.email) == email_norm, User.id != user.id).first()
        if otro:
            raise HTTPException(status_code=400, detail="Ese email ya lo usa otra cuenta")
        user.email = email_norm
    if data.role is not None and data.role != user.role:
        if user.role == UserRole.ADMIN:
            if user.id == admin.id:
                raise HTTPException(status_code=400, detail="No podés sacarte el rol de administrador a vos mismo")
            otros = db.query(User).filter(User.role == UserRole.ADMIN, User.is_active == True,  # noqa: E712
                                          User.id != user.id).count()
            if not otros:
                raise HTTPException(status_code=400, detail="Tiene que quedar al menos un administrador activo")
        user.role = data.role
    if data.password:
        if len(data.password) < 6:
            raise HTTPException(status_code=400, detail="La contraseña tiene que tener al menos 6 caracteres")
        user.hashed_password = get_password_hash(data.password)
    db.commit()
    db.refresh(user)
    return user


class SupervisorIn(BaseModel):
    supervisor_id: Optional[int] = None


@router.put("/usuarios/{user_id}/supervisor")
def supervisor_usuario(user_id: int, data: SupervisorIn, db: Session = Depends(get_db),
                       _admin: User = Depends(require_admin)):
    """Supervisor predeterminado del auditor (se asigna a los DS nuevos que crea)."""
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    user.supervisor_id = data.supervisor_id or None
    db.commit()
    return {"id": user.id, "supervisor_id": user.supervisor_id}


@router.put("/usuarios/{user_id}/estado")
def toggle_usuario(
    user_id: int,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    user.is_active = not user.is_active
    db.commit()
    return {"id": user.id, "is_active": user.is_active}


@router.delete("/usuarios/{user_id}")
def eliminar_usuario(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Elimina una cuenta sin perder información: lo que la cuenta creó pasa a
    quien la elimina, el historial queda sin autor y se la saca de los equipos."""
    from sqlalchemy import update, delete
    from ...core.database import Base
    from ...models.user import UserRole
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="No podés eliminar tu propia cuenta")
    if user.role == UserRole.ADMIN and db.query(User).filter(
            User.role == UserRole.ADMIN, User.is_active == True, User.id != user.id).count() == 0:  # noqa: E712
        raise HTTPException(status_code=400, detail="Tiene que quedar al menos un administrador activo")

    # Casilla de mail personal: queda guardada (con sus mails) pero desactivada
    from ...models.mail import CasillaMail
    db.query(CasillaMail).filter(CasillaMail.user_id == user.id).update(
        {CasillaMail.activa: False, CasillaMail.es_default: False})
    # Todas las referencias a la cuenta, recorriendo el esquema (sirve también
    # para tablas que se agreguen después).
    for tabla in Base.metadata.sorted_tables:
        for col in tabla.columns:
            if not any(fk.column.table.name == "users" for fk in col.foreign_keys):
                continue
            if col.primary_key or tabla.name == "notificaciones":
                db.execute(delete(tabla).where(col == user.id))           # equipo, colaboradores, avisos
            elif not col.nullable:
                db.execute(update(tabla).where(col == user.id).values({col.name: admin.id}))  # dueño del DS
            else:
                db.execute(update(tabla).where(col == user.id).values({col.name: None}))      # historial, autor
    db.query(User).filter(User.supervisor_id == user.id).update({User.supervisor_id: None})
    nombre = user.nombre
    db.delete(user)
    db.commit()
    return {"ok": True, "eliminado": nombre}


# ── Maestro Syngenta ─────────────────────────────────────────────────────────

@router.post("/maestro-syngenta")
def cargar_maestro_syngenta(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """
    Carga/actualiza el maestro de productos Syngenta desde un Excel.
    Usa smart_parser para detectar las columnas con IA si los keywords fallan.
    """
    content = file.file.read()
    tmp_path = _guardar_temp(content)
    try:
        resultado = parsear_excel(
            path=tmp_path,
            task_id="maestro_syngenta",
            schema=MAESTRO_SCHEMA,
            columnas_criticas=["nombre_estandar"],
        )
        df = resultado["df"]
        mapping = resultado["mapping"]
        col_nombre = mapping.get("nombre_estandar") or df.columns[0]
        col_codigo = mapping.get("codigo")
        col_pa = mapping.get("principio_activo")
        col_cat = mapping.get("categoria")

        # Marcar todos los anteriores como inactivos
        db.query(MaestroSyngenta).update({"is_active": False})

        count = 0
        for _, row in df.iterrows():
            nombre = str(row.get(col_nombre, "")).strip()
            if not nombre or nombre.lower() == "nan":
                continue
            item = MaestroSyngenta(
                codigo=str(row.get(col_codigo, "")).strip() if col_codigo else None,
                nombre_estandar=nombre,
                principio_activo=str(row.get(col_pa, "")).strip() if col_pa else None,
                categoria=str(row.get(col_cat, "")).strip() if col_cat else None,
                is_active=True,
            )
            db.add(item)
            count += 1

        db.commit()
        return {
            "message": f"Maestro actualizado: {count} productos cargados",
            "count": count,
            "mapping": mapping,
            "metodo_deteccion": resultado["metodo"],
            "confianza": resultado["confianza"],
            "warnings": resultado["warnings"],
            "columnas_archivo": resultado.get("columnas_archivo", []),
            "columnas_faltantes": resultado.get("columnas_faltantes", []),
            "columnas_no_mapeadas": resultado.get("columnas_no_mapeadas", []),
        }
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


@router.get("/maestro-syngenta")
def obtener_maestro_syngenta(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    items = db.query(MaestroSyngenta).filter(MaestroSyngenta.is_active == True).all()
    return [
        {
            "id": i.id,
            "codigo": i.codigo,
            "nombre_estandar": i.nombre_estandar,
            "principio_activo": i.principio_activo,
            "categoria": i.categoria,
        }
        for i in items
    ]


# ── Proveedores de la competencia (lista global) ─────────────────────────────

class CompetidoresIn(BaseModel):
    nombres: List[str]


@router.get("/competidores")
def listar_competidores(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    from ...models.competidor import Competidor
    return [c.nombre for c in db.query(Competidor).order_by(Competidor.nombre).all()]


@router.put("/competidores")
def guardar_competidores(data: CompetidoresIn, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    """Reemplaza la lista completa. Los resultados del Análisis Producto Ventas se recalculan al volver a leerlos."""
    from ...models.competidor import Competidor
    from ...models.expediente import ResultadoPaso
    nombres = sorted({n.strip().upper() for n in data.nombres if n and n.strip()})
    db.query(Competidor).delete()
    db.add_all([Competidor(nombre=n) for n in nombres])
    # Forzar que las facturas a revisar se vuelvan a calcular con la lista nueva
    for r in db.query(ResultadoPaso).filter(ResultadoPaso.paso == 3, ResultadoPaso.subtipo == "totales").all():
        if isinstance(r.datos, dict) and "facturas_revisar" in r.datos:
            r.datos = {k: v for k, v in r.datos.items() if k != "facturas_revisar"}
    db.commit()
    return {"ok": True, "cantidad": len(nombres)}


# ── Stock de terceros (archivo consolidado de Syngenta) ──────────────────────

@router.post("/stock-terceros")
def cargar_stock(anio: int = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db),
                 _admin: User = Depends(require_admin)):
    """Reemplaza el stock de terceros del año con el archivo nuevo."""
    from ...models.stock import StockTercero
    from ...services.stock_service import leer_stock
    with tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(file.filename or "")[1] or ".xlsx") as tmp:
        tmp.write(file.file.read())
        ruta = tmp.name
    try:
        filas = leer_stock(ruta)
    finally:
        os.unlink(ruta)
    if not filas:
        raise HTTPException(400, "No se encontraron filas con CUIT y EMPRESA en el archivo")
    db.query(StockTercero).filter(StockTercero.anio == anio).delete()
    db.add_all([StockTercero(anio=anio, archivo=file.filename, **{k: f[k] for k in (
        "cuit", "nombre_ds", "empresa", "producto", "principio_activo", "activo", "volumen", "presentacion", "fecha")})
        for f in filas])
    db.commit()
    return {"ok": True, "filas": len(filas), "distribuidores": len({f["cuit"] for f in filas})}


@router.get("/stock-terceros")
def resumen_stock(db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    from sqlalchemy import func
    from ...models.stock import StockTercero
    rows = db.query(StockTercero.anio, StockTercero.cuit, func.max(StockTercero.nombre_ds), func.count(StockTercero.id),
                    func.max(StockTercero.archivo)).group_by(StockTercero.anio, StockTercero.cuit).all()
    return [{"anio": a, "cuit": c, "nombre_ds": n, "filas": k, "archivo": f} for a, c, n, k, f in rows]


# ── Tipos de Cambio (maestro global) ─────────────────────────────────────────

@router.post("/tipos-cambio")
def cargar_tipos_cambio(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """
    Carga el maestro global de tipos de cambio desde un Excel.
    Columnas esperadas: fecha + cotización (USD/ARS).
    Al cargar, reemplaza el maestro completo.
    Este maestro se usa para todos los expedientes (Cruce de Base de Datos) — los
    expedientes ya no necesitan subir su propio archivo de TC.
    """
    content = file.file.read()
    tmp_path = _guardar_temp(content)
    try:
        resultado = parsear_excel(
            path=tmp_path,
            task_id="tipos_cambio",
            schema=TC_SCHEMA,
            columnas_criticas=["fecha", "cotizacion"],
        )
        df = resultado["df"]
        mapping = resultado["mapping"]
        col_fecha = mapping.get("fecha") or df.columns[0]
        col_tc = mapping.get("cotizacion") or (df.columns[1] if len(df.columns) > 1 else df.columns[0])

        # Marcar todos los anteriores como inactivos
        db.query(TipoCambioMaestro).update({"is_active": False})
        db.flush()

        registros = []
        descartados = 0
        for _, row in df.iterrows():
            try:
                fecha = parse_fecha(row[col_fecha])
                tc = normalizar_monto(row[col_tc])
                if tc <= 0 or pd.isna(fecha):
                    descartados += 1
                    continue
                registros.append({
                    "fecha": fecha.date(),
                    "cotizacion_usd": tc,
                    "is_active": True,
                })
            except (ValueError, TypeError):
                descartados += 1
                continue

        if registros:
            db.bulk_insert_mappings(TipoCambioMaestro, registros)

        db.commit()
        count = len(registros)
        return {
            "message": f"Tipos de cambio actualizados: {count} fechas cargadas"
                       + (f" ({descartados} descartadas)" if descartados else ""),
            "count": count,
            "descartados": descartados,
            "mapping": mapping,
            "metodo_deteccion": resultado["metodo"],
            "confianza": resultado["confianza"],
            "warnings": resultado["warnings"],
            "columnas_archivo": resultado.get("columnas_archivo", []),
            "columnas_faltantes": resultado.get("columnas_faltantes", []),
            "columnas_no_mapeadas": resultado.get("columnas_no_mapeadas", []),
        }
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


@router.get("/tipos-cambio")
def obtener_tipos_cambio(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    q = db.query(TipoCambioMaestro).filter(TipoCambioMaestro.is_active == True)
    total = q.count()
    # Muestra: últimos 200 ordenados por fecha desc
    items = q.order_by(TipoCambioMaestro.fecha.desc()).limit(200).all()
    return {
        "total": total,
        "items": [
            {
                "fecha": i.fecha.isoformat() if i.fecha else None,
                "cotizacion_usd": i.cotizacion_usd,
            }
            for i in items
        ],
    }
