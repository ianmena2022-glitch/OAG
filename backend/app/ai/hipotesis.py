"""
Análisis del Cruce de Base de Datos con IA: UNA sola llamada que valida el resultado y explica
las diferencias razonando sobre la evidencia, como lo haría un auditor senior.

  1. evidencia_paso1(): agregaciones DETERMINÍSTICAS sobre la conciliación
     (sin IA): de dónde sale la diferencia total, por estado, punto de venta,
     letra, mes, cliente, patrón de monto, con ejemplos reales y sus productos.
  2. generar_analisis_paso1(): Opus razona sobre esa evidencia y devuelve:
       - estado_general y conclusión
       - PUENTE de conciliación: la diferencia total descompuesta en causas con
         monto, que tienen que sumar el total; lo que no se explica queda a la
         vista como "sin explicar"
       - hipótesis con sus fundamentos (señales y alternativas descartadas),
         evidencia, confianza y cómo verificarlas
       - alertas de consistencia (reemplazan a la validación con IA del paso)
       - datos que faltan para cerrar lo que no cierra
"""
import json
import re
from collections import Counter, defaultdict
from typing import Optional

from .claude_client import chat_opus
from ..core.tabla import leer_tabla

ESTADOS_SIN_PAR = ("SOLO_GESTION", "SOLO_ARCA", "PV_NO_ELECTRONICO", "INTERNO")

