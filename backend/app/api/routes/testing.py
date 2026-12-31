"""Testing con casos resueltos (ver models/testing.py)."""
import os
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...core.config import settings
from ...core.database import get_db
from ...core.deps import get_current_user
from ...core.pasos import PASOS_ACTIVOS, nombre_paso
from ...core.progreso import etapa
from ...core.trabajos import en_segundo_plano
from ...models.expediente import Expediente
from ...models.testing import ArchivoResuelto, ComparacionTesting, ProblemaTesting
from ...models.user import User

router = APIRouter(prefix="/testing", tags=["testing"])

GUARDAR_COMO_PROBLEMA = ("sistema", "criterio")


def _equipo(u: User):
    if u.role.value not in ("ADMIN", "AUDITOR"):
        raise HTTPException(403, "Testing es para el equipo de O&G")


def _caso(db: Session, u: User, exp_id: int) -> Expediente:
    from ...core.permisos import es_miembro, ve_todos
    e = db.get(Expediente, exp_id)
    if not e or not (e.es_prueba or e.en_testing):
        raise HTTPException(404, "Caso de prueba no encontrado")
    if not (ve_todos(u) or es_miembro(db, u, e)):
        raise HTTPException(403, "Sin acceso a este caso")
    return e


def _nombres(db):
    return {x.id: x.nombre for x in db.query(User).all()}


def _problema_json(p: ProblemaTesting, nombres: dict, exps: dict) -> dict:
    e = exps.get(p.expediente_id)
    return {"id": p.id, "expediente_id": p.expediente_id, "ds": e.nombre_distribuidor if e else None,
            "anio": e.anio_analisis if e else None, "paso": p.paso, "paso_nombre": nombre_paso(p.paso) if p.paso else "",
            "titulo": p.titulo, "detalle": p.detalle, "causa_probable": p.causa_probable, "evidencia": p.evidencia,
            "sugerencia": p.sugerencia, "clasificacion": p.clasificacion, "estado": p.estado, "origen": p.origen,
            "comentarios": p.comentarios or [], "creado_por": nombres.get(p.creado_por),
            "resuelto_por": nombres.get(p.resuelto_por), "resuelto_en": p.resuelto_en.isoformat() if p.resuelto_en else None,
            "comparacion_id": p.comparacion_id, "created_at": p.created_at.isoformat() if p.created_at else None}


# ── Casos ─────────────────────────────────────────────────────────────────────

class CasoIn(BaseModel):
    nombre_distribuidor: str
    cuit_distribuidor: str = ""
    anio_analisis: int


