from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
from ..models.expediente import EstadoExpediente, TipoArchivo


class ExpedienteCreate(BaseModel):
    nombre_distribuidor: str
    cuit_distribuidor: str
    anio_analisis: int


class ExpedienteUpdate(BaseModel):
    nombre_distribuidor: Optional[str] = None
    cuit_distribuidor: Optional[str] = None
    anio_analisis: Optional[int] = None
    estado: Optional[EstadoExpediente] = None


class ArchivoResponse(BaseModel):
    id: int
    tipo: TipoArchivo
    nombre_original: str
    size_bytes: Optional[int]
    created_at: datetime
    config_lectura: Optional[dict] = None   # columnas/moneda confirmadas en la vista previa
    lectura_aprobada: bool = False

    class Config:
        from_attributes = True


class TipoCambioResponse(BaseModel):
    fecha: str
    cotizacion_usd: float


class ExpedienteResponse(BaseModel):
    id: int
    nombre_distribuidor: str
    cuit_distribuidor: str
    anio_analisis: int
    estado: EstadoExpediente
    paso_actual: int
    es_prueba: Optional[bool] = False
    pasos_completados: List[int]
    distribuidor_id: Optional[int] = None
    etapa: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime]
    archivos: List[ArchivoResponse] = []
    revision1_aprobada: Optional[bool] = False
    ipss_publicado: Optional[bool] = False
    ipss_fecha: Optional[str] = None
    observaciones: Optional[str] = None
    etapa_desde: Optional[datetime] = None
    etapa_comentario: Optional[str] = None
    front_office_ids: List[int] = []
    back_office_ids: List[int] = []
    supervisor_ids: List[int] = []
    puede_editar: bool = True
    motivo_solo_lectura: Optional[str] = None
    soy_miembro: bool = True
    mi_rol: Optional[str] = None

    class Config:
        from_attributes = True


class ExpedienteListItem(BaseModel):
    id: int
    nombre_distribuidor: str
    cuit_distribuidor: str
    anio_analisis: int
    estado: EstadoExpediente
    paso_actual: int
    pasos_completados: List[int]
    distribuidor_id: Optional[int] = None
    etapa: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True