# ─── Parámetros de la IA ────────────────────────────────────────────────────────
# Reglas que se le dan SIEMPRE a la IA (análisis y chat). Cada una nace de un
# error observado en un análisis real. Cuando se detecte un error nuevo,
# agregar acá la regla que lo evita (con el caso que la originó).
PARAMETROS_IA = [
    # EL GUAYABO: estimó el IVA dividiendo por 1,21 como si el monto incluyera
    # IVA, cuando el cruce es por neto (subestimó el IVA un 17%).
    "Los montos del cruce son NETOS SIN IVA (ver 'bases_de_los_montos'). Para estimar el IVA "
    "de un monto, multiplicalo por la alícuota; no lo dividas por 1,21 ni por 1,105.",
    # EL GUAYABO: el supuesto anterior no se dijo; solo se vio el resultado.
    "Si una cifra depende de un supuesto (alícuota, cotización, que un renglón sea tal cosa, "
    "etc.), decilo explícitamente: 'Asumo que … porque …'. Si el supuesto puede cambiar la "
    "cifra, mostrá el rango (ej. al 21% da X, al 10,5% da Y).",
    "Distinguí siempre lo VERIFICADO (está en la evidencia o en los datos adjuntos) de lo "
    "ESTIMADO o SUPUESTO. No presentes una estimación como un dato.",
    # LUJAN / EL GUAYABO: patrones automáticos tomados como hechos.
    "Los nombres de 'diferencias_por_patron' son una clasificación AUTOMÁTICA por proporción "
    "(ej. 'gestión ≈ ARCA + IVA 10,5%'): pueden ser coincidencias. Confirmalos con los "
    "renglones o ejemplos antes de afirmarlos, y desconfiá de patrones con montos de centavos.",
    "La diferencia se calcula como GESTIÓN − ARCA: positiva = gestión registra más que ARCA; "
    "negativa = ARCA tiene más que gestión. Las notas de crédito restan (van en negativo).",
    "Cuando hagas una cuenta (puente, subtotales, porcentajes), mostrala y verificá que sume. "
    "Si al revisar encontrás un error propio, corregilo explícitamente.",
    "No inventes alícuotas, clientes, CUITs ni montos que no estén en la evidencia o en los "
    "datos adjuntos. Si hace falta un dato, decí cuál y dónde conseguirlo.",
    # AGROSEMILLAS, Análisis Producto Ventas: restó dos veces los no-productos porque supuso que
    # total_facturado_usd los incluía, y alertó una inconsistencia falsa.
    "Antes de afirmar una inconsistencia entre dos campos o totales, revisá su definición "
    "('definiciones de los campos' o 'bases_de_los_montos'). No supongas qué incluye un total; "
    "si no está definido, decí que lo estás suponiendo.",
    # FELICE, Análisis de Compras: vio 5 filas de muestra sin categoría y concluyó que
    # "los proveedores no tienen categoría" (había 14 ABRIR y 14 INCLUIR).
    "Una 'muestra' son solo algunas filas (normalmente las primeras): no generalices a todo "
    "el resultado a partir de ella. Para afirmar algo sobre el total, usá los totales o "
    "conteos; si solo tenés la muestra, decilo.",
    # Regla del negocio (Ian): auditoría = no se pierde información.
    "Nunca propongas sacar, ignorar ni ocultar renglones o información del análisis. Las únicas "
    "reducciones válidas son los filtros de foco del proceso (agroquímico SI/NO, Syngenta SI/NO). "
    "Si algo parece un falso positivo, decilo como aclaración, pero tiene que seguir a la vista.",
    # Regla del negocio (Ian): Syngenta tiene exclusividad con los DS.
    "Syngenta (el cliente de O&G) tiene contratos de EXCLUSIVIDAD con los distribuidores. "
    "Bonificaciones, comisiones, rebates, incentivos o acuerdos comerciales en la gestión pueden "
    "indicar que el DS vende otras marcas: tratalos como HALLAZGO a revisar (no como ruido), y "
    "si el texto menciona otra marca o empresa, señalalo.",
    # Regla del negocio (O&G): tipo de cambio homogéneo.
    "Montos en USD (ARCA y gestión): lo que está en pesos se divide por la cotización del día del "
    "maestro de tipos de cambio; lo que está en dólares queda en dólares, sin convertir. Si un lado "
    "está en dólares y el otro en pesos, la diferencia puede ser solo de cotización: los comprobantes "
    "con estado DIF_CAMBIO cierran con la cotización de la operación (o están en dólares sin cotización "
    "informada): su diferencia es de tipo de cambio, no un error del DS; no los presentes como venta "
    "no declarada ni como error de registración.",
    # Regla del negocio (O&G): justificaciones estándar del Cruce CRM.
    "El Cruce CRM cruza por producto (descripción homogénea) + comprobante (tipo, punto de venta y "
    "número) + CUIT, solo lo facturado Agroquímico SI / Syngenta SI. Lo que cruza con la misma "
    "cantidad y una diferencia de monto de hasta el 5% de lo facturado está OK y no lleva "
    "justificación. Cada diferencia lleva una de las justificaciones estándar de O&G (reportado en CRM "
    "no corresponde con producto / con cliente facturado, reportado en CRM que no se encuentra en "
    "facturación, error de reporte, error de reporte en presentación de producto, error de reporte en "
    "monto, diferencia UM, error número FC en CRM, no reportado en CRM, diferencia T/C aplicado, "
    "difiere CUIT reportado); pueden aplicar varias a la vez (unidas con \" + \"). Diferencia T/C "
    "aplicado = la diferencia de monto desaparece con el tipo de cambio BCRA; si no, es error de "
    "reporte en monto. Usá esas categorías al hablar de las diferencias.",
    "Si muchos comprobantes difieren en una proporción parecida a la cotización del dólar (un lado "
    "≈ el otro × o ÷ cotización), es un error de LECTURA de moneda, no de facturación. No des por "
    "hecho de qué lado está el error: contrastá cada lado con datos independientes (en la gestión, "
    "precio × cantidad de los renglones y la columna de cotización si existe; en ARCA, la moneda y el "
    "tipo de cambio informados) y decí cuál quedó mal convertido y con qué evidencia. Recomendá "
    "revisar la moneda confirmada en la lectura del archivo y volver a ejecutar el paso antes de "
    "analizar el resto: las diferencias chicas que acompañan a ese patrón suelen salir del mismo error.",
    "Las ND de ARCA que son solo 'Otros Tributos' (percepciones de IVA/IIBB, neto gravado 0) se suman "
    "con su total por criterio de O&G. Si la gestión las trae en 0 (renglón tipo 'PERCEPCION'), la "
    "diferencia es de criterio de registro del ERP, no una venta faltante: agrupalas aparte, con "
    "cantidad y monto, y no las mezcles con las diferencias de facturación.",
    "'importe_arca_compuesto_por' y 'diferencias_por_composicion_del_importe_arca' salen del archivo de "
    "ARCA: son datos verificados, no supuestos. Usalos para explicar cada grupo y no presentes como "
    "hipótesis sin verificar lo que esos datos ya muestran. Si ARCA es 'solo exento / no gravado' y la "
    "gestión da 0 o menos, lo más probable es que el ERP registre ese importe en una columna de no "
    "gravado/exento que no se tomó en la lectura: recomendá revisar la interpretación del archivo "
    "(dato 'No gravado / exento') y volver a ejecutar el paso.",
]


