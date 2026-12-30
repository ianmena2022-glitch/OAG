"""
Clasifica productos como Agroquímico SI/NO y Syngenta SI/NO usando Claude.

Optimización: trabaja en DOS etapas para ahorrar tokens y tiempo.
  Etapa 1 — clasifica TODOS los productos como agroquímico SI/NO (prompt corto,
            sin contexto Syngenta).
  Etapa 2 — SOLO para los que dieron agroquímico=SI, decide si son Syngenta
            (prompt enfocado, con el maestro Syngenta como contexto).

Para los productos con agroquímico=NO, syngenta queda automáticamente en "NO"
y se conserva la justificación de la Etapa 1.
"""
import json
import re
from .json_ia import cargar
from typing import List, Dict
from .claude_client import chat
from ..core.config import settings


def _chat_cheap(system: str, user_msg: str, max_tokens: int = 8192) -> str:
    """
    Llama al modelo barato. Si falla (nombre invalido, no disponible, etc.)
    cae automaticamente al modelo principal (mas caro pero seguro) y deja
    el error visible en los logs.
    """
    try:
        return chat(system, user_msg, max_tokens=max_tokens,
                    model=settings.CLAUDE_MODEL_CHEAP)
    except Exception as e:
        print(f"[CLASIFICADOR] Modelo cheap '{settings.CLAUDE_MODEL_CHEAP}' fallo "
              f"({type(e).__name__}: {e}). Cayendo a '{settings.CLAUDE_MODEL}'.")
        return chat(system, user_msg, max_tokens=max_tokens,
                    model=settings.CLAUDE_MODEL)


# ─── Etapa 1: ¿es agroquímico? ─────────────────────────────────────────────────

