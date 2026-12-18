"""Testing con casos resueltos: los auditores cargan un DS del año pasado (marcado como
prueba) con los archivos que resolvieron a mano en cada paso; la IA los entiende, los
compara con lo que hizo el sistema y guarda los problemas para corregirlos después."""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from ..core.database import Base


class ArchivoResuelto(Base):
    __tablename__ = "testing_resueltos"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    paso = Column(Integer, nullable=False)
    nombre = Column(String(500), nullable=False)
    path = Column(String(1000), nullable=False)
    size_bytes = Column(Integer)
    subido_por = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class ComparacionTesting(Base):
    __tablename__ = "testing_comparaciones"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    paso = Column(Integer, nullable=False)
    resultado = Column(JSON)          # entendimiento, resumen, totales, diferencias
    costo_usd = Column(String(20))
    creado_por = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class ProblemaTesting(Base):
    __tablename__ = "testing_problemas"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="SET NULL"), nullable=True, index=True)
    comparacion_id = Column(Integer, ForeignKey("testing_comparaciones.id", ondelete="SET NULL"), nullable=True)
    paso = Column(Integer)
    titulo = Column(String(500), nullable=False)
    detalle = Column(Text)
    causa_probable = Column(Text)
    evidencia = Column(Text)
    sugerencia = Column(Text)
    clasificacion = Column(String(30))   # sistema | criterio | archivo_resuelto | informacion
    estado = Column(String(20), default="abierto")   # abierto | en_analisis | resuelto | descartado
    origen = Column(String(20), default="ia")        # ia | auditor
    comentarios = Column(JSON, default=list)          # [{user, fecha, texto}]
    creado_por = Column(Integer, ForeignKey("users.id"), nullable=True)
    resuelto_por = Column(Integer, ForeignKey("users.id"), nullable=True)
    resuelto_en = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
