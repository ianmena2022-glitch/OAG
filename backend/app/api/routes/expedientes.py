import os
import shutil
import uuid
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session
from sqlalchemy import or_
from typing import List
from pydantic import BaseModel, EmailStr

from ...core.database import get_db
from ...core.deps import get_current_user
from ...core.config import settings
from ...models.user import User
from ...models.expediente import (
    Expediente, Archivo, TipoCambio, TipoArchivo, EstadoExpediente,
    expediente_colaboradores,
)
from ...schemas.expediente import (
    ExpedienteCreate, ExpedienteResponse, ExpedienteListItem, ExpedienteUpdate
)


class ColaboradorInvite(BaseModel):
    email: EmailStr

router = APIRouter(prefix="/expedientes", tags=["expedientes"])


def ve_todos(u: User) -> bool:
    """Admin, revisor, técnico y lector ven todos (ver core/permisos.py)."""
    from ...core.permisos import ve_todos as _vt
    return _vt(u)


@router.get("", response_model=List[ExpedienteListItem])
def listar_expedientes(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Expedientes propios + aquellos en los que es colaborador (Admin ve todos)
    from ...core.permisos import filtro_visibles, filtrar_anio
    if ve_todos(current_user):
        q = db.query(Expediente)
    else:
        q = db.query(Expediente).filter(filtro_visibles(db, current_user))
    q = filtrar_anio(q, current_user)
    return q.order_by(Expediente.created_at.desc()).all()


@router.get("/anios")
def anios(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Años con distribuidores que el usuario puede ver (para el selector de año), sin filtrar por año."""
    from ...core.permisos import filtro_visibles
    q = db.query(Expediente.anio_analisis).distinct()
    if not ve_todos(current_user):
        q = q.filter(filtro_visibles(db, current_user))
    return sorted({a for (a,) in q.all() if a}, reverse=True)


@router.post("", response_model=ExpedienteResponse)
def crear_expediente(
    data: ExpedienteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role.value not in ("AUDITOR", "ADMIN"):
        raise HTTPException(403, "Los distribuidores los crea el equipo de O&G")
    exp = _nuevo_expediente(db, current_user, data.nombre_distribuidor, data.cuit_distribuidor, data.anio_analisis)
    db.commit()
    db.refresh(exp)
    return exp


def _nuevo_expediente(db: Session, current_user: User, nombre: str, cuit: str, anio: int,
                      mail_contacto: bool = True) -> Expediente:
    exp = Expediente(
        nombre_distribuidor=nombre,
        cuit_distribuidor=cuit,
        anio_analisis=anio,
        user_id=current_user.id,
        pasos_completados=[],
    )
    # Equipo inicial (después lo asigna el admin): quien lo crea es front y back; su supervisor predeterminado
    exp.asignar_equipo("front", [current_user.id])
    exp.asignar_equipo("back", [current_user.id])
    exp.asignar_equipo("supervisor", [current_user.supervisor_id])
    db.add(exp)
    db.flush()
    from ...services.crm_service import vincular_expediente
    vincular_expediente(db, exp)
    # Queda listo el mail de contacto inicial (si hay plantilla): al enviarlo, el
    # expediente pasa solo a la etapa 2
    if mail_contacto:
        try:
            from ...services.mail_service import borrador_por_etapa
            borrador_por_etapa(db, exp, current_user.id, etapa="CONTACTADO")
        except Exception as e:
            print(f"[mail] borrador de contacto inicial: {e}")
    return exp


# ── Importar la base de DS (el primer día Syngenta pasa la lista de distribuidores) ──

def _leer_base_ds(path: str) -> list[dict]:
    """Busca la fila de títulos y las columnas de CUIT y razón social (y, si vienen, mail,
    contacto y teléfono). Devuelve una fila por distribuidor."""
    import re
    from ...core.tabla import leer_tabla
    from ...ai.smart_parser import reparar_texto
    crudo = leer_tabla(path, header=None, dtype=str).fillna("")
    norm = lambda v: re.sub(r"[^a-z]", "", reparar_texto(str(v)).lower()  # noqa: E731
                            .translate(str.maketrans("áéíóú", "aeiou")))
    h, cols = None, {}
    for i in range(min(20, len(crudo))):
        fila = [norm(v) for v in crudo.iloc[i].tolist()]
        c_cuit = next((j for j, v in enumerate(fila) if "cuit" in v), None)
        c_nom = next((j for j, v in enumerate(fila) if j != c_cuit and any(k in v for k in
                      ("distribuidor", "razonsocial", "nombre", "denominacion", "cliente"))), None)
        if c_cuit is not None and c_nom is not None:
            h, cols = i, {"cuit": c_cuit, "nombre": c_nom}
            for j, v in enumerate(fila):
                if j in cols.values():
                    continue
                if "mail" in v or "correo" in v:
                    cols.setdefault("email", j)
                elif "contacto" in v or "responsable" in v:
                    cols.setdefault("contacto", j)
                elif "tel" in v or "celular" in v:
                    cols.setdefault("telefono", j)
            break
    if h is None:
        raise ValueError("No encontré las columnas de CUIT y de razón social (ej. \"CUIT DS\" y \"Distribuidor\")")
    out = []
    for i in range(h + 1, len(crudo)):
        f = crudo.iloc[i]
        nombre = re.sub(r"\s+", " ", str(f.iloc[cols["nombre"]]).strip())
        digitos = re.sub(r"\D", "", str(f.iloc[cols["cuit"]]).split(".")[0])
        if not nombre and not digitos:
            continue
        r = {"fila": i + 1, "nombre": nombre, "cuit": digitos}
        for k in ("email", "contacto", "telefono"):
            if k in cols:
                r[k] = str(f.iloc[cols[k]]).strip()
        out.append(r)
    return out


def _cuit_con_guiones(d: str) -> str:
    return f"{d[:2]}-{d[2:10]}-{d[10:]}" if len(d) == 11 else d


@router.post("/importar")
def importar_base_ds(anio: int = Form(...), confirmar: bool = Form(False), mail_contacto: bool = Form(True),
                     file: UploadFile = File(...), db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user)):
    """Previsualiza (confirmar=False) o crea (confirmar=True) los distribuidores de la base.
    No duplica: si ya existe ese distribuidor (mismo nombre o mismo CUIT y nombre) en ese año, lo saltea."""
    import re
    import tempfile
    if current_user.role.value not in ("AUDITOR", "ADMIN"):
        raise HTTPException(403, "Los distribuidores los crea el equipo de O&G")
    if not 2000 <= anio <= 2100:
        raise HTTPException(400, "Año inválido")
    ext = os.path.splitext(file.filename or "")[1] or ".xlsx"
    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as t:
        t.write(file.file.read())
        tmp = t.name
    try:
        filas = _leer_base_ds(tmp)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"No se pudo leer el archivo: {e}")
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    clave = lambda n: re.sub(r"[^a-z0-9]", "", (n or "").lower())  # noqa: E731
    del_anio = db.query(Expediente).filter(
        Expediente.anio_analisis == anio, or_(Expediente.es_prueba.is_(None), Expediente.es_prueba == False)).all()  # noqa: E712
    existentes = {clave(e.nombre_distribuidor) for e in del_anio}
    cuit_existente = {}
    for e in del_anio:
        cuit_existente.setdefault(re.sub(r"\D", "", e.cuit_distribuidor or ""), e.nombre_distribuidor)
    # Un CUIT con varios nombres en la base (ej. dos razones del mismo grupo) se compara por nombre
    nombres_por_cuit = {}
    for r in filas:
        nombres_por_cuit.setdefault(r["cuit"], set()).add(clave(r["nombre"]))
    vistos = set()
    for r in filas:
        k = clave(r["nombre"])
        if r["cuit"] in cuit_existente and len(nombres_por_cuit[r["cuit"]]) == 1 and k not in existentes:
            existentes.add(k)
            r["_mismo_cuit"] = cuit_existente[r["cuit"]]
        if not r["nombre"]:
            r["estado"], r["motivo"] = "error", "Falta la razón social"
        elif len(r["cuit"]) != 11:
            r["estado"], r["motivo"] = "error", "El CUIT no tiene 11 dígitos"
        elif k in existentes:
            r["estado"], r["motivo"] = "existe", (f"Ya está cargado en {anio} como «{r.pop('_mismo_cuit')}» (mismo CUIT)"
                                                  if r.get("_mismo_cuit") else f"Ya está cargado en {anio}")
        elif k in vistos:
            r["estado"], r["motivo"] = "existe", "Repetido en el archivo"
        else:
            r["estado"], r["motivo"] = "nuevo", ""
            vistos.add(k)
        r["cuit_fmt"] = _cuit_con_guiones(r["cuit"])
    creados = 0
    if confirmar:
        from ...models.crm import ContactoDS
        for r in filas:
            if r["estado"] != "nuevo":
                continue
            exp = _nuevo_expediente(db, current_user, r["nombre"], r["cuit_fmt"], anio, mail_contacto=False)
            if exp.distribuidor_id and (r.get("email") or r.get("contacto")):
                ya = db.query(ContactoDS).filter(ContactoDS.distribuidor_id == exp.distribuidor_id,
                                                 ContactoDS.email == (r.get("email") or None)).first()
                if not ya:
                    db.add(ContactoDS(distribuidor_id=exp.distribuidor_id, nombre=r.get("contacto") or r.get("email"),
                                      email=r.get("email") or None, telefono=r.get("telefono") or None))
                    db.flush()
            if mail_contacto:
                try:
                    from ...services.mail_service import borrador_por_etapa
                    borrador_por_etapa(db, exp, current_user.id, etapa="CONTACTADO")
                except Exception as e:
                    print(f"[mail] borrador de contacto inicial: {e}")
            r["estado"], r["expediente_id"] = "creado", exp.id
            creados += 1
        db.commit()
    resumen = {k: sum(1 for r in filas if r["estado"] == k) for k in ("nuevo", "existe", "error", "creado")}
    return {"anio": anio, "filas": filas, "resumen": resumen, "creados": creados}


@router.get("/{exp_id}", response_model=ExpedienteResponse)
def obtener_expediente(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    # Para la pantalla: si este usuario puede modificarlo (y por qué no)
    from ...core.permisos import puede_editar, es_miembro, rol
    exp.puede_editar, exp.motivo_solo_lectura = puede_editar(current_user, exp)
    exp.soy_miembro = es_miembro(db, current_user, exp)
    exp.mi_rol = rol(current_user)
    return exp


@router.put("/{exp_id}", response_model=ExpedienteResponse)
def actualizar_expediente(
    exp_id: int,
    data: ExpedienteUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(exp, field, value)
    if data.cuit_distribuidor is not None:
        from ...services.crm_service import vincular_expediente
        vincular_expediente(db, exp)
    db.commit()
    db.refresh(exp)
    return exp


@router.delete("/{exp_id}")
def eliminar_expediente(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    if not _es_owner_o_admin(exp, current_user):
        raise HTTPException(status_code=403, detail="Solo el dueño del distribuidor puede eliminarlo")
    # Eliminar archivos físicos
    upload_dir = os.path.join(settings.UPLOAD_DIR, str(exp_id))
    if os.path.exists(upload_dir):
        shutil.rmtree(upload_dir)
    db.delete(exp)
    db.commit()
    return {"message": "Expediente eliminado"}


def _verificar_subida(upload_dir: str, nombre: str, content: bytes):
    """Antes de guardar: un Excel dañado o un PDF que no se puede pasar a tabla se rechaza
    con un mensaje claro, en vez de fallar después al interpretarlo."""
    from ...core.tabla import verificar_excel, es_pdf, legible
    tmp = os.path.join(upload_dir, f".verificar_{uuid.uuid4().hex}")
    with open(tmp, "wb") as f:
        f.write(content)
    try:
        verificar_excel(tmp)
        if es_pdf(tmp):
            return legible(tmp)   # arma la tabla (se reutiliza); si el PDF no tiene texto, avisa
        return None
    except ValueError as e:
        raise HTTPException(400, f"'{nombre}': {e}")
    except Exception as e:
        raise HTTPException(400, f"'{nombre}': no se pudo leer el archivo ({e})")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _mismo_archivo(db: Session, exp_id: int, tipo, content: bytes):
    """El archivo ya cargado con el mismo contenido (aunque tenga otro nombre), o None."""
    for a in db.query(Archivo).filter(Archivo.expediente_id == exp_id, Archivo.tipo == tipo,
                                      Archivo.size_bytes == len(content)):
        if os.path.exists(a.path):
            with open(a.path, "rb") as f:
                if f.read() == content:
                    return a
    return None


@router.post("/{exp_id}/archivos")
def subir_archivo(
    exp_id: int,
    tipo: TipoArchivo = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)

    upload_dir = os.path.join(settings.UPLOAD_DIR, str(exp_id))
    os.makedirs(upload_dir, exist_ok=True)
    content = file.file.read()
    tabla_pdf = _verificar_subida(upload_dir, file.filename, content)

    # BAJADA_GESTION admite múltiples archivos → nombre único con UUID
    # El resto de tipos reemplaza el archivo anterior
    if tipo == TipoArchivo.BAJADA_GESTION:
        unique_prefix = uuid.uuid4().hex[:8]
        filename = f"{tipo.value}_{unique_prefix}_{file.filename}"
    else:
        filename = f"{tipo.value}_{file.filename}"
        # Eliminar archivo anterior del mismo tipo si existe
        old = db.query(Archivo).filter(
            Archivo.expediente_id == exp_id,
            Archivo.tipo == tipo,
        ).first()
        if old:
            if os.path.exists(old.path):
                os.remove(old.path)
            db.delete(old)

    # El mismo archivo del ERP subido dos veces se cargaría dos veces: se reconoce por su contenido
    if tipo == TipoArchivo.BAJADA_GESTION:
        ya = _mismo_archivo(db, exp_id, tipo, content)
        if ya:
            if tabla_pdf and os.path.exists(tabla_pdf):
                os.remove(tabla_pdf)
            return {"id": ya.id, "tipo": tipo, "nombre": ya.nombre_original, "size": ya.size_bytes, "ya_estaba": True}

    path = os.path.join(upload_dir, filename)
    with open(path, "wb") as f:
        f.write(content)
        size = len(content)
    if tabla_pdf and os.path.exists(tabla_pdf):
        os.replace(tabla_pdf, path + ".tabla.xlsx")      # la tabla del PDF ya armada
        os.utime(path + ".tabla.xlsx")

    archivo = Archivo(
        expediente_id=exp_id,
        tipo=tipo,
        nombre_original=file.filename,
        path=path,
        size_bytes=size,
    )
    db.add(archivo)
    # Copia automática al Drive, en la carpeta año/DS/Paso N del expediente
    from ...services.drive_service import respaldar_insumo
    respaldar_insumo(db, exp, tipo, file.filename, content, current_user.id)
    db.commit()
    db.refresh(archivo)
    return {"id": archivo.id, "tipo": tipo, "nombre": file.filename, "size": size}


@router.get("/{exp_id}/archivos")
def listar_archivos(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_exp(exp_id, db, current_user)
    archivos = db.query(Archivo).filter(Archivo.expediente_id == exp_id).all()
    return [
        {
            "id": a.id,
            "tipo": a.tipo,
            "nombre_original": a.nombre_original,
            "size_bytes": a.size_bytes,
            "created_at": a.created_at,
            "lectura_confirmada": a.lectura_aprobada if a.tipo == TipoArchivo.BAJADA_GESTION
                                  else bool((a.config_lectura or {}).get("confirmado_en")),
        }
        for a in archivos
    ]


@router.delete("/{exp_id}/archivos/{archivo_id}")
def eliminar_archivo(
    exp_id: int,
    archivo_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Elimina un archivo específico por ID. Útil para quitar uno de varios ERP subidos."""
    _get_exp(exp_id, db, current_user)
    archivo = db.query(Archivo).filter(
        Archivo.id == archivo_id,
        Archivo.expediente_id == exp_id,
    ).first()
    if not archivo:
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    for x in (archivo.path, archivo.path + ".tabla.xlsx"):   # y la tabla armada desde un PDF
        if os.path.exists(x):
            os.remove(x)
    db.delete(archivo)
    db.commit()
    return {"message": "Archivo eliminado"}


def _get_exp(exp_id: int, db: Session, user: User) -> Expediente:
    exp = _get_exp_acceso(exp_id, db, user)
    # Escrituras: con el expediente en revisión, el auditor no lo modifica
    from ...core.permisos import controlar_edicion_expediente
    controlar_edicion_expediente(user, exp)
    return exp


def _get_exp_acceso(exp_id: int, db: Session, user: User) -> Expediente:
    exp = db.query(Expediente).filter(Expediente.id == exp_id).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Distribuidor no encontrado")
    if exp.user_id == user.id:
        return exp
    if ve_todos(user):
        return exp
    from ...core.permisos import funciones
    if funciones(user, exp):
        return exp
    # Verificar si es colaborador
    es_colab = db.query(expediente_colaboradores).filter(
        expediente_colaboradores.c.expediente_id == exp_id,
        expediente_colaboradores.c.user_id == user.id,
    ).first()
    if es_colab:
        return exp
    raise HTTPException(status_code=403, detail="Sin acceso a este distribuidor")


def _es_owner_o_admin(exp: Expediente, user: User) -> bool:
    """Solo el dueño o un admin pueden invitar/remover colaboradores y eliminar el expediente."""
    return exp.user_id == user.id or user.role.value == "ADMIN"


# ── Colaboradores ────────────────────────────────────────────────────────────

@router.get("/{exp_id}/colaboradores")
def listar_colaboradores(
    exp_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    # Info del dueño
    owner = db.query(User).filter(User.id == exp.user_id).first()
    # Lista de colaboradores con metadata
    rows = db.query(
        User, expediente_colaboradores.c.invited_at, expediente_colaboradores.c.invited_by
    ).join(
        expediente_colaboradores, User.id == expediente_colaboradores.c.user_id
    ).filter(
        expediente_colaboradores.c.expediente_id == exp_id
    ).all()

    return {
        "owner": {
            "id": owner.id,
            "email": owner.email,
            "nombre": owner.nombre,
        } if owner else None,
        "soy_owner": exp.user_id == current_user.id,
        "soy_admin": current_user.role.value == "ADMIN",
        "colaboradores": [
            {
                "id": u.id,
                "email": u.email,
                "nombre": u.nombre,
                "role": u.role.value,
                "invited_at": invited_at.isoformat() if invited_at else None,
            }
            for (u, invited_at, _invited_by) in rows
        ],
    }


@router.post("/{exp_id}/colaboradores")
def invitar_colaborador(
    exp_id: int,
    data: ColaboradorInvite,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    if not _es_owner_o_admin(exp, current_user):
        raise HTTPException(status_code=403, detail="Solo el dueño puede invitar colaboradores")

    from sqlalchemy import func
    email_norm = (data.email or "").strip().lower()
    target = db.query(User).filter(func.lower(User.email) == email_norm).first()
    if not target:
        raise HTTPException(status_code=404, detail=f"No existe un usuario con email {data.email}")
    if not target.is_active:
        raise HTTPException(status_code=400, detail="El usuario está deshabilitado")
    if target.id == exp.user_id:
        raise HTTPException(status_code=400, detail="El usuario ya es dueño de este distribuidor")

    # Verificar si ya es colaborador
    ya_existe = db.query(expediente_colaboradores).filter(
        expediente_colaboradores.c.expediente_id == exp_id,
        expediente_colaboradores.c.user_id == target.id,
    ).first()
    if ya_existe:
        raise HTTPException(status_code=400, detail=f"{data.email} ya es colaborador de este distribuidor")

    db.execute(
        expediente_colaboradores.insert().values(
            expediente_id=exp_id,
            user_id=target.id,
            invited_by=current_user.id,
        )
    )
    db.commit()

    return {
        "message": f"{target.nombre} ({target.email}) agregado como colaborador",
        "colaborador": {
            "id": target.id,
            "email": target.email,
            "nombre": target.nombre,
            "role": target.role.value,
        },
    }


@router.delete("/{exp_id}/colaboradores/{user_id}")
def remover_colaborador(
    exp_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exp = _get_exp(exp_id, db, current_user)
    # Permitir: el dueño / un admin / el propio colaborador (auto-removerse)
    if not (_es_owner_o_admin(exp, current_user) or current_user.id == user_id):
        raise HTTPException(status_code=403, detail="Sin permiso para remover este colaborador")

    result = db.execute(
        expediente_colaboradores.delete().where(
            expediente_colaboradores.c.expediente_id == exp_id,
            expediente_colaboradores.c.user_id == user_id,
        )
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="El usuario no era colaborador")
    db.commit()
    return {"message": "Colaborador removido"}


# ── Vista previa y lectura confirmada de la bajada de gestión (Cruce de Base de Datos) ───────

def _archivo_gestion(exp_id: int, archivo_id: int, db: Session) -> Archivo:
    a = db.query(Archivo).filter(Archivo.id == archivo_id, Archivo.expediente_id == exp_id).first()
    if not a:
        raise HTTPException(404, "Archivo no encontrado")
    if a.tipo != TipoArchivo.BAJADA_GESTION:
        raise HTTPException(400, "La vista previa con selección de columnas es para la bajada de gestión")
    if not os.path.exists(a.path):
        raise HTTPException(400, f"El archivo '{a.nombre_original}' no está en el servidor: volvé a subirlo")
    return a


@router.get("/{exp_id}/archivos/{archivo_id}/vista-previa")
def vista_previa_archivo(exp_id: int, archivo_id: int, header_row: int | None = None, reinterpretar: bool = False,
                         filas: int = 100, hoja: str | None = None,
                         db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """La IA (Opus) interpreta el archivo la primera vez (o al pedir "volver a interpretar");
    el auditor revisa, corrige si hace falta y aprueba."""
    from ...services import lectura_service as ls
    from ...ai.interprete_erp import interpretar
    _get_exp(exp_id, db, current_user)
    a = _archivo_gestion(exp_id, archivo_id, db)
    conf = dict(a.config_lectura or {})
    from ...core.tabla import hojas as _hojas
    varias_hojas = len(_hojas(a.path)) > 1
    aprobada = ls.aprobada(conf, a.path) and not reinterpretar
    if aprobada:
        base, ia = conf, conf.get("ia") or {}
    else:
        ia = conf.get("propuesta_ia")
        if ia and varias_hojas and "hoja" not in ia:
            ia = None      # propuesta de antes de elegir hoja: se vuelve a interpretar
        if not ia or reinterpretar:
            try:
                ia = interpretar(a.path)
            except Exception as e:
                raise HTTPException(400, f"La IA no pudo interpretar el archivo: {e}")
            a.config_lectura = {"propuesta_ia": ia, "ia_v": ls.IA_V}
            db.commit()
        base = {k: ia.get(k) for k in ("header_row", "hoja", "mapping", "moneda_modo", "valores_usd")}
    try:
        out = ls.vista_previa(a.path, base, None, header_row, filas=max(30, min(int(filas or 100), 2000)),
                              hoja=hoja)
    except Exception as e:
        raise HTTPException(400, f"No se pudo leer el archivo: {e}")
    out.update({"origen": "archivo" if aprobada else "ia", "confirmado": aprobada,
                "ia": {k: ia.get(k) for k in ("explicacion_moneda", "explicacion_hoja", "hojas_resumen",
                                              "explicaciones", "advertencias", "confianza", "hoja")}})
    return {**out, "archivo_id": a.id, "nombre": a.nombre_original}


@router.get("/{exp_id}/archivos/{archivo_id}/valores")
def valores_columna(exp_id: int, archivo_id: int, columna: str, header_row: int = 0, hoja: str | None = None,
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from ...services import lectura_service as ls
    _get_exp(exp_id, db, current_user)
    a = _archivo_gestion(exp_id, archivo_id, db)
    return ls.valores_de_columna(a.path, header_row, columna, hoja)


class ConfigLectura(BaseModel):
    header_row: int = 0
    hoja: str | None = None
    mapping: dict
    moneda_modo: str = "ARS"
    valores_usd: List[str] = []


@router.put("/{exp_id}/archivos/{archivo_id}/lectura")
def confirmar_lectura(exp_id: int, archivo_id: int, data: ConfigLectura,
                      db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from ...services import lectura_service as ls
    from ...models.crm import Distribuidor
    exp = _get_exp(exp_id, db, current_user)
    a = _archivo_gestion(exp_id, archivo_id, db)
    ds = db.get(Distribuidor, exp.distribuidor_id) if exp.distribuidor_id else None
    try:
        conf = ls.confirmar(db, a, ds, data.model_dump(), current_user.id, current_user.nombre)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "config": conf}
