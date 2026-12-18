"""Analizador estructurado de licitaciones mediante Google Gemini API.

Reemplaza los filtros estáticos por palabras y las expresiones regulares frágiles
por lectura contextual con respuesta JSON estricta:
- Clasifica cada llamado según el perfil real de la empresa constructora.
- Extrae sin mutilaciones el organismo real, objeto limpio, número/código de proceso,
  presupuesto oficial (nunca confundido con valor del pliego) y fecha de apertura.
- Aplica guardas determinísticas anti-alucinación sobre montos y categorías.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from typing import Any

import requests

from .filtro import extraer_montos_etiquetados
from .modelo import NO_INFORMADO, Licitacion

_log = logging.getLogger(__name__)

VERSION_ANALIZADOR = "v1_2026_12_04"

CATEGORIAS_PERTINENTES = {
    "obra_arquitectura",
    "obra_vial",
    "obra_infraestructura",
    "espacio_publico_alumbrado",
}

CATEGORIAS_VALIDAS = CATEGORIAS_PERTINENTES | {
    "mantenimiento_o_refaccion_menor",
    "servicio_no_obra",
    "compra_o_alquiler",
    "circular_prorroga_o_adjudicacion",
}

_PROMPT_SISTEMA = """Sos un analista experto en licitaciones públicas de la República Argentina trabajando para una EMPRESA CONSTRUCTORA con alcance en TODA LA ARGENTINA y sin monto mínimo de obra.

Debés analizar un lote de avisos/licitaciones (cada uno identificado por su "idx") y devolver estrictamente un objeto JSON con la lista "resultados".

REGLAS DE CLASIFICACIÓN (elegí exactamente UNA categoría por ítem):

CATEGORÍAS QUE SÍ SIRVEN (es_pertinente = true):
1. "obra_arquitectura": Construcción de edificios nuevos, ampliaciones edilicias, remodelaciones integrales, restauraciones y puestas en valor de edificios completos o sectores relevantes (escuelas, hospitales, centros de salud/CAPS/CeSAC, universidades, oficinas públicas, bancos, galpones, hangares, terminales, polideportivos edificados).
2. "obra_vial": Obras viales, rutas, autopistas, autovías, pavimentación, repavimentación, bacheo de hormigón/asfáltico a escala de obra vial, cordón cuneta, puentes, pasos bajo nivel, rotondas, alteo/reconformado de caminos rurales de envergadura.
3. "obra_infraestructura": Obras hidráulicas, pluviales y sanitarias (conductos pluviales, desagües, presas, entubamientos, canalizaciones, muros de contención, redes de agua potable/cloacas, acueductos, plantas depuradoras/potabilizadoras, gasoductos), obras eléctricas de media/alta tensión o parques solares/fotovoltaicos, obras portuarias (muelles, dragado de mantenimiento de canales portuarios) y aeroportuarias (pistas, calles de rodaje).
4. "espacio_publico_alumbrado": Obras de espacio público y urbanización (construcción o puesta en valor de plazas, parques, veredas a escala urbana, paseos, centros comerciales a cielo abierto) y obras de alumbrado público o reconversión lumínica en vía pública que impliquen ejecución de obra/instalación (NO compra suelta de luminarias).

CATEGORÍAS QUE NO SIRVEN (es_pertinente = false):
5. "mantenimiento_o_refaccion_menor": Refacciones y mantenimientos chicos puntuales: pintura de oficinas/fachadas chicas, cambio/reparación de puertas o aberturas, adecuación de una cocina o baño aislado, reparaciones menores de Consejos Escolares ("contratación menor", filtración puntual, recambio de cielorraso de un salón, arreglo de ascensor/bomba/termotanque/split/grupo electrógeno), canchas deportivas menores o colocación de césped sintético, plazas caninas chicas.
6. "servicio_no_obra": Contrataciones de servicios, INCLUIDAS las contrataciones de "servicio de obra": servicio de mantenimiento edilicio preventivo/correctivo, limpieza y desobstrucción de redes cloacales/pluviales, operación y mantenimiento de estaciones de bombeo o plantas, corte de pasto/poda/riego, higiene/residuos, saneamiento ambiental/plagas, consultorías/estudios/prefactibilidades sin ejecución de obra, seguros, seguridad/vigilancia, software/nube/conectividad/storage.
7. "compra_o_alquiler": Adquisición, compra, provisión o suministro de bienes, materiales, equipamiento, luminarias, máquinas viales, vehículos, repuestos, mobiliario, indumentaria, alimentos, medicamentos/insumos médicos, o alquiler de maquinaria/camiones/contenedores (incluso si dice "para obra" o "con instalación" de un bien puntual).
8. "circular_prorroga_o_adjudicacion": Circulares (con/sin consulta, aclaratorias o modificatorias), prórrogas o postergaciones de apertura, fe de erratas, adjudicaciones, preadjudicaciones, actas de apertura o anulaciones.

