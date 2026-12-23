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
  - Maquinaria, repuestos, herramientas, bolsas silo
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
    "justificacion": "breve explicación (máx 100 chars)"
  },
  ...
]
"""


# ─── Etapa 2: ¿es Syngenta? (solo agroquímicos) ────────────────────────────────

SYSTEM_SYNGENTA = """Eres un experto en la cartera comercial de Syngenta Argentina.

Todos los productos que recibís YA son agroquímicos. Tu única tarea es decidir
si pertenecen a la cartera de Syngenta.

Marcas y productos de Syngenta (lista no exhaustiva — incluye históricas y
modernas que actualmente comercializa Syngenta Argentina):

Herbicidas: Gramoxone, Touchdown (Sulfosato Touchdown), Dual Gold, Callisto,
Lumax, Camix, Halex GT, Axial, Axial Plus, Acuron (Acuron Uno), Boxer,
Reflex, Sequence, Peak, Lambolt, Nuvoxl, Traspect, Voleris, Spirit,
Pack Gold, Trophy, Adengo, Banvel, Gesaprim, Gesagard, Bicep,
Atrazina Syngenta, Flontus, Eforia, Borja, Enelan, Festio, Chikara,
Clearsol, Carexo.

Fungicidas: Amistar, Amistar Top, Priori, Priori Xtra, Quadris, Tilt,
Bravo, Cherokee, Score, Daconil, Folicur (cuando es Syngenta), Elatus,
Elatus Ace, Mazen, Mazen Ace, Miravis, Miravis Duo, Miravis Top,
Miravis Neo, Vibrance, Vibrance Gold, Vibrance Integral, Vesdua,
Vesdua P, Helios, Helios Max, Artea, Bontima, Revus.

Insecticidas: Actara, Engeo, Engeo Pleno, Karate, Karate Zeon, Ampligo,
Voliam, Voliam Flexi, Voliam Targo, Force, Match, Polo, Plenum, Curyom,
Goten, Proclaim, Demand, Atabron, Lannate (cuando Syngenta).

Curasemillas (seed treatments): Maxim, Maxim XL, Maxim Quattro, Maxim Evolution,
CruiserMaxx, Cruiser, Vibrance Gold, Vibrance Integral, Apron, Apron XL,
Apron Maxx, Dividend, Force CS.

Bioestimulantes y nutricionales (Valagro, adquirida por Syngenta en 2020):
Megafol, Viva, Sweet, Maxifruit, Brexil, Erger, Kendal, YieldOn,
Talete, Kiem, Top Set, Sumitec.

Otros: Rainbow (cuando es Syngenta), Heliosulf, Inscalis.

Productos detectados en distribuidores argentinos 2025: Bice Pack, Verdavis, Prime+ / Prime Plus,
Virantra, Topas, Nogred, Tekarium, Norbiza Extra, Oderis, Perdure, Zavobia, Onduty Plus, Imatron,
Dash MSO Max.

Regla práctica: Si el nombre contiene una de las marcas listadas como
subcadena (case-insensitive), es Syngenta. Ej: "AXIAL PLUS 4X5 L ARA" → SI.
"VIBRANCE GOLD 1000L ARA" → SI. "VOLERIS X 20 LTS" → SI.

CRITERIO DE O&G (manda sobre la regla práctica):
- Syngenta = SI solo si el producto corresponde a un producto del MAESTRO de Syngenta (descripciones
  homogéneas del CRM, la lista que te paso), en cualquier presentación o envase. Es lo que después se
  cruza contra el CRM.
- Decidí por el NOMBRE COMERCIAL, nunca por el principio activo: lo que recuerdes de la composición de un
  producto puede estar mal y no es motivo para decir NO. Si la descripción trae el principio activo y la
  marca, manda la marca: el principio activo no es "otra marca", aunque no coincida con el que vos recordás.
  Ej: "DICLOSULAN - NOGRED X 0.5 KG." corresponde a "NOGRED 5 KG ARA" → SI.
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
    "Clasificalos de nuevo:")


_SIN_RESPUESTA = "La IA no devolvió este producto: revisarlo a mano"


