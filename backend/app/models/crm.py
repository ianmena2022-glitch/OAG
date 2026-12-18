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
    # IPSS = Informe Preliminar de Shelf Share (Cruce de Base de Datos + Tabla de Apertura)
    ("IPSS_EN_PROCESO", "5. IPSS - En proceso"),
    ("IPSS_INFO_FALTANTE", "6. IPSS - Información faltante"),
    ("IPSS_EN_SUPERVISION", "7. IPSS - En supervisión"),
    ("IPSS_REPORTADO", "8. IPSS - Reportado"),
    # IF = Informe Final (se rehacen todos los pasos, con la información que falte)
    ("IF_EN_PROCESO", "9. IF - En proceso"),
    ("IF_INFO_FALTANTE", "10. IF - Información faltante"),
    ("IF_EN_SUPERVISION", "11. IF - En supervisión"),
    ("PENDIENTE_CIERRE", "12. Pendiente reunión de cierre"),
    ("CIERRE_PROPUESTO", "13. Reunión de cierre propuesta"),
    ("CIERRE_PROGRAMADO", "14. Reunión de cierre programada"),
    ("PENDIENTE_VALIDACION", "15. Pendiente de validación"),
    ("IF_REPORTADO", "16. IF - Reportado"),
    ("MUESTREO_INICIADO", "17. Muestreo iniciado"),
    ("MUESTREO_FINALIZADO", "18. Muestreo finalizado"),
    ("PROCESO_FINALIZADO", "19. Proceso finalizado"),
]
ETAPA_CODIGOS = [c for c, _ in ETAPAS]
ETAPA_COLOR = {
    "NO_INICIADO": "#e2e8f0", "CONTACTADO": "#94a3b8", "BAJADA_PENDIENTE": "#7dd3fc", "BAJADA_PROGRAMADA": "#0ea5e9",
    "IPSS_EN_PROCESO": "#5eead4", "IPSS_INFO_FALTANTE": "#fca5a5", "IPSS_EN_SUPERVISION": "#fde68a", "IPSS_REPORTADO": "#86efac",
    "IF_EN_PROCESO": "#17E8C4", "IF_INFO_FALTANTE": "#f87171", "IF_EN_SUPERVISION": "#fbbf24", "PENDIENTE_CIERRE": "#fb923c",
    "CIERRE_PROPUESTO": "#f9a8d4", "CIERRE_PROGRAMADO": "#f472b6", "PENDIENTE_VALIDACION": "#a78bfa", "IF_REPORTADO": "#16a34a",
    "MUESTREO_INICIADO": "#60a5fa", "MUESTREO_FINALIZADO": "#3b82f6", "PROCESO_FINALIZADO": "#1e3a8a",
}
# El comentario es obligatorio al pasar a estos estados (en el resto es opcional)
COMENTARIO_OBLIGATORIO = ("BAJADA_PENDIENTE", "IPSS_INFO_FALTANTE", "IF_INFO_FALTANTE", "PENDIENTE_CIERRE")
# Syngenta no ve el muestreo: para ella esos estados se muestran como "IF - Reportado"
OCULTAS_SYNGENTA = ("MUESTREO_INICIADO", "MUESTREO_FINALIZADO", "PROCESO_FINALIZADO")
# Planilla "STATUS DETALLADO POR ETAPAS" (12/2026): el aging (días en el estado) lo ve
# siempre O&G; Syngenta lo ve solo en estos estados (los que dependen del DS o ya se le reportaron)
AGING_SYNGENTA = ("CONTACTADO", "BAJADA_PENDIENTE", "BAJADA_PROGRAMADA", "IPSS_INFO_FALTANTE", "IPSS_REPORTADO",
                  "IF_INFO_FALTANTE", "PENDIENTE_CIERRE", "CIERRE_PROPUESTO", "CIERRE_PROGRAMADO",
                  "PENDIENTE_VALIDACION", "IF_REPORTADO")
ETAPAS_IPSS = ("IPSS_EN_PROCESO", "IPSS_INFO_FALTANTE", "IPSS_EN_SUPERVISION")
ETAPAS_SUPERVISION = ("IPSS_EN_SUPERVISION", "IF_EN_SUPERVISION")
# Estados del circuito anterior que se parten en IPSS o IF según si la
# primera revisión ya estaba aprobada
ETAPAS_PARTIDAS = {"EN_PROCESO": ("IPSS_EN_PROCESO", "IF_EN_PROCESO"),
                   "INFO_FALTANTE": ("IPSS_INFO_FALTANTE", "IF_INFO_FALTANTE"),
                   "EN_SUPERVISION": ("IPSS_EN_SUPERVISION", "IF_EN_SUPERVISION")}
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
    "BAJADA_AGENDADA": ("BAJADA_PROGRAMADA", False), "BAJADA_REALIZADA": ("IPSS_EN_PROCESO", False),
    "INICIO_AUDITORIA": ("IPSS_EN_PROCESO", False), "AUDITORIA": ("IPSS_EN_PROCESO", False),
    "EJECUCION_P1": ("IPSS_EN_PROCESO", False), "REVISION_P1": ("IPSS_EN_SUPERVISION", False),
    "APERTURA_A_SYN": ("IF_EN_PROCESO", True), "EJECUCION_RESTO": ("IF_EN_PROCESO", True),
    "ENVIADO_REVISION": ("IF_EN_SUPERVISION", True), "REVISION_EJECUTADA": ("PENDIENTE_CIERRE", True),
    "CIERRE_SOLICITADO": ("PENDIENTE_CIERRE", True), "CIERRE_AGENDADO": ("PENDIENTE_CIERRE", True),
    "CIERRE_REALIZADO": ("PENDIENTE_CIERRE", True), "INFORME_A_DS": ("PENDIENTE_VALIDACION", True),
    "DS_APROBO": ("PENDIENTE_VALIDACION", True), "INFORME_ENVIADO": ("PENDIENTE_VALIDACION", True),
    "INFORME_A_SYN": ("IF_REPORTADO", True), "CERRADO": ("IF_REPORTADO", True), "FIN": ("IF_REPORTADO", True), "REPORTADO": ("IF_REPORTADO", True),
}

# Mails de los botones del flujo (Mails → Plantillas): código → nombre
MAILS_FLUJO = [
    ("MAIL_CIERRE", "Botón: propuesta de reunión de cierre al DS (pasa a \"Reunión de cierre propuesta\")"),
    ("MAIL_CIERRE_PROGRAMADO", "Botón: confirmación de la reunión de cierre (pasa a \"Reunión de cierre programada\")"),
    ("MAIL_INFORME_DS", "Botón: informe final y certificación al DS"),
    ("MAIL_INFORME_SYN", "Aviso a Syngenta al publicar en su dashboard (IPSS, actualización o informe final)"),
    ("MAIL_MUESTREO", "Botón: mail estándar de muestreo al DS (pasa a \"Muestreo iniciado\")"),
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
