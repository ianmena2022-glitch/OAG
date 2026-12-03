from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Date, Float
from ..core.database import Base


class StockTercero(Base):
    """Stock de productos de la competencia en cada DS (archivo consolidado que
    pasa Syngenta). No aplica a todos los DS: solo a los que figuran."""
    __tablename__ = "stock_terceros"

    id = Column(Integer, primary_key=True, index=True)
    anio = Column(Integer, index=True)
    cuit = Column(String(20), index=True)          # solo dígitos
    nombre_ds = Column(String(255))
    empresa = Column(String(255))                  # empresa de la competencia
    producto = Column(String(255))                 # nombre comercial
    principio_activo = Column(String(255))
    activo = Column(String(255))
    volumen = Column(Float)
    presentacion = Column(String(120))
    fecha = Column(Date, nullable=True)
    archivo = Column(String(500))
    created_at = Column(DateTime, default=datetime.utcnow)
