"""Pre-filtro de higiene previo al análisis con IA.

Su única responsabilidad es:
1) Descartar avisos que claramente NO son un llamado nuevo (circulares, prórrogas,
   adjudicaciones, anulaciones, fe de erratas).
2) En portales generalistas (BAC, PBAC, COMPR.AR, boletines), filtrar obvia mercadería
   diaria (medicamentos, libros, alimentos, repuestos) y exigir al menos una señal amplia
   de potencial obra para no desperdiciar cuota de IA.
3) En portales exclusivos de obra pública (Minfra, BA Obras, Vialidad, AUSA, CONTRAT.AR, etc.),
   NO descartar por palabras clave: toda licitación vigente pasa directo a la IA.
"""

from __future__ import annotations

import re

_RX_CIRCULAR = re.compile(
    r"(?:^\s*circular\b|\bcircular(?:es)?\s+(?:con\s+consulta|sin\s+consulta|aclaratoria|modificatoria|"
    r"informativa|sobre|n[°ºo.]|\d+)|texto\s+de\s+la\s+circular)",
    re.IGNORECASE | re.MULTILINE,
)

_RX_PRORROGA_LLAMADO = re.compile(
    r"(?:^\s*pr[oó]rroga\s*$|^\s*pr[oó]rroga\b(?!\s+contractual)|"
    r"\bpr[oó]rroga\s+(?:de\s+(?:apertura|recepci[oó]n|fecha|licitaci[oó]n|llamado|ofertas|plazo\s+de)|n[°ºo.])|"
    r"\bse\s+prorroga\b|\bpostergaci[oó]n\s+de\s+(?:apertura|fecha|llamado)|^\s*postergaci[oó]n\b)",
    re.IGNORECASE | re.MULTILINE,
)

_RX_PRORROGA_CONTRACTUAL = re.compile(
    r"\b(?:(?:con|sin)\s+)?(?:opci[oó]n\s+a|posibilidad\s+de)\s+pr[oó]rroga\b",
    re.IGNORECASE,
)

_RX_NO_LLAMADO = re.compile(
    r"(?:\badjudicaci[oó]n\b|\bpreadjudicaci[oó]n\b|\bacta\s+de\s+apertura\b|"
    r"\banulaci[oó]n\b|^\s*anulada\b|\bdeja(?:se|r)?\s+sin\s+efecto\b|"
    r"\bdeclarar?\s+desiert[ao]\b|\bdesiert[ao]\b|\bfracasad[ao]\b|"
    r"\bfe\s+de\s+erratas\b|^\s*(?:subasta|remate)\b|"
    r"\bcobertura\s+de(?:l)?\s+cargo\b|\bconcurso\s+(?:cerrado|de\s+antecedentes)\b)",
    re.IGNORECASE | re.MULTILINE,
)

_RX_SUMINISTRO_OBVIO = re.compile(
    r"\b("
    # Salud / farmacia / insumos clínicos
    r"medicamentos?|f[aá]rmacos?|farmacia|reactivos?|suturas?|pr[oó]tesis|cat[eé]ter(?:es)?|"
    r"jeringas?|gasas?|descartables?\s+m[eé]dicos?|abastecimiento\s+\d+\s+meses|"
    r"oxigenoterapia|ambulancias?|residuos\s+patog[eé]nicos|biom[eé]dicos?|"
    r"esterilizaci[oó]n\s+de\s+instrumental|resectoscopio|endoscopio|tom[oó]grafo|resonador|"
    r"hemograma|hemo\s*filtraci[oó]n|anestesia|terapia\s+ocupacional|lentes\s+a[eé]reos|"
    # Alimentos / agua envasada / limpieza / oficina
    r"alimentos?|v[ií]veres|raciones|viandas|comedor|sae\s+comedor|"
    r"bidones?\s+de\s+agua|botellones?\s+de\s+agua|dispenser\s+de\s+agua|"
    r"libros?\s+(?:escolares|de\s+ilustraci[oó]n)|gu[ií]as\s+de\s+orientaci[oó]n\s+docente|"
    r"resmas|t[oó]ner|cartuchos\s+de\s+tinta|art[ií]culos\s+de\s+librer[ií]a|"
    r"indumentaria|uniformes?|calzado\s+de\s+trabajo|banderas\s+de\s+ceremonia|"
    # Vehículos / repuestos sueltos
    r"reparaci[oó]n\s+(?:de\s+)?(?:camioneta|veh[ií]culo|autom[oó]vil|ford|toyota|chevrolet|renault)|"
    r"repuestos?\s+para\s+(?:ford|camioneta|veh[ií]culo|tractor|maquinaria)|"
    r"cubiertas\s+del\s+tractor|neum[aá]ticos|"
    # Servicios no constructivos inequívocos
    r"p[oó]liza\s+de\s+seguro|seguro\s+automotor|seguro\s+responsabilidad\s+civil|"
    r"licencias?\s+(?:perpetuas|de\s+software)|storage\s+hitachi|software\s+de\s+gesti[oó]n|"
    r"equipamiento\s+inform[aá]tico|equipos?\s+y\s+accesorios-\s*lnc|"
    r"auditor[ií]a\s+de\s+medios|vigilancia|seguridad\s+privada|"
    r"recarga\s+(?:y\s+prueba\s+hidr[aá]ulica\s+)?de\s+matafuegos|"
    r"desinfecci[oó]n|control\s+de\s+plagas|limpieza\s+y\s+desinfecci[oó]n|"
    r"alquiler\s+de\s+(?:fotocopiadoras?|contenedores?\s+(?:refrigerados?|higi[eé]nicos?)|cocheras?)"
    r")\b",
    re.IGNORECASE,
)