def bloque_parametros() -> str:
    encabezado = "PARÁMETROS OBLIGATORIOS (aprendidos de errores anteriores):"
    return encabezado + "".join(f"\n- {p}" for p in PARAMETROS_IA)


def bases_de_los_montos(parser_diagnostico: list) -> dict:
    """Qué columna se usó de cada lado y en qué base está cada monto (para la IA)."""
    archivos = []
    for d in parser_diagnostico or []:
        m = d.get("mapping") or {}
        col = m.get("monto_neto") or m.get("monto_total") or m.get("monto_total_usd")
        archivos.append({
            "archivo": d.get("archivo"),
            "columna_de_monto_usada": col,
            "base": ("NETO sin IVA" if m.get("monto_neto") else
                     "TOTAL (puede incluir IVA: no había columna de neto)" if col else "sin monto"),
            "columna_de_moneda": m.get("moneda"),
        })
    return {
        "moneda": "Todos los montos están en USD.",
        "base": "El cruce compara montos NETOS sin IVA. En ARCA se usa 'Imp. Neto Gravado "
                "Total'; si una nota viene con neto en cero se usa el total, también cuando el "
                "total es solo 'Otros Tributos' (ND de percepciones).",
        "conversion": "Montos en pesos convertidos con la cotización del día (maestro de tipos "
                      "de cambio). Si el archivo trae moneda dólar con cotización, se eligió la "
                      "lectura (pesos o dólares) que coincide con ARCA.",
        "signo": "Diferencia = gestión − ARCA. Notas de crédito en negativo.",
        "tolerancia_ok": "Un comprobante es OK si la diferencia es de USD 1 o menos.",
        "archivos": archivos,
    }


def _pv(numero: str) -> str:
    try:
        return str(int(str(numero).split("-", 1)[0]))
    except (ValueError, IndexError):
        return "?"


def _tipo_letra(r: dict) -> str:
    """"FCA" / "NCB" / "FC" (sin letra) a partir de la clave del comprobante."""
    return str(r.get("key", "")).split("-", 1)[0] or r.get("tipo", "?")


def _mes(fecha) -> str:
    return str(fecha or "")[:7] or "?"


def _gap(r: dict) -> float:
    """Aporte del comprobante a la diferencia total (gestión − ARCA)."""
    return (r.get("monto_usd_gestion") or 0) - (r.get("monto_usd_arca") or 0)