SYSTEM_AGROQUIMICO = """Eres un experto en productos agropecuarios argentinos.

Tu tarea: para cada producto, decidir si es un AGROQUÍMICO de uso agrícola.

ES agroquímico:
  - Herbicidas (glifosato, atrazina, 2,4-D, dicamba, etc.)
  - Insecticidas (clorpirifos, lambdacialotrina, imidacloprid, etc.)
  - Fungicidas (mancozeb, tebuconazole, azoxystrobin, etc.)
  - Fertilizantes (urea, fosfatos, nitrógeno, micronutrientes, etc.)
  - Coadyuvantes / adherentes / aceites agrícolas
  - Inoculantes (productos para inocular semillas, NO semillas inoculadas)
  - Curasemillas vendidos como producto independiente (ej. Maxim, Cruiser,
    Vibrance) — el producto en sí es el principio activo
  - Acaricidas, nematicidas, rodenticidas de uso agrícola
  - Bioestimulantes / reguladores de crecimiento

NO es agroquímico (categoría separada en el informe ejecutivo):
  - SEMILLAS de cualquier tipo, incluso tratadas, curadas, inoculadas o
    con tratamiento de fábrica. La SEMILLA TRATADA es una SEMILLA, no un
    agroquímico — el principio activo va incluido pero el producto vendido
    es la semilla. Ejemplos típicos que son SEMILLA (no agroquímico):
      - "MAIZ NIDERA AX7761VT3P TRATADO 80MIL SEMILLA" → NO
      - "GIRASOL NIDERA NS1113CL TRATADO 180MIL SEM" → NO
      - "SEM SOJA NS 3220 STS PRIMU BIG BAG" → NO
      - "MAÍZ DK 7210 VT3P TRATADO" → NO
      - "SOJA RR2 TRATADA CON CRUISER" → NO (la semilla es lo principal)
      - "ALFALFA PICASSO 617 (PEL.CON CRUISER) X 25 KGS" → NO (semilla forrajera peleteada)
    Palabras clave que indican SEMILLA: "MAIZ", "MAÍZ", "SOJA", "GIRASOL",
    "TRIGO", "SORGO", "CEBADA", "ALFALFA", "AVENA", "RAIGRAS", "VICIA", "MIJO",
    "PELETEADA", "PEL.", "SEMILLA", "SEM ", "SEM.", "BOLSA",
    "BIG BAG", "MIL SEM", "MIL SEMILLA", combinados con "TRATADO/A".
  - Maquinaria, repuestos, herramientas
  - Silo bolsa y accesorios o kits para armar silos y almacenar (un fumigante para grano
    almacenado SÍ es agroquímico)
  - Alimentos para animales (forrajes, balanceados)
  - Veterinarios (antibióticos, antiparasitarios, vacunas)
  - Combustibles, lubricantes
  - Servicios, mano de obra, fletes
  - Packaging, envases
  - Artículos de limpieza, higiene, oficina. Incluye los limpiadores de tanque o de
    pulverizadora ("LIMPSHOCK (LIMPIADOR DE TANQUES)"): no se aplican al cultivo
  - Análisis de suelo, asesoramiento, monitoreo y otros servicios técnicos

Algunos productos traen "rubro_erp": cómo los agrupa el sistema del distribuidor.
Usalo para saber qué es cuando el nombre no alcanza o engaña. Ej: "+ FERTIL P1" con
rubro "ANALISIS DE SUELO" es un servicio (CONCEPTO), no un fertilizante. Si el nombre
identifica bien al producto, manda el nombre: un rubro mal cargado no cambia qué es.
Si trae "se_vende_en_fracciones", se facturó en cantidades como 1,5 unidades: no puede ser una
máquina ni una herramienta aunque el nombre lo parezca.

ADEMÁS, decidí si el renglón es un PRODUCTO o un CONCEPTO:
  - CONCEPTO = no es una mercadería vendida sino un ajuste financiero o
    contable que el ERP factura como renglón: diferencias de cambio o de
    cotización (en cualquier abreviatura: "DIF TC", "AJ. T/C", "DIF.
    CAMBIARIA"…), intereses, recargos, punitorios, bonificaciones o
    descuentos sin producto, refacturaciones, anulaciones, renglones que
    citan otra factura ("S/FC 0003-00001234"), servicios, honorarios,
    fletes, percepciones/retenciones.
  - Una NC/ND que nombra un producto real (ej. "NC DEVOLUCION AMISTAR XTRA")
    es PRODUCTO. Ante la duda, PRODUCTO (excluir una venta real es peor).
  - Si el renglón nombra MERCADERÍA de cualquier tipo (granos, semillas,
    hacienda, insumos, repuestos: "CONTENIDO TRIGO", "SOJA 1RA", "MAIZ
    CAMARA") es PRODUCTO aunque no sea agroquímico.
  - Un texto que solo dice que falta la descripción ("SIN DESCRIPCIÓN",
    "S/D", "VARIOS", "-") NO es concepto: no sabemos qué se vendió → PRODUCTO.
  Un CONCEPTO siempre es agroquimico "NO".

Responde ÚNICAMENTE un JSON array. Para cada producto:
[
  {
    "id": número recibido,
    "agroquimico": "SI" | "NO",
    "concepto": true | false,
    "maquina": true | false,   (true = maquinaria, herramienta o repuesto)
    "identificado": true | false,   (false = el nombre no alcanza para saber qué producto es y estás suponiendo)
    "justificacion": "breve explicación (máx 100 chars)"
  },
  ...
]
"""


# ─── Etapa 2: ¿es Syngenta? (solo agroquímicos) ────────────────────────────────

