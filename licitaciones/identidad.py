"""Motor de identidad canónica y deduplicación definitiva de licitaciones.

Evita que la misma licitación vuelva a enviarse por salir en varias ediciones
del Boletín Oficial o en distintos portales (ej. Minfra + Sistemas GBA + BOPBA,
o AGP + BORA, o BAC + BOCBA), eligiendo y enriqueciendo siempre la mejor versión.
"""

from __future__ import annotations

import re
import unicodedata
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .modelo import Licitacion

_NO_INFORMADO_VALS = {
    "",
    "no informado en la web",
    "no informado",
    "no publicado",
    "no especificado",
    "ver pliego en bora",
    "s/d",
    "-",
}

_PREFIJOS_FUENTE = re.compile(
    r"^(?:BOPBA|BOCBA|BORA|GBA|PBA|GCBA|Naci[oó]n|CONTRAT\.AR)\s*-\s*",
    re.IGNORECASE,
)

_STOPWORDS_OBJETO = {
    "por", "dias", "dia", "objeto", "motivo", "llamado", "llamase", "llama",
    "licitacion", "publica", "privada", "nacional", "internacional", "abreviada",
    "contratacion", "directa", "ejecucion", "tareas", "trabajos", "trabajo",
    "obra", "obras", "para", "con", "sin", "del", "las", "los", "una", "uno",
    "segun", "pliego", "bases", "condiciones", "anexo", "secretaria",
    "ministerio", "direccion", "subsecretaria", "municipalidad", "partido",
    "provincia", "buenos", "aires", "apertura", "presupuesto", "oficial",
    "total", "fecha", "hora", "horas", "hs", "destino", "nro", "numero",
    "expediente", "proceso", "compra", "presente", "marco", "resolucion",
    "disposicion", "decreto", "iva", "incluido", "pesos", "son", "sobre",
    "entre", "localidad", "localidades", "distintas", "distintos", "ciudad",
    "sector", "area", "integral", "general", "plan", "texto", "cta", "cte",
    "complementarias", "infraestructura", "publicas", "publicos", "servicios",
    "economia", "hacienda", "planeamiento", "urbano",
}

_MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9,
    "octubre": 10, "noviembre": 11, "diciembre": 12,
}

_RX_PROCESO = re.compile(
    r"\b(\d{1,5}-\d{3,5}-(?:LPU|LPR|CDI|CON|LPN|LPI|LA|LP|LIC)\d{2,4})\b",
    re.IGNORECASE,
)
_RX_EXP_GDE = re.compile(r"\bEX-(\d{4})-(\d{5,12})\b", re.IGNORECASE)
_RX_EXP_PBA = re.compile(r"\b(\d{1,5}-\d{5,9}-\d{4})\b")
_RX_LIC_NUM = re.compile(
    r"\b(Licitaci[oó]n\s+(?:P[uú]blica|Privada|Internacional|Nacional|Abreviada)|LPI|LPN|Concurso(?:\s+P[uú]blico|\s+Privado)?)"
    r"(?:\s+(?:Nacional|Internacional))?\s*(?:N[°ºo.]*)?\s*(\d{1,5})\s*/\s*(\d{2,4})\b",
    re.IGNORECASE,
)


