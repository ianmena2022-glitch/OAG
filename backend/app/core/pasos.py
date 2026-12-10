"""Pasos de la auditoría: número (= posición) y nombre como se muestra."""
NOMBRE_PASO = {
    1: "Cruce de Base de Datos",
    2: "Tabla de Apertura",
    3: "Análisis Producto Ventas",
    4: "Cruce CRM",
    5: "Informe Ejecutivo",
}

PASOS_ACTIVOS = (1, 2, 3, 4, 5)

# Datos de pasos dados de baja: quedan guardados con estos números (no se muestran).
PASO_ARCHIVADO_COMPRAS = 104   # ex Análisis de Compras
PASO_ARCHIVADO_GLOSARIO = 106  # ex informe con glosario


def nombre_paso(n) -> str:
    try:
        return NOMBRE_PASO.get(int(n), str(n))
    except (TypeError, ValueError):
        return str(n)
