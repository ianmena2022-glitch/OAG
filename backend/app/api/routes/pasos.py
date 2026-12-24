"""
Rutas unificadas para ejecutar los 6 pasos de auditoría.
"""
import os
import io
import json
import zipfile
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, StreamingResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List, Optional

from ...core.database import get_db
from ...core.deps import get_current_user
from ...models.user import User
from ...models.expediente import (
    Expediente, Archivo, ResultadoPaso, MaestroSyngenta,
    AnotacionConciliacion, TipoArchivo, EstadoExpediente, TipoCambioMaestro
)
from ...services import paso1_service, paso2_service, paso3_service
from ...services import paso5_service
from ...ai.validator import validar_paso, combinar_validacion
from ...core.logger import log as _log
import time
from ...core.pasos import nombre_paso
from ...core.tabla import leer_tabla
from ...core.progreso import etapa
from ...core.trabajos import en_segundo_plano
from ...core.serial import respuesta_json

router = APIRouter(prefix="/expedientes/{exp_id}/pasos", tags=["pasos"])


def _get_exp(exp_id, db, user):
    # Misma regla que el resto de la app: dueño, admin o colaborador invitado.
    from .expedientes import _get_exp as _get_exp_con_acceso
    return _get_exp_con_acceso(exp_id, db, user)


def _get_archivo_path(exp_id, tipo, db) -> str:
    a = db.query(Archivo).filter(
        Archivo.expediente_id == exp_id,
        Archivo.tipo == tipo,
    ).first()
    if not a:
        raise HTTPException(400, f"Archivo {tipo.value} no cargado")
    if not os.path.exists(a.path):
        raise HTTPException(
            400,
            f"El archivo {tipo.value} se perdió del servidor (probablemente por un "
            f"redeploy). Volvé a subirlo desde el expediente."
        )
    return a.path


def _save_resultado(db, exp_id, paso, subtipo, datos=None, archivo_path=None):
    # Las ediciones manuales de las tablas sobreviven a volver a correr el paso
    if datos is not None:
        from ...services.tablas_service import reaplicar
        datos = reaplicar(db, exp_id, paso, subtipo, datos)
    existing = db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id,
        ResultadoPaso.paso == paso,
        ResultadoPaso.subtipo == subtipo,
    ).first()
    if existing:
        existing.datos = datos
        existing.archivo_path = archivo_path
        existing.created_at = datetime.utcnow()   # = cuándo se calculó por última vez
    else:
        db.add(ResultadoPaso(
            expediente_id=exp_id,
            paso=paso,
            subtipo=subtipo,
            datos=datos,
            archivo_path=archivo_path,
        ))
    db.commit()


PASO_FINAL = 5  # el Paso 6 (informe con glosario) se eliminó
PASO_APERTURA = 2   # Tabla de Apertura
PASO_VENTAS = 3     # Análisis Producto Ventas
PASO_CRM = 4        # Cruce CRM


def stock_del_ds(db, exp_id: int) -> list:
    """Stock de terceros del DS (por CUIT) para el año del expediente."""
    import re as _re
    from ...models.stock import StockTercero
    exp = db.get(Expediente, exp_id)
    cuit = _re.sub(r"\D", "", exp.cuit_distribuidor or "") if exp else ""
    if not cuit:
        return []
    rows = db.query(StockTercero).filter(StockTercero.cuit == cuit, StockTercero.anio == exp.anio_analisis) \
        .order_by(StockTercero.empresa, StockTercero.producto).all()
    return [{"empresa": r.empresa, "producto": r.producto, "principio_activo": r.principio_activo, "activo": r.activo,
             "volumen": r.volumen, "presentacion": r.presentacion,
             "fecha": r.fecha.isoformat() if r.fecha else None} for r in rows]


def _exigir_primera_revision(exp):
    """El Análisis Producto Ventas, el Cruce CRM y el Informe Ejecutivo son del informe final:
    se hacen después de que el IPSS (Cruce de Base de Datos + Tabla de Apertura) se aprobó
    y se publicó a Syngenta."""
    from ...services.crm_service import ipss_publicado
    if getattr(exp, "es_prueba", False):
        return          # casos de Testing: sin supervisión del IPSS
    if not ipss_publicado(exp):
        raise HTTPException(
            400, "Primero va el IPSS: con el Cruce de Base de Datos y la Tabla de Apertura hechos, mandalo a "
                 "supervisión y, cuando se apruebe, publicalo para Syngenta. Después se sigue con el informe final.")


def _marcar_paso_completado(exp, paso, db):
    # IMPORTANTE: hacer una COPIA de la lista. Si modificamos in-place la lista
    # existente y reasignamos la misma referencia, SQLAlchemy no detecta el
    # cambio en la columna JSON y el commit es un no-op. Esto hacía que solo
    # Cruce de Base de Datos se marcara (porque arrancaba en None) y los siguientes nunca.
    completados = list(exp.pasos_completados or [])
    if paso not in completados:
        completados.append(paso)
    exp.pasos_completados = completados
    from ...core.pasos import PASOS_ACTIVOS
    pendientes = [p for p in PASOS_ACTIVOS if p not in completados]
    exp.paso_actual = pendientes[0] if pendientes else PASOS_ACTIVOS[-1]
    if PASO_FINAL in completados:
        exp.estado = EstadoExpediente.COMPLETADO
    elif completados:
        exp.estado = EstadoExpediente.EN_PROCESO
    from ...services.crm_service import avance_automatico_por_paso
    avance_automatico_por_paso(db, exp)
    db.commit()


def _log_paso_inicio(db, exp_id, user_id, paso):
    _log(db, expediente_id=exp_id, user_id=user_id, paso=paso,
         nivel="info", evento="paso_iniciado", mensaje=f"{nombre_paso(paso)} iniciado")
    # CRM: ejecutar los Cruce de Base de Datos y Análisis Producto Ventas lleva a la etapa 5 y los Cruce CRM, Análisis de Compras e Informe Ejecutivo a la 8
    try:
        from ...services.crm_service import avance_al_ejecutar
        exp = db.get(Expediente, exp_id)
        if exp:
            avance_al_ejecutar(db, exp, paso, user_id)
    except Exception as e:
        print(f"[crm] avance al ejecutar el paso {paso}: {e}")


def _log_paso_fin(db, exp_id, user_id, paso, t0, contexto=None):
    _log(db, expediente_id=exp_id, user_id=user_id, paso=paso,
         nivel="info", evento="paso_completado",
         mensaje=f"{nombre_paso(paso)} ejecutado correctamente",
         contexto=contexto, duracion_ms=int((time.time() - t0) * 1000))


def _log_paso_error(db, exp_id, user_id, paso, t0, exc, tb_str=None):
    _log(db, expediente_id=exp_id, user_id=user_id, paso=paso,
         nivel="error", evento="paso_error",
         mensaje=f"{nombre_paso(paso)} falló: {type(exc).__name__}: {str(exc)[:500] or '(sin mensaje)'}",
         contexto={"traceback": tb_str} if tb_str else None,
         duracion_ms=int((time.time() - t0) * 1000))


def _safe_validar(db, exp_id: int, paso: int, build_validacion):
    """
    Corre la validación (IA + guardas) de forma defensiva. Si algo falla
    (red, API, serialización, etc.) NO bloquea el avance del paso — devuelve
    una validación vacía y deja un mensaje en logs.

    Llamarse SIEMPRE después de _marcar_paso_completado para que el paso quede
    marcado como hecho aunque la validación falle.

    Agrega automáticamente cross-step consistency checks (Capa 2).
    """
    try:
        validacion = build_validacion() or {}
        # ── Cross-step checks ──────────────────────────────────────────
        try:
            extras = _cross_step_checks(db, exp_id, paso)
            if extras:
                validacion = dict(validacion or {})
                alertas = list(validacion.get("alertas") or [])
                alertas.extend(extras)
                validacion["alertas"] = alertas
                # Si hay alguna alerta crítica, elevar la severidad global
                if any(a.get("nivel") == "error" for a in extras):
                    validacion["severidad"] = "error"
                elif any(a.get("nivel") == "warning" for a in extras) \
                        and validacion.get("severidad") in (None, "info"):
                    validacion["severidad"] = "warning"
        except Exception as e:
            print(f"[PASO {paso}] cross-step checks fallaron (no bloquea): {e}")

        _save_resultado(db, exp_id, paso, "validacion", datos=validacion)
        return validacion
    except Exception as e:
        print(f"[PASO {paso}] Validación falló — el paso queda igualmente completado. Error: {e}")
        return {"ok": True, "severidad": "info", "alertas": []}


def _parser_diag_paso1(db: Session, exp_id: int) -> list:
    """Diagnóstico del parser guardado del Cruce de Base de Datos (qué columna de monto se usó, etc.)."""
    r = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp_id,
                                       ResultadoPaso.paso == 1,
                                       ResultadoPaso.subtipo == "parser_diagnostico").first()
    return ((r.datos or {}).get("items") or []) if r else []


