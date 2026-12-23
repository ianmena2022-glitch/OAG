import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from .core.config import settings
from .core.database import engine, Base
from .models import user, expediente, crm, drive, edicion, mail, competidor, stock, portal, notificacion, reunion, testing, ejecucion  # noqa: F401 — importar para crear tablas
from .api.routes import auth, expedientes, admin, pasos, logs, revision, crm as crm_routes, drive as drive_routes, tablas as tablas_routes, mail as mail_routes, dashboard as dashboard_routes, portal as portal_routes, notificaciones as notif_routes, testing as testing_routes, en_vivo

# Crear tablas
Base.metadata.create_all(bind=engine)


def _ensure_enum_values():
    """
    SQLAlchemy create_all NO altera tipos enum existentes en Postgres.
    Cuando agregamos un valor nuevo a un Enum de Python (ej: TECNICO en
    UserRole), tenemos que ejecutar ALTER TYPE ... ADD VALUE manualmente.
    Esta función se asegura de que todos los valores del enum Python existan
    en el enum de Postgres. En SQLite (dev local) es no-op.
    """
    from sqlalchemy import text
    if not engine.url.drivername.startswith("postgres"):
        return
    # Map: enum name in DB -> valores del Python enum
    enums = {
        "userrole": ["ADMIN", "AUDITOR", "TECNICO", "REVISOR", "LECTOR", "SYNGENTA"],
        "estadoexpediente": ["BORRADOR", "EN_PROCESO", "COMPLETADO"],
    }
    for enum_name, values in enums.items():
        for val in values:
            try:
                # ADD VALUE IF NOT EXISTS está disponible en Postgres 9.6+
                # y se puede ejecutar dentro de transacción desde PG 12.
                with engine.connect() as conn:
                    conn.execute(text(
                        f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{val}'"
                    ))
                    conn.commit()
            except Exception as e:
                # No bloquear el arranque si una migración falla — solo loggear.
                print(f"[migration] No se pudo agregar '{val}' al enum {enum_name}: {e}")


_ensure_enum_values()


def _ensure_columnas_crm():
    """create_all no agrega columnas a tablas existentes: las agregamos a mano."""
    from sqlalchemy import text
    pg = engine.url.drivername.startswith("postgres")
    cols = [
        ("distribuidor_id", "INTEGER REFERENCES distribuidores(id)" if pg else "INTEGER"),
        ("etapa", "VARCHAR(40)"),  # sin DEFAULT: los viejos quedan NULL y se calculan por pasos
        ("etapa_desde", "TIMESTAMP"),
        ("revision1_aprobada", "BOOLEAN DEFAULT FALSE" if pg else "BOOLEAN DEFAULT 0"),
        ("observaciones", "TEXT"),
        ("etapa_comentario", "TEXT"),
        ("supervisor_id", "INTEGER"),
        ("ipss", "JSON" if pg else "TEXT"),
        ("es_prueba", "BOOLEAN DEFAULT FALSE" if pg else "BOOLEAN DEFAULT 0"),
        ("en_testing", "BOOLEAN DEFAULT FALSE" if pg else "BOOLEAN DEFAULT 0"),
    ]
    cols = [("expedientes", c, t) for c, t in cols] + [
        ("archivos", "config_lectura", "JSON" if pg else "TEXT"),
        ("distribuidores", "perfil_lectura", "JSON" if pg else "TEXT"),
        ("users", "supervisor_id", "INTEGER"),
        ("email_mensajes", "reunion", "JSON" if pg else "TEXT"),
        ("ejecuciones", "visto", "BOOLEAN"),    # las anteriores quedan NULL: no se muestran como pendientes de ver
    ]
    for tabla, col, tipo in cols:
        try:
            with engine.connect() as conn:
                if pg:
                    conn.execute(text(f"ALTER TABLE {tabla} ADD COLUMN IF NOT EXISTS {col} {tipo}"))
                else:
                    existentes = [r[1] for r in conn.execute(text(f"PRAGMA table_info({tabla})"))]
                    if col not in existentes:
                        conn.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}"))
                conn.commit()
        except Exception as e:
            print(f"[migration] columna {tabla}.{col}: {e}")


_ensure_columnas_crm()


