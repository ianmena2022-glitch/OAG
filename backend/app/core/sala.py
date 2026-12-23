"""Trabajo en conjunto: quién está en cada distribuidor, sus cursores, qué está editando y la vista
compartida de las tablas (filtros, orden, búsqueda y página).

Todo vive en memoria (el servidor corre en un solo proceso) y nada pasa por la base: si el servidor
se reinicia, las pantallas se vuelven a conectar y reponen la vista. Mensajes (JSON, `t` = tipo):

  de la pantalla → hola {token} · estoy {exp, paso, tab, solo, aus, vistas?} · cur {c} · marca {m}
                   · vista {tabla, cambio, n}
  del servidor  → hola {yo, arranque} · personas {p} · sala {exp, vistas, marcas} · curs {c}
                   · marca {de, m} · vista {tabla, v, de, n}

El orden en que el servidor recibe los cambios de vista es el que vale para todos: cada cambio vuelve
también a quien lo hizo, y así las pantallas terminan siempre iguales aunque dos personas toquen a la vez.
"""
import asyncio
import itertools

import orjson

LIMPIAR_TRAS = 60       # segundos con la sala vacía antes de olvidar los filtros (aguanta recargar la página)
CADA = 0.04             # cada cuánto se manda lo acumulado a cada pantalla
COLA_MAX = 2000         # pantalla que no llega a recibir: se corta y se reconecta sola
COLORES = 12
_CAMPOS_VISTA = {"filtros", "orden", "buscar", "pagina", "buscarGrilla"}
MAX_TABLAS = 60

_ids = itertools.count(1)
conexiones: dict[int, "Conexion"] = {}
salas: dict[int, dict] = {}         # distribuidor → vistas de sus tablas
_avisar_pendiente = False


class Conexion:
    def __init__(self, ws, user_id: int, nombre: str, visibles):
        self.id, self.ws, self.user_id, self.nombre = next(_ids), ws, user_id, nombre
        self.visibles = visibles            # None = todos
        self.exp, self.paso, self.tab, self.solo, self.aus = None, None, None, False, False
        self.cur, self.marca = None, None
        self.cola: list = []
        self.cursores: dict = {}            # solo importa el último de cada persona
        self.hay = asyncio.Event()
        usados = {c.user_id: c.color for c in conexiones.values()}
        libres = [i for i in range(COLORES) if i not in usados.values()]
        self.color = usados.get(user_id, libres[0] if libres else user_id % COLORES)

    def mandar(self, m: dict):
        self.cola.append(m)
        self.hay.set()

    def ve(self, exp) -> bool:
        return exp is None or self.visibles is None or exp in self.visibles


async def repartir(c: Conexion):
    """Manda a una pantalla lo que se fue juntando. Una conexión lenta no demora a las demás."""
    while True:
        await c.hay.wait()
        c.hay.clear()
        if len(c.cola) > COLA_MAX:
            return
        lote, c.cola = c.cola, []
        if c.cursores:
            lote.append({"t": "curs", "c": list(c.cursores.items())})
            c.cursores = {}
        await c.ws.send_text(orjson.dumps(lote).decode())
        await asyncio.sleep(CADA)


def _en(exp, menos=None):
    return [c for c in conexiones.values() if c.exp == exp and c is not menos]


def _personas(para: Conexion) -> list:
    return [{"id": c.id, "u": c.user_id, "nombre": c.nombre, "color": c.color, "exp": c.exp if para.ve(c.exp) else None,
             "paso": c.paso, "tab": c.tab, "solo": c.solo, "aus": c.aus} for c in conexiones.values()]


def _avisar_personas():
    """Junta los movimientos seguidos en un solo aviso."""
    global _avisar_pendiente
    if _avisar_pendiente:
        return
    _avisar_pendiente = True

    def ya():
        global _avisar_pendiente
        _avisar_pendiente = False
        for c in conexiones.values():
            c.mandar({"t": "personas", "p": _personas(c)})
    asyncio.get_running_loop().call_later(0.05, ya)


def entrar(c: Conexion):
    conexiones[c.id] = c
    _avisar_personas()


def salir(c: Conexion):
    conexiones.pop(c.id, None)
    _dejar(c)
    _avisar_personas()


def _dejar(c: Conexion):
    exp, c.exp, c.cur, c.marca = c.exp, None, None, None
    if exp is None:
        return
    for o in _en(exp):
        o.cursores[c.id] = None
        o.mandar({"t": "marca", "de": c.id, "m": None})
    if not _en(exp):
        def limpiar():
            if not _en(exp):
                salas.pop(exp, None)
        asyncio.get_running_loop().call_later(LIMPIAR_TRAS, limpiar)


def ubicar(c: Conexion, m: dict, puede: bool):
    """La persona abrió un distribuidor, cambió de paso o lo dejó."""
    exp = m.get("exp") if puede else None
    if exp != c.exp:
        _dejar(c)
        c.exp = exp
        if exp is not None:
            vistas = salas.setdefault(exp, {})
            if not vistas and not _en(exp, c):      # se reinició el servidor: repone lo que tenía la pantalla
                for t, v in list((m.get("vistas") or {}).items())[:MAX_TABLAS]:
                    vistas[str(t)[:60]] = _limpia(v)
            c.mandar({"t": "sala", "exp": exp, "vistas": vistas, "marcas": [(o.id, o.marca) for o in _en(exp, c) if o.marca]})
    c.paso, c.tab = m.get("paso"), m.get("tab")
    c.solo, c.aus = bool(m.get("solo")), bool(m.get("aus"))
    _avisar_personas()


def _limpia(v) -> dict:
    return {k: x for k, x in v.items() if k in _CAMPOS_VISTA} if isinstance(v, dict) else {}


def recibir(c: Conexion, m: dict):
    """Lo que se reenvía a quienes están en el mismo distribuidor."""
    if c.exp is None:
        return
    t = m.get("t")
    if t == "cur":
        c.cur = m.get("c")
        for o in _en(c.exp, c):
            o.cursores[c.id] = c.cur
            o.hay.set()
    elif t == "marca":
        c.marca = m.get("m")
        for o in _en(c.exp, c):
            o.mandar({"t": "marca", "de": c.id, "m": c.marca})
    elif t == "vista":
        tabla, vistas = str(m.get("tabla"))[:60], salas.setdefault(c.exp, {})
        if tabla not in vistas and len(vistas) >= MAX_TABLAS:
            return
        vistas[tabla] = {**vistas.get(tabla, {}), **_limpia(m.get("cambio"))}
        for o in _en(c.exp):
            o.mandar({"t": "vista", "tabla": tabla, "v": vistas[tabla], "de": c.id, "n": m.get("n")})
