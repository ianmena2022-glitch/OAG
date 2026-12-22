"""Lectura de las respuestas JSON de la IA.

En respuestas largas la IA a veces deja una comilla sin escapar o una coma de menos, y json.loads
falla aunque el contenido esté completo. Se intenta primero la lectura normal y, si falla, se
repara el texto (json-repair) en vez de perder la respuesta.
"""
import json
import re

from json_repair import repair_json


def cargar(texto: str):
    """json.loads que, si la IA dejó un error de formato, repara el texto. Sirve para objetos y listas.
    Si no se puede reparar, lanza json.JSONDecodeError como json.loads."""
    try:
        return json.loads(texto)
    except json.JSONDecodeError as e:
        out = repair_json(texto or "", return_objects=True)
        if out in ("", None) or (isinstance(out, (dict, list)) and not out and (texto or "").strip() not in ("{}", "[]")):
            raise e
        print(f"[ia] JSON reparado ({len(texto or '')} caracteres)")
        return out


def extraer_json(texto: str, error: str = "La IA no devolvió una respuesta válida") -> dict:
    t = (texto or "").strip()
    if "```" in t:                                   # bloque ```json ... ```
        partes = t.split("```")
        if len(partes) >= 3:
            t = partes[1].removeprefix("json").strip()
    m = re.search(r"\{[\s\S]*\}", t)
    if not m:
        raise ValueError(error)
    crudo = m.group(0)
    try:
        out = cargar(crudo)
    except json.JSONDecodeError:
        raise ValueError(error)
    if not isinstance(out, dict):
        raise ValueError(error)
    return out
