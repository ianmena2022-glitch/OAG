"""Reuniones con los DS (bajada de información y cierre), que se agendan al mandar el
mail de programación: el mail lleva la invitación (.ics) y la reunión queda en la Agenda."""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from ..core.database import Base


class Reunion(Base):
    __tablename__ = "reuniones"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    tipo = Column(String(20), nullable=False)          # bajada | cierre
    inicio = Column(DateTime, nullable=False)          # hora de Argentina
    duracion_min = Column(Integer, default=60)
    link = Column(String(1000))
    mail_id = Column(Integer, ForeignKey("email_mensajes.id", ondelete="SET NULL"), nullable=True)
    creado_por = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