SYSTEM_SYNGENTA = """Eres un experto en la cartera comercial de Syngenta Argentina.

Todos los productos que recibís YA son agroquímicos. Tu única tarea es decidir
si pertenecen a la cartera de Syngenta.

CRITERIO DE O&G:
- Syngenta = SI solo si el producto corresponde a un producto del MAESTRO de Syngenta (descripciones
  homogéneas del CRM, la lista que te paso), en cualquier presentación o envase. Es lo que después se
  cruza contra el CRM. Una marca que recordás como de Syngenta pero no está en el maestro es NO.
- Decidí por el NOMBRE COMERCIAL, nunca por el principio activo: lo que recuerdes de la composición de un
  producto puede estar mal y no es motivo para decir NO. Si la descripción trae el principio activo y la
  marca, manda la marca: el principio activo no es "otra marca", aunque no coincida con el que vos recordás.
- El ERP suele abreviar: la marca sin la versión (PLUS, XTRA, GOLD...) o con un error de tipeo igual corresponde
  al producto del maestro → SI, y en "maestro" poné cuál es.
- PACKS / KITS / COMBOS: si el pack está en el maestro (ej. "ACURON PACK", "ONDUTY PLUS PACK"), o si TODOS
  sus componentes son productos del maestro, es SI. Si el pack incluye AL MENOS UN producto que no es de
  Syngenta, es NO aunque traiga un componente Syngenta.
  Ej: "BIOFILM LEGUMBRES EVOLUTION CON APRON MAX (PACK)" → NO (Biofilm no es Syngenta).
- Un producto de otra marca que solo NOMBRA un producto Syngenta como tratamiento o componente
  ("semilla peleteada con Cruiser", "inoculante con Apron") → NO.
- ACTELLIC (en cualquier presentación o proveedor): siempre NO, aunque figure en el maestro.
- En "maestro" poné el producto del maestro que le corresponde (o null si es NO).

Responde ÚNICAMENTE un JSON array. Para cada producto:
[
  {
    "id": número recibido,
    "syngenta": "SI" | "NO",
    "maestro": "producto del maestro que le corresponde" | null,
    "otra_marca": "marca comercial o empresa ajena a Syngenta que nombra la descripción" | null,   (nunca un principio activo ni un genérico)
    "justificacion": "breve explicación (máx 100 chars)"
  },
  ...
]
"""


def _parse_json_array(response: str) -> list:
    """
    Extrae un JSON array de la respuesta, tolerante a bloques markdown y a
    texto antes/después del JSON (EL GUAYABO: 2 tandas fallaban con
    "Expecting value: line 1 column 1" y 100 productos quedaban sin clasificar).
    """
    text = (response or "").strip()
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0].strip()
    elif "```" in text:
        text = text.split("```")[1].split("```")[0].strip()
    try:
        return cargar(text)
    except json.JSONDecodeError:
        ini, fin = text.find("["), text.rfind("]")
        if ini == -1 or fin <= ini:
            raise
        return cargar(text[ini:fin + 1])


def _llamar_tanda(system: str, user_msg: str, intentos: int = 2) -> list:
    """Llama a la IA y parsea el array; reintenta una vez ante respuesta inválida."""
    ultimo = None
    for _ in range(intentos):
        try:
            return _parse_json_array(_chat_cheap(system, user_msg))
        except Exception as e:
            ultimo = e
            print(f"[CLASIFICADOR] Tanda inválida ({type(e).__name__}: {str(e)[:80]}) — reintentando")
    raise ultimo


def _tanda_por_id(system: str, consigna: str, productos: List[str], contexto: Dict[str, Dict] = None) -> Dict[str, Dict]:
    """
    Clasifica una tanda identificando cada producto por número, no por el nombre que devuelve la
    IA: un espacio especial o una letra cambiada lo dejaba afuera del análisis sin aviso. Los que
    la IA se saltea se piden una vez más; el que igual falte no está en el resultado.
    """
    hechos: Dict[str, Dict] = {}
    for _ in range(2):
        faltan = [(n, p) for n, p in enumerate(productos, 1) if p not in hechos]
        if not faltan:
            break
        items = [{"id": n, "producto": " ".join(str(p).split()),
                  **((contexto or {}).get(p) or {})} for n, p in faltan]
        respuesta = _llamar_tanda(system, f"{consigna.format(n=len(items))}\n\n{json.dumps(items, ensure_ascii=False)}")
        por_id = dict(faltan)
        for r in respuesta:
            try:
                p = por_id.get(int(r.get("id")))
            except (AttributeError, TypeError, ValueError):
                continue
            if p is not None:
                hechos[p] = r
    return hechos


# Una máquina no se vende de a 1,5 unidades: si la IA la tomó por máquina, fue por cómo suena el nombre.
_REPREGUNTA_MAQUINA = (
    "A estos {n} productos los tomaste por máquinas, herramientas o repuestos, pero se facturaron en "
    "cantidades fraccionadas (como 1,5 unidades), así que no son un equipo. El nombre puede ser la marca "
    "comercial de un agroquímico (un PACK, KIT o COMBO en un distribuidor de agroquímicos suele serlo). "
    "Si es un material que se vende por metro, kilo o litro (cable, manguera, cadena), mantené NO. "
    "contenido_declarado es el peso o el volumen del envase que trae el nombre: un equipo no se vende así. "
    "Clasificalos de nuevo:")


