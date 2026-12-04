"""Fuente: Boletín Oficial de la Ciudad Autónoma de Buenos Aires (BOCBA).

Consume la API REST oficial del Boletín Oficial de CABA (obtenerBoletin/0/true),
descarta circulares/prórrogas/adjudicaciones, extrae el PDF oficial con pypdf
y entrega el texto íntegro al analizador IA para clasificar y extraer campos exactos.
URL Oficial: https://boletinoficial.buenosaires.gob.ar/
"""

from __future__ import annotations

import io
import logging
import re
import zlib
from datetime import datetime
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from ..filtro import extraer_montos_etiquetados
from ..identidad import _RX_EXP_GDE, _RX_PROCESO
from ..modelo import NO_INFORMADO, Licitacion
from ..prefiltro import es_candidato_para_ia, es_circular_o_no_llamado
from .aspnet_comun import parsear_fecha_apertura
from .base import EstructuraCambiada, Fuente, registrar

_log = logging.getLogger(__name__)
TZ_ARG = ZoneInfo("America/Argentina/Buenos_Aires")

API_BOCBA = "https://api-restboletinoficial.buenosaires.gob.ar/obtenerBoletin/0/true"


def _extraer_texto_pdf_bocba(pdf_bytes: bytes) -> str:
    """Extrae el texto legible de un PDF del BOCBA usando pypdf y fallback zlib."""
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        texto = "\n".join((p.extract_text() or "") for p in reader.pages).strip()
        if len(texto) >= 40:
            return texto
    except Exception:
        pass

    def _oct(match: re.Match) -> str:
        try:
            return chr(int(match.group(1), 8))
        except Exception:
            return ""

    def _limpiar(s: str) -> str:
        s = re.sub(r"\\([0-7]{3})", _oct, s)
        return s.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")

    lineas: list[str] = []
    for m in re.finditer(rb"stream[\r\n]+(.*?)[\r\n]+endstream", pdf_bytes, re.S):
        try:
            dec = zlib.decompress(m.group(1))
        except Exception:
            continue
        if b"BT" not in dec:
            continue
        txt_latin = dec.decode("latin-1", errors="ignore")
        for bloque in re.findall(r"BT(.*?)ET", txt_latin, re.S):
            tokens = [_limpiar(p[1:-1]) for p in re.findall(r"\((?:\\.|[^\\()])*\)", bloque)]
            if tokens:
                linea = "".join(tokens)
                ratio = sum(1 for c in linea if c.isalnum() or c in " .,:$0123456789/-") / max(1, len(linea))
                if ratio > 0.75:
                    lineas.append(linea.strip())
    return "\n".join(lineas)


