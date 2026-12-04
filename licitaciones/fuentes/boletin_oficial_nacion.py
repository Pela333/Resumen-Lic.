"""Fuente: Boletín Oficial de la República Argentina (BORA) - Tercera Sección (Contrataciones).

Monitorea la publicación legal diaria obligatoria de llamados a licitación pública, privada,
subastas y contrataciones de todos los organismos nacionales. Descarga en paralelo los avisos
candidatos, descarta circulares/prórrogas y entrega el texto íntegro al analizador IA.
URL Oficial: https://www.boletinoficial.gob.ar/seccion/tercera
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from ..filtro import extraer_montos_etiquetados
from ..identidad import _RX_EXP_GDE, _RX_PROCESO
from ..modelo import NO_INFORMADO, Licitacion
from ..prefiltro import es_candidato_para_ia, es_circular_o_no_llamado
from .aspnet_comun import parsear_fecha_apertura
from .base import EstructuraCambiada, Fuente, registrar

_log = logging.getLogger(__name__)
TZ_ARG = ZoneInfo("America/Argentina/Buenos_Aires")


@registrar
class BoletinOficialNacion(Fuente):
    clave = "boletin_oficial_nacion"
    nombre = "Boletín Oficial de la Nación - 3ª Sección"
    url = "https://www.boletinoficial.gob.ar/seccion/tercera"

    def recolectar(self) -> list[Licitacion]:
        hoy = datetime.now(TZ_ARG).date()
        headers = {"User-Agent": "Mozilla/5.0"}

        try:
            resp = requests.get(
                self.url,
                headers=headers,
                timeout=12,
                verify=False,
            )
            resp.raise_for_status()
        except Exception as exc:
            raise EstructuraCambiada(f"Error conectando con Boletín Oficial de la Nación: {exc}") from exc

        soup = BeautifulSoup(resp.text, "html.parser")
        links_avisos = [
            a for a in soup.find_all("a", href=True)
            if "/detalleAviso/tercera/" in a["href"]
        ]

        if not links_avisos:
            raise EstructuraCambiada("No se encontraron avisos en la Tercera Sección del Boletín Oficial.")

        pendientes_descarga: list[tuple[str, str, str, str]] = []
        vistos: set[str] = set()

        for a in links_avisos:
            href = a["href"]
            if href in vistos:
                continue
            vistos.add(href)

            texto_resumen = a.get_text(" | ", strip=True)
            if es_circular_o_no_llamado(texto_resumen):
                continue

            partes = [p.strip() for p in texto_resumen.split("|") if p.strip()]
            organismo_tit = partes[0] if partes else self.nombre
            proceso_tit = partes[1] if len(partes) > 1 else ""
            link_aviso = f"https://www.boletinoficial.gob.ar{href}" if href.startswith("/") else href
            pendientes_descarga.append((href, organismo_tit, proceso_tit, link_aviso))

        def _procesar_aviso(item: tuple[str, str, str, str]) -> Licitacion | None:
            href, organismo_tit, proceso_tit, link_aviso = item
            try:
                r_det = requests.get(link_aviso, headers=headers, timeout=(5, 8), verify=False)
                if r_det.status_code != 200:
                    return None
                s_det = BeautifulSoup(r_det.text, "html.parser")
                cuerpo = s_det.find(id="cuerpoDetalleAviso") or s_det.find(class_="cuerpoDetalleAviso")
                if not cuerpo:
                    return None
                t_det = cuerpo.get_text(" \n ", strip=True)
                t_low = t_det.lower()

                if (
                    es_circular_o_no_llamado(t_det[:300])
                    or "texto de la circular:" in t_low
                    or "circular modificatoria" in t_low
                    or "circular aclaratoria" in t_low
                ):
                    return None

                m_obj = re.search(
                    r"Objeto:\s*(.*?)(?:PRESENTACI[OÓ]N|APERTURA|RETIRO|LUGAR|CONSULTA|INFORMES|PLAZO|VALOR|PRESUPUESTO|\n\n|$)",
                    t_det,
                    re.DOTALL | re.IGNORECASE,
                )
                objeto = re.sub(r"\s+", " ", m_obj.group(1)).strip(" “\"'”").strip() if m_obj else proceso_tit

                organismo_bora = f"BORA - {organismo_tit}"
                if not es_candidato_para_ia(objeto, organismo=organismo_bora, texto_completo=t_det):
                    return None

                m_ap = re.search(
                    r"Acto de apertura.*?Plazo y horario:\s*(.*?)(?:Lugar|\n\n|$)",
                    t_det,
                    re.DOTALL | re.IGNORECASE,
                )
                ap_str = re.sub(r"\s+", " ", m_ap.group(1)).strip() if m_ap else ""

                if not ap_str:
                    m_f_gen = re.search(r"(\d{1,2}/\d{1,2}/\d{4}\s+\d{2}:\d{2})", t_det)
                    ap_str = m_f_gen.group(1) if m_f_gen else ""

                if ap_str:
                    f_dt = parsear_fecha_apertura(ap_str)
                    if f_dt and f_dt < hoy:
                        return None

                m_exp = re.search(r"Expediente N°:\s*([A-Z0-9\-#]+)", t_det, re.IGNORECASE)
                expediente = m_exp.group(1).strip() if m_exp else ""

                montos = extraer_montos_etiquetados(t_det)
                presupuesto = montos.get("presupuesto", NO_INFORMADO)
                valor_pliego = montos.get("pliego", NO_INFORMADO)

                m_id = re.search(r"/tercera/(\d+)/", href)
                id_aviso = m_id.group(1) if m_id else href

                numero = proceso_tit if proceso_tit else (expediente if expediente else id_aviso)
                codigo_proc = ""
                texto_ids = f"{proceso_tit} {expediente} {t_det[:1500]}"
                m_proc = _RX_PROCESO.search(texto_ids)
                if m_proc:
                    codigo_proc = m_proc.group(1)
                else:
                    m_ex = _RX_EXP_GDE.search(texto_ids)
                    if m_ex:
                        codigo_proc = m_ex.group(0)

                texto_original = f"ORGANISMO: {organismo_bora}\nPROCESO: {proceso_tit}\nAVISO COMPLETO:\n{t_det[:3200]}"

                return Licitacion(
                    fuente=self.clave,
                    id_fuente=id_aviso,
                    organismo=organismo_bora,
                    numero=numero,
                    objeto=objeto,
                    link=link_aviso,
                    presupuesto_oficial=presupuesto,
                    valor_pliego=valor_pliego,
                    apertura=ap_str if ap_str else "Ver pliego en BORA",
                    texto_original=texto_original,
                    codigo_proceso=codigo_proc,
                )
            except Exception as exc:
                _log.debug("Error procesando aviso BORA %s: %s", href, exc)
                return None

        resultados: list[Licitacion] = []
        with ThreadPoolExecutor(max_workers=5) as pool:
            futuros = [pool.submit(_procesar_aviso, item) for item in pendientes_descarga]
            for fut in as_completed(futuros):
                lic = fut.result()
                if lic is not None:
                    resultados.append(lic)

        return resultados
