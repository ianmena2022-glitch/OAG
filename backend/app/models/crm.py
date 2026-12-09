"""CRM: distribuidores (DS), contactos y circuito de etapas de gestión."""
import re
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from sqlalchemy.orm import relationship
from ..core.database import Base

# Estados del CRM (planilla "STATUS PROCESO" de O&G, 12/2026), en orden. El
# avance dentro de "En proceso" se ve como % de pasos completos; la primera
# revisión aprobada se guarda aparte (Expediente.revision1_aprobada) porque
# habilita los Cruce CRM, Análisis de Compras e Informe Ejecutivo.
ETAPAS = [
    ("NO_INICIADO", "1. Proceso no iniciado"),
    ("CONTACTADO", "2. Distribuidor contactado"),
    ("BAJADA_PENDIENTE", "3. Pendiente reunión de bajada de datos"),
    ("BAJADA_PROGRAMADA", "4. Programada reunión de bajada de datos"),
    ("EN_PROCESO", "5. En proceso"),
    ("INFO_FALTANTE", "6. Información faltante"),
    ("EN_SUPERVISION", "7. En supervisión"),
    ("PENDIENTE_CIERRE", "8. Pendiente reunión de cierre"),
    ("CIERRE_PROGRAMADO", "9. Reunión de cierre programada"),
    ("PENDIENTE_VALIDACION", "10. Pendiente de validación"),
    ("REPORTADO", "11. Reportado"),
]
ETAPA_CODIGOS = [c for c, _ in ETAPAS]
ETAPA_COLOR = {
    "NO_INICIADO": "#e2e8f0", "CONTACTADO": "#94a3b8", "BAJADA_PENDIENTE": "#7dd3fc", "BAJADA_PROGRAMADA": "#0ea5e9",
    "EN_PROCESO": "#17E8C4", "INFO_FALTANTE": "#f87171", "EN_SUPERVISION": "#fbbf24", "PENDIENTE_CIERRE": "#fb923c",
    "CIERRE_PROGRAMADO": "#f472b6", "PENDIENTE_VALIDACION": "#a78bfa", "REPORTADO": "#16a34a",
}
# Al pasar a estos estados el comentario es obligatorio (en el resto, opcional)
COMENTARIO_OBLIGATORIO = ("BAJADA_PENDIENTE", "INFO_FALTANTE")
# Las plantillas de estos estados son el mail estándar que LLEVA al estado: al
# enviarse, el DS pasa a ese estado. El borrador se arma al crear el DS
# (contacto) o al entrar al estado previo (programación de bajada).
ETAPAS_POR_MAIL = ("CONTACTADO", "BAJADA_PROGRAMADA")
MAIL_AL_ENTRAR = {"BAJADA_PENDIENTE": "BAJADA_PROGRAMADA"}
# Días en el mismo estado a partir de los cuales el DS figura atrasado
AGING_DIAS = 7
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
    ("MAIL_INFORME_SYN", "Aviso a Syngenta al publicar en su dashboard (actualización o informe final)"),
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