def _equipo_por_ds():
    from datetime import datetime
    """Roles: queda Admin, "Equipo O&G" (AUDITOR) y Syngenta: revisor, técnico y
    lector pasan a equipo (siempre). Una sola vez: el front y el back office de
    cada distribuidor arrancan siendo quien lo creó, y el supervisor el que tenía
    (después el admin asigna el equipo, sin límite por función)."""
    from sqlalchemy import text
    from .core.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("UPDATE users SET role = 'AUDITOR' WHERE role IN ('REVISOR', 'TECNICO', 'LECTOR')"))
        db.execute(text("CREATE TABLE IF NOT EXISTS migraciones_app (nombre VARCHAR(100) PRIMARY KEY, fecha VARCHAR(40))"))
        if not db.execute(text("SELECT 1 FROM migraciones_app WHERE nombre = 'equipo_ds_v2'")).first():
            for f in ("front", "back"):
                db.execute(text("INSERT INTO expediente_equipo (expediente_id, user_id, funcion) "
                                f"SELECT id, user_id, '{f}' FROM expedientes WHERE user_id IS NOT NULL"))
            db.execute(text("INSERT INTO expediente_equipo (expediente_id, user_id, funcion) "
                            "SELECT id, supervisor_id, 'supervisor' FROM expedientes WHERE supervisor_id IS NOT NULL"))
            db.execute(text("INSERT INTO migraciones_app (nombre, fecha) VALUES ('equipo_ds_v2', :f)"),
                       {"f": datetime.utcnow().isoformat()})
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"[migration] equipo por DS: {e}")
    finally:
        db.close()


_equipo_por_ds()


def _modelos_mail_2025():
    """Carga una vez los modelos de mails de O&G (después se editan en Mails → Plantillas)."""
    from datetime import datetime
    from sqlalchemy import text as _t
    from .core.database import SessionLocal
    from .models.mail import PlantillaMail
    from .services.modelos_mail import MODELOS
    db = SessionLocal()
    try:
        db.execute(_t("CREATE TABLE IF NOT EXISTS migraciones_app (nombre VARCHAR(100) PRIMARY KEY, fecha VARCHAR(40))"))
        if db.execute(_t("SELECT 1 FROM migraciones_app WHERE nombre='modelos_mail_2026'")).first():
            # Modelos agregados después: se cargan solo si esa etapa no tiene plantilla
            for etapa, (nombre, asunto, cuerpo) in MODELOS.items():
                if not db.query(PlantillaMail).filter(PlantillaMail.etapa == etapa).first():
                    db.add(PlantillaMail(nombre=nombre, etapa=etapa, destinatario="ds", asunto=asunto, cuerpo=cuerpo, activa=True))
            db.commit()
            return
        for etapa, (nombre, asunto, cuerpo) in MODELOS.items():
            pl = db.query(PlantillaMail).filter(PlantillaMail.etapa == etapa).first()
            if pl:
                pl.nombre, pl.asunto, pl.cuerpo, pl.activa = nombre, asunto, cuerpo, True
                pl.destinatario = pl.destinatario or "ds"
            else:
                db.add(PlantillaMail(nombre=nombre, etapa=etapa, destinatario="ds", asunto=asunto, cuerpo=cuerpo, activa=True))
        db.execute(_t("INSERT INTO migraciones_app (nombre, fecha) VALUES ('modelos_mail_2026', :f)"), {"f": datetime.utcnow().isoformat()})
        db.commit()
    except Exception as e:
        db.rollback(); print(f"[migracion] modelos de mail: {e}")
    finally:
        db.close()


_modelos_mail_2025()


def _drive_bases_de_datos():
    """Los adjuntos de los mails del DS pasan de "Mails recibidos" a "Bases de datos" (solo cambia la carpeta
    que muestra el Drive: el archivo guardado no se mueve ni se borra)."""
    from sqlalchemy import text as _t
    from .core.database import SessionLocal
    db = SessionLocal()
    try:
        n = db.execute(_t("UPDATE drive_archivos SET carpeta = REPLACE(carpeta, '/Mails recibidos', '/Bases de datos') "
                          "WHERE carpeta LIKE '%/Mails recibidos'")).rowcount
        db.commit()
        if n:
            print(f"[migracion] Drive: {n} adjunto(s) de mails a Bases de datos")
    except Exception as e:
        db.rollback(); print(f"[migracion] Drive bases de datos: {e}")
    finally:
        db.close()


_drive_bases_de_datos()


