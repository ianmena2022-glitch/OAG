"""Ediciones manuales de las tablas de resultados (con trazabilidad completa)."""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON, Boolean
from ..core.database import Base


class SnapshotTabla(Base):
    """Foto de la tabla completa tal como estaba ANTES de guardar una tanda de ediciones."""
    __tablename__ = "snapshots_tabla"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    paso = Column(Integer, nullable=False)
    tabla = Column(String(60), nullable=False)
    filas = Column(JSON, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class EdicionTabla(Base):
    """Un cambio de una celda. `activa` = sigue aplicándose (no fue revertida ni pisada)."""
    __tablename__ = "ediciones_tabla"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    paso = Column(Integer, nullable=False)
    tabla = Column(String(60), nullable=False, index=True)
    fila_key = Column(String(500), nullable=False)
    fila_desc = Column(String(500))          # texto legible de la fila (para el log)
    columna = Column(String(120), nullable=False)
    valor_original = Column(JSON)            # valor que calculó el sistema
    valor_anterior = Column(JSON)            # valor justo antes de este cambio
    valor_nuevo = Column(JSON)
    activa = Column(Boolean, default=True, index=True)
    revertida = Column(Boolean, default=False)
    snapshot_id = Column(Integer, ForeignKey("snapshots_tabla.id"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    nota = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
