"""Utilidades de montos y puente de compatibilidad hacia el nuevo pre-filtro e IA.

La clasificación temática definitiva ahora la realiza `licitaciones/analizador_ia.py`
mediante Gemini con esquema JSON estructurado, y el pre-filtro de higiene vive en
`licitaciones/prefiltro.py`. Aquí se mantienen las utilidades determinísticas de
extracción y validación de montos y la firma `es_de_obra_o_arquitectura` para compatibilidad.
"""

from __future__ import annotations

import re

from .prefiltro import es_candidato_para_ia


def es_de_obra_o_arquitectura(texto: str, organismo: str = "") -> bool:
    """Puente de compatibilidad hacia `es_candidato_para_ia`."""
    return es_candidato_para_ia(texto, organismo=organismo)


_MONTO = re.compile(r"(?:\$|USD|U\$S)\s*\d[\d.,]*", re.IGNORECASE)
_ETIQUETAS_MONTO = (
    ("presupuesto", re.compile(r"presupuesto", re.IGNORECASE)),
    ("pliego", re.compile(r"(?:valor|costo|precio|arancel)\s+(?:del?\s+)?(?:los?\s+)?(?:pliegos?|legajos?)|pliegos?\b", re.IGNORECASE)),
    ("garantia", re.compile(r"garant[ií]a", re.IGNORECASE)),
    ("otro", re.compile(r"sellado|tasa|canon|multa|anticipo", re.IGNORECASE)),
)


def extraer_montos_etiquetados(texto: str, ventana: int = 160) -> dict[str, str]:
    """Asigna cada monto del texto a la etiqueta que lo precede más de cerca.

    Evita confundir, por ejemplo, el 'Valor del pliego $359.089,78' con el presupuesto oficial:
    cada importe se atribuye a la última etiqueta (presupuesto / pliego / garantía) que aparece
    antes de él, sin cruzar el fin de la oración anterior que ya traía otro importe.
    Devuelve el primer monto encontrado de cada etiqueta, tal cual figura en el texto.
    """
    resultado: dict[str, str] = {}
    for m in _MONTO.finditer(texto):
        inicio = max(0, m.start() - ventana)
        contexto = texto[inicio:m.start()]
        previo = list(_MONTO.finditer(contexto))
        if previo:
            contexto = contexto[previo[-1].end():]
        mejor, pos = None, -1
        for nombre, patron in _ETIQUETAS_MONTO:
            for hallazgo in patron.finditer(contexto):
                if hallazgo.start() > pos:
                    mejor, pos = nombre, hallazgo.start()
        if mejor and mejor not in resultado:
            resultado[mejor] = re.sub(r"\s+", "", m.group(0)).rstrip(".,")
            if m.group(0).upper().startswith("USD"):
                resultado[mejor] = "USD " + resultado[mejor][3:]
    return resultado


def parsear_monto_pesos(texto: str) -> float | None:
    """Extrae el valor numérico en pesos (ARS) de una cadena de presupuesto o monto.

    Admite formatos comunes argentinos:
      '$ 114.778.350,00' -> 114778350.0
      '$2.504.026.390,89' -> 2504026390.89
      '$ 7638061962,000000' -> 7638061962.0
      'USD 930.000,00' -> 930000.0 * 1350 (aprox oficial/libre para referencia)
    """
    if not texto or "no informado" in texto.lower():
        return None

    es_usd = bool(re.search(r"\b(?:usd|u\$s|d[oó]lares)\b", texto, re.IGNORECASE))

    m = re.search(r"[\$]?\s*([\d]{1,3}(?:\.[\d]{3})+(?:,[\d]+)?|[\d]+(?:,[\d]+)?)", texto)
    if not m:
        return None

    num_str = m.group(1).replace(".", "").replace(",", ".")
    try:
        val = float(num_str)
        if es_usd:
            val *= 1350.0
        return val
    except ValueError:
        return None


def cumple_filtro_monto(
    presupuesto_str: str,
    monto_minimo_pesos: float = 0.0,
    descartar_si_no_informado: bool = False,
) -> bool:
    """Valida si la licitación cumple con la política de montos mínimos configurada."""
    if monto_minimo_pesos <= 0:
        return True

    monto = parsear_monto_pesos(presupuesto_str)
    if monto is None:
        return not descartar_si_no_informado

    return monto >= monto_minimo_pesos
