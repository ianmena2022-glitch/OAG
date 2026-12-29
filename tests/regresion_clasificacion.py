#!/usr/bin/env python3
"""
Regresión de la clasificación con IA (Tabla de Apertura): agroquímico SI/NO y Syngenta SI/NO.

Clasifica con el código LOCAL los productos de los distribuidores que ya resolvió un auditor
(archivos resueltos de Testing) y compara. Falla si un producto que estaba bien pasa a estar mal.
Correrla antes de publicar cualquier cambio en ai/clasificador.py o services/marcas.py.

  python tests/regresion_clasificacion.py               # comparar
  python tests/regresion_clasificacion.py --exp 11 20   # solo algunos distribuidores
  python tests/regresion_clasificacion.py --actualizar  # sumar los archivos resueltos nuevos
  python tests/regresion_clasificacion.py --guardar     # aceptar las diferencias de la última corrida (sin IA)
  --auditor 21=ruta.xlsx   (con --actualizar) clasificación de un archivo muy grande, leída acá

Usa la IA de verdad: corre en el servidor de producción (railway ssh) con una copia temporal del
código, solo en memoria. No escribe en la base ni en los archivos del sistema. Tiene costo de API.

Privacidad: el repo es público. La referencia queda en backend/local/ (en .gitignore).
"""
import argparse
import base64
import gzip
import json
import subprocess
import sys
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BACKEND = RAIZ / "backend"
REF = BACKEND / "local" / "golden_clasificacion.json"
ULTIMA = BACKEND / "local" / "clasificacion_ultima.json"
PRIMERA = BACKEND / "local" / "clasificacion_primera_vuelta.json"     # lo que falló antes de repreguntar
CODIGO = ("app/ai/clasificador.py", "app/ai/json_ia.py", "app/services/marcas.py")
LIMITE_MB = 30          # archivos resueltos más grandes no se leen en el servidor
TROZO = 6000
MAX_A_VECES, MAX_A_VECES_USD = 20, 100_000     # lo que se tolera que falle solo en la primera vuelta


def norm(t) -> str:
    return " ".join(str(t).upper().split())


def ssh(comando: str, timeout: int = 60) -> str:
    r = subprocess.run(["railway", "ssh", "-s", "OGSA", "--", comando], cwd=BACKEND, timeout=timeout,
                       capture_output=True, encoding="utf-8", errors="replace", shell=sys.platform == "win32")
    return r.stdout + r.stderr


def remoto(script: str, archivos: dict, timeout: int) -> list:
    """Corre un script en el servidor, dentro de una copia temporal del código, y devuelve sus filas JSON."""
    t = f"/tmp/reg_{uuid.uuid4().hex[:8]}"
    cuerpo = base64.b64encode(gzip.compress(json.dumps({"s": script, "f": archivos}).encode(), 9)).decode()
    trozos = [cuerpo[i:i + TROZO] for i in range(0, len(cuerpo), TROZO)]
    def subir(x):
        for intento in range(3):        # la conexión a veces se cuelga: subir un trozo se puede repetir
            try:
                return ssh(f"echo {x[1]} > {t}/c/{x[0]:04d}", 30)
            except subprocess.TimeoutExpired:
                if intento == 2:
                    raise

    ssh(f"mkdir -p {t}/c && cp -r /app/app {t}/app")
    try:
        with ThreadPoolExecutor(6) as ex:
            list(ex.map(subir, enumerate(trozos)))
        arranque = ("import base64,gzip,glob,json,os,sys;"
                    f"d=json.loads(gzip.decompress(base64.b64decode(''.join(open(p).read().strip() for p in sorted(glob.glob('{t}/c/*'))))));"
                    f"[open(os.path.join('{t}',k),'w',encoding='utf-8').write(v) for k,v in d['f'].items()];"
                    f"open('{t}/run.py','w',encoding='utf-8').write(d['s'])")
        b = base64.b64encode(arranque.encode()).decode()
        out = ssh(f"echo {b} | base64 -d > {t}/a.py && python {t}/a.py && cd {t} && "
                  f"timeout {timeout} python run.py 2>&1 | grep -a '^@@\\|Error\\|CLASIF'", timeout + 60)
    finally:
        ssh(f"rm -rf {t}")
    filas = [json.loads(l[2:]) for l in out.splitlines() if l.startswith("@@")]
    otros = [l for l in out.splitlines() if ("Error" in l or "CLASIF" in l) and not l.startswith("@@")]
    if otros:
        print("  avisos del servidor:", *otros[:5], sep="\n    ")
    if not filas or filas[-1] != "FIN":
        sys.exit(f"El servidor no terminó la corrida.\n{out[-800:]}")
    return filas[:-1]


