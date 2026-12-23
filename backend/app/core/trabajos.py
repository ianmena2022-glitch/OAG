"""Ejecuciones largas en procesos aparte: mientras un cruce calcula, el resto de la app
responde igual de rápido (antes compartían el mismo proceso y todos esperaban).

@en_segundo_plano(router, ruta, tipo) registra el POST y corre la función original en otro
proceso. La función no cambia: sigue recibiendo ids, db y current_user, y devolviendo lo mismo."""
import inspect
import multiprocessing
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import TimeoutError as Demora
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from . import cambios
from .database import SessionLocal, get_db
from .deps import get_current_user
from ..models.ejecucion import CORRIENDO, ERROR, INTERRUMPIDA, OK, Ejecucion
from ..models.user import User

MAX_A_LA_VEZ = int(os.environ.get("EJECUCIONES_A_LA_VEZ", "4"))
_lock = threading.Lock()
_pool = None
_futuros: dict = {}
INTERRUMPIDO = "Se cortó porque el servidor se reinició. Volvé a ejecutarlo."


def _crear_pool():
    return ProcessPoolExecutor(MAX_A_LA_VEZ, mp_context=multiprocessing.get_context("spawn"), initializer=_preparar)


def _preparar():
    """En el proceso nuevo: dejar cargado lo pesado (pandas, los pasos)."""
    from ..api.routes import pasos, testing  # noqa: F401


def _enviar(*args):
    global _pool
    with _lock:
        for intento in (1, 2):
            if _pool is None:
                _pool = _crear_pool()
            try:
                return _pool.submit(_correr, *args)
            except BrokenProcessPool:       # un proceso se cayó (ej. sin memoria): se arma de nuevo
                _pool = None
                if intento == 2:
                    raise


def iniciar() -> None:
    """Al arrancar el servidor: lo que quedó "corriendo" se cortó con el reinicio. Deja un proceso listo."""
    db = SessionLocal()
    try:
        db.query(Ejecucion).filter(Ejecucion.estado == CORRIENDO).update(
            {"estado": INTERRUMPIDA, "error": INTERRUMPIDO, "fin": datetime.utcnow()})
        db.commit()
    finally:
        db.close()
    global _pool
    with _lock:
        if _pool is None:
            _pool = _crear_pool()
        for _ in range(min(2, MAX_A_LA_VEZ)):       # dos listos: dos personas ejecutan sin esperar el arranque
            _pool.submit(time.sleep, 1)


def cerrar() -> None:
    """Al apagar el servidor: no esperar a que terminen los cálculos."""
    global _pool
    with _lock:
        if _pool is not None:
            for p in list((_pool._processes or {}).values()):
                p.terminate()
            _pool.shutdown(wait=False, cancel_futures=True)
            _pool = None


# ── En el proceso de la ejecución ─────────────────────────────────────────────

def _correr(ejec_id: int, modulo: str, funcion: str, kwargs: dict, user_id: int, pedido: tuple, anio):
    import gc
    import importlib
    import traceback

    from . import progreso
    from .serial import liviano
    db, db_etapa = SessionLocal(), SessionLocal()

    def _etapa(texto):
        db_etapa.query(Ejecucion).filter(Ejecucion.id == ejec_id).update({"etapa": texto})
        db_etapa.commit()
    progreso.conectar(_etapa)
    estado, codigo, error, resultado = OK, None, None, None
    try:
        user = db.get(User, user_id)
        user._pedido, user._anio = pedido, anio
        fn = getattr(importlib.import_module(modulo), funcion)
        resultado = liviano(fn(**kwargs, db=db, current_user=user))
    except HTTPException as e:
        db.rollback()
        estado, codigo, error = ERROR, e.status_code, str(e.detail)
    except Exception as e:
        db.rollback()
        traceback.print_exc()
        estado, codigo, error = ERROR, 500, f"{type(e).__name__}: {e}"
    finally:
        progreso.conectar(None)
        db.close()
    try:
        db_etapa.query(Ejecucion).filter(Ejecucion.id == ejec_id).update(
            {"estado": estado, "codigo_error": codigo, "error": error, "resultado": resultado,
             "etapa": None, "fin": datetime.utcnow()})
        db_etapa.commit()
    finally:
        db_etapa.close()
        gc.collect()
    return estado, codigo, error, resultado


