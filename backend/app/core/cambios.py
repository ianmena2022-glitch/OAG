"""Novedades en vivo: qué cambió en la base, para que las pantallas abiertas se actualicen al instante.

Cada vez que se confirma un cambio se anota (tabla, distribuidor) con un número creciente. Las
apps dejan un pedido abierto (GET /api/en-vivo) que se responde apenas hay algo nuevo.
Vale para un solo proceso web; las ejecuciones en otro proceso avisan al terminar y por etapa."""
import asyncio
import contextvars
import threading
import uuid
from collections import deque

from sqlalchemy import event
from sqlalchemy.orm import Session

ARRANQUE = uuid.uuid4().hex[:8]     # cambia si el servidor se reinicia: la app vuelve a pedir todo
_cond = threading.Lock()
_num = 0
_cola: deque = deque(maxlen=2000)   # (número, tabla, expediente_id | None)
_espera: set = set()                # (loop, asyncio.Event) de los pedidos abiertos

# Los pedidos de solo lectura (GET) a veces guardan algo (ej. completar un borrador al abrirlo).
# No se avisan: si no, cada lectura dispararía otra lectura.
es_lectura: contextvars.ContextVar[bool] = contextvars.ContextVar("es_lectura", default=False)

# Se escriben en cada paso y no cambian ninguna pantalla en uso (el panel de logs se actualiza solo)
_SIN_AVISO = {"logs_evento"}


def avisar(cambios) -> None:
    """cambios: iterable de (tabla, expediente_id o None)."""
    global _num
    cambios = [c for c in set(cambios) if c[0] not in _SIN_AVISO]
    if not cambios:
        return
    with _cond:
        for tabla, exp in cambios:
            _num += 1
            _cola.append((_num, tabla, exp))
        esperando = list(_espera)
    for loop, ev in esperando:
        try:
            loop.call_soon_threadsafe(ev.set)
        except RuntimeError:        # el loop ya se cerró
            pass


def desde(n: int):
    """(último número, [(tabla, exp)], completo?). completo=False: se perdieron cambios viejos."""
    with _cond:
        completo = n >= (_cola[0][0] - 1 if _cola else _num) and n <= _num
        vistos, out = set(), []
        for num, tabla, exp in _cola:
            if num > n and (tabla, exp) not in vistos:
                vistos.add((tabla, exp))
                out.append((tabla, exp))
        return _num, out, completo


async def esperar(n: int, segundos: float):
    """Espera hasta que haya algo después de n (o se cumpla el tiempo)."""
    ev = asyncio.Event()
    yo = (asyncio.get_running_loop(), ev)
    with _cond:
        _espera.add(yo)
        hay = _num != n
    try:
        if not hay:
            try:
                await asyncio.wait_for(ev.wait(), segundos)
            except asyncio.TimeoutError:
                pass
            else:
                await asyncio.sleep(0.05)     # juntar los cambios que se confirman seguidos
    finally:
        with _cond:
            _espera.discard(yo)
    return desde(n)


def _exp_de(obj):
    if obj.__tablename__ == "expedientes":
        return obj.id
    return getattr(obj, "expediente_id", None)


def conectar() -> None:
    """Escucha todos los guardados de la app (solo en el proceso web)."""

    @event.listens_for(Session, "after_flush")
    def _juntar(session, _ctx):
        if es_lectura.get():
            return
        pend = session.info.setdefault("cambios", set())
        for obj in list(session.new) + list(session.deleted) + [o for o in session.dirty if session.is_modified(o)]:
            if hasattr(obj, "__tablename__"):
                pend.add((obj.__tablename__, _exp_de(obj)))

    @event.listens_for(Session, "do_orm_execute")
    def _masivos(st):
        if (st.is_update or st.is_delete or st.is_insert) and not es_lectura.get():
            tabla = getattr(getattr(st.bind_mapper, "local_table", None), "name", None)
            if tabla:
                st.session.info.setdefault("cambios", set()).add((tabla, None))

    @event.listens_for(Session, "after_commit")
    def _listo(session):
        pend = session.info.pop("cambios", None)
        if pend:
            avisar(pend)

    @event.listens_for(Session, "after_rollback")
    def _nada(session):
        session.info.pop("cambios", None)
