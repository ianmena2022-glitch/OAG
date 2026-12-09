"""Avisos en la plataforma (y por mail) para auditores y supervisores."""
from datetime import datetime
from sqlalchemy import Column, Integer, Text, Boolean, DateTime, ForeignKey
from ..core.database import Base


class Notificacion(Base):
    __tablename__ = "notificaciones"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=True)
    texto = Column(Text, nullable=False)
    leida = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