def _renumerar_pasos():
    """Una sola vez: los pasos pasan a numerarse por su posición.
        antes: 1 Cruce BD · 7 Tabla de Apertura · 2 Análisis Producto Ventas · 3 Cruce CRM · 5 Informe
        ahora: 1 Cruce BD · 2 Tabla de Apertura · 3 Análisis Producto Ventas · 4 Cruce CRM · 5 Informe
    Los datos de pasos dados de baja (4 = Compras, 6 = glosario) se conservan como 104 / 106.
    La Tabla de Apertura ya guardaba sus resultados con paso=2 (subtipos de apertura)."""
    from sqlalchemy import text
    from .core.database import SessionLocal
    from .models.expediente import Expediente, ResultadoPaso
    MARCA = "renumerar_pasos_v2"
    db = SessionLocal()
    try:
        db.execute(text("CREATE TABLE IF NOT EXISTS migraciones_app (nombre VARCHAR(100) PRIMARY KEY, fecha VARCHAR(40))"))
        db.commit()
        if db.execute(text("SELECT 1 FROM migraciones_app WHERE nombre = :n"), {"n": MARCA}).first():
            return
        apertura = "('clasificacion', 'tabla_apertura', 'agroquimicos', 'syngenta', 'totales_apertura')"
        con_apertura = {r[0] for r in db.execute(text(
            "SELECT DISTINCT expediente_id FROM resultados_pasos WHERE paso = 2 AND subtipo = 'tabla_apertura'"))}
        # Pasos completados (los de antes de la 1.5.62 tenían la apertura dentro del paso 2)
        viejo_a_nuevo = {1: 1, 7: 2, 2: 3, 3: 4, 5: 5}
        for e in db.query(Expediente).all():
            comp = list(e.pasos_completados or [])
            if 2 in comp and 7 not in comp and e.id in con_apertura:
                comp.append(7)
            nuevos = sorted({viejo_a_nuevo[p] for p in comp if p in viejo_a_nuevo})
            e.pasos_completados = nuevos
            pend = [p for p in (1, 2, 3, 4, 5) if p not in nuevos]
            e.paso_actual = pend[0] if pend else 5
        # Resultados: la apertura queda en 2, el resto del 2 pasa al 3, el 3 al 4
        db.execute(text(f"""UPDATE resultados_pasos SET paso = CASE
            WHEN paso = 2 AND subtipo IN {apertura} THEN 2
            WHEN paso = 2 THEN 3 WHEN paso = 3 THEN 4 WHEN paso = 4 THEN 104 WHEN paso = 6 THEN 106
            ELSE paso END WHERE paso IN (2, 3, 4, 6)"""))
        db.execute(text("UPDATE resultados_pasos SET subtipo = 'totales' WHERE paso = 2 AND subtipo = 'totales_apertura'"))
        # Totales propios de la Tabla de Apertura donde no los tenía (se copian de los del paso 3)
        claves = ("total_agro_usd", "total_syngenta_usd", "cant_productos_agro", "cant_productos_syngenta")
        con_tot2 = {r[0] for r in db.execute(text(
            "SELECT expediente_id FROM resultados_pasos WHERE paso = 2 AND subtipo = 'totales'"))}
        for exp_id in con_apertura - con_tot2:
            t3 = db.query(ResultadoPaso).filter(ResultadoPaso.expediente_id == exp_id, ResultadoPaso.paso == 3,
                                                ResultadoPaso.subtipo == "totales").first()
            datos = {k: (t3.datos or {}).get(k) for k in claves} if t3 and isinstance(t3.datos, dict) else {}
            db.add(ResultadoPaso(expediente_id=exp_id, paso=2, subtipo="totales", datos=datos))
        caso = "CASE WHEN paso = 7 THEN 2 WHEN paso = 2 THEN 3 WHEN paso = 3 THEN 4 WHEN paso = 4 THEN 104 WHEN paso = 6 THEN 106 ELSE paso END"
        for tabla in ("logs_evento", "anotaciones_conciliacion", "chat_mensajes", "drive_archivos"):
            db.execute(text(f"UPDATE {tabla} SET paso = {caso} WHERE paso IN (2, 3, 4, 6, 7)"))
        # Aprendizajes: los del 2 eran de la clasificación IA, que ahora es la Tabla de Apertura (2)
        db.execute(text("UPDATE aprendizajes_ia SET paso = CASE WHEN paso = 3 THEN 4 WHEN paso = 4 THEN 104 "
                        "WHEN paso = 6 THEN 106 ELSE paso END WHERE paso IN (3, 4, 6)"))
        # Tablas editables: nombre y paso
        for tabla in ("ediciones_tabla", "snapshots_tabla"):
            db.execute(text(f"""UPDATE {tabla} SET
                paso = CASE WHEN tabla IN ('p2_clasificacion', 'p2_tabla_apertura') THEN 2
                            WHEN tabla LIKE 'p2_%' THEN 3 WHEN tabla = 'p3_conciliacion' THEN 4
                            WHEN tabla = 'p4_resumen' THEN 104 ELSE paso END,
                tabla = CASE tabla WHEN 'p2_ranking_clientes' THEN 'p3_ranking_clientes'
                                   WHEN 'p2_ranking_productos' THEN 'p3_ranking_productos'
                                   WHEN 'p2_muestreo' THEN 'p3_muestreo'
                                   WHEN 'p2_excluidos' THEN 'p3_excluidos'
                                   WHEN 'p3_conciliacion' THEN 'p4_conciliacion'
                                   WHEN 'p4_resumen' THEN 'p104_resumen' ELSE tabla END"""))
        from datetime import datetime as _dt
        db.execute(text("INSERT INTO migraciones_app (nombre, fecha) VALUES (:n, :f)"),
                   {"n": MARCA, "f": _dt.utcnow().isoformat()})
        db.commit()
        print("[migration] pasos renumerados (1 BD · 2 Apertura · 3 Ventas · 4 CRM · 5 Informe)")
    except Exception as ex:
        db.rollback()
        print(f"[migration] renumerar pasos: {ex}")
        return
    finally:
        db.close()
    _mover_carpetas_drive()