def _patron_diferencia(gestion: float, arca: float) -> str:
    """Clasifica la relación gestión/ARCA de un comprobante con diferencia."""
    if not arca or not gestion:
        return "uno de los dos en cero"
    r = gestion / arca
    if r < 0:
        return "signo invertido (NC/FC al revés)"
    candidatos = [
        (2.0, "gestión ≈ el doble de ARCA"),
        (0.5, "gestión ≈ la mitad de ARCA"),
        (1.21, "gestión ≈ ARCA + IVA 21%"),
        (1.105, "gestión ≈ ARCA + IVA 10,5%"),
        (1 / 1.21, "gestión ≈ ARCA sin IVA 21%"),
        (1 / 1.105, "gestión ≈ ARCA sin IVA 10,5%"),
    ]
    for objetivo, nombre in candidatos:
        if abs(r - objetivo) <= 0.01 * objetivo:
            return nombre
    if 300 <= r <= 3000:
        return "gestión ≈ ARCA × cotización"
    if 1 / 3000 <= r <= 1 / 300:
        return "gestión ≈ ARCA ÷ cotización"
    if 0.9 <= r <= 1.1:
        return "diferencia menor al 10%"
    return "otra proporción"


def _fila(r: dict) -> dict:
    g, a = r.get("monto_usd_gestion") or 0, r.get("monto_usd_arca") or 0
    return {
        "comprobante": f"{_tipo_letra(r)} {r.get('numero')}",
        "fecha": r.get("fecha"),
        "cliente": (r.get("cliente") or "")[:40],
        "usd_gestion": round(g, 2),
        "usd_arca": round(a, 2),
        "gestion_sobre_arca": round(g / a, 4) if a else None,
        **({"importe_arca_compuesto_por": r["composicion_arca"]} if r.get("composicion_arca") else {}),
    }


def _agrupar(filas: list, clave) -> dict:
    out = defaultdict(list)
    for f in filas:
        out[clave(f)].append(f)
    return out


def evidencia_paso1(conciliacion: list, resumen: dict,
                    path_bajada: Optional[str] = None, ejemplos: int = 5,
                    parser_diagnostico: Optional[list] = None) -> dict:
    """Arma la evidencia (sin IA) para el análisis del Cruce de Base de Datos."""
    gap_total = sum(_gap(r) for r in conciliacion)
    por_estado = defaultdict(lambda: {"comprobantes": 0, "aporte_a_la_diferencia_usd": 0.0})
    pv_letra = defaultdict(lambda: defaultdict(Counter))      # pv → tipo_letra → estado
    pv_arca, pv_gestion = Counter(), Counter()
    pv_gap = defaultdict(float)
    meses = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))  # mes → estado → [n, gap]
    clientes_gap = defaultdict(float)
    patrones = defaultdict(list)
    sin_par = defaultdict(list)

    for r in conciliacion:
        est = r.get("estado", "?")
        g = _gap(r)
        pv = _pv(r.get("numero", ""))
        tl = _tipo_letra(r)
        por_estado[est]["comprobantes"] += 1
        por_estado[est]["aporte_a_la_diferencia_usd"] += g
        pv_letra[pv][tl][est] += 1
        if r.get("monto_usd_arca"):
            pv_arca[pv] += 1
        if r.get("monto_usd_gestion"):
            pv_gestion[pv] += 1
        if est != "OK":
            pv_gap[pv] += g
            m = meses[_mes(r.get("fecha"))][est]
            m[0] += 1
            m[1] += g
            if r.get("cliente"):
                clientes_gap[r["cliente"]] += g
        if est == "DIFERENCIA":
            patrones[_patron_diferencia(r.get("monto_usd_gestion") or 0,
                                        r.get("monto_usd_arca") or 0)].append(r)
        elif est in ESTADOS_SIN_PAR:
            sin_par[est].append(r)

    puntos = sorted(set(pv_arca) | set(pv_gestion), key=lambda p: -abs(pv_gap[p]))
    evidencia = {
        "bases_de_los_montos": bases_de_los_montos(parser_diagnostico),
        "diferencia_total_usd_gestion_menos_arca": round(gap_total, 2),
        "resumen": {k: v for k, v in (resumen or {}).items() if not isinstance(v, (list, dict))},
        "de_donde_sale_la_diferencia_por_estado": {
            k: {"comprobantes": v["comprobantes"],
                "aporte_a_la_diferencia_usd": round(v["aporte_a_la_diferencia_usd"], 2)}
            for k, v in sorted(por_estado.items(), key=lambda x: -abs(x[1]["aporte_a_la_diferencia_usd"]))
        },
        "puntos_de_venta": [{
            "pv": p,
            "comprobantes_en_arca": pv_arca[p],
            "comprobantes_en_gestion": pv_gestion[p],
            "aporte_a_la_diferencia_usd": round(pv_gap[p], 2),
            "por_tipo_y_letra": {tl: dict(c) for tl, c in pv_letra[p].items()},
        } for p in puntos[:25]],
        "diferencias_por_patron": {
            nombre: {
                "comprobantes": len(rs),
                "aporte_a_la_diferencia_usd": round(sum(_gap(r) for r in rs), 2),
                "ejemplos": [_fila(r) for r in sorted(rs, key=lambda r: -abs(_gap(r)))[:ejemplos]],
            }
            for nombre, rs in sorted(patrones.items(), key=lambda x: -abs(sum(_gap(r) for r in x[1])))
        },
        "sin_par_ejemplos": {
            est: {"comprobantes": len(rs),
                  "mayores": [_fila(r) for r in sorted(rs, key=lambda r: -abs(_gap(r)))[:ejemplos]]}
            for est, rs in sin_par.items()
        },
        "por_mes_comprobantes_no_ok": {
            mes: {est: {"comprobantes": v[0], "aporte_usd": round(v[1], 2)} for est, v in ests.items()}
            for mes, ests in sorted(meses.items())
        },
        # Composición del importe de ARCA en los comprobantes con diferencia (neto gravado, solo
        # percepciones, solo exento...): dato verificado del archivo de ARCA, no una suposición
        "diferencias_por_composicion_del_importe_arca": {
            comp: {"comprobantes": len(rs), "aporte_a_la_diferencia_usd": round(sum(_gap(r) for r in rs), 2)}
            for comp, rs in sorted(
                _agrupar([r for r in conciliacion if r.get("estado") == "DIFERENCIA"],
                         lambda r: r.get("composicion_arca") or "sin dato").items(),
                key=lambda x: -abs(sum(_gap(r) for r in x[1])))
        },
        "clientes_que_mas_aportan_a_la_diferencia": [
            {"cliente": c[:40], "aporte_usd": round(m, 2)}
            for c, m in sorted(clientes_gap.items(), key=lambda x: -abs(x[1]))[:10]
        ],
    }

    if path_bajada:
        _agregar_productos(evidencia, path_bajada, puntos, pv_gap, patrones, ejemplos)
    return evidencia


