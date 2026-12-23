import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, Enum, ForeignKey, JSON, Date, Float, Boolean, Table
from sqlalchemy.orm import relationship
from ..core.database import Base


# Tabla de asociación many-to-many entre Expediente y User (colaboradores invitados)
expediente_colaboradores = Table(
    "expediente_colaboradores",
    Base.metadata,
    Column("expediente_id", Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("invited_at", DateTime, default=datetime.utcnow),
    Column("invited_by", Integer, ForeignKey("users.id"), nullable=True),
)


# Equipo de cada distribuidor: cualquier cantidad de front office, back office y supervisores
FUNCIONES_EQUIPO = ("front", "back", "supervisor")


class ExpedienteEquipo(Base):
    __tablename__ = "expediente_equipo"
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    funcion = Column(String(20), primary_key=True)   # front | back | supervisor


class EstadoExpediente(str, enum.Enum):
    BORRADOR = "BORRADOR"
    EN_PROCESO = "EN_PROCESO"
    COMPLETADO = "COMPLETADO"


class TipoArchivo(str, enum.Enum):
    BAJADA_GESTION = "BAJADA_GESTION"
    COMPROBANTES_EMITIDOS = "COMPROBANTES_EMITIDOS"
    COMPROBANTES_RECIBIDOS = "COMPROBANTES_RECIBIDOS"
    TIPOS_CAMBIO = "TIPOS_CAMBIO"
    CRM = "CRM"
    MAESTRO_SYNGENTA = "MAESTRO_SYNGENTA"
    GLOSARIO = "GLOSARIO"
    CLIENTES_ESPECIALES = "CLIENTES_ESPECIALES"
    PROVEEDORES_APERTURA = "PROVEEDORES_APERTURA"


class Expediente(Base):
    __tablename__ = "expedientes"

    id = Column(Integer, primary_key=True, index=True)
    nombre_distribuidor = Column(String(255), nullable=False)
    cuit_distribuidor = Column(String(20), nullable=False)
    anio_analisis = Column(Integer, nullable=False)
    estado = Column(Enum(EstadoExpediente), default=EstadoExpediente.BORRADOR)
    paso_actual = Column(Integer, default=1)
    pasos_completados = Column(JSON, default=list)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # CRM: distribuidor (DS) y etapa del circuito de gestión (ver models/crm.ETAPAS)
    distribuidor_id = Column(Integer, ForeignKey("distribuidores.id"), nullable=True, index=True)
    etapa = Column(String(40), default="NO_INICIADO")   # planilla: al crearlo, "Proceso no iniciado"
    revision1_aprobada = Column(Boolean, default=False)   # supervisión aprobó el IPSS (falta publicarlo)
    # IPSS publicado a Syngenta, congelado: {fecha, user_id, publicacion_id, pasos: {"1": resultado, "2": resultado}}
    es_prueba = Column(Boolean, default=False)   # caso de Testing: no aparece en listados ni manda mails
    # DS real sumado a Testing para comparar con archivos resueltos: sigue siendo un DS normal
    en_testing = Column(Boolean, default=False)
    ipss = Column(JSON, nullable=True)
    # Equipo del distribuidor (lo asigna el admin): sin límite por función
    equipo = relationship("ExpedienteEquipo", cascade="all, delete-orphan", lazy="selectin")

    def ids_funcion(self, funcion: str) -> list[int]:
        return sorted(m.user_id for m in (self.equipo or []) if m.funcion == funcion)

    @property
    def front_office_ids(self) -> list[int]:
        return self.ids_funcion("front")

    @property
    def back_office_ids(self) -> list[int]:
        return self.ids_funcion("back")

    @property
    def supervisor_ids(self) -> list[int]:
        return self.ids_funcion("supervisor")

    def asignar_equipo(self, funcion: str, user_ids) -> None:
        nuevos = {int(i) for i in (user_ids or []) if i}
        self.equipo = [m for m in (self.equipo or []) if m.funcion != funcion] + [
            ExpedienteEquipo(user_id=i, funcion=funcion) for i in sorted(nuevos)]

    @property
    def ipss_publicado(self) -> bool:
        from ..services.crm_service import ipss_publicado
        return ipss_publicado(self)

    @property
    def ipss_fecha(self):
        return self.ipss.get("fecha") if isinstance(self.ipss, dict) else None
    observaciones = Column(Text, nullable=True)           # campo libre del CRM
    etapa_comentario = Column(Text, nullable=True)        # comentario del estado actual
    supervisor_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # (viejo: ahora en `equipo`)
    etapa_desde = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    archivos = relationship("Archivo", back_populates="expediente", cascade="all, delete-orphan")
    tipos_cambio = relationship("TipoCambio", back_populates="expediente", cascade="all, delete-orphan")
    resultados = relationship("ResultadoPaso", back_populates="expediente", cascade="all, delete-orphan")
    colaboradores = relationship(
        "User",
        secondary=expediente_colaboradores,
        primaryjoin="Expediente.id == expediente_colaboradores.c.expediente_id",
        secondaryjoin="User.id == expediente_colaboradores.c.user_id",
    )


class Archivo(Base):
    __tablename__ = "archivos"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id"), nullable=False)
    tipo = Column(Enum(TipoArchivo), nullable=False)
    nombre_original = Column(String(500), nullable=False)
    path = Column(String(1000), nullable=False)
    size_bytes = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Cómo leer el archivo, confirmado por el auditor en la vista previa:
    # {header_row, mapping, moneda_modo, valores_usd, confirmado_por, confirmado_en}
    config_lectura = Column(JSON, nullable=True)

    expediente = relationship("Expediente", back_populates="archivos")

    @property
    def lectura_aprobada(self) -> bool:
        """Bajada de gestión con la lectura aprobada (incluida la hoja, si el Excel tiene varias)."""
        from ..services.lectura_service import aprobada
        return aprobada(self.config_lectura, self.path)


class TipoCambio(Base):
    __tablename__ = "tipos_cambio"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id"), nullable=False)
    fecha = Column(Date, nullable=False)
    cotizacion_usd = Column(Float, nullable=False)

    expediente = relationship("Expediente", back_populates="tipos_cambio")


class ResultadoPaso(Base):
    __tablename__ = "resultados_pasos"

    id = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id"), nullable=False)
    paso = Column(Integer, nullable=False)
    subtipo = Column(String(100), nullable=False)
    datos = Column(JSON, nullable=True)
    archivo_path = Column(String(1000), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    expediente = relationship("Expediente", back_populates="resultados")


class MaestroSyngenta(Base):
    __tablename__ = "maestro_syngenta"

    id = Column(Integer, primary_key=True, index=True)
    codigo = Column(String(100), nullable=True)
    nombre_estandar = Column(String(500), nullable=False)
    principio_activo = Column(String(500), nullable=True)
    categoria = Column(String(200), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Glosario(Base):
    __tablename__ = "glosario"

    id = Column(Integer, primary_key=True, index=True)
    nombre_original = Column(String(500), nullable=False)
    nombre_estandar = Column(String(500), nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class TipoCambioMaestro(Base):
    """
    Tipos de cambio globales. Reemplazan al archivo por expediente:
    si el expediente no sube su propio archivo de TC, se usa este maestro.
    Si sube uno, el del expediente tiene prioridad.
    """
    __tablename__ = "tipos_cambio_maestro"

    id = Column(Integer, primary_key=True, index=True)
    fecha = Column(Date, nullable=False, index=True)
    cotizacion_usd = Column(Float, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class AprendizajeIA(Base):
    """
    Aprendizajes del sistema generados por el botón "Revisar con IA".

    Cuando el auditor encuentra un bug en algún paso, sube su archivo
    de referencia (la versión correcta) y Opus compara contra el output
    OGSA + los inputs originales para diagnosticar. Si el auditor aprueba
    la propuesta de fix, se aplica al expediente Y se guarda acá.

    Próximas ejecuciones de pasos pueden leer estos aprendizajes y:
      - Pasarlos como contexto adicional a las llamadas de IA
        (clasificador, smart_parser) para que la IA "aprenda" sin
        cambiar código.
      - Aplicar reglas estructuradas determinísticamente cuando son
        codificables (ej. conversión de moneda).

    No reemplaza fixes de código — es complementario y reversible
    (se puede desactivar borrando o marcando activo=False).
    """
    __tablename__ = "aprendizajes_ia"

    id = Column(Integer, primary_key=True, index=True)
    paso = Column(Integer, nullable=False, index=True)
    titulo = Column(String(300), nullable=False)
    descripcion = Column(String(3000), nullable=False)
    causa_raiz = Column(String(2000), nullable=True)
    # Fix aplicado al expediente origen (qué cambió). Puede ser:
    #   {"tipo": "edicion_filas", "cambios": [...]}
    #   {"tipo": "re_ejecucion_override", "override": {...}}
    fix_aplicado = Column(JSON, nullable=True)
    # Regla estructurada universal (cuándo aplica, qué hacer). Puede ser
    # None si el aprendizaje es solo descriptivo (texto para la IA).
    # Ejemplo:
    #   {"cuando": {"moneda_in": ["DOLAR"], "tc_archivo_gt": 1},
    #    "entonces": {"dividir_monto_por": "tc_archivo"}}
    regla_estructurada = Column(JSON, nullable=True)
    expediente_origen_id = Column(Integer, ForeignKey("expedientes.id", ondelete="SET NULL"),
                                   nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    confianza_ia = Column(Float, nullable=True)        # 0..1, lo que dijo Opus
    activo = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class LogEvento(Base):
    """
    Log estructurado por expediente. Captura qué pasó en cada paso
    (ejecución, duración, archivos procesados, mappings detectados, errores).
    Pensado para que el rol TECNICO pueda debuggear sin pedir acceso al server.
    """
    __tablename__ = "logs_evento"

    id            = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"),
                          nullable=True, index=True)
    user_id       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    paso          = Column(Integer, nullable=True)              # 1..6 o null
    nivel         = Column(String(20), default="info", nullable=False)  # info|warning|error
    evento        = Column(String(100), nullable=False)         # tag corto: "paso_ejecutado"
    mensaje       = Column(String(2000), nullable=False)        # texto humano
    contexto      = Column(JSON, nullable=True)                 # datos estructurados
    duracion_ms   = Column(Integer, nullable=True)              # si aplica
    created_at    = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class AnotacionConciliacion(Base):
    """
    Anotaciones manuales del auditor sobre comprobantes de la conciliación.
    Una por (expediente, paso, comprobante_key). Persiste entre sesiones.

    Uso principal: completar datos faltantes en SOLO_ARCA (gestión no encontró
    el comprobante) y clasificar si es o no agroquímico para el Análisis Producto Ventas.
    """
    __tablename__ = "anotaciones_conciliacion"

    id            = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True)
    paso          = Column(Integer, nullable=False, default=1)
    # Clave del comprobante en la conciliación, ej: "FC-00001-00000034"
    comprobante_key = Column(String(100), nullable=False)

    # Datos del comprobante (readonly desde ARCA, completables manualmente)
    tipo    = Column(String(10), nullable=True)
    numero  = Column(String(30), nullable=True)
    fecha   = Column(String(20), nullable=True)

    # Datos de Gestión ingresados manualmente
    cliente          = Column(String(500), nullable=True)
    monto_gestion_usd = Column(Float, nullable=True)

    # Clasificación agroquímico
    es_agroquimico = Column(Boolean, nullable=True)   # None = sin responder
    producto       = Column(String(500), nullable=True)
    cantidad       = Column(Float, nullable=True)
    unidad         = Column(String(50), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ChatMensaje(Base):
    """
    Conversación del auditor con la IA sobre el análisis de un paso
    (por ahora, el análisis de diferencias del Cruce de Base de Datos). Se guarda por
    expediente para que cualquier colaborador pueda retomarla.
    """
    __tablename__ = "chat_mensajes"

    id            = Column(Integer, primary_key=True, index=True)
    expediente_id = Column(Integer, ForeignKey("expedientes.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    paso          = Column(Integer, nullable=False, default=1)
    rol           = Column(String(20), nullable=False)       # "user" | "assistant"
    contenido     = Column(Text, nullable=False)
    user_id       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at    = Column(DateTime, default=datetime.utcnow, nullable=False)