def _mover_carpetas_drive():
    """Archivos del Drive a la carpeta de su paso nuevo (Paso 3 → Paso 4, Paso 2 → Paso 3;
    los del ex Paso 4 de Compras a "Compras (anterior)"). Si un archivo no se puede
    mover queda donde estaba, con su ruta vieja (sigue accesible)."""
    from .core.database import SessionLocal
    from .models.drive import DriveArchivo
    from .services import drive_service as dsv
    if not dsv.drive_configurado():
        return
    db = SessionLocal()
    movidos = fallidos = 0
    try:
        for viejo, nuevo in (("Paso 4", "Compras (anterior)"), ("Paso 3", "Paso 4"), ("Paso 2", "Paso 3")):
            for f in db.query(DriveArchivo).filter(DriveArchivo.carpeta.like(f"%/{viejo}")).all():
                carpeta = f.carpeta[: -len(viejo)] + nuevo
                key = f"{carpeta}/{f.nombre}"
                try:
                    cli = dsv._cliente()
                    cli.copy_object(Bucket=settings.R2_BUCKET, Key=key,
                                    CopySource={"Bucket": settings.R2_BUCKET, "Key": f.key})
                    cli.delete_object(Bucket=settings.R2_BUCKET, Key=f.key)
                    f.key, f.carpeta = key, carpeta
                    db.commit()
                    movidos += 1
                except Exception as ex:
                    db.rollback()
                    fallidos += 1
                    print(f"[migration] drive: no se pudo mover {f.key}: {ex}")
        if movidos or fallidos:
            print(f"[migration] drive: {movidos} archivo(s) movidos, {fallidos} sin mover")
    finally:
        db.close()


_renumerar_pasos()

from .services.crm_service import sincronizar_distribuidores  # noqa: E402
sincronizar_distribuidores()
from .services.tablas_service import sincronizar_ediciones  # noqa: E402
sincronizar_ediciones()
from .services.mail_service import iniciar_lector  # noqa: E402
iniciar_lector()

# Crear directorio de uploads
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url=None,
)

from .core.compresion import Comprimir, MarcarLecturas  # noqa: E402
app.add_middleware(MarcarLecturas)
app.add_middleware(Comprimir)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # El navegador pregunta antes de cada pedido (OPTIONS): que recuerde la respuesta 2 horas
    max_age=7200,
)

