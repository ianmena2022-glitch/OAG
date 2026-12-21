"""Declaración de Integridad de Información: el modelo de O&G completado con los datos del DS.
Va adjunta al mail del reporte final; el DS la devuelve firmada y escaneada."""
import io
import os
import re
import zipfile
from xml.sax.saxutils import escape

PLANTILLA = os.path.join(os.path.dirname(os.path.dirname(__file__)), "plantillas", "declaracion_integridad.docx")


def _cuit(c) -> str:
    d = re.sub(r"\D", "", str(c or ""))
    return f"{d[:2]}-{d[2:10]}-{d[10:]}" if len(d) == 11 else str(c or "").strip()


def generar(exp) -> tuple[str, bytes]:
    """(nombre del archivo, contenido .docx) con razón social, CUIT y período del expediente."""
    nombre = (exp.nombre_distribuidor or "").strip()
    cuit = _cuit(exp.cuit_distribuidor)
    valores = {
        "ds_cuit": f"{nombre}, CUIT {cuit}," if cuit else f"{nombre},",
        "ds": nombre,
        "anio": str(exp.anio_analisis or ""),
    }
    salida = io.BytesIO()
    with zipfile.ZipFile(PLANTILLA) as z, zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as o:
        for it in z.infolist():
            data = z.read(it.filename)
            if it.filename == "word/document.xml":
                x = data.decode("utf-8")
                for k, v in valores.items():
                    x = x.replace("{{" + k + "}}", escape(v))
                data = x.encode("utf-8")
            o.writestr(it, data)
    return f"Declaración de Integridad de Información - {nombre} {exp.anio_analisis}.docx", salida.getvalue()
