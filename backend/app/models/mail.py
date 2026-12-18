"""Mails: casillas del hosting (SMTP/IMAP), plantillas por etapa y mensajes."""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON, Boolean, BigInteger
from ..core.database import Base


class CasillaMail(Base):
    __tablename__ = "casillas_mail"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(120), nullable=False)          # "Auditorías OGSA"
    email = Column(String(255), nullable=False)           # remitente
    usuario = Column(String(255), nullable=False)         # login SMTP/IMAP (suele ser el email)
    password_enc = Column(Text, nullable=False)           # cifrada (Fernet)
    smtp_host = Column(String(255), nullable=False)
    smtp_port = Column(Integer, default=465)
    smtp_seguridad = Column(String(10), default="ssl")    # ssl | starttls | none
    imap_host = Column(String(255), nullable=False)
    imap_port = Column(Integer, default=993)
    firma = Column(Text)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)   # casilla propia de un auditor
    es_default = Column(Boolean, default=False)
    activa = Column(Boolean, default=True)
    ultimo_uid = Column(BigInteger, nullable=True)        # último UID leído del INBOX
    uidvalidity = Column(BigInteger, nullable=True)
    ultima_lectura = Column(DateTime, nullable=True)
    ultimo_error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class PlantillaMail(Base):
    __tablename__ = "plantillas_mail"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(200), nullable=False)
    etapa = Column(String(40), nullable=True, index=True)  # al entrar a esta etapa se arma el borrador
    destinatario = Column(String(20), default="ds")        # ds | fijo | manual
    para_fijo = Column(String(1000))                       # mails fijos (SYN, revisor), separados por coma
    cc = Column(String(1000))
    asunto = Column(String(500), nullable=False)
    cuerpo = Column(Text, nullable=False)                  # texto con {{variables}}
    activa = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EmailMensaje(Base):
    __tablename__ = "email_mensajes"

    id = Column(Integer, primary_key=True, index=True)
    casilla_id = Column(Integer, ForeignKey("casillas_mail.id"), nullable=True)
    direccion = Column(String(4), nullable=False)          # out | in
    estado = Column(String(12), nullable=False)            # pendiente | enviado | error | descartado | recibido
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="SET NULL"), nullable=True, index=True)
    distribuidor_id = Column(Integer, ForeignKey("distribuidores.id"), nullable=True, index=True)
    plantilla_id = Column(Integer, ForeignKey("plantillas_mail.id"), nullable=True)
    etapa = Column(String(40))                             # etapa que originó el borrador
    de = Column(String(500))
    para = Column(String(2000))
    cc = Column(String(2000))
    asunto = Column(String(1000))
    cuerpo = Column(Text)
    message_id = Column(String(500), index=True)
    in_reply_to = Column(String(500))
    referencias = Column(Text)
    fecha = Column(DateTime, default=datetime.utcnow)
    adjuntos = Column(JSON)            # [{nombre, size, drive_id}]
    ia = Column(JSON)                  # interpretación de la IA (solo recibidos)
    reunion = Column(JSON)             # {inicio, link}: mail de programación de reunión (lleva .ics y va a la Agenda)
    imap_uid = Column(BigInteger)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    error = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class ResumenComunicacion(Base):
    """Estado de la comunicación con el DS de un expediente, resumido por la IA."""
    __tablename__ = "resumen_comunicacion"

    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), primary_key=True)
    resumen = Column(Text)
    etapa_sugerida = Column(String(40))
    motivo_etapa = Column(Text)
    pendientes = Column(JSON)          # lo que falta (del DS o de O&G)
    ultimo_mensaje_id = Column(Integer)
    actualizado = Column(DateTime, default=datetime.utcnow)