@router.get("/casos")
def listar_casos(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _equipo(u)
    from ...core.permisos import filtro_visibles, ve_todos
    from sqlalchemy import or_
    q = db.query(Expediente).filter(or_(Expediente.es_prueba == True, Expediente.en_testing == True))  # noqa: E712
    if not ve_todos(u):
        q = q.filter(filtro_visibles(db, u))
    exps = q.order_by(Expediente.created_at.desc()).all()
    ids = [e.id for e in exps] or [0]
    res = {}
    for a in db.query(ArchivoResuelto).filter(ArchivoResuelto.expediente_id.in_(ids)).all():
        res.setdefault(a.expediente_id, {}).setdefault(a.paso, []).append({"id": a.id, "nombre": a.nombre, "size": a.size_bytes})
    comps = {}
    for c in db.query(ComparacionTesting).filter(ComparacionTesting.expediente_id.in_(ids)).order_by(ComparacionTesting.created_at).all():
        comps.setdefault(c.expediente_id, {})[c.paso] = {"id": c.id, "fecha": c.created_at.isoformat(),
                                                         "coincide": (c.resultado or {}).get("coincide"),
                                                         "diferencias": len((c.resultado or {}).get("diferencias") or [])}
    probs = {}
    for p in db.query(ProblemaTesting).filter(ProblemaTesting.expediente_id.in_(ids),
                                              ProblemaTesting.estado.in_(("abierto", "en_analisis"))).all():
        probs[p.expediente_id] = probs.get(p.expediente_id, 0) + 1
    nombres = _nombres(db)
    return [{"id": e.id, "ds": e.nombre_distribuidor, "cuit": e.cuit_distribuidor, "anio": e.anio_analisis,
             "creado_por": nombres.get(e.user_id), "created_at": e.created_at.isoformat() if e.created_at else None,
             "pasos_completados": [p for p in (e.pasos_completados or []) if p in PASOS_ACTIVOS],
             "resueltos": res.get(e.id, {}), "comparaciones": comps.get(e.id, {}), "problemas_abiertos": probs.get(e.id, 0),
             "existente": not e.es_prueba}
            for e in exps]


class ExistenteIn(BaseModel):
    expediente_id: int


@router.get("/existentes")
def distribuidores_existentes(db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Distribuidores reales que el usuario puede ver y que todavía no están en Testing."""
    _equipo(u)
    from sqlalchemy import or_
    from ...core.permisos import filtro_visibles, ve_todos
    q = db.query(Expediente).filter(or_(Expediente.es_prueba.is_(None), Expediente.es_prueba == False),  # noqa: E712
                                    or_(Expediente.en_testing.is_(None), Expediente.en_testing == False))  # noqa: E712
    if not ve_todos(u):
        q = q.filter(filtro_visibles(db, u))
    return [{"id": e.id, "ds": e.nombre_distribuidor, "cuit": e.cuit_distribuidor, "anio": e.anio_analisis}
            for e in q.order_by(Expediente.nombre_distribuidor, Expediente.anio_analisis.desc()).all()]


@router.post("/casos/existente")
def agregar_existente(data: ExistenteIn, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Suma un DS real a Testing para comparar sus pasos con archivos resueltos. No lo oculta ni cambia su recorrido."""
    _equipo(u)
    from ...core.permisos import es_miembro, ve_todos
    e = db.get(Expediente, data.expediente_id)
    if not e or e.es_prueba:
        raise HTTPException(404, "Distribuidor no encontrado")
    if not (ve_todos(u) or es_miembro(db, u, e)):
        raise HTTPException(403, "Sin acceso a este distribuidor")
    e.en_testing = True
    db.commit()
    return {"id": e.id}


@router.post("/casos")
def crear_caso(data: CasoIn, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """DS de prueba: corre los mismos pasos que uno real, pero no aparece en ningún listado,
    no manda mails ni avisos y no pasa por la supervisión del IPSS."""
    _equipo(u)
    e = Expediente(nombre_distribuidor=data.nombre_distribuidor.strip(), cuit_distribuidor=data.cuit_distribuidor.strip(),
                   anio_analisis=data.anio_analisis, user_id=u.id, pasos_completados=[], es_prueba=True,
                   etapa="IPSS_EN_PROCESO", etapa_desde=datetime.utcnow())
    e.asignar_equipo("front", [u.id])
    e.asignar_equipo("back", [u.id])
    db.add(e)
    db.commit()
    return {"id": e.id}


@router.delete("/casos/{exp_id}")
def borrar_caso(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    e = _caso(db, u, exp_id)
    if not e.es_prueba:
        # DS real: solo sale de Testing. El distribuidor, sus pasos, los archivos resueltos,
        # las comparaciones y los problemas se conservan (si se vuelve a sumar, reaparecen).
        e.en_testing = False
        db.commit()
        return {"ok": True, "quitado": True}
    if u.role.value != "ADMIN" and e.user_id != u.id:
        raise HTTPException(403, "Lo borra quien lo creó o el admin")
    for a in db.query(ArchivoResuelto).filter(ArchivoResuelto.expediente_id == e.id).all():
        try:
            os.remove(a.path)
        except OSError:
            pass
    from ...api.routes.expedientes import eliminar_expediente
    return eliminar_expediente(e.id, db, u)


# ── Archivos resueltos ────────────────────────────────────────────────────────

@router.post("/casos/{exp_id}/resueltos")
def subir_resuelto(exp_id: int, paso: int = Form(...), file: UploadFile = File(...),
                   db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    e = _caso(db, u, exp_id)
    if paso not in PASOS_ACTIVOS:
        raise HTTPException(400, "Paso inválido")
    carpeta = os.path.join(settings.UPLOAD_DIR, str(e.id), "resueltos")
    os.makedirs(carpeta, exist_ok=True)
    nombre = os.path.basename(file.filename or "resuelto.xlsx")
    path = os.path.join(carpeta, f"paso{paso}_{uuid.uuid4().hex[:8]}_{nombre}")
    contenido = file.file.read()
    with open(path, "wb") as f:
        f.write(contenido)
    a = ArchivoResuelto(expediente_id=e.id, paso=paso, nombre=nombre, path=path, size_bytes=len(contenido), subido_por=u.id)
    db.add(a)
    db.commit()
    return {"id": a.id, "nombre": a.nombre}


@router.delete("/resueltos/{rid}")
def borrar_resuelto(rid: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    a = db.get(ArchivoResuelto, rid)
    if not a:
        raise HTTPException(404, "Archivo no encontrado")
    _caso(db, u, a.expediente_id)
    try:
        os.remove(a.path)
    except OSError:
        pass
    db.delete(a)
    db.commit()
    return {"ok": True}


# ── Comparación con IA ────────────────────────────────────────────────────────

def _acceso_comparar(exp_id: int, db: Session, u: User):
    return _caso(db, u, exp_id)


@en_segundo_plano(router, "/casos/{exp_id}/comparar/{paso}", "comparacion", acceso=_acceso_comparar)
def comparar_paso(exp_id: int, paso: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    u = current_user
    from ...ai.comparador_testing import comparar
    e = _caso(db, u, exp_id)
    resueltos = db.query(ArchivoResuelto).filter(ArchivoResuelto.expediente_id == e.id, ArchivoResuelto.paso == paso).all()
    etapa("IA comparando con el archivo resuelto")
    try:
        out = comparar(db, e, paso, resueltos)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    except Exception as ex:
        raise HTTPException(400, f"La IA no pudo comparar: {ex}")
    costo = out.pop("_costo_usd", None)
    c = ComparacionTesting(expediente_id=e.id, paso=paso, resultado=out, costo_usd=str(costo or ""), creado_por=u.id)
    db.add(c)
    db.flush()
    # La comparación nueva revisa el paso entero: lo que había marcado la IA antes se reemplaza. Si sigue
    # pasando, aparece de nuevo abajo. No se toca lo que ya trabajó una persona, ni los controles (se actualizan).
    controles = {(d.get("titulo") or "")[:500] for d in out["diferencias"] if d.get("control")}
    for p in db.query(ProblemaTesting).filter(ProblemaTesting.expediente_id == e.id, ProblemaTesting.paso == paso,
                                              ProblemaTesting.estado == "abierto", ProblemaTesting.origen == "ia").all():
        if not p.comentarios and p.titulo not in controles:
            p.estado = "descartado"
            p.comentarios = [{"user": "Sistema", "fecha": datetime.utcnow().isoformat(),
                              "texto": "Se volvió a comparar este paso: si la diferencia sigue, está en la comparación nueva."}]
    # Lo que es un problema (del sistema o de criterio sin definir) queda en la base de problemas
    for i, d in enumerate(out["diferencias"]):
        previo = _problema_abierto(db, e.id, paso, d.get("titulo")) if d.get("control") else None
        if previo:              # el mismo control sigue sin cerrar: se actualiza, no se repite
            previo.detalle, previo.comparacion_id = _txt(d.get("detalle"), d.get("impacto"), d.get("ejemplos")), c.id
            d["problema_id"] = previo.id
        elif d.get("clasificacion") in GUARDAR_COMO_PROBLEMA:
            p = ProblemaTesting(expediente_id=e.id, comparacion_id=c.id, paso=paso, titulo=(d.get("titulo") or "Diferencia")[:500],
                                detalle=_txt(d.get("detalle"), d.get("impacto"), d.get("ejemplos")),
                                causa_probable=d.get("causa_probable"), evidencia=d.get("evidencia"),
                                sugerencia=d.get("sugerencia"), clasificacion=d.get("clasificacion"),
                                origen="ia", creado_por=u.id, comentarios=[])
            db.add(p)
            db.flush()
            d["problema_id"] = p.id
    import json as _json
    from sqlalchemy.orm.attributes import flag_modified
    c.resultado = _json.loads(_json.dumps(out, default=str))
    flag_modified(c, "resultado")      # el objeto anterior ya se había modificado: sin esto no se guardan los problema_id
    db.commit()
    return _comp_json(c, _nombres(db))


def _problema_abierto(db, exp_id: int, paso: int, titulo: str):
    return db.query(ProblemaTesting).filter(ProblemaTesting.expediente_id == exp_id, ProblemaTesting.paso == paso,
                                            ProblemaTesting.titulo == (titulo or "")[:500],
                                            ProblemaTesting.estado.in_(("abierto", "en_analisis"))).first()


def _txt(detalle, impacto, ejemplos) -> str:
    out = detalle or ""
    if impacto:
        out += f"\n\nImpacto: {impacto}"
    if ejemplos:
        out += "\n\nEjemplos:\n" + "\n".join(f"- {x}" for x in ejemplos)
    return out.strip()


def _comp_json(c: ComparacionTesting, nombres: dict) -> dict:
    return {"id": c.id, "paso": c.paso, "paso_nombre": nombre_paso(c.paso), "resultado": c.resultado,
            "costo_usd": c.costo_usd, "creado_por": nombres.get(c.creado_por), "fecha": c.created_at.isoformat()}


@router.get("/casos/{exp_id}/comparaciones")
def comparaciones(exp_id: int, paso: Optional[int] = None, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    e = _caso(db, u, exp_id)
    q = db.query(ComparacionTesting).filter(ComparacionTesting.expediente_id == e.id)
    if paso:
        q = q.filter(ComparacionTesting.paso == paso)
    nombres = _nombres(db)
    return [_comp_json(c, nombres) for c in q.order_by(ComparacionTesting.created_at.desc()).limit(50).all()]


@router.get("/casos/{exp_id}/controles")
def controles(exp_id: int, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    """Control de totales con los resultados de ahora, sin IA: si los pasos cierran entre sí y si algo
    cambió desde la última comparación (usa los totales del auditor que ya se ubicaron)."""
    e = _caso(db, u, exp_id)
    from ...core.reglas import aviso_reejecutar
    from ...services import controles_testing as ct
    datos, fechas = ct.leer_datos(db, e.id)
    ultimas = {}
    for c in db.query(ComparacionTesting).filter(ComparacionTesting.expediente_id == e.id).order_by(ComparacionTesting.created_at).all():
        ultimas[c.paso] = c
    subidos = {}
    for a in db.query(ArchivoResuelto).filter(ArchivoResuelto.expediente_id == e.id).all():
        subidos[a.paso] = max(subidos.get(a.paso, a.created_at), a.created_at)
    out = {}
    for paso in PASOS_ACTIVOS:
        c = ultimas.get(paso)
        d = {"internos": ct.controles_internos(datos, fechas, paso), "ejecutado_despues": False, "archivo_despues": False, "cambios": [],
             "reglas_nuevas": aviso_reejecutar(fechas, paso) if fechas.get(paso) else None}
        if c:
            d["ejecutado_despues"] = bool(fechas.get(paso) and fechas[paso] > c.created_at)
            d["archivo_despues"] = bool(subidos.get(paso) and subidos[paso] > c.created_at)
            antes = {f["clave"]: f for f in ((c.resultado or {}).get("control") or {}).get("totales") or []}
            if d["ejecutado_despues"]:
                for t in ct.totales_sistema(datos, paso):
                    f = antes.get(t["clave"])
                    if f and abs(t["sistema"] - f["sistema"]) > (ct.TOL if t["unidad"] == "usd" else 0):
                        d["cambios"].append({"nombre": t["nombre"], "unidad": t["unidad"], "antes": f["sistema"],
                                             "ahora": t["sistema"], "auditor": f["auditor"]})
        out[paso] = d
    return out


# ── Base de problemas ─────────────────────────────────────────────────────────

@router.get("/problemas")
def listar_problemas(estado: Optional[str] = None, paso: Optional[int] = None, expediente_id: Optional[int] = None,
                     db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _equipo(u)
    q = db.query(ProblemaTesting)
    if estado:
        q = q.filter(ProblemaTesting.estado == estado)
    if paso:
        q = q.filter(ProblemaTesting.paso == paso)
    if expediente_id:
        q = q.filter(ProblemaTesting.expediente_id == expediente_id)
    probs = q.order_by(ProblemaTesting.created_at.desc()).limit(1000).all()
    exps = {e.id: e for e in db.query(Expediente).filter(Expediente.id.in_([p.expediente_id for p in probs] or [0])).all()}
    nombres = _nombres(db)
    return [_problema_json(p, nombres, exps) for p in probs]


class ProblemaIn(BaseModel):
    comparacion_id: int
    indice: int                       # diferencia de esa comparación que se guarda como problema


@router.post("/problemas")
def crear_problema(data: ProblemaIn, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    c = db.get(ComparacionTesting, data.comparacion_id)
    if not c:
        raise HTTPException(404, "Comparación no encontrada")
    _caso(db, u, c.expediente_id)
    difs = (c.resultado or {}).get("diferencias") or []
    if not 0 <= data.indice < len(difs):
        raise HTTPException(400, "Diferencia inválida")
    d = difs[data.indice]
    if d.get("problema_id"):
        raise HTTPException(400, "Esa diferencia ya está guardada como problema")
    p = ProblemaTesting(expediente_id=c.expediente_id, comparacion_id=c.id, paso=c.paso, titulo=(d.get("titulo") or "Diferencia")[:500],
                        detalle=_txt(d.get("detalle"), d.get("impacto"), d.get("ejemplos")), causa_probable=d.get("causa_probable"),
                        evidencia=d.get("evidencia"), sugerencia=d.get("sugerencia"), clasificacion=d.get("clasificacion"),
                        origen="auditor", creado_por=u.id, comentarios=[])
    db.add(p)
    db.flush()
    nuevo = dict(c.resultado)
    nuevo["diferencias"] = [dict(x, problema_id=p.id) if i == data.indice else dict(x) for i, x in enumerate(difs)]
    c.resultado = nuevo
    db.commit()
    return {"id": p.id}


class ProblemaUpd(BaseModel):
    estado: Optional[str] = None
    comentario: Optional[str] = None


@router.put("/problemas/{pid}")
def actualizar_problema(pid: int, data: ProblemaUpd, db: Session = Depends(get_db), u: User = Depends(get_current_user)):
    _equipo(u)
    p = db.get(ProblemaTesting, pid)
    if not p:
        raise HTTPException(404, "Problema no encontrado")
    if data.estado:
        if data.estado not in ("abierto", "en_analisis", "resuelto", "descartado"):
            raise HTTPException(400, "Estado inválido")
        if data.estado == "resuelto" and u.role.value != "ADMIN":
            raise HTTPException(403, "Lo marca como resuelto el admin")
        p.estado = data.estado
        p.resuelto_por, p.resuelto_en = (u.id, datetime.utcnow()) if data.estado == "resuelto" else (None, None)
    if data.comentario and data.comentario.strip():
        p.comentarios = list(p.comentarios or []) + [{"user": u.nombre, "fecha": datetime.utcnow().isoformat(),
                                                      "texto": data.comentario.strip()}]
    db.commit()
    exps = {p.expediente_id: db.get(Expediente, p.expediente_id)} if p.expediente_id else {}
    return _problema_json(p, _nombres(db), exps)