def _sin_tildes(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()


def _normalizar(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _sin_tildes(texto).lower())


def _fecha_clave(texto: str) -> str:
    """Devuelve la fecha del texto como AAAA-MM-DD (o el texto normalizado si no se reconoce)."""
    t = _sin_tildes(texto).lower()
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.search(r"(\d{1,2})\D{0,4}\s+de\s+([a-z]+)\s+de\s+(\d{4})", t)
    if m and m.group(2) in _MESES:
        return f"{m.group(3)}-{_MESES[m.group(2)]:02d}-{int(m.group(1)):02d}"
    return _normalizar(texto)[:20]


def _es_dato_valido(valor: str) -> bool:
    return bool(valor and valor.strip().lower() not in _NO_INFORMADO_VALS)


def _tiene_presupuesto(lic: Licitacion) -> bool:
    return _es_dato_valido(lic.presupuesto_oficial) and bool(re.search(r"\d|[a-z]{4,}", lic.presupuesto_oficial, re.I))


def normalizar_entidad_raiz(organismo: str) -> str:
    """Reduce el nombre del organismo a una clave institucional raíz estable."""
    t = _sin_tildes(organismo).strip()
    while _PREFIJOS_FUENTE.match(t):
        t = _PREFIJOS_FUENTE.sub("", t, count=1).strip()
    t = re.sub(r"^\d+(?:\.\d+)*\s*-\s*", "", t).strip()
    # Cortar sub-reparticiones después de guión o paréntesis
    partes = [p.strip() for p in re.split(r"\s+-\s+", t) if p.strip()]
    base = partes[0] if partes else t
    low = re.sub(r"\s+", " ", base.lower()).strip(" .,-")

    if not low:
        return ""
    if "administracion general de puertos" in low or re.search(r"\bagp\b", low):
        return "agp"
    if "universidad nacional de la plata" in low or re.search(r"\bunlp\b|\bsedici\b", low):
        return "unlp"
    if "infraestructura y servicios publicos" in low or "infraestructura pba" in low:
        return "min_infraestructura_pba"
    if "autopistas urbanas" in low or re.search(r"\bausa\b", low):
        return "ausa"
    if "autopistas de buenos aires" in low or re.search(r"\baubasa\b", low):
        return "aubasa"
    if "vialidad de la provincia" in low or "direccion de vialidad" in low:
        return "vialidad_pba"
    if "banco de la provincia de buenos aires" in low or "banco provincia" in low:
        return "banco_provincia"
    if "agua y saneamientos argentinos" in low or re.search(r"\baysa\b", low):
        return "aysa"
    if "aguas bonaerenses" in low or re.search(r"\babsa\b", low):
        return "absa"
    if "opisu" in low or "integracion social y urbana" in low:
        return "opisu"

    m_mun = re.match(r"^(?:municipalidad|municipio|mun\.?)\s+de\s+(.+)$", low)
    if m_mun:
        loc = re.sub(r"[^a-z0-9]+", "_", m_mun.group(1)).strip("_")
        return f"mun_{loc}" if loc else ""

    norm = re.sub(r"[^a-z0-9]+", "_", low).strip("_")
    if norm in {"provincia_de_buenos_aires", "nacion", "gcba", "caba", "pba", "buenos_aires"}:
        return ""
    return norm


def _tipo_lic_corto(tipo_raw: str) -> str:
    t = _sin_tildes(tipo_raw).lower()
    if "internacional" in t or t == "lpi":
        return "lpi"
    if "privada" in t:
        return "lpr"
    if "concurso" in t:
        return "con"
    if "abreviada" in t:
        return "la"
    return "lp"


def extraer_claves_canonicas(lic: Licitacion) -> set[str]:
    """Extrae identificadores determinísticos (proceso, expediente, entidad+número/año)."""
    claves: set[str] = set()
    extras = " ".join(f"{k} {v}" for k, v in (lic.extra or {}).items())
    texto_busqueda = " ".join(
        p for p in (lic.codigo_proceso, lic.numero, lic.id_fuente, lic.objeto[:300], extras, lic.texto_original[:1500]) if p
    )

    for m in _RX_PROCESO.finditer(texto_busqueda):
        claves.add(f"proc:{m.group(1).lower()}")

    for m in _RX_EXP_GDE.finditer(texto_busqueda):
        claves.add(f"exp:ex-{m.group(1)}-{m.group(2).lstrip('0') or '0'}")

    for m in _RX_EXP_PBA.finditer(texto_busqueda):
        claves.add(f"exp:{m.group(1)}")

    entidad = normalizar_entidad_raiz(lic.organismo)
    if len(entidad) >= 4:
        for fuente_num in (lic.numero, lic.codigo_proceso, lic.objeto[:180]):
            if not fuente_num:
                continue
            m = _RX_LIC_NUM.search(fuente_num)
            if m:
                tipo = _tipo_lic_corto(m.group(1))
                num = m.group(2).lstrip("0") or "0"
                anio = m.group(3)
                if len(anio) == 2:
                    anio = f"20{anio}"
                claves.add(f"orgnum:{entidad}:{tipo}:{num}/{anio}")

    return claves


def _tokens_y_atributos(objeto: str) -> tuple[set[str], dict[str, set[str]]]:
    limpio = _sin_tildes(objeto).lower()
    # Cortar colas administrativas comunes antes de tokenizar
    limpio = re.sub(r"\b(?:presupuesto\s+oficial|fecha\s+(?:y\s+hora\s+)?de\s+apertura|valor\s+del\s+pliego)\b.*$", "", limpio)
    # Limpiar signos de dinero para no contar montos como identificadores
    limpio = re.sub(r"\$\s*[\d.,]+", " ", limpio)

    attrs: dict[str, set[str]] = {"etapa": set(), "lote": set(), "escuela": set(), "ruta": set(), "nums": set()}
    for m in re.finditer(r"\betapa\s*(?:n[o.]*\s*)?(\d+|[ivx]+)\b", limpio):
        attrs["etapa"].add(m.group(1))
    for m in re.finditer(r"\blote\s*(?:n[o.]*\s*)?(\d+)\b", limpio):
        attrs["lote"].add(m.group(1))
    for m in re.finditer(
        r"\b(?:escuela(?:\s+(?:primaria|secundaria|especial|tecnica|agraria))?|ep|ees|eest|eesa|primaria|secundaria|jirimm|jardin|cec|cfp)\s*(?:n[o.]*\s*)?(\d+)\b",
        limpio,
    ):
        attrs["escuela"].add(m.group(1))
    for m in re.finditer(r"\b(?:ruta(?:\s+(?:provincial|nacional))?|r\.?p\.?|r\.?n\.?)\s*(?:n[o.]*\s*)?(\d+)\b", limpio):
        attrs["ruta"].add(m.group(1))

    # Números distintivos cortos (excluyendo años 2020..2035 y fechas/horas)
    sin_fechas = re.sub(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", " ", limpio)
    sin_fechas = re.sub(r"\b\d{1,2}:\d{2}\b", " ", sin_fechas)
    for m in re.finditer(r"\b(\d{1,4})\b", sin_fechas):
        val = int(m.group(1))
        if not (2020 <= val <= 2035):
            attrs["nums"].add(m.group(1).lstrip("0") or "0")

    palabras = re.findall(r"[a-z]{3,}", limpio)
    tokens = {p for p in palabras if p not in _STOPWORDS_OBJETO}
    return tokens, attrs


def _tokens_compatibles(t_a: set[str], attr_a: dict[str, set[str]], t_b: set[str], attr_b: dict[str, set[str]]) -> bool:
    menor = min(len(t_a), len(t_b))
    if menor < 3:
        return False

    # Si ambos especifican etapa / lote / escuela / ruta y no coinciden, son obras distintas
    for campo in ("etapa", "lote", "escuela", "ruta"):
        sa, sb = attr_a[campo], attr_b[campo]
        if sa and sb and sa != sb:
            return False

    na, nb = attr_a["nums"], attr_b["nums"]
    if na and nb and not (na <= nb or nb <= na):
        return False

    inter = t_a & t_b
    if menor == 3:
        return len(inter) == 3

    union = len(t_a | t_b)
    solapamiento = len(inter) / menor
    jaccard = len(inter) / union
    return solapamiento >= 0.85 or jaccard >= 0.75


def misma_obra_por_tokens(a: Licitacion, b: Licitacion) -> bool:
    """Detecta la misma obra aunque cambien el texto introductorio, el formato o la fecha."""
    ent_a = normalizar_entidad_raiz(a.organismo)
    ent_b = normalizar_entidad_raiz(b.organismo)
    if ent_a.startswith("mun_") and ent_b.startswith("mun_") and ent_a != ent_b:
        return False

    t_a, attr_a = _tokens_y_atributos(a.objeto)
    t_b, attr_b = _tokens_y_atributos(b.objeto)
    if not _tokens_compatibles(t_a, attr_a, t_b, attr_b):
        return False

    # Si ambas informan fecha de apertura reconocida y difieren > 45 días, evitar colisión entre llamados anuales distintos
    fa, fb = _fecha_clave(a.apertura), _fecha_clave(b.apertura)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", fa) and re.match(r"^\d{4}-\d{2}-\d{2}$", fb):
        if fa[:4] != fb[:4]:
            return False
    return True


def son_la_misma(a: Licitacion, b: Licitacion) -> bool:
    """True si a y b representan el mismo llamado/obra."""
    claves_a = extraer_claves_canonicas(a)
    claves_b = extraer_claves_canonicas(b)
    if claves_a and claves_b and (claves_a & claves_b):
        return True
    return misma_obra_por_tokens(a, b)


def _puntaje_riqueza(lic: Licitacion) -> tuple[int, int, int, int, int]:
    """Mayor puntaje = versión más completa y confiable para mostrar al usuario."""
    es_portal_directo = 0 if lic.fuente.startswith("boletin_oficial_") else 1
    tiene_pres = 1 if _tiene_presupuesto(lic) else 0
    tiene_ap = 1 if _es_dato_valido(lic.apertura) else 0
    tiene_codigo = 1 if lic.codigo_proceso else 0
    tiene_pliego = 1 if _es_dato_valido(lic.valor_pliego) else 0
    return (es_portal_directo, tiene_pres, tiene_ap, tiene_codigo, tiene_pliego)


def _enriquecer_ganadora(ganadora: Licitacion, duplicada: Licitacion) -> None:
    """Completa campos faltantes en la versión elegida usando los datos de su duplicada."""
    if not _tiene_presupuesto(ganadora) and _tiene_presupuesto(duplicada):
        ganadora.presupuesto_oficial = duplicada.presupuesto_oficial
    if not _es_dato_valido(ganadora.apertura) and _es_dato_valido(duplicada.apertura):
        ganadora.apertura = duplicada.apertura
    if not _es_dato_valido(ganadora.valor_pliego) and _es_dato_valido(duplicada.valor_pliego):
        ganadora.valor_pliego = duplicada.valor_pliego
    if not _es_dato_valido(ganadora.recepcion_ofertas) and _es_dato_valido(duplicada.recepcion_ofertas):
        ganadora.recepcion_ofertas = duplicada.recepcion_ofertas
    if not ganadora.codigo_proceso and duplicada.codigo_proceso:
        ganadora.codigo_proceso = duplicada.codigo_proceso
    if not ganadora.texto_original and duplicada.texto_original:
        ganadora.texto_original = duplicada.texto_original
    if len(duplicada.objeto) > len(ganadora.objeto) + 15 and "boletin" not in duplicada.fuente:
        ganadora.objeto = duplicada.objeto


def deduplicar(
    candidatas: list[Licitacion],
    ya_vistas: list[Licitacion] | None = None,
    claves_historicas: set[str] | None = None,
) -> tuple[list[Licitacion], list[Licitacion]]:
    """Separa (únicas, duplicadas) usando identidad canónica + tokens distintivos.

    1) Descarta primero todo lo que ya fue enviado en lotes anteriores (`claves_historicas` o `ya_vistas`).
    2) Dentro del lote nuevo, ordena por riqueza de datos, conserva la mejor versión de cada obra
       y la enriquece con los campos informados por sus copias en otros portales/ediciones.
    """
    ya_vistas = ya_vistas or []
    claves_hist = claves_historicas or set()

    # Precomputar claves y tokens del histórico una sola vez para escalar bien
    hist_claves: set[str] = set(claves_hist)
    hist_comp = []
    for h in ya_vistas:
        hist_claves.update(extraer_claves_canonicas(h))
        hist_comp.append((h, normalizar_entidad_raiz(h.organismo), *_tokens_y_atributos(h.objeto)))

    unicas: list[Licitacion] = []
    unicas_meta: list[tuple[Licitacion, set[str], str, set[str], dict[str, set[str]]]] = []
    duplicadas: list[Licitacion] = []

    ordenadas = sorted(candidatas, key=_puntaje_riqueza, reverse=True)
    for lic in ordenadas:
        claves_lic = extraer_claves_canonicas(lic)
        # 1) Chequeo contra historial ya enviado
        if claves_lic and (claves_lic & hist_claves):
            duplicadas.append(lic)
            continue

        ent_l = normalizar_entidad_raiz(lic.organismo)
        t_l, attr_l = _tokens_y_atributos(lic.objeto)

        es_hist = False
        for h, ent_h, t_h, attr_h in hist_comp:
            if ent_l.startswith("mun_") and ent_h.startswith("mun_") and ent_l != ent_h:
                continue
            if _tokens_compatibles(t_l, attr_l, t_h, attr_h):
                fa, fb = _fecha_clave(lic.apertura), _fecha_clave(h.apertura)
                if not (
                    re.match(r"^\d{4}-\d{2}-\d{2}$", fa)
                    and re.match(r"^\d{4}-\d{2}-\d{2}$", fb)
                    and fa[:4] != fb[:4]
                ):
                    es_hist = True
                    break
        if es_hist:
            duplicadas.append(lic)
            continue

        # 2) Chequeo contra únicas ya aceptadas en este lote
        coincidencia: Licitacion | None = None
        for u, claves_u, ent_u, t_u, attr_u in unicas_meta:
            if claves_lic and claves_u and (claves_lic & claves_u):
                coincidencia = u
                claves_u.update(claves_lic)
                break
            if ent_l.startswith("mun_") and ent_u.startswith("mun_") and ent_l != ent_u:
                continue
            if _tokens_compatibles(t_l, attr_l, t_u, attr_u):
                fa, fb = _fecha_clave(lic.apertura), _fecha_clave(u.apertura)
                if not (
                    re.match(r"^\d{4}-\d{2}-\d{2}$", fa)
                    and re.match(r"^\d{4}-\d{2}-\d{2}$", fb)
                    and fa[:4] != fb[:4]
                ):
                    coincidencia = u
                    claves_u.update(claves_lic)
                    break

        if coincidencia is not None:
            _enriquecer_ganadora(coincidencia, lic)
            duplicadas.append(lic)
        else:
            unicas.append(lic)
            unicas_meta.append((lic, set(claves_lic), ent_l, t_l, attr_l))

    orden = {id(l): i for i, l in enumerate(candidatas)}
    unicas.sort(key=lambda l: orden[id(l)])
    return unicas, duplicadas
