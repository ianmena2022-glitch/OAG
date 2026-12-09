"""Nombres de los pasos como se muestran (lenguaje O&G: sin "Paso N")."""
NOMBRE_PASO = {
    1: "Cruce de Base de Datos",
    2: "Análisis Producto Ventas",
    3: "Cruce CRM",
    4: "Análisis de Compras",
    5: "Informe Ejecutivo",
}


def nombre_paso(n) -> str:
    try:
        return NOMBRE_PASO.get(int(n), str(n))
    except (TypeError, ValueError):
        return str(n)