CLASIFICAR = r'''
import json
from concurrent.futures import ThreadPoolExecutor
from app.ai.clasificador import clasificar_productos
from app.core.database import SessionLocal
from app.models.expediente import MaestroSyngenta
maestro = [m.nombre_estandar for m in SessionLocal().query(MaestroSyngenta).filter(MaestroSyngenta.is_active == True)]
def tanda(t):
    exp, prods = t
    return exp, clasificar_productos([p for p, _ in prods], maestro, contexto={p: c for p, c in prods if c})
with ThreadPoolExecutor(8) as ex:
    for exp, res in ex.map(tanda, json.loads(TANDAS)):
        for r in res:
            print("@@" + json.dumps([exp, r["producto"], r["agroquimico"], r["syngenta"],
                                     ("[al aviso: sin identificar] " if r.get("sin_identificar") else "") + (r.get("justificacion") or "")]), flush=True)
print('@@"FIN"')
'''

LEER = r'''
import glob, json, os
import pandas as pd
from python_calamine import CalamineWorkbook
from app.core.config import settings
from app.core.tabla import leer_tabla
from app.services.paso1_service import motivo_no_producto
from app.services.paso2_service import _contexto_por_articulo, _preparar_df
for f in sorted(glob.glob(os.path.join(settings.UPLOAD_DIR, "*", "resueltos", "paso2*"))):
    base = os.path.dirname(os.path.dirname(f)); exp = os.path.basename(base)
    baj = os.path.join(base, "bajada_gestion_normalizada.xlsx")
    if not os.path.exists(baj): continue
    if os.path.getsize(f) > LIMITE: print("@@" + json.dumps(["grande", exp, os.path.basename(f)]))
    else:
        w = CalamineWorkbook.from_path(f)
        for s in [s for s in w.sheet_names if "CLASIFICACION" in s.upper()][:1]:   # la segunda suele ser del año anterior
                for r in w.get_sheet_by_name(s).to_python():
                    if len(r) > 2 and str(r[1]).strip().upper() in ("SI", "NO"):
                        print("@@" + json.dumps(["aud", exp, str(r[0]), str(r[1]).strip().upper(), str(r[2]).strip().upper()]))
    df = _preparar_df(leer_tabla(baj), 0); df = df[df["articulo"].notna()]
    ctx = _contexto_por_articulo(df)
    for a, m in df.groupby("articulo")["monto_usd"].sum().items():
        if not motivo_no_producto(a): print("@@" + json.dumps(["prod", exp, a, ctx.get(a) or {}, round(float(m), 2)]))
print('@@"FIN"')
'''


def auditor_local(ruta: str) -> list:
    from python_calamine import CalamineWorkbook
    w = CalamineWorkbook.from_path(ruta)
    hoja = next(s for s in w.sheet_names if "CLASIFICACION" in s.upper())
    return [(r[0], str(r[1]).strip().upper(), str(r[2]).strip().upper())
            for r in w.get_sheet_by_name(hoja).to_python() if len(r) > 2 and str(r[1]).strip().upper() in ("SI", "NO")]


def actualizar(ref: dict, locales: dict) -> None:
    filas = remoto(LEER.replace("LIMITE", str(LIMITE_MB * 1024 * 1024)), {}, 170)
    aud, prods = {}, {}
    for f in filas:
        if f[0] == "aud":
            aud.setdefault(f[1], {})[norm(f[2])] = (f[3], f[4])
        elif f[0] == "prod":
            prods.setdefault(f[1], []).append(f[2:])
        elif f[1] not in locales:
            print(f"  exp {f[1]}: {f[2]} es muy grande; pasalo con --auditor {f[1]}=ruta"
                  + (" (se mantiene la referencia que había)" if f[1] in ref["ds"] else ""))
    for exp, ruta in locales.items():
        aud[exp] = {norm(a): (b, c) for a, b, c in auditor_local(ruta)}
    for exp, clas in aud.items():
        # el ERP y el archivo del auditor pueden cortar los nombres largos en distinto largo
        cortos = {k[:58]: v for k, v in clas.items() if len(k) > 40}
        nuevo = {}
        for p, ctx, monto in prods.get(exp, []):
            v = clas.get(norm(p)) or (cortos.get(norm(p)[:58]) if len(norm(p)) > 40 else None)
            if v:
                nuevo[p] = {"agro": v[0], "syng": v[1] if v[0] == "SI" else "NO", "ctx": ctx, "monto": monto}
        if nuevo:
            ref["ds"][exp] = nuevo
        print(f"  exp {exp}: {len(nuevo)} productos con clasificación del auditor (de {len(prods.get(exp, []))})")


def clasificar(ds: dict) -> dict:
    tandas = []
    for exp, prods in ds.items():
        items = [(p, d["ctx"]) for p, d in prods.items()]
        tandas += [(exp, items[i:i + 50]) for i in range(0, len(items), 50)]
    script = "TANDAS = " + repr(json.dumps(tandas)) + "\n" + CLASIFICAR
    archivos = {f: (BACKEND / f).read_text(encoding="utf-8") for f in CODIGO}
    return {(e, p): (a, s, j) for e, p, a, s, j in remoto(script, archivos, 280)}