def _generar_hipotesis_paso1(db: Session, exp, conciliacion: list, resumen: dict,
                             path_bajada: Optional[str]) -> Optional[dict]:
    """
    "Posibles causas de las diferencias" (IA) del Cruce de Base de Datos. Best-effort: si la
    IA no está disponible, guarda el error para mostrarlo y NO bloquea el paso.
    """
    from ...ai.hipotesis import evidencia_paso1, generar_analisis_paso1, hay_algo_que_explicar
    if not hay_algo_que_explicar(resumen):
        _save_resultado(db, exp.id, 1, "hipotesis", datos=None)
        return None
    t0 = time.time()
    try:
        evidencia = evidencia_paso1(conciliacion, resumen, path_bajada,
                                    parser_diagnostico=_parser_diag_paso1(db, exp.id))
        _save_resultado(db, exp.id, 1, "evidencia_ia", datos=evidencia)
        datos = generar_analisis_paso1(evidencia, {
            "nombre_distribuidor": exp.nombre_distribuidor,
            "anio_analisis": exp.anio_analisis,
        })
        datos["generado"] = datetime.utcnow().isoformat()
    except Exception as e:
        print(f"[PASO 1] Hipótesis IA no disponibles: {type(e).__name__}: {e}")
        datos = {"error": f"El análisis con IA no está disponible ahora ({type(e).__name__}). "
                          f"Podés volver a generarlo más tarde."}
    _save_resultado(db, exp.id, 1, "hipotesis", datos=datos)
    _log(db, expediente_id=exp.id, paso=1, nivel="info" if "error" not in datos else "warning",
         evento="hipotesis_ia", mensaje="Hipótesis de diferencias generadas"
         if "error" not in datos else datos["error"],
         duracion_ms=int((time.time() - t0) * 1000))
    return datos


def _get_resumen_paso(db: Session, exp_id: int, paso: int) -> dict:
    """Lee el subtipo 'resumen' o 'totales' del paso indicado. {} si no existe."""
    # El Cruce de Base de Datos y el Cruce CRM guardan su resumen como dict en
    # "resumen"; los demás en "totales".
    sub = "resumen" if paso in (1, PASO_CRM) else "totales"
    rp = db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id,
        ResultadoPaso.paso == paso,
        ResultadoPaso.subtipo == sub,
    ).first()
    if rp and isinstance(rp.datos, dict):
        return rp.datos
    return {}


def _cross_step_checks(db: Session, exp_id: int, paso: int) -> list[dict]:
    """
    Capa 2 — Checks de consistencia cruzada entre pasos.

    Compara totales del paso recién ejecutado contra pasos previos.
    Si hay desvíos significativos, devuelve alertas como warning (no bloquea).

    Formato de alerta: {nivel, titulo, mensaje}
      nivel: 'warning' | 'error' | 'info'
    """
    alertas: list[dict] = []

    def _ratio_check(a: float, b: float, tol_pct: float, titulo: str, ctx: str):
        """Si a/b se aparta más de tol_pct (ej. 0.05 = 5%) → warning."""
        if not a or not b:
            return
        ratio = a / b
        diff_pct = abs(ratio - 1) * 100
        if diff_pct > tol_pct * 100:
            alertas.append({
                "nivel": "warning",
                "titulo": titulo,
                "mensaje": (f"{ctx}: ratio {ratio:.3f} (diferencia {diff_pct:.1f}%, "
                            f"tolerancia {tol_pct*100:.0f}%). "
                            f"Valores: {a:,.0f} vs {b:,.0f}."),
            })

    # ── Análisis Producto Ventas vs Cruce de Base de Datos ──────────────────────────────────────────────
    if paso == PASO_VENTAS:
        r1 = _get_resumen_paso(db, exp_id, 1)
        r2 = _get_resumen_paso(db, exp_id, PASO_VENTAS)
        t1_gestion = r1.get("monto_total_gestion_usd")
        if t1_gestion:   # las percepciones se cruzan contra ARCA pero no son ventas
            t1_gestion -= r1.get("percepciones_gestion_usd") or 0
        # Análisis Producto Ventas excluye a propósito los no-productos (intereses, servicios…):
        # se suman antes de comparar para no dar una alerta falsa.
        t2_facturado = (r2.get("total_facturado_usd") or 0) + (r2.get("excluido_no_producto_usd") or 0)
        _ratio_check(
            t2_facturado, t1_gestion, 0.05,
            "Análisis Producto Ventas vs Cruce de Base de Datos: total facturado",
            "Análisis Producto Ventas.total_facturado vs Cruce de Base de Datos.total_gestion",
        )

    # ── Cruce CRM vs Análisis Producto Ventas ──────────────────────────────────────────────
    if paso == PASO_CRM:
        r2 = _get_resumen_paso(db, exp_id, PASO_APERTURA)   # total Syngenta: lo calcula la Tabla de Apertura
        r3 = _get_resumen_paso(db, exp_id, PASO_CRM)
        t2_syngenta = r2.get("total_syngenta_usd")
        # Cruce CRM puede tener varios totales — buscar el de gestion matched
        t3_gestion = r3.get("monto_gestion_total_usd") or r3.get("monto_g_total") \
                       or r3.get("total_gestion_usd")
        if t2_syngenta and t3_gestion:
            _ratio_check(
                t3_gestion, t2_syngenta, 0.10,
                "Cruce CRM vs Análisis Producto Ventas: monto Syngenta",
                "Cruce CRM.gestion vs Análisis Producto Ventas.total_syngenta",
            )

    return alertas


# ── PASO 1 ────────────────────────────────────────────────────────────────────

@en_segundo_plano(router, "/1/ejecutar", "paso", 1)
def ejecutar_paso1(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)

    # Múltiples archivos de Bajada de Gestión
    archivos_bajada = db.query(Archivo).filter(
        Archivo.expediente_id == exp_id,
        Archivo.tipo == TipoArchivo.BAJADA_GESTION,
    ).order_by(Archivo.created_at).all()
    if not archivos_bajada:
        raise HTTPException(400, "No hay archivos de Bajada de Gestión cargados")
    paths_bajada = []
    for a in archivos_bajada:
        if not os.path.exists(a.path):
            raise HTTPException(
                400,
                f"El archivo '{a.nombre_original}' se perdió del servidor "
                f"(probablemente por un redeploy). Volvé a subirlo desde el expediente."
            )
        paths_bajada.append((a.path, a.nombre_original, a.config_lectura))
    # Cada archivo de gestión tiene que tener su lectura confirmada por el
    # auditor (vista previa: columnas clave y moneda del importe)
    from ...services.lectura_service import aprobada as _lectura_aprobada
    sin_confirmar = [a.nombre_original for a in archivos_bajada if not _lectura_aprobada(a.config_lectura, a.path)]
    if sin_confirmar:
        raise HTTPException(
            400, "Antes de ejecutar, revisá y aprobá la interpretación de la IA de: " + ", ".join(sin_confirmar))

    path_emitidos = _get_archivo_path(exp_id, TipoArchivo.COMPROBANTES_EMITIDOS, db)

    # Tipos de cambio: maestro global (Administración). Si no hay, error 400.
    tc_count = db.query(TipoCambioMaestro).filter(TipoCambioMaestro.is_active == True).count()
    if tc_count == 0:
        raise HTTPException(
            400,
            "No hay tipos de cambio cargados. Pedile al administrador que los "
            "suba en Administración → Tipos de Cambio."
        )

    _t0 = time.time()
    _log_paso_inicio(db, exp_id, current_user.id, 1)
    import traceback

    def _guardar_cruce(r):
        # El cruce se guarda apenas está, sin esperar a la IA: ya se puede ver y trabajar.
        # Marcar completado ACÁ: si después falla la IA, el paso queda igualmente cerrado.
        _save_resultado(db, exp_id, 1, "conciliacion", datos=r["conciliacion"])
        _save_resultado(db, exp_id, 1, "resumen", datos=r["resumen"])
        _save_resultado(db, exp_id, 1, "bajada_normalizada", archivo_path=r["bajada_normalizada_path"])
        _save_resultado(db, exp_id, 1, "parser_diagnostico", datos={"items": r["parser_diagnostico"]})
        # Lo que la IA dijo del cruce anterior ya no vale
        _save_resultado(db, exp_id, 1, "hipotesis", datos={"pendiente": True} if r["con_ia"] else None)
        _save_resultado(db, exp_id, 1, "evidencia_ia", datos=None)
        _marcar_paso_completado(exp, 1, db)

    try:
        resultado = paso1_service.ejecutar_paso1(
            paths_bajada, path_emitidos, exp_id, db=db, al_cruzar=_guardar_cruce,
            contexto={"nombre_distribuidor": exp.nombre_distribuidor,
                      "anio_analisis": exp.anio_analisis})
    except Exception as e:
        _log_paso_error(db, exp_id, current_user.id, 1, _t0, e, traceback.format_exc())
        raise HTTPException(500, f"Error en Cruce de Base de Datos: {str(e)}")

    # El cruce ya lo guardó _guardar_cruce; acá queda lo que aportó la IA
    _safe_validar(db, exp_id, 1, lambda: resultado.get("validacion"))
    _log_paso_fin(db, exp_id, current_user.id, 1, _t0, contexto={
        "resumen": resultado.get("resumen"),
        "archivos_gestion": len(paths_bajada),
    })
    # El análisis IA ya vino en la misma ejecución (una sola llamada)
    hipotesis = resultado.get("analisis")
    if hipotesis and "error" not in hipotesis:
        hipotesis["generado"] = datetime.utcnow().isoformat()
    _save_resultado(db, exp_id, 1, "hipotesis", datos=hipotesis)
    _save_resultado(db, exp_id, 1, "evidencia_ia", datos=resultado.get("evidencia_ia"))

    return {
        "hipotesis": hipotesis,
        "resumen": resultado["resumen"],
        "conciliacion": resultado["conciliacion"][:500],  # Limitar para respuesta API
        "total_registros": len(resultado["conciliacion"]),
        "validacion": resultado.get("validacion"),
        "parser_diagnostico": resultado.get("parser_diagnostico", []),
    }


