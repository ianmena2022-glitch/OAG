#!/usr/bin/env python3
"""
Controles antes de publicar (segundos, sin IA ni datos de clientes):
  1. Si cambió la lógica de un paso, hay que decidir si cambia resultados: si los cambia, se suma a CAMBIOS en
     backend/app/core/reglas.py (Testing avisa qué volver a ejecutar). Después: --actualizar.
  2. Las tablas editables identifican cada fila igual en la app y en el servidor (si no, las ediciones no se guardan).
  3. Los títulos del Cruce CRM son los mismos en la pantalla y en los Excel.

Uso: backend/.venv/Scripts/python tests/regresion_reglas.py [--actualizar]
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
sys.stdout.reconfigure(encoding="utf-8")
GOLDEN = RAIZ / "tests" / "golden" / "reglas.json"
S, IA = "backend/app/services/", "backend/app/ai/"
LOGICA = {
    1: [S + "paso1_service.py"],
    2: [S + "paso2_service.py", S + "marcas.py", IA + "clasificador.py"],
    3: [S + "paso2_service.py"],
    4: [S + "paso3_service.py", S + "crm_cruce.py", S + "equivalencias.py"],
}


def leer(p: str) -> str:
    return (RAIZ / p).read_text(encoding="utf-8").replace("\r\n", "\n")


def main() -> int:
    os.chdir(RAIZ / "backend")          # el .env se lee desde ahí
    from app.core.reglas import CAMBIOS
    from app.services.crm_cruce import COLUMNAS
    from app.services.tablas_service import TABLAS
    mal = []

    ahora = {str(p): {"archivos": {a: hashlib.sha256(leer(a).encode()).hexdigest()[:16] for a in arch},
                      "cambios": sum(c[0] == p for c in CAMBIOS)} for p, arch in LOGICA.items()}
    if "--actualizar" in sys.argv:
        GOLDEN.write_text(json.dumps(ahora, indent=1), encoding="utf-8", newline="\n")
    antes = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
    for p, d in ahora.items():
        a = antes.get(p, {})
        toc = [f for f, h in d["archivos"].items() if a.get("archivos", {}).get(f) != h]
        if toc:
            extra = " (ya hay un cambio nuevo en CAMBIOS)" if d["cambios"] > a.get("cambios", 0) else ""
            mal.append(f"Paso {p}: cambió {', '.join(Path(f).name for f in toc)}{extra}. Si cambia resultados, sumalo a CAMBIOS "
                       "en core/reglas.py; después corré esto con --actualizar.")

    ts = leer("frontend/src/renderer/lib/tablas.ts")
    bloque = re.search(r"CLAVES_TABLA[^{]*\{(.*?)\n\}", ts, re.S).group(1)
    front = {m[0]: re.findall(r"'(\w+)'", m[1]) for m in re.findall(r"(\w+): \[(.*?)\]", bloque)}
    for t, c in TABLAS.items():
        if front.get(t) != c["clave"]:
            mal.append(f"Tabla {t}: la app identifica las filas por {front.get(t)} y el servidor por {c['clave']}: las ediciones no se guardarían.")

    pantalla = dict(re.findall(r"key: '(\w+)', label: '([^']+)'", leer("frontend/src/renderer/pages/Expediente/Paso4.tsx")))
    for campo, titulo, _ in COLUMNAS:
        if pantalla.get(campo) != titulo:
            mal.append(f"Cruce CRM, {campo}: en la pantalla dice {pantalla.get(campo)!r} y en el Excel {titulo!r}.")

    print("\n".join("MAL  " + m for m in mal) or "OK: reglas registradas, claves de tablas y títulos del Cruce CRM.")
    return 1 if mal else 0


if __name__ == "__main__":
    sys.exit(main())