# ── En el proceso web ─────────────────────────────────────────────────────────

def _seguir(ejec_id: int, exp_id: int, futuro) -> None:
    """Avisa a las pantallas cada cambio de etapa y el final."""
    db = SessionLocal()
    visto = None
    try:
        while True:
            try:
                futuro.result(timeout=0.7)
                break
            except Demora:
                e = db.query(Ejecucion.etapa).filter(Ejecucion.id == ejec_id).scalar()
                # Un resultado guardado a mitad de camino (el cruce antes que la IA) también se avisa
                if e != visto:
                    visto = e
                    cambios.avisar([("ejecuciones", exp_id), ("resultados_pasos", exp_id), ("expedientes", exp_id)]
                                   if (e or "").startswith("IA") else [("ejecuciones", exp_id)])
                db.rollback()
            except Exception as ex:         # el proceso se cayó sin poder anotarlo
                texto = ("El servidor se quedó sin memoria o se cortó la ejecución. Volvé a intentarlo."
                         if isinstance(ex, BrokenProcessPool) else f"{type(ex).__name__}: {ex}")
                db.query(Ejecucion).filter(Ejecucion.id == ejec_id, Ejecucion.estado == CORRIENDO).update(
                    {"estado": ERROR, "codigo_error": 500, "error": texto, "etapa": None, "fin": datetime.utcnow()})
                db.commit()
                break
    finally:
        db.close()
        _futuros.pop(ejec_id, None)
        cambios.avisar([(t, exp_id) for t in ("ejecuciones", "resultados_pasos", "expedientes", "historial_etapas",
                                              "notificaciones", "testing_comparaciones", "testing_problemas")])


def _titulo(e: Ejecucion) -> str:
    from .pasos import nombre_paso
    n = nombre_paso(e.paso)
    return {"hipotesis": f"Análisis de la IA ({n})", "comparacion": f"Comparación de Testing ({n})"}.get(e.tipo, n)


def a_json(e: Ejecucion, usuarios: dict, ds: dict, con_resultado=False) -> dict:
    out = {"id": e.id, "expediente_id": e.expediente_id, "ds": ds.get(e.expediente_id), "tipo": e.tipo, "paso": e.paso,
           "titulo": _titulo(e), "estado": e.estado, "etapa": e.etapa, "error": e.error, "user_id": e.user_id,
           "usuario": usuarios.get(e.user_id), "codigo_error": e.codigo_error, "visto": e.visto is not False,
           # segundos y no fecha: el reloj de cada PC puede estar corrido
           "segundos": int(((e.fin or datetime.utcnow()) - e.inicio).total_seconds())}
    if con_resultado:
        out["resultado"] = e.resultado
    return out


def json_de(db, ejecuciones, con_resultado=False) -> list:
    from ..models.expediente import Expediente
    us = {i: n for i, n in db.query(User.id, User.nombre)}
    ids = {e.expediente_id for e in ejecuciones}
    ds = {i: n for i, n in db.query(Expediente.id, Expediente.nombre_distribuidor).filter(Expediente.id.in_(ids))}
    return [{**a_json(e, us, ds, con_resultado), "estimado": _estimado(db, e) if e.estado == CORRIENDO else None}
            for e in ejecuciones]


def _estimado(db, e: Ejecucion):
    """Segundos que tardó la última vez en este mismo distribuidor (None si es la primera: el tamaño
    de los archivos cambia tanto entre distribuidores que el tiempo de otro no sirve)."""
    ult = (db.query(Ejecucion.inicio, Ejecucion.fin)
           .filter(Ejecucion.expediente_id == e.expediente_id, Ejecucion.tipo == e.tipo, Ejecucion.paso == e.paso,
                   Ejecucion.estado == OK, Ejecucion.fin.isnot(None))
           .order_by(Ejecucion.id.desc()).first())
    return max(1, int((ult.fin - ult.inicio).total_seconds())) if ult else None