def _recalcular_resumen(conciliacion: list, resumen_original: dict) -> dict:
    """Recalcula el resumen desde las filas de conciliación actuales (post-anotaciones)."""
    # Se cuentan los comprobantes que existen de cada lado, aunque su importe sea 0
    # (antes se contaban solo los de importe distinto de 0, y "Match OK" podía superar a los totales).
    # Una fila editada a mano (MANUAL) perdió su estado original: ahí se mira el importe.
    _sin_arca = ("SOLO_GESTION", "INTERNO", "PV_NO_ELECTRONICO")

    def _en_arca(r):
        return (r.get("monto_usd_arca") or 0) != 0 if r.get("estado") == "MANUAL" else r.get("estado") not in _sin_arca

    def _en_gestion(r):
        return (r.get("monto_usd_gestion") or 0) != 0 if r.get("estado") == "MANUAL" else r.get("estado") != "SOLO_ARCA"
    total_arca      = sum(1 for r in conciliacion if _en_arca(r))
    total_gestion   = sum(1 for r in conciliacion if _en_gestion(r))
    solo_arca       = sum(1 for r in conciliacion if r.get("estado") == "SOLO_ARCA")
    solo_gestion    = sum(1 for r in conciliacion if r.get("estado") == "SOLO_GESTION")
    # INTERNO: NC/ND internas del ERP (no van a ARCA). No son OK ni diferencia.
    interno         = sum(1 for r in conciliacion if r.get("estado") == "INTERNO")
    pvs_no_elec     = paso1_service.resumen_pv_no_electronicos(conciliacion)
    # OK: diferencia ≤ 1 USD y no es SOLO_*, INTERNO ni PV no electrónico (incluye MANUAL)
    _sin_par = ("SOLO_ARCA", "SOLO_GESTION", "INTERNO", "PV_NO_ELECTRONICO")
    ok              = sum(1 for r in conciliacion
                         if r.get("estado") not in _sin_par
                         and abs(r.get("diferencia_usd") or 0) <= 1)
    con_diferencia  = sum(1 for r in conciliacion
                         if r.get("estado") not in _sin_par
                         and abs(r.get("diferencia_usd") or 0) > 1)
    dif_cambio      = [r for r in conciliacion if r.get("estado") == "DIF_CAMBIO"]

    def _usd(estados, campo):
        return round(sum(r.get(campo) or 0 for r in conciliacion if r.get("estado") in estados), 2)
    usd_por_tipo = {
        "ok": _usd(("OK", "MANUAL"), "monto_usd_arca"),
        "con_diferencia": round(sum(r.get("diferencia_usd") or 0 for r in conciliacion
                                    if r.get("estado") not in _sin_par and abs(r.get("diferencia_usd") or 0) > 1), 2),
        "solo_arca": _usd(("SOLO_ARCA",), "monto_usd_arca"),
        "solo_gestion": _usd(("SOLO_GESTION",), "monto_usd_gestion"),
        "interno": _usd(("INTERNO",), "monto_usd_gestion"),
        "pv_no_electronico": _usd(("PV_NO_ELECTRONICO",), "monto_usd_gestion"),
    }
    monto_arca      = round(sum(r.get("monto_usd_arca")    or 0 for r in conciliacion), 2)
    monto_gestion   = round(sum(r.get("monto_usd_gestion") or 0 for r in conciliacion), 2)
    return {
        **resumen_original,          # conserva archivos_gestion, nombre_distribuidor, etc.
        "total_arca":               total_arca,
        "total_gestion":            total_gestion,
        "ok":                       ok,
        "con_diferencia":           con_diferencia,
        "dif_cambio":               len(dif_cambio),
        "usd_por_tipo":             usd_por_tipo,
        "monto_dif_cambio_usd":     round(sum(r.get("diferencia_usd") or 0 for r in dif_cambio), 2),
        "solo_arca":                solo_arca,
        "solo_gestion":             solo_gestion,
        "interno":                  interno,
        "pv_no_electronico":        sum(p["comprobantes"] for p in pvs_no_elec),
        "monto_pv_no_electronico_usd": round(sum(p["monto_usd"] for p in pvs_no_elec), 2),
        "pvs_no_electronicos":      pvs_no_elec,
        "monto_total_arca_usd":     monto_arca,
        "monto_total_gestion_usd":  monto_gestion,
        "percepciones_arca_usd":    round(sum(r.get("monto_usd_arca") or 0 for r in conciliacion
                                              if str(r.get("composicion_arca") or "").startswith("solo percepciones")), 2),
    }


def _recalcular_alertas(conciliacion: list) -> list:
    """Regenera las alertas estructurales desde el estado actual de la conciliación."""
    alertas = []
    solo_g = [r for r in conciliacion if r.get("estado") == "SOLO_GESTION"]
    if solo_g:
        monto = sum(r.get("monto_usd_gestion") or 0 for r in solo_g)
        ejemplos = ", ".join(r.get("numero", "") for r in solo_g[:3])
        alertas.append({
            "nivel": "error",
            "titulo": f"{len(solo_g)} comprobante(s) en Gestión sin registro en ARCA",
            "detalle": (
                f"Monto total: US$ {monto:,.2f}. "
                f"Ejemplos: {ejemplos}. "
                "Esto no debería ocurrir: verificá que el archivo ARCA cubra el mismo período."
            ),
        })
    aviso_pv = paso1_service.alerta_pv_no_electronicos(
        paso1_service.resumen_pv_no_electronicos(conciliacion))
    if aviso_pv:
        alertas.append(aviso_pv)
    return alertas


@router.get("/1/resultado")
def resultado_paso1(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_exp(exp_id, db, current_user)
    res = db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id,
        ResultadoPaso.paso == 1,
    ).all()
    if not res:
        raise HTTPException(404, "Cruce de Base de Datos no ejecutado aún")

    datos = {r.subtipo: r.datos for r in res}
    datos.pop("evidencia_ia", None)   # solo la usa el chat; no viajar al front

    # Mergear anotaciones manuales en la conciliación
    anotaciones = db.query(AnotacionConciliacion).filter(
        AnotacionConciliacion.expediente_id == exp_id,
        AnotacionConciliacion.paso == 1,
    ).all()

    conciliacion = datos.get("conciliacion") or []

    if anotaciones and conciliacion:
        anot_idx = {a.comprobante_key: a for a in anotaciones}
        for row in conciliacion:
            key = row.get("key")
            if key and key in anot_idx:
                a = anot_idx[key]
                # Aplicar campos editados
                if a.cliente is not None:
                    row["cliente"] = a.cliente
                if a.monto_gestion_usd is not None:
                    row["monto_usd_gestion"] = a.monto_gestion_usd
                    row["diferencia_usd"] = round(
                        a.monto_gestion_usd - (row.get("monto_usd_arca") or 0), 2
                    )
                # Estado: MANUAL
                row["estado"] = "MANUAL"
                # Datos de anotación para el frontend
                row["anotacion"] = {
                    "es_agroquimico": a.es_agroquimico,
                    "producto": a.producto,
                    "cantidad": a.cantidad,
                    "unidad": a.unidad,
                    "cliente": a.cliente,
                    "monto_gestion_usd": a.monto_gestion_usd,
                }
        datos["conciliacion"] = conciliacion

    # Siempre recalcular resumen y alertas desde las filas actuales
    datos["resumen"] = _recalcular_resumen(conciliacion, datos.get("resumen") or {})
    datos["alertas"] = _recalcular_alertas(conciliacion)

    return respuesta_json(datos)