# Si el nombre no alcanza, decide lo más probable en el contexto; igual queda avisado para el auditor.
_REPREGUNTA_SIN_IDENTIFICAR = (
    "De estos {n} productos dijiste que el nombre no alcanza para saber qué son. Son renglones de venta de un "
    "distribuidor de agroquímicos. Decidí lo más probable: un nombre de fantasía que no conocés suele ser la marca "
    "comercial de un agroquímico, foliar, biológico o coadyuvante (SI); una palabra que describe otro tipo de "
    "mercadería, o que no dice nada (VARIOS, S/D), es NO. contenido_declarado es el peso o el volumen del envase "
    "que trae el nombre: indica un producto envasado, no un equipo ni un repuesto. Clasificalos de nuevo:")


_CONTENIDO = re.compile(r"\bX\s*(\d+(?:[.,]\d+)?\s*(?:KGS?|GRS?|LTS?|LITROS?|L|ML|CC))\b", re.I)
_VOTOS = 3


def _repreguntar(consigna: str, productos: List[str], contexto: Dict[str, Dict] = None) -> Dict[str, Dict]:
    """En los dudosos la IA puede contestar distinto cada vez: se pregunta tres veces y decide la mayoría."""
    from collections import Counter
    from concurrent.futures import ThreadPoolExecutor
    ctx = {}
    for p in productos:
        ctx[p] = dict((contexto or {}).get(p) or {})
        m = _CONTENIDO.search(str(p))
        if m:
            ctx[p]["contenido_declarado"] = m.group(1)
    with ThreadPoolExecutor(_VOTOS) as ex:
        rondas = list(ex.map(lambda _: _tanda_por_id(SYSTEM_AGROQUIMICO, consigna, productos, ctx), range(_VOTOS)))
    out = {}
    for p in productos:
        votos = [r[p] for r in rondas if p in r]
        if votos:
            gana = Counter(v.get("agroquimico") for v in votos).most_common(1)[0][0]
            out[p] = next(v for v in votos if v.get("agroquimico") == gana)
    return out


_SIN_RESPUESTA = "La IA no devolvió este producto: revisarlo a mano"


_TANDAS_A_LA_VEZ = 6


def _por_tandas(clasificar, productos: List[str], batch_size: int, titulo: str) -> list:
    """Clasifica de a varias tandas a la vez, en el mismo orden, y muestra por cuál producto va."""
    from concurrent.futures import ThreadPoolExecutor
    from ..core.progreso import etapa
    tandas = [productos[i: i + batch_size] for i in range(0, len(productos), batch_size)]
    out, hechos = [], 0
    with ThreadPoolExecutor(_TANDAS_A_LA_VEZ) as ex:
        for tanda, r in zip(tandas, ex.map(clasificar, tandas)):
            out.append(r)
            hechos += len(tanda)
            if len(tandas) > 1:
                etapa(f"{titulo}: {hechos:,} de {len(productos):,}".replace(",", "."))
    return out