def marcar_vistas(db, user_id: int, exp_id: int, paso: int, comparacion: bool) -> None:
    """El usuario entró a ver ese paso (o la comparación de Testing): sus ejecuciones terminadas ya no avisan."""
    q = db.query(Ejecucion).filter(Ejecucion.user_id == user_id, Ejecucion.expediente_id == exp_id, Ejecucion.paso == paso,
                                   Ejecucion.estado != CORRIENDO, Ejecucion.visto.is_(False))
    q = q.filter(Ejecucion.tipo == "comparacion") if comparacion else q.filter(Ejecucion.tipo != "comparacion")
    if q.update({"visto": True}, synchronize_session=False):
        db.commit()
        cambios.avisar([("ejecuciones", exp_id)])


def _se_pisan(tipo_a, paso_a, tipo_b, paso_b) -> bool:
    """Dos pasos del mismo distribuidor no corren a la vez (uno usa el resultado del otro). La
    comparación de Testing solo choca con su mismo paso."""
    if "comparacion" in (tipo_a, tipo_b):
        return paso_a == paso_b
    return True


def _lanzar(db, exp_id, tipo, paso, user, modulo, funcion, kwargs):
    with _lock_ds:
        otra = next((o for o in db.query(Ejecucion).filter(Ejecucion.expediente_id == exp_id, Ejecucion.estado == CORRIENDO)
                     if _se_pisan(o.tipo, o.paso, tipo, paso)), None)
        if otra:
            j = json_de(db, [otra])[0]
            hace = f"{j['segundos'] // 60} min" if j["segundos"] >= 60 else f"{j['segundos']} s"
            raise HTTPException(409, f"Ya se está ejecutando {j['titulo']} en este distribuidor "
                                     f"(lo inició {j['usuario'] or 'otro usuario'} hace {hace}). "
                                     f"El resultado aparece solo cuando termina.")
        marcar_vistas(db, user.id, exp_id, paso, tipo == "comparacion")     # la anterior ya no importa
        e = Ejecucion(expediente_id=exp_id, tipo=tipo, paso=paso, user_id=user.id, etapa="Preparando")
        db.add(e)
        db.commit()
    fut = _enviar(e.id, modulo, funcion, kwargs, user.id, user._pedido, user._anio)
    _futuros[e.id] = fut
    threading.Thread(target=_seguir, args=(e.id, exp_id, fut), daemon=True).start()
    return e, fut


_lock_ds = threading.Lock()


def en_segundo_plano(router, ruta: str, tipo: str, paso: int = None, acceso=None):
    """Decorador para un POST largo. Con el encabezado X-Segundo-Plano responde enseguida (202) con la
    ejecución en curso; sin él (versiones anteriores de la app) espera y responde como siempre."""
    def deco(fn):
        params = [p for n, p in inspect.signature(fn).parameters.items() if n not in ("db", "current_user")]

        def endpoint(request: Request, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user), **kw):
            from ..api.routes.expedientes import _get_exp
            (acceso or _get_exp)(kw["exp_id"], db, current_user)
            e, fut = _lanzar(db, kw["exp_id"], tipo, kw.get("paso", paso), current_user, fn.__module__, fn.__name__, kw)
            segundo_plano = bool(request.headers.get("x-segundo-plano"))
            ejec_id = e.id
            db.close()                      # no retener una conexión mientras se espera
            try:
                # Lo que falla enseguida (falta un archivo, etc.) se responde directo
                estado, codigo, error, resultado = fut.result(timeout=1.2 if segundo_plano else None)
            except Demora:
                j = json_de(db, [db.get(Ejecucion, ejec_id)])[0]
                return JSONResponse({"ejecucion": j}, status_code=202)
            except Exception:
                raise HTTPException(500, "La ejecución se cortó en el servidor. Volvé a intentarlo.")
            if estado != OK:
                raise HTTPException(codigo or 500, error)
            return JSONResponse(resultado)

        propios = [inspect.Parameter("request", inspect.Parameter.KEYWORD_ONLY, annotation=Request),
                   inspect.Parameter("db", inspect.Parameter.KEYWORD_ONLY, annotation=Session, default=Depends(get_db)),
                   inspect.Parameter("current_user", inspect.Parameter.KEYWORD_ONLY, annotation=User,
                                     default=Depends(get_current_user))]
        endpoint.__signature__ = inspect.Signature(
            [p.replace(kind=inspect.Parameter.KEYWORD_ONLY) for p in params] + propios)
        endpoint.__name__ = f"lanzar_{fn.__name__}"
        endpoint.__doc__ = fn.__doc__
        router.post(ruta)(endpoint)
        return fn
    return deco