app.include_router(auth.router, prefix="/api")
# revision va ANTES que expedientes: si no, GET /api/expedientes/aprendizajes
# lo captura la ruta /api/expedientes/{exp_id} y responde 422.
app.include_router(revision.router, prefix="/api")
app.include_router(expedientes.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(pasos.router, prefix="/api")
app.include_router(logs.router, prefix="/api")
app.include_router(crm_routes.router, prefix="/api")
app.include_router(drive_routes.router, prefix="/api")
app.include_router(tablas_routes.router, prefix="/api")
app.include_router(mail_routes.router, prefix="/api")
app.include_router(dashboard_routes.router, prefix="/api")
app.include_router(portal_routes.router, prefix="/api")
app.include_router(testing_routes.router, prefix="/api")
app.include_router(notif_routes.router, prefix="/api")
app.include_router(en_vivo.router, prefix="/api")


@app.on_event("startup")
def _al_arrancar():
    from .core import cambios, trabajos
    cambios.conectar()
    trabajos.iniciar()


@app.on_event("shutdown")
def _al_apagar():
    from .core import trabajos
    trabajos.cerrar()


@app.get("/syngenta", include_in_schema=False)
def portal_syngenta():
    """Dashboard de Syngenta en el navegador: entra con su usuario y contraseña (rol SYNGENTA)."""
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(os.path.dirname(__file__), "static", "portal_syngenta.html"),
                        media_type="text/html", headers={"X-Robots-Tag": "noindex"})


@app.get("/logo.png", include_in_schema=False)
def logo():
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(os.path.dirname(__file__), "static", "logo.png"), media_type="image/png")


GITHUB_REPO = "ianmena2022-glitch/OAG"
GITHUB_RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"


_cache_instalador = {"url": None, "t": 0.0}


def _url_instalador_latest() -> str:
    """
    URL del .exe de la última release. El nombre incluye la versión
    (ogsa-auditoria-setup-X.Y.Z.exe), así que se lee de latest.yml (el mismo
    archivo que usa el auto-updater). Es una descarga directa de GitHub, sin
    el límite de 60 pedidos/hora de la API (la IP de Railway es compartida).
    Se cachea 10 minutos. Si falla, se manda a la página de la release.
    """
    import time
    import httpx
    if _cache_instalador["url"] and time.time() - _cache_instalador["t"] < 120:
        return _cache_instalador["url"]
    try:
        r = httpx.get(f"https://github.com/{GITHUB_REPO}/releases/latest/download/latest.yml",
                      follow_redirects=True, timeout=5.0)
        r.raise_for_status()
        version = exe = None
        for linea in r.text.splitlines():
            if linea.startswith("version:"):
                version = linea.split(":", 1)[1].strip()
            elif linea.startswith("path:"):
                exe = linea.split(":", 1)[1].strip()
        if version and exe:
            # Enlace fijo a esa versión: "latest/download/<exe viejo>" da 404 apenas sale otra release
            url = f"https://github.com/{GITHUB_REPO}/releases/download/v{version}/{exe}"
            _cache_instalador.update(url=url, t=time.time())
            return url
    except Exception as e:
        print(f"[download] No se pudo resolver el instalador: {e}")
    return GITHUB_RELEASES_PAGE


