#!/usr/bin/env python3
"""
Regresión del Paso 1 (cruce Gestión vs ARCA) sobre los expedientes reales del
entorno LOCAL (backend/.env con SQLite + backend/local/uploads).

Corre el Paso 1 de cada expediente con el código actual y compara contra los
resultados de referencia guardados. Sirve para detectar que un cambio en el
parser rompió un expediente que antes andaba.

  # Guardar los resultados actuales como referencia (después de verificarlos)
  backend/.venv/Scripts/python tests/regresion_paso1.py --guardar

  # Comparar contra la referencia (antes de cada commit que toque pasos/parser)
  backend/.venv/Scripts/python tests/regresion_paso1.py

  # Solo algunos expedientes
  backend/.venv/Scripts/python tests/regresion_paso1.py --exp 5 7

  # Casos de Testing (archivos y lecturas aprobadas de producción), en paralelo.
  # Antes de publicar cualquier cambio en el Paso 1:
  backend/.venv/Scripts/python tests/regresion_paso1.py --exp 4 5 6 7 9 --casos

Los casos están en backend/local/casos_paso1/ (casos.json: expediente, archivo de
ARCA y archivos del ERP con su lectura; tc.json: cotizaciones). Para sumar uno, se
agrega ahí y se corre con --casos <exp> --guardar después de verificar el resultado.

Privacidad: el repo es público. Los archivos de los distribuidores y la
referencia (backend/local/golden_paso1.json) quedan en backend/local/, que
está en .gitignore. Este script no imprime nombres de distribuidores.

No usa IA (la validación con IA se reemplaza por un stub): es gratis y
determinístico. No toca los archivos del entorno local: el Paso 1 escribe su
bajada normalizada en una carpeta temporal.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BACKEND = RAIZ / "backend"
GOLDEN = BACKEND / "local" / "golden_paso1.json"
CASOS = BACKEND / "local" / "casos_paso1"
PROCESOS = 4

# Conteos: deben coincidir exacto. Montos: tolerancia relativa.
CONTEOS = ("total_arca", "total_gestion", "ok", "con_diferencia", "solo_arca",
           "solo_gestion", "interno", "pv_no_electronico")
MONTOS = ("monto_total_arca_usd", "monto_total_gestion_usd")
# Solo en los casos de Testing. monto_bajada_usd es lo que reciben los pasos siguientes: tiene que
# ser el mismo total que el del cruce (un error ahí no se ve en los conteos).
CONTEOS_CASO = ("dif_cambio",)
MONTOS_CASO = ("percepciones_gestion_usd", "percepciones_arca_usd", "monto_bajada_usd")
TOLERANCIA_MONTO = 0.0001   # 0,01 %


def _preparar_entorno() -> None:
    from dotenv import load_dotenv
    env = BACKEND / ".env"
    if not env.exists():
        sys.exit("Falta backend/.env (ver backend/.env.example).")
    load_dotenv(env, override=True)
    if not os.environ.get("DATABASE_URL", "").startswith("sqlite"):
        sys.exit("Por seguridad este script solo corre contra la base LOCAL (SQLite).")
    os.environ["AI_PROVIDER"] = "api"   # nunca se llama: la validación IA va con stub
    sys.path.insert(0, str(BACKEND))


def _hash_archivos(paths) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        with open(p, "rb") as f:
            while chunk := f.read(1 << 16):
                h.update(chunk)
    return h.hexdigest()[:16]


def _correr(exp_ids=None) -> dict:
    from app.core.database import SessionLocal
    from app.core.config import settings
    from app.models.expediente import Archivo, Expediente, TipoArchivo
    import app.ai.validator as validator
    import app.services.paso1_service as paso1

    import app.ai.hipotesis as hipotesis

    # Sin IA: ni la validación liviana ni el análisis de diferencias
    validator.validar_paso = lambda *a, **k: {"alertas": []}
    hipotesis.evidencia_paso1 = lambda *a, **k: {}
    hipotesis.generar_analisis_paso1 = lambda *a, **k: {"alertas": []}

    db = SessionLocal()
    q = db.query(Expediente).order_by(Expediente.id)
    if exp_ids:
        q = q.filter(Expediente.id.in_(exp_ids))
    resultados = {}
    upload_real = settings.UPLOAD_DIR
    tmp = tempfile.mkdtemp(prefix="regresion_p1_")
    settings.UPLOAD_DIR = tmp
    try:
        for exp in q.all():
            archivos = db.query(Archivo).filter(Archivo.expediente_id == exp.id).all()
            gestion = [(a.path, a.nombre_original) for a in archivos
                       if a.tipo == TipoArchivo.BAJADA_GESTION]
            emitidos = [a.path for a in archivos if a.tipo == TipoArchivo.COMPROBANTES_EMITIDOS]
            if not gestion or not emitidos:
                continue
            t0 = time.time()
            entrada = {"hash_archivos": _hash_archivos([p for p, _ in gestion] + emitidos)}
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    r = paso1.ejecutar_paso1(gestion, emitidos[0], exp.id, db=db)["resumen"]
                entrada.update({k: r.get(k) or 0 for k in CONTEOS + MONTOS})
            except Exception as e:   # el error también es un resultado a comparar
                entrada["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            entrada["segundos"] = round(time.time() - t0, 1)
            resultados[str(exp.id)] = entrada
            print(f"  exp {exp.id}: listo en {entrada['segundos']}s", flush=True)
    finally:
        settings.UPLOAD_DIR = upload_real
        shutil.rmtree(tmp, ignore_errors=True)
        db.close()
    return resultados


def _correr_caso(exp: int) -> dict:
    """Un caso de Testing, con las cotizaciones y las lecturas aprobadas que tenía en producción."""
    import pandas as pd
    from app.core.config import settings
    from app.core.database import SessionLocal
    import app.ai.hipotesis as hipotesis
    import app.ai.validator as validator
    import app.services.paso1_service as paso1

    validator.validar_paso = lambda *a, **k: {"alertas": []}
    hipotesis.evidencia_paso1 = lambda *a, **k: {}
    hipotesis.generar_analisis_paso1 = lambda *a, **k: {"alertas": []}
    tc = json.loads((CASOS / "tc.json").read_text(encoding="utf-8"))
    paso1.leer_tipos_cambio = lambda *a, **k: dict(tc)
    caso = next(c for c in _casos() if c["exp"] == exp)
    gestion = [(str(CASOS / g["archivo"]), g["nombre"], g["conf"]) for g in caso["gestion"]]
    arca = str(CASOS / caso["arca"])
    entrada = {"hash_archivos": _hash_archivos([g[0] for g in gestion] + [arca])}
    t0, db = time.time(), SessionLocal()
    settings.UPLOAD_DIR = tempfile.mkdtemp(prefix="regresion_p1_")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            r = paso1.ejecutar_paso1(gestion, arca, exp, db=db)
        entrada.update({k: r["resumen"].get(k) or 0 for k in CONTEOS + MONTOS + CONTEOS_CASO + MONTOS_CASO})
        b = pd.read_excel(r["bajada_normalizada_path"], engine="calamine")
        entrada["monto_bajada_usd"] = round(float(b["monto_usd"].sum() + b["percepcion_usd"].sum()), 2)
    except Exception as e:
        entrada["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    finally:
        db.rollback()
        db.close()
        shutil.rmtree(settings.UPLOAD_DIR, ignore_errors=True)
    entrada["segundos"] = round(time.time() - t0, 1)
    return entrada


def _casos() -> list:
    p = CASOS / "casos.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def _correr_casos(exp_ids=None) -> dict:
    """Cada caso en su proceso; primero los más pesados, para que el total dure lo que dura el mayor."""
    from concurrent.futures import ThreadPoolExecutor
    casos = [c for c in _casos() if not exp_ids or c["exp"] in exp_ids]
    peso = lambda c: sum((CASOS / g["archivo"]).stat().st_size for g in c["gestion"])

    def _uno(caso):
        r = subprocess.run([sys.executable, __file__, "--un-caso", str(caso["exp"])], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", cwd=BACKEND)
        linea = next((x for x in r.stdout.splitlines() if x.startswith("RESULTADO ")), None)
        res = json.loads(linea[10:]) if linea else {"hash_archivos": "", "error": f"no terminó: {r.stderr[-200:]}"}
        print(f"  caso {caso['exp']}: listo en {res.get('segundos')}s", flush=True)
        return f"caso-{caso['exp']}", res

    with ThreadPoolExecutor(PROCESOS) as ex:
        return dict(ex.map(_uno, sorted(casos, key=peso, reverse=True)))


def _comparar(actual: dict, golden: dict) -> list:
    problemas = []
    for exp_id, ref in golden.items():
        act = actual.get(exp_id)
        if act is None:
            continue   # filtrado con --exp o expediente sin archivos
        if act["hash_archivos"] != ref.get("hash_archivos"):
            problemas.append(f"exp {exp_id}: cambiaron los archivos de entrada; "
                             f"volvé a guardar la referencia si el cambio es intencional")
            continue
        if ref.get("error") or act.get("error"):
            if ref.get("error") != act.get("error"):
                problemas.append(f"exp {exp_id}: error antes={ref.get('error')!r} "
                                 f"ahora={act.get('error')!r}")
            continue
        for k in CONTEOS + tuple(k for k in CONTEOS_CASO if k in ref):
            if act.get(k) != ref.get(k):
                problemas.append(f"exp {exp_id}: {k} {ref.get(k)} → {act.get(k)}")
        for k in MONTOS + tuple(k for k in MONTOS_CASO if k in ref):
            a, b = ref.get(k) or 0, act.get(k) or 0
            if abs(a - b) > max(1.0, abs(a) * TOLERANCIA_MONTO):
                problemas.append(f"exp {exp_id}: {k} {a:,.2f} → {b:,.2f}")
    for exp_id in actual:
        if exp_id.startswith("caso-") and exp_id not in golden:
            problemas.append(f"{exp_id}: no tiene referencia guardada")
    return problemas


def _tabla(resultados: dict) -> None:
    cols = ("total_gestion", "ok", "con_diferencia", "solo_arca", "solo_gestion",
            "interno", "pv_no_electronico")
    print(f"\n{'exp':>5} " + " ".join(f"{c[:12]:>12}" for c in cols) + f" {'gest/arca':>10}")
    for exp_id, r in resultados.items():
        if r.get("error"):
            print(f"{exp_id:>5}  ERROR: {r['error'][:90]}")
            continue
        ratio = (r["monto_total_gestion_usd"] / r["monto_total_arca_usd"]
                 if r.get("monto_total_arca_usd") else 0)
        print(f"{exp_id:>5} " + " ".join(f"{r.get(c, 0):>12,}" for c in cols) + f" {ratio:>10.4f}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--guardar", action="store_true",
                    help="guarda los resultados actuales como referencia")
    ap.add_argument("--exp", type=int, nargs="*", help="ids de expediente a correr")
    ap.add_argument("--casos", type=int, nargs="*",
                    help="casos de Testing (sin números: todos); solo, no corre los expedientes locales")
    ap.add_argument("--un-caso", type=int, help=argparse.SUPPRESS)
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    _preparar_entorno()
    if args.un_caso:
        print("RESULTADO " + json.dumps(_correr_caso(args.un_caso)))
        return 0
    print("Corriendo Paso 1 (sin IA)...")
    # Los expedientes locales y los casos, a la vez
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as ex:
        casos = ex.submit(_correr_casos, args.casos) if args.casos is not None else None
        actual = _correr(args.exp) if args.exp or args.casos is None else {}
        if casos:
            actual.update(casos.result())
    _tabla(actual)

    if args.guardar:
        golden = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
        golden.update(actual)
        GOLDEN.write_text(json.dumps(golden, indent=2), encoding="utf-8")
        print(f"\nReferencia guardada en {GOLDEN.relative_to(RAIZ)} ({len(actual)} expedientes).")
        return 0

    if not GOLDEN.exists():
        print("\nNo hay referencia guardada: corré con --guardar después de verificar los resultados.")
        return 1
    problemas = _comparar(actual, json.loads(GOLDEN.read_text(encoding="utf-8")))
    if problemas:
        print("\nREGRESIÓN — cambió el resultado del Paso 1:")
        for p in problemas:
            print("  -", p)
        return 1
    print("\nOK — el Paso 1 da lo mismo que la referencia.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
