"""En qué anda una ejecución ("Leyendo archivo 3 de 12"). Fuera de una ejecución no hace nada."""
import time

_avisar = None
_ultimo = {"t": 0.0, "texto": None}


def conectar(funcion) -> None:
    """La usa el proceso que corre la ejecución: funcion(texto) guarda la etapa."""
    global _avisar
    _avisar = funcion
    _ultimo.update(t=0.0, texto=None)


def etapa(texto: str) -> None:
    if _avisar is None or texto == _ultimo["texto"]:
        return
    _ultimo.update(t=time.time(), texto=texto)
    try:
        _avisar(texto[:200])
    except Exception as e:          # informar el avance nunca corta la ejecución
        print(f"[progreso] {e}")