REGLAS DE EXTRACCIÓN LIMPIA DE CAMPOS:
- "organismo_limpio": Nombre institucional claro, limpio y conciso del ente comitente REAL según todo el texto (ej. "Municipalidad de La Matanza", "Ministerio de Infraestructura PBA", "Mercado Regional de La Plata", "Consorcio de Gestión Puerto Coronel Rosales", "AGP - Administración General de Puertos"). NO arrastres el organismo del aviso vecino si en el texto figura el verdadero comitente; NO encadenes 3 sub-secretarías ni códigos numéricos internos si no aportan claridad.
- "numero_limpio": Número de licitación o expediente limpio (ej. "Licitación Pública N° 121/2026" o "1003-0018-LPU26").
- "codigo_proceso": Código único de proceso o expediente si aparece en el texto (ej. "1003-0018-LPU26", "EX-2026-24639939", "401-0049-LPU26"); cadena vacía "" si no hay.
- "objeto_limpio": Título limpio, completo y bien redactado de la obra. Quitar basura de boletín como "POR 2 DÍAS -", "del llamado: El presente Llamado a Licitación tiene por objeto...", "Mano de Obra para llevar la Contratación...", fechas o presupuestos pegados al final. Conservar intacto el sentido y ubicación/etapa de la obra.
- "presupuesto_oficial": SOLO el presupuesto oficial de la obra tal como figura en el texto (ej. "$600.000.000,00" o "USD 1.375.000 + IVA"; o en letras si el aviso lo expresa únicamente en letras). NUNCA inventar números, NUNCA confundir con el "Valor del pliego" ni con garantías de oferta. Si no se informa presupuesto oficial, devolver "".
- "valor_pliego": Valor del pliego si figura (ej. "$359.089,78" o "Sin cargo"), o "" si no figura.
- "apertura_limpia": Fecha y hora de apertura limpias (ej. "24/11/2026 10:00 hs"), o "" si no figura.
- "motivo": Justificación breve (máximo 15 palabras) en español."""

_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "resultados": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "idx": {"type": "INTEGER"},
                    "es_pertinente": {"type": "BOOLEAN"},
                    "categoria": {
                        "type": "STRING",
                        "enum": sorted(CATEGORIAS_VALIDAS),
                    },
                    "motivo": {"type": "STRING"},
                    "organismo_limpio": {"type": "STRING"},
                    "numero_limpio": {"type": "STRING"},
                    "codigo_proceso": {"type": "STRING"},
                    "objeto_limpio": {"type": "STRING"},
                    "presupuesto_oficial": {"type": "STRING"},
                    "valor_pliego": {"type": "STRING"},
                    "apertura_limpia": {"type": "STRING"},
                },
                "required": [
                    "idx",
                    "es_pertinente",
                    "categoria",
                    "motivo",
                    "organismo_limpio",
                    "numero_limpio",
                    "codigo_proceso",
                    "objeto_limpio",
                    "presupuesto_oficial",
                    "valor_pliego",
                    "apertura_limpia",
                ],
            },
        }
    },
    "required": ["resultados"],
}


class FaltaClaveIA(RuntimeError):
    """Falta la clave GEMINI_API_KEY en el entorno o .env."""


class ErrorAnalisisIA(RuntimeError):
    """Error comunicándose con la API de Gemini o validando su respuesta."""


def hash_contenido_lic(lic: Licitacion) -> str:
    """Huella determinística de entrada para cachear la respuesta de IA en SQLite."""
    payload = {
        "v": VERSION_ANALIZADOR,
        "fuente": lic.fuente,
        "obra": lic.es_fuente_exclusiva_obra,
        "org": lic.organismo,
        "num": lic.numero,
        "obj": lic.objeto,
        "pres": lic.presupuesto_oficial,
        "pliego": lic.valor_pliego,
        "ap": lic.apertura,
        "txt": (lic.texto_original or "")[:3200],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _presupuesto_es_fiel(presupuesto_ia: str, lic: Licitacion, valor_pliego_ia: str = "") -> bool:
    """Verifica que el presupuesto devuelto por la IA exista en el texto original y no sea el pliego."""
    p = (presupuesto_ia or "").strip()
    if not p or p.lower() == NO_INFORMADO.lower():
        return False

    origen = " ".join(
        x for x in (lic.presupuesto_oficial, lic.objeto, lic.texto_original, lic.valor_pliego) if x
    )
    origen_sin_sep = re.sub(r"[.\s]", "", origen).lower()

    # Caso 1: presupuesto con dígitos (ej. "$600.000.000,00" o "USD 1.375.000")
    m_num = re.search(r"[\d.,]{2,}", p)
    if m_num:
        solo_dig = re.sub(r"\D", "", m_num.group(0))
        if not solo_dig:
            return False
        muestra = solo_dig[: min(len(solo_dig), 6)]
        if len(solo_dig) >= 3 and muestra not in origen_sin_sep:
            # Probar solo parte entera antes de la coma
            parte_ent = m_num.group(0).split(",")[0]
            dig_ent = re.sub(r"\D", "", parte_ent)
            if not dig_ent or dig_ent[: min(len(dig_ent), 6)] not in origen_sin_sep:
                _log.warning("IA devolvió presupuesto no presente en origen (%s); descartado.", p)
                return False

        # Verificar que no haya copiado el valor del pliego sin que figure como presupuesto
        montos_det = extraer_montos_etiquetados(origen)
        pres_det = re.sub(r"\D", "", montos_det.get("presupuesto", ""))
        pliego_det = re.sub(r"\D", "", montos_det.get("pliego", ""))
        pliego_ia_dig = re.sub(r"\D", "", valor_pliego_ia or "")
        if pliego_ia_dig and solo_dig == pliego_ia_dig and solo_dig != pres_det:
            _log.warning("IA repitió valor del pliego (%s) como presupuesto; descartado.", p)
            return False
        if pliego_det and solo_dig == pliego_det and solo_dig != pres_det:
            _log.warning("Presupuesto IA (%s) coincide con pliego y no con etiqueta presupuesto; descartado.", p)
            return False
        return True

    # Caso 2: presupuesto expresado solo en letras
    palabras = [w for w in re.findall(r"[a-záéíóúñ]{4,}", p.lower())]
    if len(palabras) >= 2:
        coincidencias = sum(1 for w in palabras if w in origen.lower())
        return coincidencias >= max(2, len(palabras) // 2)
    return False


def aplicar_resultado_ia(lic: Licitacion, res: dict[str, Any]) -> tuple[bool, Licitacion]:
    """Aplica la clasificación y campos limpios de la IA sobre una copia de la licitación."""
    categoria = str(res.get("categoria") or "").strip()
    if categoria not in CATEGORIAS_VALIDAS:
        categoria = "obra_arquitectura" if res.get("es_pertinente") else "servicio_no_obra"
    es_pertinente = categoria in CATEGORIAS_PERTINENTES

    nueva = Licitacion.desde_dict(lic.a_dict())
    nueva.categoria_obra = categoria

    org_limpio = str(res.get("organismo_limpio") or "").strip()
    if org_limpio:
        nueva.organismo = org_limpio

    num_limpio = str(res.get("numero_limpio") or "").strip()
    if num_limpio:
        nueva.numero = num_limpio

    cod_proc = str(res.get("codigo_proceso") or "").strip()
    if cod_proc:
        nueva.codigo_proceso = cod_proc

    obj_limpio = str(res.get("objeto_limpio") or "").strip()
    if obj_limpio and len(obj_limpio) >= 8:
        nueva.objeto = obj_limpio

    pliego_ia = str(res.get("valor_pliego") or "").strip()
    if pliego_ia and pliego_ia.lower() not in ("no informado", "n/a", "-"):
        nueva.valor_pliego = pliego_ia

    pres_ia = str(res.get("presupuesto_oficial") or "").strip()
    if _presupuesto_es_fiel(pres_ia, lic, valor_pliego_ia=pliego_ia):
        nueva.presupuesto_oficial = pres_ia
    elif lic.presupuesto_oficial and lic.presupuesto_oficial != NO_INFORMADO:
        # Si ya venía de una API estructurada (ej. Vialidad/AUSA/Minfra/Puerto) pero IA devolvió vacío o erróneo
        # verificar que no sea el pliego antes de conservarlo
        if _presupuesto_es_fiel(lic.presupuesto_oficial, lic, valor_pliego_ia=pliego_ia):
            nueva.presupuesto_oficial = lic.presupuesto_oficial
        else:
            nueva.presupuesto_oficial = NO_INFORMADO
    else:
        nueva.presupuesto_oficial = NO_INFORMADO

    ap_ia = str(res.get("apertura_limpia") or "").strip()
    if ap_ia and ap_ia.lower() not in ("no informado", "n/a", "-"):
        nueva.apertura = ap_ia

    return es_pertinente, nueva


class AnalizadorIA:
    """Cliente REST para Google Gemini con esquema JSON estricto, lotes y reintentos."""

    def __init__(
        self,
        api_key: str | None = None,
        modelo_principal: str = "gemini-3.5-flash",
        modelo_respaldo: str = "gemini-3.5-flash-lite",
        tamano_lote: int = 6,
        pausa_entre_lotes: float = 2.0,
        timeout: int = 90,
    ) -> None:
        clave = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
        if not clave:
            raise FaltaClaveIA(
                "Falta GEMINI_API_KEY en el archivo .env (obtenela gratis en https://aistudio.google.com/apikey)."
            )
        self.api_key = clave
        self.modelo_principal = modelo_principal
        self.modelo_respaldo = modelo_respaldo
        self.tamano_lote = max(1, int(tamano_lote))
        self.pausa_entre_lotes = max(0.0, float(pausa_entre_lotes))
        self.timeout = timeout
        self._fallos_principal = 0

    def _endpoint(self, modelo: str) -> str:
        return f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"

    def _construir_payload(self, lote: list[Licitacion]) -> dict[str, Any]:
        items = []
        for idx, lic in enumerate(lote):
            items.append({
                "idx": idx,
                "fuente": lic.fuente,
                "es_portal_exclusivo_obra": lic.es_fuente_exclusiva_obra,
                "organismo_crudo": lic.organismo,
                "numero_crudo": lic.numero,
                "objeto_crudo": lic.objeto,
                "presupuesto_crudo": lic.presupuesto_oficial,
                "valor_pliego_crudo": lic.valor_pliego,
                "apertura_cruda": lic.apertura,
                "texto_original": (lic.texto_original or lic.objeto)[:3200],
            })
        contenido = (
            "Analizá y clasificá las siguientes licitaciones según las instrucciones del sistema:\n\n"
            + json.dumps(items, ensure_ascii=False)
        )
        return {
            "systemInstruction": {"parts": [{"text": _PROMPT_SISTEMA}]},
            "contents": [{"role": "user", "parts": [{"text": contenido}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
                "responseSchema": _RESPONSE_SCHEMA,
            },
        }

    def _llamar_modelo(self, modelo: str, payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
        url = self._endpoint(modelo)
        esperas = [6, 15]
        for intento in range(len(esperas) + 1):
            resp = requests.post(
                url,
                headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                json=payload,
                timeout=self.timeout,
            )
            if resp.status_code in (429, 503):
                if intento < len(esperas):
                    espera = esperas[intento]
                    _log.warning("Gemini (%s) devolvió HTTP %d; reintentando en %ds...", modelo, resp.status_code, espera)
                    time.sleep(espera)
                    continue
                raise requests.HTTPError(f"HTTP {resp.status_code}: {resp.text[:200]}", response=resp)

            if resp.status_code != 200:
                raise ErrorAnalisisIA(f"Error Gemini HTTP {resp.status_code} ({modelo}): {resp.text[:300]}")

            data = resp.json()
            candidatos = data.get("candidates") or []
            if not candidatos:
                raise ErrorAnalisisIA(f"Gemini ({modelo}) devolvió respuesta sin candidatos: {str(data)[:200]}")

            texto_json = candidatos[0]["content"]["parts"][0]["text"]
            parsed = json.loads(texto_json)
            lista = parsed.get("resultados")
            if not isinstance(lista, list):
                raise ErrorAnalisisIA("La respuesta JSON de Gemini no contiene la lista 'resultados'.")

            mapa: dict[int, dict[str, Any]] = {}
            for item in lista:
                if isinstance(item, dict) and isinstance(item.get("idx"), int):
                    mapa[item["idx"]] = item
            return mapa

        raise ErrorAnalisisIA(f"No se pudo completar llamada a Gemini ({modelo}).")

    def _analizar_lote(self, lote: list[Licitacion]) -> list[dict[str, Any]]:
        payload = self._construir_payload(lote)
        modelos = [self.modelo_principal]
        if self.modelo_respaldo and self.modelo_respaldo != self.modelo_principal:
            if self._fallos_principal >= 2:
                modelos = [self.modelo_respaldo, self.modelo_principal]
            else:
                modelos.append(self.modelo_respaldo)

        ultimo_error: Exception | None = None
        for modelo in modelos:
            try:
                mapa = self._llamar_modelo(modelo, payload)
                if len(mapa) == len(lote) and all(i in mapa for i in range(len(lote))):
                    return [mapa[i] for i in range(len(lote))]
                raise ErrorAnalisisIA(
                    f"Cantidad de resultados ({len(mapa)}) no coincide con el lote ({len(lote)})."
                )
            except Exception as exc:
                ultimo_error = exc
                if modelo == self.modelo_principal:
                    self._fallos_principal += 1
                _log.warning("Fallo analizando lote con %s: %s", modelo, exc)

        # Si falla el lote entero (salvo error fatal de auth/modelo 401/403/404), dividir a la mitad
        if len(lote) > 1 and not re.search(r"HTTP 40[134]", str(ultimo_error or "")):
            mitad = len(lote) // 2
            _log.info("Dividiendo lote de %d en (%d + %d) para reintento.", len(lote), mitad, len(lote) - mitad)
            return self._analizar_lote(lote[:mitad]) + self._analizar_lote(lote[mitad:])

        raise ErrorAnalisisIA(f"No se pudo analizar ítem con IA: {ultimo_error}") from ultimo_error

    def analizar_con_cache(
        self,
        candidatas: list[Licitacion],
        cache_getter: Any = None,
        cache_setter: Any = None,
    ) -> list[tuple[Licitacion, dict[str, Any]]]:
        """Analiza cada candidata usando caché si está disponible y envía lo nuevo en lotes."""
        resultados: list[dict[str, Any] | None] = [None] * len(candidatas)
        faltantes: list[tuple[int, Licitacion, str]] = []

        for idx, lic in enumerate(candidatas):
            h = hash_contenido_lic(lic)
            cached = cache_getter(h) if cache_getter else None
            if isinstance(cached, dict) and "categoria" in cached:
                resultados[idx] = cached
            else:
                faltantes.append((idx, lic, h))

        if faltantes:
            _log.info(
                "Analizador IA: %d en caché, %d nuevos para evaluar en lotes de %d.",
                len(candidatas) - len(faltantes),
                len(faltantes),
                self.tamano_lote,
            )

        for start in range(0, len(faltantes), self.tamano_lote):
            if start > 0 and self.pausa_entre_lotes > 0:
                time.sleep(self.pausa_entre_lotes)
            chunk = faltantes[start : start + self.tamano_lote]
            lote_lics = [it[1] for it in chunk]
            res_lote = self._analizar_lote(lote_lics)
            for (orig_idx, lic, h), res in zip(chunk, res_lote):
                resultados[orig_idx] = res
                if cache_setter:
                    cache_setter(h, lic.uid, res)

        return [(lic, resultados[i] or {}) for i, lic in enumerate(candidatas)]
