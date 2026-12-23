"""Datos → JSON sin sorpresas (fechas, números de numpy, NaN)."""
import json
import math

from fastapi.encoders import jsonable_encoder

MAX_FILAS = 50      # las tablas completas se piden aparte (GET .../resultado)


def _limpio(x):
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _limpio(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_limpio(v) for v in x]
    return x


def liviano(x):
    """Lo que devuelve un paso, para guardar en la ejecución: las listas largas van recortadas."""
    if isinstance(x, dict):
        x = {k: (v[:MAX_FILAS] if isinstance(v, list) else v) for k, v in x.items()}
    x = _limpio(jsonable_encoder(x))
    json.dumps(x, allow_nan=False)
    return x


def respuesta_json(datos):
    """Para resultados grandes (un cruce puede tener 100.000 comprobantes): se escribe de una vez,
    sin recorrer cada valor como hace FastAPI."""
    import orjson
    from fastapi.responses import Response
    return Response(orjson.dumps(datos, default=str, option=orjson.OPT_SERIALIZE_NUMPY | orjson.OPT_NON_STR_KEYS),
                    media_type="application/json")