def _clasificar_agroquimicos(productos: List[str], batch_size: int = 50,
                             contexto: Dict[str, Dict] = None) -> List[Dict]:
    """Etapa 1: clasifica cada producto como agroquímico SI/NO. contexto: lo que se sabe de cada
    producto por la facturación ({producto: {"rubro_erp", "se_vende_en_fracciones"}})."""
    resultados = []
    for i in range(0, len(productos), batch_size):
        batch = productos[i: i + batch_size]
        try:
            hechos = _tanda_por_id(SYSTEM_AGROQUIMICO, "Clasificá los siguientes {n} productos:", batch, contexto)
            dudosos = [p for p in batch if hechos.get(p, {}).get("maquina") is True
                       and (contexto or {}).get(p, {}).get("se_vende_en_fracciones")]
            if dudosos:
                hechos.update(_tanda_por_id(SYSTEM_AGROQUIMICO, _REPREGUNTA_MAQUINA, dudosos, contexto))
            resultados.extend({**hechos[p], "producto": p} if p in hechos else
                              {"producto": p, "agroquimico": "REVISAR", "justificacion": _SIN_RESPUESTA}
                              for p in batch)
        except Exception as e:
            print(f"[CLASIFICADOR] Etapa1 batch {i}-{i+len(batch)} fallo "
                  f"({type(e).__name__}: {e}). Productos quedan en REVISAR.")
            for p in batch:
                resultados.append({
                    "producto": p,
                    "agroquimico": "REVISAR",
                    "justificacion": f"Error en clasificación automática — {type(e).__name__}: "
                                     f"{str(e)[:100]}",
                })
    return resultados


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

    mapa: Dict[str, Dict] = {}
    for i in range(0, len(productos_agro), batch_size):
        batch = productos_agro[i: i + batch_size]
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
            print(f"[CLASIFICADOR] Etapa2 (Syngenta) batch {i}-{i+len(batch)} fallo "
                  f"({type(e).__name__}: {e}). Productos quedan en REVISAR.")
            for p in batch:
                mapa[p] = {
                    "syngenta": "REVISAR",
                    "justificacion": f"Error en clasificación Syngenta — {type(e).__name__}: "
                                     f"{str(e)[:100]}",
                }
    return mapa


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
    productos_agro = [r["producto"] for r in etapa1 if r.get("agroquimico") == "SI"]
    con_marca = _con_marca_syngenta([r["producto"] for r in etapa1
                                     if r.get("agroquimico") == "NO" and r.get("concepto") is not True],
                                    maestro_syngenta)
    mapa_syngenta = _clasificar_syngenta(productos_agro + con_marca, maestro_syngenta,
                                          aprendizajes_texto=aprendizajes_texto)
    # Un agroquímico que nombra una marca de la DH solo puede ser NO si también nombra una marca ajena
    # (un pack con Biofilm). Si no hay ninguna, la IA lo descartó por el principio activo que recordaba.
    for p in _con_marca_syngenta(productos_agro, maestro_syngenta):
        m = mapa_syngenta.get(p) or {}
        if m.get("syngenta") == "NO" and not str(m.get("otra_marca") or "").strip():
            m.update(syngenta="SI", justificacion="Nombra una marca de la DH y ninguna otra marca comercial")
    # Y al revés: solo puede ser SI si el nombre incluye la marca del producto de la DH que le asignó
    # ("ACEITE MSO MAX" no es "DASH MSO MAX").
    from ..services.marcas import nombra_marca_de
    for p, m in mapa_syngenta.items():
        if m.get("syngenta") == "SI" and m.get("maestro") and "SYNG" not in str(p).upper() \
                and not nombra_marca_de(p, m["maestro"]):
            m.update(syngenta="NO", a_confirmar=m["maestro"], maestro=None,
                     justificacion=f"Se parece a {m['maestro']} de la DH, pero no nombra la marca")
    for r in etapa1:
        if r.get("producto") in con_marca and mapa_syngenta.get(r["producto"], {}).get("syngenta") == "SI":
            r["agroquimico"] = "SI"     # producto Syngenta del maestro: es agroquímico

    # Mezclar y devolver con la estructura clásica
    from ..services.marcas import NOTA_NO_SYNGENTA, es_agro_no_syngenta
    resultados: List[Dict] = []
    for r in etapa1:
        nombre = r.get("producto")
        agro = r.get("agroquimico", "REVISAR")
        if r.get("concepto") is not True and es_agro_no_syngenta(nombre):
            resultados.append({"producto": nombre, "agroquimico": "SI", "syngenta": "NO",
                               "justificacion": NOTA_NO_SYNGENTA})
            continue
        if agro == "SI":
            syng = mapa_syngenta.get(nombre, {})
            resultados.append({
                "producto": nombre,
                "agroquimico": "SI",
                "syngenta": syng.get("syngenta", "REVISAR"),
                "maestro": syng.get("maestro") if syng.get("syngenta") == "SI" else None,
                "a_confirmar": syng.get("a_confirmar"),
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