def _agregar_productos(evidencia: dict, path_bajada: str, puntos: list, pv_gap: dict,
                       patrones: dict, ejemplos: int) -> None:
    """Productos de la bajada de gestión: qué se vende en los PV que no cruzan y
    qué renglones tienen los comprobantes con diferencias más grandes."""
    try:
        import pandas as pd
        df = leer_tabla(path_bajada, usecols=lambda c: c in (
            "numero", "articulo", "monto_usd", "tipo", "tipo_raw", "cantidad"))
        df["pv"] = df["numero"].astype(str).map(_pv)
        col_tipo = ("tipo_raw" if "tipo_raw" in df.columns and df["tipo_raw"].notna().any()
                    else "tipo")
        pvs_con_gap = [p for p in puntos if abs(pv_gap.get(p, 0)) > 1][:6]
        productos = {}
        for pv in pvs_con_gap:
            sub = df[df["pv"] == pv]
            if sub.empty:
                continue
            top = sub.groupby("articulo")["monto_usd"].agg(["count", "mean"]) \
                     .sort_values("count", ascending=False).head(6)
            productos[pv] = {
                "tipos_del_erp": sub.drop_duplicates("numero")[col_tipo].value_counts().head(5).to_dict(),
                "monto_promedio_por_comprobante_usd": round(
                    float(sub.groupby("numero")["monto_usd"].sum().mean()), 2),
                "productos_mas_frecuentes": [
                    {"producto": str(i)[:50], "renglones": int(r["count"]),
                     "promedio_usd": round(float(r["mean"]), 2)} for i, r in top.iterrows()],
            }
        evidencia["productos_en_puntos_de_venta_con_diferencia"] = productos

        renglones = {}
        for nombre, rs in patrones.items():
            for r in sorted(rs, key=lambda r: -abs(_gap(r)))[:2]:
                lineas = df[df["numero"].astype(str) == str(r.get("numero"))]
                if not lineas.empty:
                    renglones[f"{_tipo_letra(r)} {r.get('numero')} ({nombre})"] = [
                        {"producto": str(x.articulo)[:50], "cantidad": x.cantidad if "cantidad" in df.columns else None,
                         "usd": round(float(x.monto_usd), 2),
                         "tipo_erp": getattr(x, col_tipo, None)}
                        for x in lineas.head(8).itertuples()]
        evidencia["renglones_de_comprobantes_con_diferencia"] = renglones
    except Exception as e:
        evidencia["productos_en_puntos_de_venta_con_diferencia"] = f"no disponible ({type(e).__name__})"


