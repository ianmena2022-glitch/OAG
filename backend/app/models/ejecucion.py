"""Ejecuciones en segundo plano (pasos, comparaciones de Testing, análisis de la IA).

Cada una corre en un proceso aparte (ver core/trabajos.py) y deja acá su estado, así
se ve desde cualquier pantalla y para todos los usuarios, y no se lanza dos veces."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, Column, DateTime, Integer, String, Text

from ..core.database import Base

CORRIENDO, OK, ERROR, INTERRUMPIDA = "corriendo", "ok", "error", "interrumpida"


class Ejecucion(Base):
    __tablename__ = "ejecuciones"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, index=True, nullable=False)
    tipo = Column(String(30), nullable=False)          # paso | hipotesis | comparacion
    paso = Column(Integer, nullable=False)
    user_id = Column(Integer, nullable=True)
    estado = Column(String(20), nullable=False, default=CORRIENDO, index=True)
    etapa = Column(String(200), nullable=True)         # qué está haciendo ahora
    error = Column(Text, nullable=True)
    codigo_error = Column(Integer, nullable=True)
    resultado = Column(JSON, nullable=True)            # lo que devolvía el pedido (sin las tablas grandes)
    inicio = Column(DateTime, default=datetime.utcnow, nullable=False)
    fin = Column(DateTime, nullable=True)
    # False: terminó y quien la lanzó todavía no entró a ver el resultado (isla flotante de la app)
    visto = Column(Boolean, nullable=True, default=False)
