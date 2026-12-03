"""CRM: distribuidores (DS), contactos y circuito de etapas de gestión."""
import re
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from sqlalchemy.orm import relationship
from ..core.database import Base

# Estados del CRM (reunión OGSA 1/12/2026), en orden. El avance dentro de
# "En proceso" se ve como % de pasos completos; la primera revisión aprobada se
# guarda aparte (Expediente.revision1_aprobada) porque habilita los Pasos 3-5.
ETAPAS = [
    ("CONTACTADO", "1. Distribuidor contactado"),
    ("BAJADA_PROGRAMADA", "2. Programada reunión de bajada de datos"),
    ("BAJADA_PENDIENTE", "3. Pendiente reunión bajada de datos"),
    ("EN_PROCESO", "4. En proceso"),
    ("EN_SUPERVISION", "5. En supervisión"),
    ("PENDIENTE_CIERRE", "6. Pendiente reunión de cierre"),
    ("PENDIENTE_VALIDACION", "7. Pendiente de validación - Reporte final - Certificación"),
    ("REPORTADO", "8. Reportado"),
]
ETAPA_CODIGOS = [c for c, _ in ETAPAS]
ETAPA_INICIAL = ETAPA_CODIGOS[0]

# Etapas del circuito anterior (17) → estado nuevo, y si ya tenía aprobada la primera revisión
ETAPAS_VIEJAS = {
    "CREACION": ("CONTACTADO", False), "CONTACTO_INICIAL": ("CONTACTADO", False),
    "BAJADA_AGENDADA": ("BAJADA_PROGRAMADA", False), "BAJADA_REALIZADA": ("EN_PROCESO", False),
    "INICIO_AUDITORIA": ("EN_PROCESO", False), "AUDITORIA": ("EN_PROCESO", False),
    "EJECUCION_P1": ("EN_PROCESO", False), "REVISION_P1": ("EN_SUPERVISION", False),
    "APERTURA_A_SYN": ("EN_PROCESO", True), "EJECUCION_RESTO": ("EN_PROCESO", True),
    "ENVIADO_REVISION": ("EN_SUPERVISION", True), "REVISION_EJECUTADA": ("PENDIENTE_CIERRE", True),
    "CIERRE_SOLICITADO": ("PENDIENTE_CIERRE", True), "CIERRE_AGENDADO": ("PENDIENTE_CIERRE", True),
    "CIERRE_REALIZADO": ("PENDIENTE_CIERRE", True), "INFORME_A_DS": ("PENDIENTE_VALIDACION", True),
    "DS_APROBO": ("PENDIENTE_VALIDACION", True), "INFORME_ENVIADO": ("PENDIENTE_VALIDACION", True),
    "INFORME_A_SYN": ("REPORTADO", True), "CERRADO": ("REPORTADO", True), "FIN": ("REPORTADO", True),
}

# Mails de los botones del flujo (Mails → Plantillas): código → nombre
MAILS_FLUJO = [
    ("MAIL_APERTURA_SYN", "Botón: tabla de apertura a SYN (al aprobar la primera revisión)"),
    ("MAIL_CIERRE", "Botón: pedido de reunión de cierre al DS"),
    ("MAIL_INFORME_DS", "Botón: informe final y certificación al DS"),
    ("MAIL_INFORME_SYN", "Botón: informe final a SYN"),
]
PLANTILLAS_VIEJAS = {"APERTURA_A_SYN": "MAIL_APERTURA_SYN", "CIERRE_SOLICITADO": "MAIL_CIERRE",
                     "INFORME_A_DS": "MAIL_INFORME_DS", "INFORME_A_SYN": "MAIL_INFORME_SYN",
                     "CONTACTO_INICIAL": "CONTACTADO", "CREACION": "CONTACTADO"}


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
