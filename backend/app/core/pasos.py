"""Nombres de los pasos como se muestran (lenguaje O&G: sin "Paso N")."""
NOMBRE_PASO = {
    1: "Cruce de Base de Datos",
    2: "Análisis Producto Ventas",
    3: "Cruce CRM",
    5: "Informe Ejecutivo",
    7: "Tabla de Apertura",
}


# Orden de los pasos. Los números son internos (no se muestran): el Análisis de
# Compras (ex 4) se dio de baja y la Tabla de Apertura (7) se agregó entre el
# Cruce de Base de Datos y el Análisis Producto Ventas, sin renumerar datos guardados.
PASOS_ACTIVOS = (1, 7, 2, 3, 5)


def nombre_paso(n) -> str:
    try:
        return NOMBRE_PASO.get(int(n), str(n))
    except (TypeError, ValueError):
        return str(n)