_RX_SENAL_OBRA_AMPLIA = re.compile(
    r"(?:(?<!papel )\bobra[s]?(?!\s+(?:social|m[eé]dic|en\s+(?:el\b|la\b|autos|fojas|poder)))|"
    r"construc|edific|arquitec|puesta\s+en\s+valor|restaurac|"
    r"remodelac|refacc|readecuac|adecuac|ampliac|relocaliz|demolic|"
    r"cubiert|techo|terraza|impermeabil|fachada|mampost|alba[nñ]il|hormig|losa|"
    r"paviment|repaviment|asfalt|bacheo|calzada|vial|ruta|autov|autopist|camino|"
    r"puente|paso\s+bajo\s+nivel|paso\s+a\s+nivel|rotonda|cord[oó]n\s+cuneta|vereda|"
    r"plaza|parque|espacio\s+verde|centro\s+comercial|urbaniz|polideport|gimnasio|"
    r"cesac|caps|galp[oó]n|hangar|muelle|dragado|portuar|d[aá]rsena|"
    r"pista|aeropuer|hidr[aá]ul|pluvial|conducto|sumidero|entubam|presa|canal|arroyo|"
    r"defensa|muro\s+de\s+contenci[oó]n|cloac|colector|acueduct|red\s+de\s+agua|agua\s+potable|"
    r"planta\s+depuradora|planta\s+potabilizadora|estaci[oó]n\s+de\s+bombeo|gasoduct|"
    r"sanitari|termomec|"
    r"el[eé]ctric|subestac|alta\s+tensi[oó]n|media\s+tensi[oó]n|parque\s+solar|fotovoltaic|"
    r"alumbrado|lum[ií]nic|ley\s*13\.?064|ley\s*6\.?021)",
    re.IGNORECASE,
)

_RX_OBRA_EXPLICITA_EN_OBJETO = re.compile(
    r"\b(?:obra\s+(?:p[uú]blica|civil|vial|hidr[aá]ulica|de\s+arquitectura)|"
    r"construcci[oó]n|remodelaci[oó]n|refacci[oó]n|puesta\s+en\s+valor|restauraci[oó]n|"
    r"pavimentaci[oó]n|repavimentaci[oó]n|autov[ií]a|autopista|conducto\s+pluvial|desag[uü]e\s+pluvial)\b",
    re.IGNORECASE,
)


def es_circular_o_no_llamado(titulo_o_encabezado: str) -> bool:
    """True si el aviso es una circular, prórroga, adjudicación, anulación o fe de erratas."""
    cabecera = (titulo_o_encabezado or "")[:240]
    if not cabecera.strip():
        return False
    cabecera_sin_contractual = _RX_PRORROGA_CONTRACTUAL.sub("", cabecera)
    return bool(
        _RX_CIRCULAR.search(cabecera)
        or _RX_PRORROGA_LLAMADO.search(cabecera_sin_contractual)
        or _RX_NO_LLAMADO.search(cabecera)
    )


def es_candidato_para_ia(
    objeto: str,
    organismo: str = "",
    texto_completo: str = "",
    es_portal_obra: bool = False,
) -> bool:
    """Pre-filtro de higiene. En portales exclusivos de obra solo descarta no-llamados."""
    obj = (objeto or "").strip()
    cuerpo = (texto_completo or "").strip()
    if not obj and not cuerpo:
        return False

    if es_circular_o_no_llamado(obj):
        return False
    # Si el texto original trae en sus primeras líneas un encabezado tipo "Prórroga" o "Anulación"
    if cuerpo:
        primeras_lineas = "\n".join(cuerpo.splitlines()[:4])
        if es_circular_o_no_llamado(primeras_lineas):
            return False

    if es_portal_obra:
        return True

    if _RX_SUMINISTRO_OBVIO.search(obj) and not _RX_OBRA_EXPLICITA_EN_OBJETO.search(obj):
        return False

    muestra = f"{obj} {cuerpo[:1200]}"
    return bool(_RX_SENAL_OBRA_AMPLIA.search(muestra))