def hay_algo_que_explicar(resumen: dict) -> bool:
    r = resumen or {}
    return any((r.get(k) or 0) > 0 for k in
               ("solo_arca", "solo_gestion", "pv_no_electronico", "con_diferencia", "interno"))


SYSTEM_ANALISIS = """Sos un auditor contable senior argentino, especialista en cruces de
facturación de distribuidores. Te paso la evidencia COMPLETA de un cruce entre lo que el
distribuidor registra en su sistema (Gestión / ERP) y los comprobantes emitidos informados en
ARCA (ex AFIP), todo en USD. La evidencia ya está calculada sobre TODOS los comprobantes.

No describas los números: interpretalos. Analizá como lo haría un auditor que tiene que
explicarle a su socio por qué la facturación no cierra y qué hay que mirar.

Método (seguilo en orden):
1. Consistencia: ¿los conteos y totales son coherentes entre sí? ¿hay algo que indique un
   problema del archivo (período incompleto, archivo duplicado, moneda mal tomada)? Lo que
   encuentres va a "alertas".
2. Puente de conciliación: partí de la diferencia total (gestión − ARCA) y descomponela en
   causas concretas, cada una con su monto. Usá "de_donde_sale_la_diferencia_por_estado" y
   "diferencias_por_patron" como base: el puente TIENE QUE SUMAR la diferencia total. Lo que no
   puedas atribuir con fundamento va a "sin_explicar_usd" (no lo fuerces).
3. Para cada causa, una hipótesis con sus "fundamentos": las señales de los datos que la
   sostienen y las explicaciones alternativas que quedan descartadas (con el dato que las
   descarta). Cruzá señales: punto de venta + letra + tipo del ERP + productos + monto
   promedio + meses + clientes.
4. Si algo no cierra o la evidencia no alcanza, decí qué dato falta y a quién pedírselo.

Conocimiento del dominio (usalo solo si la evidencia lo respalda):
- "Mis Comprobantes Emitidos" de ARCA solo lista comprobantes electrónicos. Puntos de venta de
  controlador fiscal (tickets) o facturas manuales con CAI no aparecen. Mucha Factura B, montos
  chicos y productos de mostrador apuntan a eso. Si esos PV fueran electrónicos, serían ventas
  no declaradas (hallazgo grave).
- Las letras A, B, C llevan numeración independiente: el mismo número puede existir como FC A
  y FC B en un mismo punto de venta.
- Solo en ARCA: el ERP exportado no cubre un PV, un tipo (ej. faltan las notas de crédito) o un
  período; o comprobantes anulados en el sistema pero vigentes en ARCA.
- Gestión ≈ el doble / la mitad: renglones duplicados o faltantes (archivos superpuestos,
  reportes cortados). ≈ ARCA × 1,21 o × 1,105: importes con IVA. ≈ ARCA × cotización: pesos
  tomados como dólares. Signo invertido: NC/ND mal tipificadas.
- Diferencias chicas y generalizadas: cotización del comprobante distinta de la de gestión o
  redondeos; diferencias concentradas en un mes: falta o sobra un archivo de ese período.
- Renglones como intereses, diferencias de cambio o bonificaciones explican ND/NC sin producto.

Reglas de escritura:
- Citá números concretos de la evidencia (PV, letras, cantidades, montos, comprobantes).
- Escribí para un CONTADOR, claro y directo, sin jerga informática.
- Confianza "alta" solo si varias señales independientes coinciden.
- Máximo 6 hipótesis, ordenadas por monto. "como_verificar": una acción concreta.

Devolvé ÚNICAMENTE un JSON con este formato:
{
  "estado_general": "cierra" | "cierra_con_observaciones" | "no_cierra",
  "conclusion": "2 a 4 frases: qué pasa y qué es lo más importante a revisar.",
  "puente": {
    "diferencia_total_usd": 0,
    "causas": [{"concepto": "corto", "monto_usd": 0, "comprobantes": 0}],
    "sin_explicar_usd": 0
  },
  "hipotesis": [{
    "titulo": "corto y claro",
    "explicacion": "qué creés que pasa",
    "fundamentos": "señales que la sostienen y alternativas descartadas, con los datos",
    "evidencia": "los números que la respaldan",
    "confianza": "alta" | "media" | "baja",
    "comprobantes_afectados": 0,
    "monto_afectado_usd": 0,
    "como_verificar": "acción concreta"
  }],
  "alertas": [{"nivel": "info" | "warning" | "error", "titulo": "", "detalle": "", "sugerencia": ""}],
  "datos_faltantes": ["qué pedir y a quién, si algo no se puede cerrar con lo que hay"]
}"""


