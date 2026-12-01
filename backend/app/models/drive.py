from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, BigInteger
from ..core.database import Base


class DriveArchivo(Base):
    """Índice de los archivos guardados en el Drive (bytes en Cloudflare R2)."""
    __tablename__ = "drive_archivos"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(1000), nullable=False, unique=True)  # ruta completa en R2
    nombre = Column(String(500), nullable=False)
    carpeta = Column(String(900), nullable=False, index=True)
    anio = Column(Integer, index=True)
    distribuidor_id = Column(Integer, ForeignKey("distribuidores.id"), nullable=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="SET NULL"), nullable=True, index=True)
    paso = Column(Integer, nullable=True)
    size_bytes = Column(BigInteger)
    content_type = Column(String(200))
    subido_por = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
