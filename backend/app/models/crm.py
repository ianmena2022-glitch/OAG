"""CRM: distribuidores (DS), contactos y circuito de etapas de gestión."""
import re
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from sqlalchemy.orm import relationship
from ..core.database import Base

# Circuito de gestión de cada expediente, en orden.
ETAPAS = [
    ("CREACION", "1. Creación de expediente"),
    ("CONTACTO_INICIAL", "2. Contacto inicial"),
    ("BAJADA_AGENDADA", "3. Reunión de bajada agendada"),
    ("BAJADA_REALIZADA", "4. Reunión de bajada realizada"),
    ("EJECUCION_P1", "5. Paso 1 + tabla apertura"),
    ("REVISION_P1", "6. Primera etapa en revisión"),
    ("APERTURA_A_SYN", "7. Tabla apertura enviada a SYN"),
    ("EJECUCION_RESTO", "8. Ejecución pasos siguientes"),
    ("ENVIADO_REVISION", "9. Enviado a revisión"),
    ("REVISION_EJECUTADA", "10. Revisión ejecutada"),
    ("CIERRE_SOLICITADO", "11. Email al DS para cierre"),
    ("CIERRE_AGENDADO", "12. Reunión de cierre agendada"),
    ("CIERRE_REALIZADO", "13. Reunión de cierre realizada"),
    ("INFORME_A_DS", "14. Informe y certificación al DS"),
    ("DS_APROBO", "15. DS aprobó y firmó"),
    ("INFORME_A_SYN", "16. Informe final a SYN"),
    ("FIN", "17. Fin"),
]
ETAPA_CODIGOS = [c for c, _ in ETAPAS]
ETAPA_INICIAL = ETAPA_CODIGOS[0]


def normalizar_cuit(cuit: str | None) -> str:
    return re.sub(r"\D", "", cuit or "")


class Distribuidor(Base):
    __tablename__ = "distribuidores"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(255), nullable=False)
    cuit = Column(String(20), nullable=False, unique=True, index=True)  # solo dígitos
    email = Column(String(255))
    telefono = Column(String(50))
    localidad = Column(String(255))
    notas = Column(Text)
    # Perfil de lectura de la bajada de gestión de este DS (columnas y moneda
    # que confirmó el auditor): precarga la vista previa de los próximos archivos
    perfil_lectura = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    contactos = relationship("ContactoDS", back_populates="distribuidor", cascade="all, delete-orphan")


class ContactoDS(Base):
    __tablename__ = "contactos_ds"

    id = Column(Integer, primary_key=True, index=True)
    distribuidor_id = Column(Integer, ForeignKey("distribuidores.id", ondelete="CASCADE"), nullable=False)
    nombre = Column(String(255), nullable=False)
    rol = Column(String(255))
    email = Column(String(255))
    telefono = Column(String(50))
    created_at = Column(DateTime, default=datetime.utcnow)

    distribuidor = relationship("Distribuidor", back_populates="contactos")


class HistorialEtapa(Base):
    __tablename__ = "historial_etapas"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    etapa_anterior = Column(String(40))
    etapa_nueva = Column(String(40), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # None = automático
    nota = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