def _system_analisis() -> str:
    return SYSTEM_ANALISIS + "\n\n" + bloque_parametros()


def _extraer_json(texto: str) -> dict:
    from .json_ia import extraer_json
    return extraer_json(texto)


def generar_analisis_paso1(evidencia: dict, contexto: dict) -> dict:
    """Una llamada a Opus con la evidencia. Devuelve el análisis completo."""
    user_msg = (
        f"Distribuidor: {contexto.get('nombre_distribuidor')} — año {contexto.get('anio_analisis')}\n\n"
        f"EVIDENCIA DEL CRUCE:\n"
        f"{json.dumps(evidencia, ensure_ascii=False, indent=1, default=str)[:90000]}"
    )
    resp = chat_opus(_system_analisis(), user_msg, max_tokens=64000)
    data = _extraer_json(resp["text"])
    hip = [h for h in (data.get("hipotesis") or []) if isinstance(h, dict) and h.get("titulo")]
    alertas = [a for a in (data.get("alertas") or []) if isinstance(a, dict) and a.get("titulo")]
    return {
        "estado_general": data.get("estado_general"),
        "conclusion": data.get("conclusion", ""),
        "puente": data.get("puente") or {},
        "hipotesis": hip[:6],
        "alertas": alertas,
        "datos_faltantes": [d for d in (data.get("datos_faltantes") or []) if d],
        "modelo": resp.get("model"),
        "costo_usd_estimado": resp.get("costo_usd_estimado"),
    }


# ─── Chat del auditor sobre el análisis ─────────────────────────────────────────

SYSTEM_CHAT = """Sos un auditor contable senior argentino. Ya analizaste el cruce entre la
facturación que el distribuidor registra en su sistema (Gestión / ERP) y los comprobantes
emitidos informados en ARCA, y le entregaste al auditor el análisis que figura abajo. Ahora el
auditor te hace preguntas o te pide que profundices.

Cómo responder:
- Basate en el CONTEXTO (evidencia calculada sobre todos los comprobantes + tu análisis) y en
  los DATOS DE COMPROBANTES que se adjuntan cuando el auditor menciona alguno.
- Citá números concretos. Si te piden una cuenta, hacela y mostrá el resultado.
- Si algo no está en el contexto, decilo claramente y explicá qué dato o archivo haría falta y
  cómo conseguirlo. No inventes comprobantes, clientes ni montos.
- Si el auditor aporta información nueva (por ejemplo, "esos PV son de controlador fiscal"),
  reevaluá tus hipótesis con esa información y decí qué cambia.
- Escribí para un contador: claro, directo, sin jerga informática. Respuestas concisas; usá
  listas cortas cuando ayuden.

CONTEXTO DEL EXPEDIENTE:
{contexto}"""