@en_segundo_plano(router, "/1/hipotesis", "hipotesis", 1)
def regenerar_hipotesis_paso1(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Vuelve a generar las "Posibles causas de las diferencias" con el resultado guardado."""
    exp = _get_exp(exp_id, db, current_user)
    res = {r.subtipo: r for r in db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == 1).all()}
    if "conciliacion" not in res:
        raise HTTPException(404, "Cruce de Base de Datos no ejecutado aún")
    conciliacion = res["conciliacion"].datos or []
    resumen = _recalcular_resumen(conciliacion, (res.get("resumen").datos if res.get("resumen") else {}) or {})
    bajada = res.get("bajada_normalizada")
    etapa("IA analizando las diferencias")
    datos = _generar_hipotesis_paso1(db, exp, conciliacion, resumen,
                                     bajada.archivo_path if bajada else None)
    return {"hipotesis": datos}


# ── Chat del auditor con la IA sobre el análisis del Cruce de Base de Datos ───────────────────

class ChatPayload(BaseModel):
    mensaje: str


def _chat_json(m) -> dict:
    return {"id": m.id, "rol": m.rol, "contenido": m.contenido,
            "created_at": m.created_at.isoformat() if m.created_at else None}


@router.get("/1/chat")
def listar_chat_paso1(exp_id: int, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    from ...models.expediente import ChatMensaje
    _get_exp(exp_id, db, current_user)
    msgs = db.query(ChatMensaje).filter(ChatMensaje.expediente_id == exp_id,
                                        ChatMensaje.paso == 1).order_by(ChatMensaje.id).all()
    return [_chat_json(m) for m in msgs]


@router.post("/1/chat")
def enviar_chat_paso1(exp_id: int, payload: ChatPayload, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """El auditor le pregunta a la IA con todo el contexto del análisis del Cruce de Base de Datos."""
    from ...models.expediente import ChatMensaje
    from ...ai.hipotesis import (armar_contexto_chat, comprobantes_mencionados,
                                 datos_de_comprobantes, evidencia_paso1, responder_chat)
    exp = _get_exp(exp_id, db, current_user)
    pregunta = (payload.mensaje or "").strip()
    if not pregunta:
        raise HTTPException(400, "El mensaje está vacío")
    res = {r.subtipo: r for r in db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == 1).all()}
    if "conciliacion" not in res:
        raise HTTPException(404, "Cruce de Base de Datos no ejecutado aún")
    conciliacion = res["conciliacion"].datos or []
    resumen = (res["resumen"].datos if res.get("resumen") else {}) or {}
    bajada = res["bajada_normalizada"].archivo_path if res.get("bajada_normalizada") else None
    evidencia = res["evidencia_ia"].datos if res.get("evidencia_ia") else None
    if not evidencia:
        evidencia = evidencia_paso1(conciliacion, resumen, bajada,
                                    parser_diagnostico=_parser_diag_paso1(db, exp_id))
        _save_resultado(db, exp_id, 1, "evidencia_ia", datos=evidencia)
    if "bases_de_los_montos" not in evidencia:   # evidencias guardadas antes del cambio
        from ...ai.hipotesis import bases_de_los_montos
        evidencia = {"bases_de_los_montos": bases_de_los_montos(_parser_diag_paso1(db, exp_id)),
                     **evidencia}
    analisis = res["hipotesis"].datos if res.get("hipotesis") else None

    historial =[{"role": m.rol, "content": m.contenido} for m in
                 db.query(ChatMensaje).filter(ChatMensaje.expediente_id == exp_id,
                                              ChatMensaje.paso == 1).order_by(ChatMensaje.id).all()]
    contexto = armar_contexto_chat(
        {"distribuidor": exp.nombre_distribuidor, "cuit": exp.cuit_distribuidor,
         "anio": exp.anio_analisis}, resumen, evidencia, analisis)
    adjuntos = datos_de_comprobantes(comprobantes_mencionados(pregunta), conciliacion, bajada)
    t0 = time.time()
    try:
        respuesta = responder_chat(contexto, historial, pregunta, adjuntos)
    except Exception as e:
        raise HTTPException(503, f"La IA no está disponible ahora ({type(e).__name__}). "
                                 f"Probá de nuevo en unos minutos.")
    m_user = ChatMensaje(expediente_id=exp_id, paso=1, rol="user", contenido=pregunta,
                         user_id=current_user.id)
    m_ia = ChatMensaje(expediente_id=exp_id, paso=1, rol="assistant", contenido=respuesta)
    db.add_all([m_user, m_ia])
    db.commit()
    _log(db, expediente_id=exp_id, user_id=current_user.id, paso=1, evento="chat_ia",
         mensaje=f"Pregunta al análisis IA ({len(adjuntos)} comprobante(s) adjuntos)",
         duracion_ms=int((time.time() - t0) * 1000))
    return {"usuario": _chat_json(m_user), "respuesta": _chat_json(m_ia)}


@router.delete("/1/chat")
def borrar_chat_paso1(exp_id: int, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    from ...models.expediente import ChatMensaje
    _get_exp(exp_id, db, current_user)
    db.query(ChatMensaje).filter(ChatMensaje.expediente_id == exp_id,
                                 ChatMensaje.paso == 1).delete()
    db.commit()
    return {"ok": True}


# ── Schema y endpoint de anotaciones ──────────────────────────────────────────

class AnotacionPayload(BaseModel):
    tipo: Optional[str] = None
    numero: Optional[str] = None
    fecha: Optional[str] = None
    cliente: Optional[str] = None
    monto_gestion_usd: Optional[float] = None
    es_agroquimico: Optional[bool] = None
    producto: Optional[str] = None
    cantidad: Optional[float] = None
    unidad: Optional[str] = None


@router.put("/1/anotaciones/{key:path}")
def guardar_anotacion(
    exp_id: int,
    key: str,
    payload: AnotacionPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Crea o actualiza la anotación manual de un comprobante de la conciliación."""
    _get_exp(exp_id, db, current_user)

    anot = db.query(AnotacionConciliacion).filter(
        AnotacionConciliacion.expediente_id == exp_id,
        AnotacionConciliacion.paso == 1,
        AnotacionConciliacion.comprobante_key == key,
    ).first()

    if anot is None:
        anot = AnotacionConciliacion(
            expediente_id=exp_id,
            paso=1,
            comprobante_key=key,
        )
        db.add(anot)

    # Actualizar campos provistos
    for field in ("tipo", "numero", "fecha", "cliente", "monto_gestion_usd",
                  "es_agroquimico", "producto", "cantidad", "unidad"):
        val = getattr(payload, field)
        if val is not None:
            setattr(anot, field, val)

    db.commit()
    db.refresh(anot)
    return {"ok": True, "key": key}


@router.get("/1/anotaciones")
def listar_anotaciones(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_exp(exp_id, db, current_user)
    anotaciones = db.query(AnotacionConciliacion).filter(
        AnotacionConciliacion.expediente_id == exp_id,
        AnotacionConciliacion.paso == 1,
    ).all()
    return [
        {
            "key": a.comprobante_key,
            "tipo": a.tipo,
            "numero": a.numero,
            "fecha": a.fecha,
            "cliente": a.cliente,
            "monto_gestion_usd": a.monto_gestion_usd,
            "es_agroquimico": a.es_agroquimico,
            "producto": a.producto,
            "cantidad": a.cantidad,
            "unidad": a.unidad,
        }
        for a in anotaciones
    ]


# ── PASO 2 ────────────────────────────────────────────────────────────────────

@en_segundo_plano(router, "/3/ejecutar", "paso", 3)
def ejecutar_paso2(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    _exigir_primera_revision(exp)

    # Va después de la Tabla de Apertura: usa los conceptos que marcó la IA ahí
    if PASO_APERTURA not in (exp.pasos_completados or []):
        raise HTTPException(400, "Completar Tabla de Apertura antes de ejecutar Análisis Producto Ventas")

    # Obtener bajada normalizada
    bajada_res = db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id,
        ResultadoPaso.paso == 1,
        ResultadoPaso.subtipo == "bajada_normalizada",
    ).first()
    if not bajada_res or not bajada_res.archivo_path:
        raise HTTPException(400, "Bajada normalizada no disponible")

    # Maestro Syngenta
    maestro = db.query(MaestroSyngenta).filter(MaestroSyngenta.is_active == True).all()
    maestro_nombres = [m.nombre_estandar for m in maestro]

    # Clientes especiales (opcional)
    clientes_especiales = []
    arch_esp = db.query(Archivo).filter(
        Archivo.expediente_id == exp_id,
        Archivo.tipo == TipoArchivo.CLIENTES_ESPECIALES,
    ).first()
    if arch_esp:
        import pandas as pd
        df_esp = leer_tabla(arch_esp.path, dtype=str)
        col = df_esp.columns[0]
        clientes_especiales = df_esp[col].dropna().str.strip().str.upper().tolist()

    _t0 = time.time()
    _log_paso_inicio(db, exp_id, current_user.id, PASO_VENTAS)
    etapa("Armando los rankings y el muestreo")
    import traceback
    try:
        resultado = paso2_service.ejecutar_paso2(
            bajada_res.archivo_path,
            maestro_nombres,
            clientes_especiales,
            exp_id,
            exp.anio_analisis,
            db=db,
        )
    except Exception as e:
        _log_paso_error(db, exp_id, current_user.id, PASO_VENTAS, _t0, e, traceback.format_exc())
        raise HTTPException(500, f"Error en Análisis Producto Ventas: {str(e)}")

    _save_resultado(db, exp_id, PASO_VENTAS, "ranking_clientes", datos=resultado["ranking_clientes"])
    _save_resultado(db, exp_id, PASO_VENTAS, "ranking_productos", datos=resultado["ranking_productos"])
    _save_resultado(db, exp_id, PASO_VENTAS, "muestreo", datos=resultado["muestreo"])
    # Los totales de agroquímicos/Syngenta los calculó la Tabla de Apertura
    r_ap = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == PASO_APERTURA,
                                          ResultadoPaso.subtipo == "totales").first()
    resultado["totales"] = {**resultado["totales"], **((r_ap.datos or {}) if r_ap else {})}
    _save_resultado(db, exp_id, PASO_VENTAS, "totales", datos=resultado["totales"])

    # Marcar completado primero — la validación que sigue es best-effort
    _marcar_paso_completado(exp, PASO_VENTAS, db)
    etapa("IA controlando el resultado (ya se puede ver)")
    validacion = _safe_validar(db, exp_id, PASO_VENTAS, lambda: combinar_validacion(
        resultado.get("guardas", []),
        validar_paso(PASO_VENTAS, resultado["totales"], muestra=resultado["ranking_clientes"][:5]),
    ))
    _log_paso_fin(db, exp_id, current_user.id, PASO_VENTAS, _t0, contexto={
        "totales": resultado.get("totales"),
    })

    return {
        "totales": resultado["totales"],
        "ranking_clientes_top10": resultado["ranking_clientes"][:10],
        "ranking_productos_top10": resultado["ranking_productos"][:10],
        "muestreo": resultado["muestreo"],
        "validacion": validacion,
    }


# ── Tabla de Apertura (número interno 7: va entre el Cruce de Base de Datos y
# el Análisis Producto Ventas). Sus resultados se guardan junto a los del Análisis Producto
# Ventas (paso 2), donde los leen el informe, el mail de apertura y los controles.
@en_segundo_plano(router, "/2/ejecutar", "paso", 2)
def ejecutar_tabla_apertura(exp_id: int, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    exp = _get_exp(exp_id, db, current_user)
    if 1 not in (exp.pasos_completados or []):
        raise HTTPException(400, "Completar Cruce de Base de Datos antes de ejecutar Tabla de Apertura")
    bajada_res = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == 1,
                                                ResultadoPaso.subtipo == "bajada_normalizada").first()
    if not bajada_res or not bajada_res.archivo_path:
        raise HTTPException(400, "Bajada normalizada no disponible. Re-ejecutá Cruce de Base de Datos.")
    maestro = [m.nombre_estandar for m in db.query(MaestroSyngenta).filter(MaestroSyngenta.is_active == True).all()]
    _t0 = time.time()
    _log_paso_inicio(db, exp_id, current_user.id, PASO_APERTURA)
    etapa("IA clasificando los productos")
    import traceback
    try:
        resultado = paso2_service.ejecutar_tabla_apertura(bajada_res.archivo_path, maestro, exp_id,
                                                          exp.anio_analisis, db=db)
    except Exception as e:
        _log_paso_error(db, exp_id, current_user.id, PASO_APERTURA, _t0, e, traceback.format_exc())
        raise HTTPException(500, f"Error en Tabla de Apertura: {str(e)}")
    _save_resultado(db, exp_id, 2, "clasificacion", datos=resultado["clasificacion"])
    _save_resultado(db, exp_id, 2, "tabla_apertura", datos=resultado["tabla_apertura"])
    _save_resultado(db, exp_id, 2, "agroquimicos", archivo_path=resultado["agroquimicos_path"])
    _save_resultado(db, exp_id, 2, "syngenta", archivo_path=resultado["syngenta_path"])
    _save_resultado(db, exp_id, 2, "totales", datos=resultado["totales"])
    # Los conceptos que marcó la IA pueden haber cambiado: el Análisis Producto
    # Ventas se vuelve a correr.
    if PASO_VENTAS in (exp.pasos_completados or []):
        exp.pasos_completados = [p for p in exp.pasos_completados if p != PASO_VENTAS]
    _marcar_paso_completado(exp, PASO_APERTURA, db)
    _log_paso_fin(db, exp_id, current_user.id, PASO_APERTURA, _t0, contexto={"totales": resultado["totales"]})
    return {"totales": resultado["totales"], "tabla_apertura": resultado["tabla_apertura"][:50],
            "validacion": {"ok": not resultado["guardas"], "alertas": resultado["guardas"]}}


@router.get("/2/resultado")
@router.get("/3/resultado")
def resultado_paso2(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_exp(exp_id, db, current_user)
    # Tabla de Apertura (2) y Análisis Producto Ventas (3) se muestran con los
    # mismos datos: los totales de agroquímicos/Syngenta los pone la Apertura.
    res = db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id,
        ResultadoPaso.paso.in_([PASO_APERTURA, PASO_VENTAS]),
    ).order_by(ResultadoPaso.paso.desc()).all()
    if not res:
        raise HTTPException(404, "Tabla de Apertura no ejecutada aún")
    datos = {}
    for r in res:   # primero Ventas (3), después Apertura (2)
        if r.subtipo == "totales" and isinstance(datos.get("totales"), dict) and isinstance(r.datos, dict):
            datos["totales"] = {**datos["totales"], **r.datos}
        elif r.subtipo == "validacion" and r.paso == PASO_APERTURA:
            datos["validacion_apertura"] = r.datos
        else:
            datos[r.subtipo] = r.datos
    # Control: Análisis Producto Ventas (productos + no productos) tiene que sumar lo mismo que la
    # gestión del Cruce de Base de Datos (misma bajada, mismos registros convertidos)
    tot2 = datos.get("totales") if isinstance(datos.get("totales"), dict) else {}
    r1 = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == 1,
                                        ResultadoPaso.subtipo == "resumen").first()
    if tot2 and r1 and r1.datos:
        g1, percep = (round(float(r1.datos.get(k) or 0), 2) for k in ("monto_total_gestion_usd", "percepciones_gestion_usd"))
        # Los tres pasos muestran el mismo total de gestión. Las percepciones no son venta de ningún
        # producto: en los otros pasos van en su propio renglón y completan el total. Si no da igual y el
        # cruce es más nuevo, alcanza con volver a ejecutar ese paso; si no, es un error del sistema.
        def _contra_cruce(venta, paso):
            total = round(venta + percep, 2)
            return {"percepciones_usd": percep, "total_paso1_usd": g1, "total_paso2_usd": total,
                    "diferencia_usd": round(total - g1, 2), "ok": abs(total - g1) <= 1,
                    "desactualizado": any(r.paso == paso and r.subtipo == "totales" and r.created_at < r1.created_at
                                          for r in res)}
        if (tot2.get("cuadre") or {}).get("total_erp_usd") is not None:
            datos["control_apertura"] = _contra_cruce(float(tot2["cuadre"]["total_erp_usd"]), PASO_APERTURA)
        g2 = round(float(tot2.get("total_facturado_usd") or 0) + float(tot2.get("excluido_no_producto_usd") or 0), 2)
        datos["control_paso1"] = _contra_cruce(g2, PASO_VENTAS)
    # Facturas a revisar (bonificaciones/comisiones y competencia): resultados
    # anteriores no las tienen → se calculan una vez desde la bajada del Cruce de Base de Datos
    if tot2 and "facturas_revisar" not in tot2:
        try:
            import pandas as pd
            from ...services.paso2_service import facturas_a_revisar
            from ...models.competidor import Competidor
            rb = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == 1,
                                                ResultadoPaso.subtipo == "bajada_normalizada").first()
            if rb and rb.archivo_path and os.path.exists(rb.archivo_path):
                fr = facturas_a_revisar(leer_tabla(rb.archivo_path), [c.nombre for c in db.query(Competidor).all()])
                rt = next(r for r in res if r.subtipo == "totales")
                rt.datos = {**tot2, "facturas_revisar": fr}
                db.commit()
                tot2 = rt.datos
                datos["totales"] = tot2
        except Exception as e:
            print(f"[paso2] facturas a revisar: {e}")
    # Stock de la competencia (archivo de Syngenta): forma parte de la tabla de
    # apertura; solo para los DS que figuran en el archivo de ese año
    datos["stock_competencia"] = stock_del_ds(db, exp_id)
    # Clasificación: con qué producto del maestro Syngenta matcheó cada producto
    # facturado (para que el auditor revise el criterio). Si el auditor ya lo
    # editó, se respeta lo guardado.
    if isinstance(datos.get("clasificacion"), list):
        from ...services.marcas import NOTA_NO_SYNGENTA, es_agro_no_syngenta, match_maestro
        maestro = [m.nombre_estandar for m in db.query(MaestroSyngenta).filter(MaestroSyngenta.is_active == True).all()]  # noqa: E712
        matches = match_maestro([c.get("articulo") for c in datos["clasificacion"]], maestro)
        filas = []
        for c in datos["clasificacion"]:
            f = dict(c)
            if "producto_maestro" in f and not f.get("criterio_match"):
                f["criterio_match"] = "definido por el auditor"
            if "producto_maestro" not in f:
                mt = matches.get(f.get("articulo"))
                f["producto_maestro"] = mt["producto_maestro"] if mt else ""
                f["criterio_match"] = (mt["criterio"] if mt else
                                       ("solo IA (no está en el maestro)" if f.get("syngenta") == "SI" else "sin match"))
                if f.get("syngenta") == "NO" and es_agro_no_syngenta(f.get("articulo")):
                    f["criterio_match"] = NOTA_NO_SYNGENTA
            filas.append(f)
        datos["clasificacion"] = filas
        datos["sin_match_maestro"] = {
            "syngenta_solo_ia": sum(1 for f in filas if f.get("syngenta") == "SI" and not f.get("producto_maestro")),
            "sin_match": sum(1 for f in filas if not f.get("producto_maestro")),
        }
    # Alerta de exclusividad calculada al leer: vale también para resultados
    # calculados antes de que existiera la regla, sin volver a correr el paso.
    tot = datos.get("totales")
    if isinstance(tot, dict) and tot.get("excluidos_no_producto"):
        from ...services.paso1_service import es_concepto_comercial, nota_concepto_comercial
        excl = [dict(e, alerta_exclusividad=es_concepto_comercial(e.get("articulo")),
                     nota_alerta=nota_concepto_comercial(e.get("articulo")))
                for e in tot["excluidos_no_producto"]]
        com = [e for e in excl if e["alerta_exclusividad"]]
        datos["totales"] = dict(tot, excluidos_no_producto=excl, alerta_exclusividad={
            "renglones": len(com),
            "probables_descuentos": sum(1 for e in com if e["nota_alerta"]),
            "monto_usd": round(sum(float(e.get("monto_usd") or 0) for e in com), 2),
        })
    return datos


