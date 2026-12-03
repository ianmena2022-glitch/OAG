"""Dashboard de Syngenta: lo que los auditores le publican a Syngenta por
distribuidor (actualizaciones e informe final). Syngenta entra con su propia
cuenta (rol SYNGENTA), que solo ve este dashboard."""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from ..core.database import Base


class PublicacionSyngenta(Base):
    __tablename__ = "publicaciones_syngenta"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    tipo = Column(String(20), default="actualizacion")      # actualizacion | informe_final
    titulo = Column(String(300), nullable=False)
    texto = Column(Text)
    archivos = Column(JSON)                                  # [{nombre, ruta, size}]
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