@registrar
class BoletinOficialCaba(Fuente):
    clave = "boletin_oficial_caba"
    nombre = "Boletín Oficial CABA (BOCBA)"
    url = "https://boletinoficial.buenosaires.gob.ar/"

    def recolectar(self) -> list[Licitacion]:
        hoy = datetime.now(TZ_ARG).date()
        sesion = self.web.sesion

        try:
            resp = sesion.get(
                API_BOCBA,
                headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
                timeout=self.web.timeout,
                verify=False,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            raise EstructuraCambiada(f"Error consultando API de BOCBA ({API_BOCBA}): {exc}") from exc

        normas_por_poder = data.get("normas", {}).get("normas", {})
        if not isinstance(normas_por_poder, dict):
            raise EstructuraCambiada("Estructura JSON inesperada en API de BOCBA.")

        resultados: list[Licitacion] = []
        vistos: set[str] = set()

        for _poder, tipos in normas_por_poder.items():
            if not isinstance(tipos, dict):
                continue
            for tipo_norma, reparticiones in tipos.items():
                if not isinstance(reparticiones, dict):
                    continue
                es_tipo_licitatorio = any(
                    k in tipo_norma.lower() for k in ("licitaci", "contrataci", "concurso", "obra")
                )
                if not es_tipo_licitatorio:
                    continue

                for reparticion, lista_normas in reparticiones.items():
                    if not isinstance(lista_normas, list):
                        continue
                    for norma in lista_normas:
                        if not isinstance(norma, dict):
                            continue
                        nombre_norma = str(norma.get("nombre") or "").strip()
                        sumario = str(norma.get("sumario") or "").strip()
                        id_norma = str(norma.get("id_norma") or "").strip()
                        url_norma = str(norma.get("url_norma") or "").strip()

                        if not id_norma or id_norma in vistos:
                            continue

                        if es_circular_o_no_llamado(f"{nombre_norma} {sumario[:180]}"):
                            continue

                        organismo_bocba = f"BOCBA - {reparticion}"
                        texto_previo = f"{nombre_norma} {sumario}"
                        if not es_candidato_para_ia(texto_previo, organismo=organismo_bocba, texto_completo=sumario):
                            continue

                        vistos.add(id_norma)

                        presupuesto = NO_INFORMADO
                        apertura_str = NO_INFORMADO
                        valor_pliego = NO_INFORMADO
                        expediente = ""
                        texto_pdf = ""

                        if url_norma:
                            try:
                                r_pdf = sesion.get(url_norma, timeout=10, verify=False)
                                if r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF"):
                                    texto_pdf = _extraer_texto_pdf_bocba(r_pdf.content)
                                    if es_circular_o_no_llamado("\n".join(texto_pdf.splitlines()[:4])):
                                        continue

                                    montos = extraer_montos_etiquetados(texto_pdf)
                                    presupuesto = montos.get("presupuesto", NO_INFORMADO)

                                    m_ap = re.search(
                                        r"Fecha(?:\s*y\s*Hora)?\s*de\s*Apertura(?:\s*de\s*Ofertas)?:\s*([^\n.]+)",
                                        texto_pdf,
                                        re.IGNORECASE,
                                    )
                                    if m_ap:
                                        apertura_str = re.sub(r"\s+", " ", m_ap.group(1)).strip()

                                    m_pliego = re.search(
                                        r"Valor\s*del\s*Pliego:\s*([^\n.]+)", texto_pdf, re.IGNORECASE
                                    )
                                    valor_pliego = montos.get("pliego") or (
                                        re.sub(r"\s+", " ", m_pliego.group(1)).strip() if m_pliego else NO_INFORMADO
                                    )

                                    m_exp = re.search(
                                        r"Expediente(?:\s*Electrónico)?:\s*(EX-[\d\w\-\s]+?)(?:\s{2,}|\n|\.|Llámase|$)",
                                        texto_pdf,
                                        re.IGNORECASE,
                                    )
                                    if m_exp:
                                        expediente = re.sub(r"\s+", "", m_exp.group(1)).strip()
                            except Exception as exc:
                                _log.debug("No se pudo extraer PDF de BOCBA %s: %s", url_norma, exc)

                        if apertura_str != NO_INFORMADO:
                            f_dt = parsear_fecha_apertura(apertura_str)
                            if f_dt and f_dt < hoy:
                                continue

                        texto_completo = f"{nombre_norma} {sumario} {texto_pdf}"
                        codigo_proc = ""
                        m_proc = _RX_PROCESO.search(texto_completo)
                        if m_proc:
                            codigo_proc = m_proc.group(1)
                        elif expediente:
                            codigo_proc = expediente
                        else:
                            m_ex = _RX_EXP_GDE.search(texto_completo)
                            if m_ex:
                                codigo_proc = m_ex.group(0)

                        numero = f"{nombre_norma} ({expediente})" if expediente else nombre_norma
                        texto_original = (
                            f"REPARTICIÓN: {reparticion}\nNORMA: {nombre_norma}\nSUMARIO: {sumario}\nPDF:\n{texto_pdf[:3200]}"
                        )

                        resultados.append(
                            Licitacion(
                                fuente=self.clave,
                                id_fuente=id_norma,
                                organismo=organismo_bocba,
                                numero=numero,
                                objeto=sumario or nombre_norma,
                                link=url_norma or self.url,
                                presupuesto_oficial=presupuesto,
                                apertura=apertura_str,
                                valor_pliego=valor_pliego,
                                texto_original=texto_original,
                                codigo_proceso=codigo_proc,
                            )
                        )

        return resultados