# ── PASO 3 ────────────────────────────────────────────────────────────────────

@en_segundo_plano(router, "/4/ejecutar", "paso", 4)
def ejecutar_paso3(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    _exigir_primera_revision(exp)

    if PASO_VENTAS not in (exp.pasos_completados or []):
        raise HTTPException(400, "Completar Análisis Producto Ventas antes de ejecutar Cruce CRM")

    # Gestión a nivel línea para el cruce con CRM. Preferimos la bajada
    # NORMALIZADA del Cruce de Base de Datos (gestión completa, antes de cualquier filtro de
    # IA) porque el Cruce CRM ahora usa las marcas del CRM como ground truth
    # para identificar productos Syngenta — más confiable que la clasificación
    # con IA. Si no hay bajada_normalizada (expediente viejo), caemos al
    # archivo de Syngenta o de agroquímicos del Análisis Producto Ventas.
    def _archivo_paso(paso, subtipo):
        r = db.query(ResultadoPaso).filter(
            ResultadoPaso.expediente_id == exp_id,
            ResultadoPaso.paso == paso,
            ResultadoPaso.subtipo == subtipo,
        ).first()
        return r.archivo_path if r and r.archivo_path else None

    # Lado gestión: lo facturado Agroquímico SI / Syngenta SI de la Tabla de Apertura
    path_paso2 = _archivo_paso(PASO_APERTURA, "syngenta")
    if not path_paso2 or not os.path.exists(path_paso2):
        raise HTTPException(400, "No se encontró la facturación Syngenta de la Tabla de Apertura. Volvé a ejecutarla.")
    path_bajada = _archivo_paso(1, "bajada_normalizada")

    # CRM
    path_crm = _get_archivo_path(exp_id, TipoArchivo.CRM, db)

    # ── Anotaciones manuales del Cruce de Base de Datos (solo las COMPLETAS) ────────────────
    # El auditor puede completar a mano comprobantes ARCA que la gestión no
    # detectó (status MANUAL en Cruce de Base de Datos). Para que cuenten en el cruce con CRM
    # tienen que estar bien clasificadas: agroquímico SÍ + producto + monto.
    # Las incompletas (cliente sin monto, sin clasificación) se ignoran para
    # no contaminar el cruce.
    anots_raw = db.query(AnotacionConciliacion).filter(
        AnotacionConciliacion.expediente_id == exp_id,
        AnotacionConciliacion.paso == 1,
        AnotacionConciliacion.es_agroquimico == True,
    ).all()
    anotaciones_manuales = []
    for a in anots_raw:
        if not a.producto or a.monto_gestion_usd is None or a.monto_gestion_usd == 0:
            continue
        # comprobante_key format: "FC-00001-00000034"
        parts = (a.comprobante_key or "").split("-", 2)
        tipo = parts[0] if len(parts) > 0 else (a.tipo or "FC")
        numero = "-".join(parts[1:]) if len(parts) > 1 else (a.numero or "")
        anotaciones_manuales.append({
            "tipo_comprobante": tipo,
            "tipo": tipo,
            "numero_comprobante": numero,
            "numero": numero,
            "fecha": a.fecha or "",
            "cliente": a.cliente or "",
            "cuit_cliente": "",
            "articulo": a.producto,
            "cantidad": a.cantidad or 0,
            "monto_usd": a.monto_gestion_usd,
        })

    _t0 = time.time()
    _log_paso_inicio(db, exp_id, current_user.id, PASO_CRM)
    etapa("Leyendo el CRM y cruzando con la facturación")
    # Capturamos TODO con traceback completo para que el toast del frontend muestre
    # el detalle real en vez de "Internal Server Error" genérico.
    import traceback
    try:
        resultado = paso3_service.ejecutar_paso3(
            path_paso2, path_crm, exp_id,
            cuit_distribuidor=exp.cuit_distribuidor,
            nombre_distribuidor=exp.nombre_distribuidor,
            anotaciones_manuales=anotaciones_manuales,
            path_bajada_completa=path_bajada,
            candidatos_dh=[m.nombre_estandar for m in db.query(MaestroSyngenta).filter(MaestroSyngenta.is_active == True)],
            tc_bcra={t.fecha: float(t.cotizacion_usd) for t in db.query(TipoCambioMaestro)
                     .filter(TipoCambioMaestro.is_active == True) if t.fecha and t.cotizacion_usd},
        )
        _save_resultado(db, exp_id, PASO_CRM, "conciliacion", datos=resultado["conciliacion"])
        _save_resultado(db, exp_id, PASO_CRM, "resumen", datos=resultado["resumen"])
        _save_resultado(db, exp_id, PASO_CRM, "parser_diagnostico",
                        datos={"items": resultado.get("parser_diagnostico", [])})
    except HTTPException:
        raise
    except Exception as e:
        tb = traceback.format_exc()
        print(f"[PASO 3] EXCEPTION: {tb}")
        _log_paso_error(db, exp_id, current_user.id, PASO_CRM, _t0, e, tb)
        raise HTTPException(500, f"Error en Cruce CRM: {type(e).__name__}: {str(e) or '(sin mensaje)'}")

    # Marcar completado primero — la validación que sigue es best-effort
    _marcar_paso_completado(exp, PASO_CRM, db)
    etapa("IA controlando el resultado (ya se puede ver)")
    validacion = _safe_validar(db, exp_id, PASO_CRM, lambda: validar_paso(
        PASO_CRM, resultado["resumen"], muestra=resultado["conciliacion"][:5],
    ))
    _log_paso_fin(db, exp_id, current_user.id, PASO_CRM, _t0, contexto={
        "resumen": resultado.get("resumen"),
        "filtro_distribuidor": resultado.get("filtro_distribuidor"),
        "anotaciones_manuales": len(anotaciones_manuales),
    })

    return {**resultado, "validacion": validacion}


@router.get("/4/resultado")
def resultado_paso3(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_exp(exp_id, db, current_user)
    res = db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id,
        ResultadoPaso.paso == PASO_CRM,
    ).all()
    if not res:
        raise HTTPException(404, "Cruce CRM no ejecutado aún")
    return respuesta_json({r.subtipo: r.datos for r in res})


# ── PASO 4 ────────────────────────────────────────────────────────────────────

@en_segundo_plano(router, "/5/ejecutar", "paso", 5)
def ejecutar_paso5(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    _exigir_primera_revision(exp)

    reqs = [PASO_APERTURA, PASO_VENTAS, PASO_CRM]
    faltantes = [p for p in reqs if p not in (exp.pasos_completados or [])]
    if faltantes:
        raise HTTPException(400, "Completar " + " y ".join(nombre_paso(p) for p in faltantes) + " antes del Informe Ejecutivo")

    # Cargar datos de pasos anteriores
    def get_datos(paso, subtipo):
        r = db.query(ResultadoPaso).filter(
            ResultadoPaso.expediente_id == exp_id,
            ResultadoPaso.paso == paso,
            ResultadoPaso.subtipo == subtipo,
        ).first()
        return r.datos if r else []

    tabla_apertura = get_datos(2, "tabla_apertura")
    conciliacion_crm = get_datos(PASO_CRM, "conciliacion")

    expediente_info = {
        "nombre_distribuidor": exp.nombre_distribuidor,
        "cuit_distribuidor": exp.cuit_distribuidor,
        "anio_analisis": exp.anio_analisis,
    }

    _t0 = time.time()
    _log_paso_inicio(db, exp_id, current_user.id, 5)
    etapa("Armando el informe")
    import traceback
    try:
        resultado = paso5_service.ejecutar_paso5(
            tabla_apertura, conciliacion_crm,
            expediente_info, exp_id
        )
    except Exception as e:
        _log_paso_error(db, exp_id, current_user.id, 5, _t0, e, traceback.format_exc())
        raise HTTPException(500, f"Error en Informe Ejecutivo: {str(e)}")

    _save_resultado(db, exp_id, 5, "informe", archivo_path=resultado["excel_path"])
    _save_resultado(db, exp_id, 5, "totales", datos=resultado["totales"])

    # Marcar completado primero — la validación que sigue es best-effort
    _marcar_paso_completado(exp, 5, db)
    validacion = _safe_validar(db, exp_id, 5, lambda: validar_paso(5, resultado["totales"]))
    _log_paso_fin(db, exp_id, current_user.id, 5, _t0, contexto={"totales": resultado.get("totales")})

    return {**resultado, "validacion": validacion}


def _armar_informe_tmp(db, exp, destino: str):
    def get_datos(paso, subtipo):
        r = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp.id, ResultadoPaso.paso == paso,
                                           ResultadoPaso.subtipo == subtipo).first()
        return r.datos if r else []
    faltantes = [p for p in (PASO_APERTURA, PASO_VENTAS, PASO_CRM) if p not in (exp.pasos_completados or [])]
    if faltantes:
        raise HTTPException(400, "Para ver el informe tiene que estar completo: " + ", ".join(nombre_paso(p) for p in faltantes))
    info = {"nombre_distribuidor": exp.nombre_distribuidor, "cuit_distribuidor": exp.cuit_distribuidor,
            "anio_analisis": exp.anio_analisis}
    paso5_service._generar_excel(get_datos(2, "tabla_apertura"),
                                 get_datos(PASO_CRM, "conciliacion"), info, destino)


@router.get("/5/vista-previa")
def vista_previa_informe(exp_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """El informe final tal como saldría ahora (con las ediciones), hoja por hoja,
    para que el revisor lo vea antes de aprobar. No toca el resultado del Informe Ejecutivo."""
    import tempfile
    from openpyxl import load_workbook
    exp = _get_exp(exp_id, db, current_user)
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, "vista_previa.xlsx")
        _armar_informe_tmp(db, exp, ruta)
        wb = load_workbook(ruta, data_only=True, read_only=True)
        hojas = []
        for ws in wb.worksheets:
            filas = []
            for fila in ws.iter_rows(values_only=True):
                if len(filas) >= 3000:
                    break
                filas.append(["" if v is None else (v if isinstance(v, (int, float)) else str(v)) for v in fila])
            # sacar columnas y filas vacías del final
            while filas and not any(str(x).strip() for x in filas[-1]):
                filas.pop()
            ancho = max((max((i + 1 for i, x in enumerate(f) if str(x).strip()), default=0) for f in filas), default=0)
            hojas.append({"nombre": ws.title, "filas": [f[:ancho] for f in filas], "total_filas": ws.max_row})
        wb.close()
    return {"hojas": hojas, "generado": datetime.utcnow().isoformat()}


@router.get("/5/vista-previa/descargar")
def descargar_vista_previa(exp_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    import tempfile
    exp = _get_exp(exp_id, db, current_user)
    tmp = tempfile.mkdtemp()
    ruta = os.path.join(tmp, "vista_previa.xlsx")
    _armar_informe_tmp(db, exp, ruta)
    with open(ruta, "rb") as f:
        data = f.read()
    from urllib.parse import quote
    nombre = f"Vista previa informe final - {exp.nombre_distribuidor} {exp.anio_analisis}.xlsx"
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nombre)}"})


