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
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BACKEND = RAIZ / "backend"
GOLDEN = BACKEND / "local" / "golden_paso1.json"

# Conteos: deben coincidir exacto. Montos: tolerancia relativa.
CONTEOS = ("total_arca", "total_gestion", "ok", "con_diferencia", "solo_arca",
           "solo_gestion", "interno", "pv_no_electronico")
MONTOS = ("monto_total_arca_usd", "monto_total_gestion_usd")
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
        for k in CONTEOS:
            if act.get(k) != ref.get(k):
                problemas.append(f"exp {exp_id}: {k} {ref.get(k)} → {act.get(k)}")
        for k in MONTOS:
            a, b = ref.get(k) or 0, act.get(k) or 0
            if abs(a - b) > max(1.0, abs(a) * TOLERANCIA_MONTO):
                problemas.append(f"exp {exp_id}: {k} {a:,.2f} → {b:,.2f}")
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
    args = ap.parse_args()

    _preparar_entorno()
    print("Corriendo Paso 1 (sin IA)...")
    actual = _correr(args.exp)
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