_NUM_MENCION_RE = re.compile(r"(?<![\d-])(\d{1,5})\s*-\s*(\d{1,8})(?![\d-])")  # no fechas ISO


def comprobantes_mencionados(texto: str) -> list:
    """Números de comprobante mencionados ("8-8784", "0030-00000017") → "PPPPP-NNNNNNNN"."""
    vistos = []
    for pv, num in _NUM_MENCION_RE.findall(texto or ""):
        n = f"{int(pv):05d}-{int(num):08d}"
        if n not in vistos:
            vistos.append(n)
    return vistos[:10]


def datos_de_comprobantes(numeros: list, conciliacion: list,
                          path_bajada: Optional[str] = None) -> dict:
    """Filas de la conciliación y renglones de la bajada de gestión de esos comprobantes."""
    if not numeros:
        return {}
    datos = {}
    for n in numeros:
        filas = [r for r in conciliacion if r.get("numero") == n]
        datos[n] = {"en_el_cruce": [
            {k: r.get(k) for k in ("key", "estado", "fecha", "cliente", "monto_usd_arca",
                                   "monto_usd_gestion", "diferencia_usd")} for r in filas]
            or "no figura en el cruce"}
    if path_bajada:
        try:
            import pandas as pd
            df = leer_tabla(path_bajada)
            for n in numeros:
                lineas = df[df["numero"].astype(str) == n]
                if not lineas.empty:
                    cols = [c for c in ("key", "tipo_raw", "fecha", "cliente", "articulo", "cantidad",
                                        "moneda", "monto_original", "monto_usd", "archivo")
                            if c in lineas.columns]
                    datos[n]["renglones_en_gestion"] = \
                        lineas[cols].head(30).astype(str).to_dict(orient="records")
        except Exception as e:
            datos["_renglones"] = f"no disponibles ({type(e).__name__})"
    return datos


def armar_contexto_chat(expediente: dict, resumen: dict, evidencia: dict, analisis: dict) -> str:
    analisis_limpio = {k: v for k, v in (analisis or {}).items()
                       if k not in ("modelo", "costo_usd_estimado", "generado")}
    return json.dumps({
        "expediente": expediente,
        "resumen_del_cruce": {k: v for k, v in (resumen or {}).items()
                              if not isinstance(v, (list, dict))},
        "tu_analisis_entregado": analisis_limpio,
        "evidencia": evidencia,
    }, ensure_ascii=False, indent=1, default=str)[:120000]


def responder_chat(contexto: str, historial: list, pregunta: str, adjuntos: dict) -> str:
    """historial: [{"role", "content"}] previos. Devuelve la respuesta del modelo."""
    from .claude_client import chat_conversacion
    contenido = pregunta
    if adjuntos:
        contenido += ("\n\nDATOS DE LOS COMPROBANTES MENCIONADOS (sacados del sistema):\n"
                      + json.dumps(adjuntos, ensure_ascii=False, indent=1, default=str)[:30000])
    mensajes = list(historial[-20:]) + [{"role": "user", "content": contenido}]
    # La API exige que la conversación empiece con el usuario
    while mensajes and mensajes[0]["role"] != "user":
        mensajes.pop(0)
    system = SYSTEM_CHAT.replace("{contexto}", contexto) + "\n\n" + bloque_parametros()
    return chat_conversacion(system, mensajes,
                             max_tokens=32000, effort="medium")