def distintos(ds: dict, res: dict) -> dict:
    return {(e, p): res.get((e, p), ("SIN RESPUESTA", "", "")) for e, prods in ds.items() for p, d in prods.items()
            if res.get((e, p), ("", ""))[:2] != (d["agro"], d["syng"])}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", nargs="*")
    ap.add_argument("--actualizar", action="store_true")
    ap.add_argument("--guardar", action="store_true")
    ap.add_argument("--auditor", nargs="*", default=[])
    a = ap.parse_args()
    ref = json.loads(REF.read_text(encoding="utf-8")) if REF.exists() else {"ds": {}, "conocidas": {}}
    if a.actualizar:
        actualizar(ref, dict(x.split("=", 1) for x in a.auditor))
        REF.write_text(json.dumps(ref, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0
    if a.guardar:
        ult = json.loads(ULTIMA.read_text(encoding="utf-8"))
        ref["conocidas"] = {k: v for k, v in ref["conocidas"].items() if k.split("|", 1)[0] not in ult["ds"]}
        ref["conocidas"].update({k: {"ia": v[:2], "fecha": str(date.today())} for k, v in ult["mal"].items()})
        REF.write_text(json.dumps(ref, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(ult['mal'])} diferencias aceptadas.")
        return 0
    ds = {e: p for e, p in ref["ds"].items() if not a.exp or e in a.exp}
    if not ds:
        sys.exit("No hay referencia: correr primero con --actualizar.")
    total = sum(map(len, ds.values()))
    print(f"Clasificando {total} productos de {len(ds)} distribuidores…")
    res = clasificar(ds)
    print(f"  {sum('sin identificar]' in v[2] for v in res.values())} sin identificar (van al aviso para el auditor)")
    mal = distintos(ds, res)
    conocida = lambda k, v: ref["conocidas"].get(f"{k[0]}|{k[1]}", {}).get("ia") == list(v[:2])
    dudosos = {k for k, v in mal.items() if not conocida(k, v)}
    a_veces = sum(abs(ds[e][p]["monto"]) for e, p in dudosos)
    muchos = len(dudosos) > MAX_A_VECES or a_veces > MAX_A_VECES_USD
    if dudosos:
        # la IA puede variar entre corridas: solo cuenta lo que sale mal dos veces
        otra = {}
        for e, p in dudosos:
            otra.setdefault(e, {})[p] = ds[e][p]
        motivos = Counter(mal[k][0] if mal[k][0] in ("SIN RESPUESTA", "REVISAR") else "otra respuesta" for k in dudosos)
        print(f"  {len(dudosos)} distintos del auditor: se vuelven a preguntar {dict(motivos)}")
        ej = next((mal[k][2] for k in dudosos if mal[k][0] == "REVISAR"), "")
        if ej:
            print(f"    REVISAR: {ej[:200]}")
        PRIMERA.write_text(json.dumps([[*k, ds[k[0]][k[1]]["agro"], ds[k[0]][k[1]]["syng"], *mal[k]] for k in dudosos],
                                      ensure_ascii=False, indent=0), encoding="utf-8")
        repetidos = distintos(otra, clasificar(otra))
        mal = {k: repetidos.get(k, v) for k, v in mal.items() if k not in dudosos or k in repetidos}
    nuevas = {k: v for k, v in mal.items() if not conocida(k, v)}
    for titulo, casos in (("DISTINTOS DEL AUDITOR (nuevos)", nuevas), ("Diferencias ya aceptadas", {k: v for k, v in mal.items() if k not in nuevas})):
        if casos:
            print(f"\n{titulo}: {len(casos)}")
            for (e, p), v in sorted(casos.items(), key=lambda x: -abs(ds[x[0][0]][x[0][1]]["monto"])):
                d = ds[e][p]
                print(f"  exp {e} | {p[:62]} | auditor {d['agro']}/{d['syng']} | IA {v[0]}/{v[1]} | USD {d['monto']:,.0f} | {v[2][:80]}")
    print(f"\n{total - len(mal)} de {total} iguales al auditor.")
    ULTIMA.write_text(json.dumps({"ds": list(ds), "mal": {f"{e}|{p}": list(v) for (e, p), v in mal.items()}}, ensure_ascii=False), encoding="utf-8")
    if muchos:
        # En producción no hay segunda vuelta: una tanda entera mal, aunque sea a veces, es un problema
        print(f"NO PUBLICAR: en la primera vuelta fallaron {len(dudosos)} productos por USD {a_veces:,.0f} "
              f"(ver {PRIMERA.name}).")
        return 1
    if nuevas:
        print("NO PUBLICAR: hay productos que cambiaron. Revisarlos uno por uno.")
        return 1
    print("OK — la clasificación no empeoró.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