LANDING_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>O&amp;G — Sistema de Auditorías Comerciales</title>
  <link rel="icon" type="image/png" href="/logo.png">
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      background: #F5F6F8;
      color: #1A1A2E;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }

    /* NAV */
    nav {
      background: #1E1665;
      padding: 0 40px;
      height: 56px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 3px solid #17E8C4;
    }
    .nav-brand { display: flex; align-items: center; gap: 12px; }
    .nav-logo { width: 36px; height: 36px; border-radius: 50%; background: white; }
    .nav-name { color: #C9C6EA; font-size: 13px; font-weight: 500; letter-spacing: 0.3px; }
    .nav-badge {
      background: #2D7A4F;
      color: white;
      font-size: 10px;
      font-weight: 700;
      padding: 3px 10px;
      border-radius: 20px;
      letter-spacing: 0.5px;
    }

    /* HERO */
    .hero {
      background: linear-gradient(135deg, #1E1665 0%, #2A2280 100%);
      color: white;
      padding: 80px 40px 70px;
      text-align: center;
      position: relative;
      overflow: hidden;
    }
    .hero::before {
      content: '';
      position: absolute;
      top: -60px; right: -60px;
      width: 300px; height: 300px;
      background: rgba(23, 232, 196, 0.10);
      border-radius: 50%;
    }
    .hero::after {
      content: '';
      position: absolute;
      bottom: -80px; left: -40px;
      width: 250px; height: 250px;
      background: rgba(23, 232, 196, 0.07);
      border-radius: 50%;
    }
    .hero-inner { position: relative; z-index: 1; max-width: 680px; margin: 0 auto; }
    .hero-eyebrow {
      color: #19F5CF;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 2px;
      text-transform: uppercase;
      margin-bottom: 16px;
    }
    .hero h1 {
      font-size: 42px;
      font-weight: 700;
      line-height: 1.15;
      margin-bottom: 20px;
      letter-spacing: -0.5px;
    }
    .hero h1 span { color: #19F5CF; }
    .hero p {
      font-size: 16px;
      color: #C9C6EA;
      line-height: 1.7;
      margin-bottom: 36px;
      max-width: 560px;
      margin-left: auto;
      margin-right: auto;
    }
    .btn-download {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      background: #17E8C4;
      color: #1E1665;
      font-size: 15px;
      font-weight: 600;
      padding: 14px 32px;
      border-radius: 8px;
      text-decoration: none;
      border: 2px solid transparent;
      transition: all 0.2s;
      box-shadow: 0 4px 20px rgba(23,232,196,0.4);
    }
    .btn-download:hover {
      background: #19F5CF;
      border-color: white;
      transform: translateY(-1px);
      box-shadow: 0 6px 24px rgba(23,232,196,0.5);
    }
    .btn-download svg { flex-shrink: 0; }
    .download-note {
      margin-top: 14px;
      font-size: 12px;
      color: #9A95D0;
    }

    /* STATS */
    .stats {
      background: #2A2280;
      border-top: 1px solid rgba(255,255,255,0.07);
      padding: 24px 40px;
      display: flex;
      justify-content: center;
      gap: 0;
    }
    .stat {
      text-align: center;
      padding: 0 40px;
      border-right: 1px solid rgba(255,255,255,0.1);
    }
    .stat:last-child { border-right: none; }
    .stat-num { font-size: 22px; font-weight: 700; color: #19F5CF; }
    .stat-lbl { font-size: 11px; color: #9A95D0; margin-top: 2px; }

    /* FEATURES */
    .features {
      max-width: 960px;
      margin: 60px auto;
      padding: 0 40px;
    }
    .features-title {
      text-align: center;
      font-size: 22px;
      font-weight: 700;
      color: #1E1665;
      margin-bottom: 8px;
    }
    .features-sub {
      text-align: center;
      color: #6B7280;
      font-size: 14px;
      margin-bottom: 40px;
    }
    .features-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 20px;
    }
    .feature-card {
      background: white;
      border: 1px solid #DDE1E7;
      border-radius: 10px;
      padding: 24px;
      transition: box-shadow 0.2s, border-color 0.2s;
    }
    .feature-card:hover {
      border-color: #1E1665;
      box-shadow: 0 4px 16px rgba(23,232,196,0.1);
    }
    .feature-icon {
      width: 40px; height: 40px;
      background: #E3FBF6;
      border-radius: 8px;
      display: flex; align-items: center; justify-content: center;
      font-size: 20px;
      margin-bottom: 14px;
    }
    .feature-card h3 { font-size: 14px; font-weight: 600; color: #1E1665; margin-bottom: 8px; }
    .feature-card p { font-size: 13px; color: #6B7280; line-height: 1.6; }

    /* STEPS */
    .steps-section {
      background: white;
      border-top: 1px solid #DDE1E7;
      border-bottom: 1px solid #DDE1E7;
      padding: 56px 40px;
    }
    .steps-inner { max-width: 960px; margin: 0 auto; }
    .steps-title {
      text-align: center;
      font-size: 22px;
      font-weight: 700;
      color: #1E1665;
      margin-bottom: 8px;
    }
    .steps-sub {
      text-align: center;
      color: #6B7280;
      font-size: 14px;
      margin-bottom: 40px;
    }
    .steps-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 16px;
    }
    .step-card {
      display: flex;
      gap: 14px;
      align-items: flex-start;
      background: #F5F6F8;
      border-radius: 10px;
      padding: 18px;
      border-left: 3px solid #1E1665;
    }
    .step-num {
      font-size: 22px;
      font-weight: 700;
      color: #1E1665;
      line-height: 1;
      min-width: 28px;
    }
    .step-content h4 { font-size: 13px; font-weight: 600; color: #1E1665; margin-bottom: 4px; }
    .step-content p { font-size: 12px; color: #6B7280; line-height: 1.5; }

    /* CTA */
    .cta {
      background: #1E1665;
      padding: 56px 40px;
      text-align: center;
      border-top: 3px solid #17E8C4;
    }
    .cta h2 { font-size: 26px; font-weight: 700; color: white; margin-bottom: 12px; }
    .cta p { color: #C9C6EA; font-size: 15px; margin-bottom: 28px; }

    /* FOOTER */
    footer {
      background: #140F47;
      color: #4B5C70;
      text-align: center;
      padding: 20px 40px;
      font-size: 12px;
    }

    @media (max-width: 700px) {
      .hero h1 { font-size: 28px; }
      .features-grid, .steps-grid { grid-template-columns: 1fr; }
      .stats { flex-wrap: wrap; }
      .stat { border-right: none; border-bottom: 1px solid rgba(255,255,255,0.1); padding: 12px 20px; }
      .stat:last-child { border-bottom: none; }
    }
  </style>
</head>
<body>

  <nav>
    <div class="nav-brand">
      <img class="nav-logo" src="/logo.png" alt="O&amp;G">
      <span class="nav-name">Auditorías Comerciales</span>
    </div>
    <span class="nav-badge">EN PRODUCCIÓN</span>
  </nav>

  <section class="hero">
    <div class="hero-inner">
      <p class="hero-eyebrow">O&amp;G · Outsourcing y Gestión SA · Syngenta Argentina</p>
      <h1>Sistema de<br/><span>Auditorías Comerciales</span></h1>
      <p>
        Plataforma integral para auditar distribuidores de Syngenta Argentina.
        Automatizá cruces de datos, clasificación con IA y generación de informes
        — todo desde una aplicación de escritorio.
      </p>
      <a href="/download" class="btn-download">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
          <polyline points="7 10 12 15 17 10"/>
          <line x1="12" y1="15" x2="12" y2="3"/>
        </svg>
        Descargar instalador (.exe)
      </a>
      <p class="download-note">Windows 10/11 · ~80 MB · Requiere conexión a internet</p>
    </div>
  </section>

  <div class="stats">
    <div class="stat"><div class="stat-num">5</div><div class="stat-lbl">Pasos de auditoría</div></div>
    <div class="stat"><div class="stat-num">100%</div><div class="stat-lbl">Proceso automatizado</div></div>
    <div class="stat"><div class="stat-num">IA</div><div class="stat-lbl">Claude Opus 5.5</div></div>
    <div class="stat"><div class="stat-num">ARS/USD</div><div class="stat-lbl">Multi-moneda</div></div>
    <div class="stat"><div class="stat-num">Cloud</div><div class="stat-lbl">Datos centralizados</div></div>
  </div>

  <section class="features">
    <h2 class="features-title">Todo lo que necesitás para auditar</h2>
    <p class="features-sub">Sin Excel manual. Sin errores de tipeo. Sin horas perdidas.</p>
    <div class="features-grid">
      <div class="feature-card">
        <div class="feature-icon">🔐</div>
        <h3>Multi-usuario con roles</h3>
        <p>Administradores y auditores. Cada usuario ve solo lo que necesita. Sesiones seguras con JWT.</p>
      </div>
      <div class="feature-card">
        <div class="feature-icon">💱</div>
        <h3>Conversión ARS / USD</h3>
        <p>Tipo de cambio del período cargado por archivo. Todos los cálculos en USD de forma automática.</p>
      </div>
      <div class="feature-card">
        <div class="feature-icon">🤖</div>
        <h3>Clasificación con IA</h3>
        <p>Claude Opus 5.5 clasifica productos como Agroquímico y Syngenta, y genera justificaciones de diferencias CRM.</p>
      </div>
      <div class="feature-card">
        <div class="feature-icon">📁</div>
        <h3>Expedientes por distribuidor</h3>
        <p>Cada DS y año tiene su propio expediente con progreso persistente y archivos asociados.</p>
      </div>
      <div class="feature-card">
        <div class="feature-icon">📊</div>
        <h3>Exportación Excel formateada</h3>
        <p>Informes con anexos de Agroquímicos y CRM con estilos O&amp;G listos para entregar.</p>
      </div>
      <div class="feature-card">
        <div class="feature-icon">☁️</div>
        <h3>Datos en la nube</h3>
        <p>Base de datos centralizada en Railway. Todos los auditores ven los mismos datos en tiempo real.</p>
      </div>
    </div>
  </section>

  <section class="steps-section">
    <div class="steps-inner">
      <h2 class="steps-title">5 pasos, un proceso claro</h2>
      <p class="steps-sub">Cada paso se habilita al completar el anterior. Sin salteos, sin errores de secuencia.</p>
      <div class="steps-grid">
        <div class="step-card">
          <div class="step-num">01</div>
          <div class="step-content">
            <h4>Cruce Gestión vs. ARCA</h4>
            <p>Concilia comprobante por comprobante entre el ERP y los emitidos en AFIP. En USD, negando NC.</p>
          </div>
        </div>
        <div class="step-card">
          <div class="step-num">02</div>
          <div class="step-content">
            <h4>Tabla de Apertura</h4>
            <p>IA clasifica agroquímicos y productos Syngenta. Apertura mensual de agroquímicos.</p>
          </div>
        </div>
        <div class="step-card">
          <div class="step-num">03</div>
          <div class="step-content">
            <h4>Análisis de Ventas</h4>
            <p>Ranking clientes y productos, muestreo, no productos y facturas a revisar.</p>
          </div>
        </div>
        <div class="step-card">
          <div class="step-num">04</div>
          <div class="step-content">
            <h4>Cruce CRM Syngenta</h4>
            <p>Compara ventas de gestión vs CRM. Claude genera justificaciones automáticas por diferencia.</p>
          </div>
        </div>
        <div class="step-card">
          <div class="step-num">05</div>
          <div class="step-content">
            <h4>Informe Ejecutivo</h4>
            <p>Excel con Anexo I (Agroquímicos) y Anexo II (CRM).</p>
          </div>
        </div>
              </div>
    </div>
  </section>

  <section class="cta">
    <h2>Instalá el sistema en minutos</h2>
    <p>Un clic para instalar. Actualizable sin reinstalar. Funciona en cualquier equipo Windows.</p>
    <a href="/download" class="btn-download">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
        <polyline points="7 10 12 15 17 10"/>
        <line x1="12" y1="15" x2="12" y2="3"/>
      </svg>
      Descargar O&amp;G Auditorías
    </a>
  </section>

  <footer>
    O&amp;G · Outsourcing y Gestión SA &copy; 2026 &nbsp;·&nbsp; ogsa.up.railway.app &nbsp;·&nbsp; Confidencial
  </footer>

</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def landing():
    return LANDING_HTML


@app.get("/download")
def download():
    return RedirectResponse(url=_url_instalador_latest())


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.APP_NAME, "version": settings.APP_VERSION}


# Crear usuario admin inicial si no existe
from .core.database import SessionLocal
from .core.auth import get_password_hash
from .models.user import User, UserRole


def create_initial_admin():
    """
    Crea el primer admin SOLO si no existe ninguno. Nunca toca la contraseña
    de un admin existente (antes se reseteaba en cada deploy a una clave
    fija que estaba escrita en el repo público).

    La contraseña sale de ADMIN_INITIAL_PASSWORD; si no está seteada se
    genera una aleatoria y se imprime una única vez en los logs del deploy.
    """
    import secrets
    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.role == UserRole.ADMIN).first()
        if existing:
            return
        password = settings.ADMIN_INITIAL_PASSWORD or secrets.token_urlsafe(12)
        admin = User(
            email=settings.ADMIN_EMAIL.strip().lower(),
            nombre="Administrador O&G",
            hashed_password=get_password_hash(password),
            role=UserRole.ADMIN,
            is_active=True,
        )
        db.add(admin)
        db.commit()
        if settings.ADMIN_INITIAL_PASSWORD:
            print(f"✓ Usuario admin creado: {admin.email} (contraseña de ADMIN_INITIAL_PASSWORD)")
        else:
            print(f"✓ Usuario admin creado: {admin.email} / contraseña generada: {password} "
                  f"— cambiala en el primer ingreso")
    except Exception as e:
        print(f"✗ Error creando admin: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


def normalizar_emails_a_lowercase():
    """One-time: bajar todos los emails de usuarios a lowercase (idempotente)."""
    db = SessionLocal()
    try:
        users = db.query(User).all()
        cambios = 0
        for u in users:
            if u.email and u.email != u.email.lower():
                u.email = u.email.lower()
                cambios += 1
        if cambios:
            db.commit()
            print(f"✓ {cambios} emails normalizados a lowercase")
    except Exception as e:
        print(f"✗ Error normalizando emails: {e}")
    finally:
        db.close()


create_initial_admin()
normalizar_emails_a_lowercase()