@router.get("/5/descargar")
def descargar_paso5(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_exp(exp_id, db, current_user)
    res = db.query(ResultadoPaso).filter(
        ResultadoPaso.expediente_id == exp_id,
        ResultadoPaso.paso == 5,
        ResultadoPaso.subtipo == "informe",
    ).first()
    if not res or not res.archivo_path:
        raise HTTPException(404, "Informe no generado aún")
    return FileResponse(
        res.archivo_path,
        filename=f"OAG_Informe_Paso5_Exp{exp_id}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ── PASO 6 ────────────────────────────────────────────────────────────────────

@router.get("/{paso}/exportar")
def exportar_paso(
    exp_id: int,
    paso: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Exporta TODO lo que genera un paso como un .zip:
      - _meta.json: metadatos del expediente y del paso
      - datos.json: todos los subtipos con datos tabulares (conciliación,
        resumen, totales, validación, etc.)
      - archivos: cualquier .xlsx/.csv que el paso haya producido (bajada
        normalizada, agroquímicos, syngenta, informes, etc.)
    Útil para reportar bugs sin tener que copiar pantallas — adjuntar el zip
    a un ticket y el dev tiene todo lo necesario para reproducir.
    """
    if paso not in (1, 2, 3, 4, 5):
        raise HTTPException(400, "Paso inexistente")
    exp = _get_exp(exp_id, db, current_user)
    resultados = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp_id,
                                                ResultadoPaso.paso == paso).all()
    if not resultados:
        raise HTTPException(404, f"{nombre_paso(paso)} no ejecutado aún")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        # Metadata del expediente y del paso
        meta = {
            "expediente_id": exp_id,
            "distribuidor": exp.nombre_distribuidor,
            "cuit": exp.cuit_distribuidor,
            "anio_analisis": exp.anio_analisis,
            "paso": paso,
            "exportado": datetime.utcnow().isoformat() + "Z",
            "exportado_por": current_user.email,
            "subtipos_presentes": [r.subtipo for r in resultados],
        }
        z.writestr("_meta.json",
                   json.dumps(meta, ensure_ascii=False, indent=2, default=str))

        # Datos tabulares
        datos_dict = {}
        for r in resultados:
            if r.datos is not None:
                datos_dict[r.subtipo] = r.datos
        if datos_dict:
            z.writestr(
                "datos.json",
                json.dumps(datos_dict, ensure_ascii=False, indent=2, default=str),
            )

        # Archivos físicos (xlsx, csv) generados por el paso
        for r in resultados:
            if r.archivo_path and os.path.exists(r.archivo_path):
                arcname = f"archivos/{r.subtipo}_{os.path.basename(r.archivo_path)}"
                try:
                    z.write(r.archivo_path, arcname)
                except Exception as e:
                    z.writestr(f"archivos/_ERROR_{r.subtipo}.txt",
                               f"No se pudo adjuntar {r.archivo_path}: {e}")

    buf.seek(0)
    fname = (
        f"OAG_paso{paso}_exp{exp_id}_"
        f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.zip"
    )
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ── EXPORT COMPLETO (todos los pasos en un solo Excel) ────────────────────────

@router.get("/exportar-completo")
def exportar_completo(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Genera un único Excel con una hoja por paso ejecutado:
      - Métricas: resumen numérico de todos los pasos
      - P1 Conciliación ARCA: tipo/número/fecha/cliente/estado/montos
      - P2 Clasificación: tabla de apertura mensual por cliente
      - P2 Productos: ranking de productos con clasificación agro/Syngenta
      - P3 Cruce CRM: conciliación gestión vs CRM por marca
      - P4 Compras: detalle por proveedor con totales mensuales
    Diseñado para comparar fácilmente con el Excel del auditor humano.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    exp = _get_exp(exp_id, db, current_user)

    # Leer todos los resultados de una vez
    todos = (
        db.query(ResultadoPaso)
        .filter(ResultadoPaso.expediente_id == exp_id)
        .all()
    )
    data: dict[tuple, any] = {(r.paso, r.subtipo): r.datos for r in todos}

    wb = Workbook()
    wb.remove(wb.active)  # quitar hoja vacía default

    # ── Estilos reutilizables ──────────────────────────────────────────────────
    H_FILL  = PatternFill("solid", fgColor="1C2B3A")
    H_FONT  = Font(color="FFFFFF", bold=True, size=9)
    H_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)
    D_FONT  = Font(size=9)
    D_ALIGN = Alignment(vertical="center")
    Z_FILL  = PatternFill("solid", fgColor="F0F4F8")
    OK_FILL = PatternFill("solid", fgColor="E6F4EA")
    ER_FILL = PatternFill("solid", fgColor="FDECEA")
    WA_FILL = PatternFill("solid", fgColor="FFF8E1")
    BORDER  = Border(
        left=Side(style="thin", color="DDE1E7"),
        right=Side(style="thin", color="DDE1E7"),
        top=Side(style="thin", color="DDE1E7"),
        bottom=Side(style="thin", color="DDE1E7"),
    )

    def _write_header(ws, cols: list[str]):
        for i, col in enumerate(cols, 1):
            c = ws.cell(row=1, column=i, value=col)
            c.fill = H_FILL; c.font = H_FONT
            c.alignment = H_ALIGN; c.border = BORDER

    def _write_row(ws, row_num: int, vals: list, fill=None):
        for i, v in enumerate(vals, 1):
            c = ws.cell(row=row_num, column=i, value=v)
            c.font = D_FONT; c.alignment = D_ALIGN; c.border = BORDER
            if fill:
                c.fill = fill
            elif row_num % 2 == 0:
                c.fill = Z_FILL

    def _autowidth(ws, max_w=50):
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=0)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(max_len + 3, max_w)

    def _freeze(ws):
        ws.freeze_panes = "A2"

    # ── Hoja: Métricas ────────────────────────────────────────────────────────
    ws_m = wb.create_sheet("Métricas")
    ws_m.sheet_properties.tabColor = "1A4A8A"

    # Header de info
    ws_m["A1"] = f"DS: {exp.nombre_distribuidor}"
    ws_m["A1"].font = Font(bold=True, size=11)
    ws_m["A2"] = f"CUIT: {exp.cuit_distribuidor or '—'}   Año: {exp.anio_analisis or '—'}"
    ws_m["A2"].font = Font(size=9, color="666666")
    ws_m["A3"] = f"Exportado: {datetime.utcnow().strftime('%d/%m/%Y %H:%M')} UTC"
    ws_m["A3"].font = Font(size=9, color="666666")
    ws_m.row_dimensions[1].height = 20
    ws_m.append([])  # fila 4 vacía

    _write_header(ws_m, ["Paso", "Métrica", "Valor"])
    ws_m.column_dimensions["A"].width = 10
    ws_m.column_dimensions["B"].width = 35
    ws_m.column_dimensions["C"].width = 22

    row = 6
    def _metric_row(paso_num, label, value):
        nonlocal row
        ws_m.cell(row=row, column=1, value=f"{nombre_paso(paso_num)}").font = D_FONT
        ws_m.cell(row=row, column=2, value=label).font = D_FONT
        ws_m.cell(row=row, column=3, value=value).font = D_FONT
        for col in range(1, 4):
            ws_m.cell(row=row, column=col).border = BORDER
            if row % 2 == 0:
                ws_m.cell(row=row, column=col).fill = Z_FILL
        row += 1

    # Cruce de Base de Datos
    r1 = data.get((1, "resumen")) or {}
    if r1:
        _metric_row(1, "ARCA total",           r1.get("total_arca"))
        _metric_row(1, "Gestión total",         r1.get("total_gestion"))
        _metric_row(1, "Matcheados OK",         r1.get("ok"))
        _metric_row(1, "Solo ARCA",             r1.get("solo_arca"))
        _metric_row(1, "Solo Gestión",          r1.get("solo_gestion"))
        _metric_row(1, "Internos",              r1.get("internos"))
        _metric_row(1, "Monto ARCA (USD)",      round(r1.get("monto_total_arca_usd") or 0))
        _metric_row(1, "Monto Gestión (USD)",   round(r1.get("monto_total_gestion_usd") or 0))
    # Análisis Producto Ventas
    t2 = data.get((2, "totales")) or {}
    if t2:
        _metric_row(2, "Total facturado (USD)", round(t2.get("total_facturado_usd") or 0))
        _metric_row(2, "Total Syngenta (USD)",  round(t2.get("total_syngenta_usd") or 0))
        _metric_row(2, "Total agroquímicos (USD)", round(t2.get("total_agroquimicos_usd") or 0))
        fac = t2.get("total_facturado_usd") or 0
        syn = t2.get("total_syngenta_usd") or 0
        _metric_row(2, "% Syngenta",            f"{syn/fac*100:.1f}%" if fac else "—")
    # Cruce CRM
    r3 = data.get((3, "resumen")) or {}
    if r3:
        _metric_row(3, "Total filas CRM",       r3.get("total"))
        _metric_row(3, "OK cruzados",           r3.get("ok"))
        _metric_row(3, "Solo CRM",              r3.get("solo_crm"))
        _metric_row(3, "Solo Gestión",          r3.get("solo_gestion"))
        _metric_row(3, "Monto Gestión (USD)",   round(r3.get("monto_gestion_total_usd") or 0))
        _metric_row(3, "Monto CRM (USD)",       round(r3.get("monto_crm_total_usd") or 0))
    # Análisis de Compras
    t4 = data.get((4, "totales")) or {}
    if t4:
        _metric_row(4, "Total compras (USD)",   round(t4.get("total_compras_usd") or 0))

    # ── Hoja: P1 Conciliación ─────────────────────────────────────────────────
    conc1 = data.get((1, "conciliacion")) or []
    if conc1:
        ws1 = wb.create_sheet("P1 Conciliación")
        COLS1 = ["Tipo", "Número", "Fecha", "Cliente", "Estado",
                 "Monto ARCA (USD)", "Monto Gestión (USD)", "Diferencia (USD)", "Productos"]
        _write_header(ws1, COLS1)
        _freeze(ws1)
        for i, row_d in enumerate(conc1, 2):
            estado = str(row_d.get("estado") or "")
            fill = (OK_FILL if estado == "OK"
                    else ER_FILL if estado in ("SOLO_ARCA", "SOLO_GESTION")
                    else WA_FILL if estado == "DIFERENCIA"
                    else None)
            _write_row(ws1, i, [
                row_d.get("tipo"),
                row_d.get("numero"),
                row_d.get("fecha"),
                row_d.get("cliente"),
                estado,
                round(row_d.get("monto_usd_arca") or 0, 2),
                round(row_d.get("monto_usd_gestion") or 0, 2),
                round(row_d.get("diferencia_usd") or 0, 2),
                (row_d.get("productos") or "")[:80],
            ], fill=fill if fill else None)
        _autowidth(ws1)
        ws1.sheet_properties.tabColor = "2E7D32"

    # ── Hoja: P2 Tabla Apertura ───────────────────────────────────────────────
    tabla2 = data.get((2, "tabla_apertura")) or []
    if tabla2:
        ws2a = wb.create_sheet("P2 Apertura mensual")
        if tabla2:
            cols2a = list(tabla2[0].keys())
            _write_header(ws2a, cols2a)
            _freeze(ws2a)
            for i, row_d in enumerate(tabla2, 2):
                _write_row(ws2a, i, [row_d.get(c) for c in cols2a])
            _autowidth(ws2a)
        ws2a.sheet_properties.tabColor = "1565C0"

    # ── Hoja: P2 Productos ────────────────────────────────────────────────────
    clas2 = data.get((2, "clasificacion")) or []
    rank2 = data.get((2, "ranking_productos")) or []
    prods_data = clas2 if clas2 else rank2
    if prods_data:
        ws2p = wb.create_sheet("P2 Productos")
        if clas2:
            COLS2P = ["Producto", "Agroquímico", "Syngenta", "Justificación"]
            _write_header(ws2p, COLS2P)
            _freeze(ws2p)
            for i, row_d in enumerate(clas2, 2):
                syng = str(row_d.get("syngenta") or "")
                fill = (OK_FILL  if syng == "SI"
                        else WA_FILL if syng == "REVISAR"
                        else None)
                _write_row(ws2p, i, [
                    row_d.get("producto"),
                    row_d.get("agroquimico"),
                    syng,
                    (row_d.get("justificacion") or "")[:100],
                ], fill=fill)
        else:
            cols2p = list(rank2[0].keys()) if rank2 else []
            _write_header(ws2p, cols2p)
            _freeze(ws2p)
            for i, row_d in enumerate(rank2, 2):
                _write_row(ws2p, i, [row_d.get(c) for c in cols2p])
        _autowidth(ws2p)
        ws2p.sheet_properties.tabColor = "1565C0"

    # ── Hoja: P3 Cruce CRM ────────────────────────────────────────────────────
    conc3 = data.get((3, "conciliacion")) or []
    if conc3:
        ws3 = wb.create_sheet("P3 Cruce CRM")
        # Detectar columnas disponibles dinámicamente
        sample = conc3[0] if conc3 else {}
        PRIORITY3 = ["marca_crm", "marca", "producto_crm", "cliente_crm", "cliente",
                     "fecha_crm", "numero_crm", "tipo_crm", "estado",
                     "monto_gestion", "monto_usd_gestion", "monto_crm", "monto_usd_crm",
                     "diferencia", "diferencia_usd", "justificacion"]
        cols3 = [c for c in PRIORITY3 if c in sample] or list(sample.keys())[:15]
        LABELS3 = {
            "marca_crm": "Marca", "marca": "Marca", "producto_crm": "Producto CRM",
            "cliente_crm": "Cliente CRM", "cliente": "Cliente",
            "fecha_crm": "Fecha", "numero_crm": "Número", "tipo_crm": "Tipo",
            "estado": "Estado",
            "monto_gestion": "Monto Gestión (USD)", "monto_usd_gestion": "Monto Gestión (USD)",
            "monto_crm": "Monto CRM (USD)", "monto_usd_crm": "Monto CRM (USD)",
            "diferencia": "Diferencia (USD)", "diferencia_usd": "Diferencia (USD)",
            "justificacion": "Justificación IA",
        }
        _write_header(ws3, [LABELS3.get(c, c) for c in cols3])
        _freeze(ws3)
        for i, row_d in enumerate(conc3, 2):
            estado = str(row_d.get("estado") or "")
            fill = (OK_FILL if estado == "OK"
                    else ER_FILL if estado in ("SOLO_CRM", "SOLO_GESTION")
                    else WA_FILL if "DIF" in estado.upper()
                    else None)
            vals3 = []
            for c in cols3:
                v = row_d.get(c)
                if isinstance(v, float): v = round(v, 2)
                if isinstance(v, str) and len(v) > 100: v = v[:100]
                vals3.append(v)
            _write_row(ws3, i, vals3, fill=fill)
        _autowidth(ws3)
        ws3.sheet_properties.tabColor = "6A1B9A"

    # ── Hoja: P4 Compras ──────────────────────────────────────────────────────
    res4 = data.get((4, "resumen")) or []
    if res4:
        ws4 = wb.create_sheet("P4 Compras")
        sample4 = res4[0] if res4 else {}
        # Columnas fijas primero, luego dinámicas
        FIXED4 = ["proveedor", "nombre_proveedor", "cuit", "cuit_proveedor",
                  "Total", "total_usd", "categoria"]
        avail4 = list(sample4.keys())
        # Primero las fijas que existan, luego el resto
        cols4 = [c for c in FIXED4 if c in sample4]
        cols4 += [c for c in avail4 if c not in cols4]
        LABELS4 = {
            "proveedor": "Proveedor", "nombre_proveedor": "Proveedor",
            "cuit": "CUIT", "cuit_proveedor": "CUIT",
            "Total": "Total (USD)", "total_usd": "Total (USD)",
            "categoria": "Categoría",
        }
        _write_header(ws4, [LABELS4.get(c, c) for c in cols4])
        _freeze(ws4)
        for i, row_d in enumerate(res4, 2):
            vals4 = []
            for c in cols4:
                v = row_d.get(c)
                if isinstance(v, float): v = round(v, 2)
                vals4.append(v)
            _write_row(ws4, i, vals4)
        _autowidth(ws4)
        ws4.sheet_properties.tabColor = "E65100"

    # ── Serializar ────────────────────────────────────────────────────────────
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    dist_slug = (exp.nombre_distribuidor or f"exp{exp_id}").replace(" ", "_")[:30]
    fname = f"OAG_{dist_slug}_{datetime.utcnow().strftime('%Y%m%d')}.xlsx"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