def _clasificar_agroquimicos(productos: List[str], batch_size: int = 50,
                             contexto: Dict[str, Dict] = None) -> List[Dict]:
    """Etapa 1: clasifica cada producto como agroquímico SI/NO. contexto: lo que se sabe de cada
    producto por la facturación ({producto: {"rubro_erp", "se_vende_en_fracciones"}})."""
    def clasificar(batch):
        resultados = []
        try:
            hechos = _tanda_por_id(SYSTEM_AGROQUIMICO, "Clasificá los siguientes {n} productos:", batch, contexto)
            sin_id = {p for p in batch if hechos.get(p, {}).get("identificado") is False
                      and hechos[p].get("concepto") is not True}
            dudosos = [p for p in batch if (hechos.get(p, {}).get("maquina") is True or p in sin_id)
                       and (contexto or {}).get(p, {}).get("se_vende_en_fracciones")]
            if dudosos:
                hechos.update(_repreguntar(_REPREGUNTA_MAQUINA, dudosos, contexto))
            otra_vez = [p for p in batch if p in sin_id and p not in dudosos and hechos[p].get("agroquimico") != "SI"]
            if otra_vez:
                hechos.update(_repreguntar(_REPREGUNTA_SIN_IDENTIFICAR, otra_vez, contexto))
            for p in sin_id:
                hechos[p]["sin_identificar"] = True
            resultados.extend({**hechos[p], "producto": p} if p in hechos else
                              {"producto": p, "agroquimico": "REVISAR", "justificacion": _SIN_RESPUESTA}
                              for p in batch)
        except Exception as e:
            print(f"[CLASIFICADOR] Etapa1: una tanda de {len(batch)} fallo "
                  f"({type(e).__name__}: {e}). Productos quedan en REVISAR.")
            for p in batch:
                resultados.append({
                    "producto": p,
                    "agroquimico": "REVISAR",
                    "justificacion": f"Error en clasificación automática — {type(e).__name__}: "
                                     f"{str(e)[:100]}",
                })
        return resultados

    return [r for tanda in _por_tandas(clasificar, productos, batch_size, "IA clasificando los productos")
            for r in tanda]


def _clasificar_syngenta(productos_agro: List[str], maestro_syngenta: List[str] = None,
                         batch_size: int = 50, aprendizajes_texto: str = "") -> Dict[str, Dict]:
    """
    Etapa 2: para los productos ya marcados como agroquímico, decide si son Syngenta.
    Devuelve un dict {producto: {syngenta, justificacion}} para fácil mezcla.
    """
    if not productos_agro:
        return {}

    maestro_context = ""
    if maestro_syngenta:
        # El maestro completo (unos 200 productos): el criterio es la correspondencia con él
        maestro_context = (
            f"\n\nMAESTRO de Syngenta (descripciones homogéneas del CRM, {len(maestro_syngenta)} productos):\n"
            f"{json.dumps(sorted(set(maestro_syngenta)), ensure_ascii=False)}"
        )

    aprendizajes_ctx = ""
    if aprendizajes_texto:
        aprendizajes_ctx = (
            f"\n\nAprendizajes previos (correcciones aplicadas en otros expedientes — "
            f"tenelos en cuenta):\n{aprendizajes_texto}"
        )

    def clasificar(batch):
        mapa: Dict[str, Dict] = {}
        contexto = f"{maestro_context}{aprendizajes_ctx}".replace("{", "{{").replace("}", "}}")
        try:
            hechos = _tanda_por_id(SYSTEM_SYNGENTA, "Decidí si cada uno pertenece a la cartera de Syngenta "
                                                    "({n} productos):" + contexto, batch)
            for p in batch:
                item = hechos.get(p) or {"justificacion": _SIN_RESPUESTA}
                mapa[p] = {"syngenta": item.get("syngenta", "REVISAR"), "maestro": item.get("maestro"),
                           "otra_marca": item.get("otra_marca"),
                           "justificacion": item.get("justificacion", "")}
        except Exception as e:
            print(f"[CLASIFICADOR] Etapa2 (Syngenta): una tanda de {len(batch)} fallo "
                  f"({type(e).__name__}: {e}). Productos quedan en REVISAR.")
            for p in batch:
                mapa[p] = {
                    "syngenta": "REVISAR",
                    "justificacion": f"Error en clasificación Syngenta — {type(e).__name__}: "
                                     f"{str(e)[:100]}",
                }
        return mapa

    return {p: v for tanda in _por_tandas(clasificar, productos_agro, batch_size, "IA buscando los productos Syngenta")
            for p, v in tanda.items()}


# ─── Orquestador público (firma sin cambios para no romper paso2_service) ──────

