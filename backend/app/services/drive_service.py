"""Drive: almacenamiento de archivos en Cloudflare R2 (API S3).

Estructura de carpetas (año analizado / DS / carpeta):
    2025/GERMINARE (30716460157)/Paso 1/archivo.xlsx
    2025/GERMINARE (30716460157)/General/acta.pdf

La tabla drive_archivos es el índice: permisos, listados y búsquedas salen de
la base; R2 solo guarda los bytes.
"""
import re
from functools import lru_cache
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.expediente import Expediente, TipoArchivo
from ..models.drive import DriveArchivo

# Paso al que pertenece cada tipo de insumo de un expediente.
PASO_POR_TIPO = {
    TipoArchivo.BAJADA_GESTION: 1,
    TipoArchivo.COMPROBANTES_EMITIDOS: 1,
    TipoArchivo.TIPOS_CAMBIO: 1,
    TipoArchivo.CLIENTES_ESPECIALES: 2,
    TipoArchivo.CRM: 3,
    TipoArchivo.COMPROBANTES_RECIBIDOS: 4,
    TipoArchivo.PROVEEDORES_APERTURA: 4,
}


def drive_configurado() -> bool:
    return all([settings.R2_ACCOUNT_ID, settings.R2_ACCESS_KEY_ID,
                settings.R2_SECRET_ACCESS_KEY, settings.R2_BUCKET])


@lru_cache(maxsize=1)
def _cliente():
    import boto3
    return boto3.client(
        "s3",
        endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        region_name="auto",
    )


def _limpio(texto: str) -> str:
    t = re.sub(r'[\\/:*?"<>|]+', " ", texto or "").strip()
    return re.sub(r"\s+", " ", t) or "sin nombre"


def carpeta_ds(exp: Expediente) -> str:
    return f"{exp.anio_analisis}/{_limpio(exp.nombre_distribuidor)} ({re.sub(r'[^0-9]', '', exp.cuit_distribuidor or '')})"


def carpeta_expediente(exp: Expediente, paso: Optional[int], subcarpeta: Optional[str] = None) -> str:
    sub = f"Paso {paso}" if paso else _limpio(subcarpeta or "General")
    return f"{carpeta_ds(exp)}/{sub}"


def subir(db: Session, exp: Expediente, nombre: str, contenido: bytes, user_id: Optional[int],
          paso: Optional[int] = None, subcarpeta: Optional[str] = None,
          content_type: Optional[str] = None) -> DriveArchivo:
    """Sube (o reemplaza, si ya existe con el mismo nombre en esa carpeta)."""
    carpeta = carpeta_expediente(exp, paso, subcarpeta)
    nombre = _limpio(nombre)
    key = f"{carpeta}/{nombre}"
    _cliente().put_object(Bucket=settings.R2_BUCKET, Key=key, Body=contenido,
                          ContentType=content_type or "application/octet-stream")
    fila = db.query(DriveArchivo).filter(DriveArchivo.key == key).first()
    if not fila:
        fila = DriveArchivo(key=key)
        db.add(fila)
    fila.nombre = nombre
    fila.carpeta = carpeta
    fila.anio = exp.anio_analisis
    fila.distribuidor_id = exp.distribuidor_id
    fila.expediente_id = exp.id
    fila.paso = paso
    fila.size_bytes = len(contenido)
    fila.content_type = content_type
    fila.subido_por = user_id
    db.flush()
    return fila


def leer(fila: DriveArchivo) -> bytes:
    return _cliente().get_object(Bucket=settings.R2_BUCKET, Key=fila.key)["Body"].read()


def borrar(db: Session, fila: DriveArchivo) -> None:
    _cliente().delete_object(Bucket=settings.R2_BUCKET, Key=fila.key)
    db.delete(fila)


def respaldar_insumo(db: Session, exp: Expediente, tipo: TipoArchivo, nombre: str,
                     contenido: bytes, user_id: Optional[int]) -> None:
    """Copia al Drive un insumo subido desde la PC, en la carpeta de su paso.
    Nunca rompe la carga del expediente si R2 falla."""
    if not drive_configurado():
        return
    try:
        subir(db, exp, nombre, contenido, user_id, paso=PASO_POR_TIPO.get(tipo))
    except Exception as e:
        print(f"[drive] no se pudo respaldar '{nombre}' del exp {exp.id}: {e}")
