from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime
from ..core.database import Base


class Competidor(Base):
    """Proveedores de la competencia de Syngenta (lista global, Administración).
    Sirven para enfocar la búsqueda de facturas de bonificaciones/comisiones."""
    __tablename__ = "competidores"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(255), nullable=False, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow)