def _con_marca_syngenta(productos: List[str], maestro: List[str] = None) -> List[str]:
    """Productos cuyo nombre contiene una marca del maestro Syngenta (palabra completa)."""
    if not productos or not maestro:
        return []
    from ..services.marcas import compilar_marcas, contiene_marca
    marcas = set()
    for nombre in maestro:
        s = str(nombre or "").strip().upper()
        if s:
            marcas.add(s)
            primera = s.split()[0]
            if len(primera) > 2 and primera.isalpha():
                marcas.add(primera)
    marcas -= {"PRODUCTO", "ARTICULO", "ITEM", "DESC", "VARIOS", "OTROS"}
    patron = compilar_marcas(marcas)
    return [p for p in productos if p and contiene_marca(p, patron)]


def clasificar_productos(productos: List[str], maestro_syngenta: List[str] = None,
                         aprendizajes_texto: str = "", contexto: Dict[str, Dict] = None) -> List[Dict]:
    """
    Clasifica una lista de productos en dos etapas:
      1. agroquímico SI/NO sobre TODOS los productos
      2. Syngenta SI/NO SOLO sobre los que dieron agroquímico=SI

    Para los no-agroquímicos, syngenta se fuerza a "NO" y se conserva la
    justificación de la etapa 1 ("es semilla", "es lubricante", etc.).

    Devuelve la MISMA estructura que antes — la app muestra todo igual:
    [{producto, agroquimico, syngenta, justificacion}, ...]
    """
    if not productos:
        return []

    # Etapa 1: ¿agroquímico?
    etapa1 = _clasificar_agroquimicos(productos, contexto=contexto)

    # Etapa 2: los agroquímicos, y también los que la etapa 1 dio NO pero nombran una marca del maestro
    # Syngenta (ej. "ALFALFA ... CON CRUISER"): la etapa 2, con el maestro completo, decide si de verdad
    # son un producto Syngenta. Así un error de la etapa 1 no hace perder una venta Syngenta, y una semilla
    # peleteada no pasa a ser Syngenta solo por nombrar al curasemilla.
    # Las semillas no van: a veces la IA contestaba SI por la marca del curasemilla, en toda una tanda,
    # o porque no conocía la variedad.
    from ..services.marcas import es_semilla, es_semilla_por_nombre
    for r in etapa1:
        if r.get("agroquimico") in ("SI", "REVISAR") and es_semilla_por_nombre(r["producto"]):
            r.update(agroquimico="NO", justificacion="Es una semilla: no es agroquímico")
    productos_agro = [r["producto"] for r in etapa1 if r.get("agroquimico") == "SI"]
    con_marca = _con_marca_syngenta([r["producto"] for r in etapa1
                                     if r.get("agroquimico") == "NO" and r.get("concepto") is not True
                                     and not es_semilla(r["producto"], r.get("justificacion"))],
                                    maestro_syngenta)
    mapa_syngenta = _clasificar_syngenta(productos_agro + con_marca, maestro_syngenta,
                                          aprendizajes_texto=aprendizajes_texto)
    # Un agroquímico que nombra una marca de la DH solo puede ser NO si también nombra una marca ajena
    # (un pack con Biofilm). Si no hay ninguna, la IA lo descartó por el principio activo que recordaba.
    for p in _con_marca_syngenta(productos_agro, maestro_syngenta):
        m = mapa_syngenta.get(p) or {}
        if m.get("syngenta") == "NO" and not str(m.get("otra_marca") or "").strip():
            m.update(syngenta="SI", justificacion="Nombra una marca de la DH y ninguna otra marca comercial")
    # Lo mismo con dos letras cambiadas de lugar ("MEGAFLO" por "MEGAFOL")
    from ..services.marcas import es_la_misma_mal_escrita, marca_con_letras_cambiadas
    for p in productos_agro:
        m = mapa_syngenta.get(p) or {}
        if m.get("syngenta") == "NO":
            propio = marca_con_letras_cambiadas(p, maestro_syngenta)
            otra = str(m.get("otra_marca") or "").strip()
            if propio and (not otra or es_la_misma_mal_escrita(otra, propio)):
                m.update(syngenta="SI", maestro=propio, justificacion=f"Es {propio} de la DH, con dos letras cambiadas de lugar")
    # Y al revés: solo puede ser SI con un producto de la DH que lo respalde. Primero, que exista uno...
    from ..services.marcas import match_maestro, misma_formulacion, nombra_marca_de, solo_otra_version
    en_dh = {" ".join(str(x).upper().split()) for x in maestro_syngenta or []}
    if en_dh:
        for p, m in mapa_syngenta.items():
            if m.get("syngenta") != "SI" or "SYNG" in str(p).upper():
                continue
            if " ".join(str(m.get("maestro") or "").upper().split()) not in en_dh:
                propio = match_maestro([p], maestro_syngenta).get(p)
                if propio:
                    m["maestro"] = propio["producto_maestro"]
                else:
                    m.update(syngenta="NO", maestro=None, justificacion="No corresponde a ningún producto de la DH")
                    continue
            # ... y que sea el mismo: otra concentración ("203 HC" / "420 HC") u otra versión es otro producto
            marca = str(m["maestro"]).upper().split()[0]
            iguales = [x for x in en_dh if x.split()[0] == marca and misma_formulacion(p, x)]
            motivo = ("tiene otra concentración" if not iguales else
                      "la DH solo tiene otra versión de esa marca"
                      if solo_otra_version(p, m["maestro"], maestro_syngenta) else None)
            if motivo:
                m.update(syngenta="NO", a_confirmar=m["maestro"], maestro=None,
                         justificacion=f"Se parece a {m['maestro']} de la DH, pero {motivo}"[:160])
    # ... y que el nombre incluya su marca ("ACEITE MSO MAX" no es "DASH MSO MAX").
    for p, m in mapa_syngenta.items():
        if m.get("syngenta") == "SI" and m.get("maestro") and "SYNG" not in str(p).upper() \
                and not nombra_marca_de(p, m["maestro"]):
            m.update(syngenta="NO", a_confirmar=m["maestro"], maestro=None,
                     justificacion=f"Se parece a {m['maestro']} de la DH, pero no nombra la marca")
    for r in etapa1:
        if r.get("producto") in con_marca and mapa_syngenta.get(r["producto"], {}).get("syngenta") == "SI":
            r["agroquimico"] = "SI"     # producto Syngenta del maestro: es agroquímico

    # Mezclar y devolver con la estructura clásica
    from ..services.marcas import NOTA_NO_AGROQUIMICO, NOTA_NO_SYNGENTA, es_agro_no_syngenta, es_no_agroquimico
    resultados: List[Dict] = []
    for r in etapa1:
        nombre = r.get("producto")
        agro = r.get("agroquimico", "REVISAR")
        if r.get("concepto") is not True and es_agro_no_syngenta(nombre):
            resultados.append({"producto": nombre, "agroquimico": "SI", "syngenta": "NO",
                               "justificacion": NOTA_NO_SYNGENTA})
            continue
        if r.get("concepto") is not True and es_no_agroquimico(nombre):
            resultados.append({"producto": nombre, "agroquimico": "NO", "syngenta": "NO",
                               "justificacion": NOTA_NO_AGROQUIMICO})
            continue
        if agro == "SI":
            syng = mapa_syngenta.get(nombre, {})
            resultados.append({
                "producto": nombre,
                "agroquimico": "SI",
                "syngenta": syng.get("syngenta", "REVISAR"),
                "maestro": syng.get("maestro") if syng.get("syngenta") == "SI" else None,
                "a_confirmar": syng.get("a_confirmar"),
                "sin_identificar": r.get("sin_identificar") is True and syng.get("syngenta") != "SI",
                # Para agroquímicos la justificación que importa es la de Syngenta
                "justificacion": syng.get("justificacion") or r.get("justificacion", ""),
            })
        elif agro == "NO":
            resultados.append({
                "producto": nombre,
                "agroquimico": "NO",
                "syngenta": "NO",   # no-agroquímico → no puede ser Syngenta
                # True = ajuste financiero/contable, no mercadería (lo excluye el Análisis Producto Ventas)
                "concepto": r.get("concepto") is True,
                "sin_identificar": r.get("sin_identificar") is True,
                "justificacion": r.get("justificacion", ""),
            })
        else:   # REVISAR
            resultados.append({
                "producto": nombre,
                "agroquimico": "REVISAR",
                "syngenta": "REVISAR",
                "justificacion": r.get("justificacion", "Revisar manualmente"),
            })

    return resultados
