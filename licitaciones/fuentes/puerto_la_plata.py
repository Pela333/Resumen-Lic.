"""Fuente: Puerto La Plata - Consorcio de Gestión del Puerto La Plata.

Monitorea licitaciones de dragado, mantenimiento de muelles, infraestructura
y obras civiles en el ámbito del Puerto de La Plata, Berisso y Ensenada.
URL Oficial: https://puertolaplata.com/servicios-y-negocios/licitaciones-publicadas
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

from ..modelo import NO_INFORMADO, Licitacion
from .aspnet_comun import es_candidato_para_ia
from .base import EstructuraCambiada, Fuente, registrar

_log = logging.getLogger(__name__)
TZ_ARG = ZoneInfo("America/Argentina/Buenos_Aires")


@registrar
class PuertoLaPlata(Fuente):
    clave = "puerto_la_plata"
    nombre = "Puerto La Plata - Consorcio de Gestión"
    url = "https://puertolaplata.com/servicios-y-negocios/licitaciones-publicadas"

    def recolectar(self) -> list[Licitacion]:
        hoy = datetime.now(TZ_ARG).date()
        sesion = self.web.sesion

        try:
            resp = sesion.get(
                self.url,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=self.web.timeout,
                verify=False,
            )
            resp.raise_for_status()
        except Exception as exc:
            raise EstructuraCambiada(f"Error conectando con Puerto La Plata: {exc}") from exc

        soup = BeautifulSoup(resp.text, "html.parser")
        texto_pagina = soup.get_text()

        # Si el sitio informa explícitamente que no hay licitaciones en este momento:
        if "no hay licitaciones publicadas" in texto_pagina.lower():
            return []

        resultados: list[Licitacion] = []

        # Formato actual del sitio: una <article> (tarjeta) por licitación.
        tarjetas = soup.find_all("article")
        for art in tarjetas:
            partes = [p.strip() for p in art.get_text("|", strip=True).split("|") if p.strip()]
            if len(partes) < 3:
                continue
            estado = partes[0]
            if estado.lower() not in ("abierta", "en consulta", "publicada"):
                continue  # Cerrada / En evaluación / Adjudicada
            objeto = partes[1]
            texto = " | ".join(partes)

            m_exp = re.search(r"(EX-\d{4}-[\w\-#]+(?:\s*-\s*[\w#\-]+)*)", texto)
            numero = m_exp.group(1).replace(" ", "") if m_exp else objeto[:40]
            m_tipo = re.search(r"TIPO:\s*([^|]+)", texto)
            m_monto = re.search(r"Monto:\s*\|\s*((?:USD|U\$S)?\s*\$?\s*[\d.,]+)(?:\s*\|\s*(\+\s*IVA))?", texto, re.IGNORECASE)
            presupuesto = NO_INFORMADO
            if m_monto:
                presupuesto = m_monto.group(1).strip() + (f" {m_monto.group(2)}" if m_monto.group(2) else "")
            m_ap = re.search(r"presentaci[oó]n de ofertas:\s*\|\s*(\d{1,2}/\d{1,2}/\d{4}(?:\s+\d{1,2}:\d{2})?)", texto, re.IGNORECASE)
            apertura = m_ap.group(1) if m_ap else NO_INFORMADO
            if m_ap:
                m_f = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", apertura)
                try:
                    if datetime(int(m_f.group(3)), int(m_f.group(2)), int(m_f.group(1))).date() < hoy:
                        continue
                except ValueError:
                    pass

            if not es_candidato_para_ia(objeto, organismo=self.nombre, texto_completo=texto):
                continue

            extra = {}
            if m_tipo:
                extra["Tipo de Proceso"] = m_tipo.group(1).strip()
            resultados.append(
                Licitacion(
                    fuente=self.clave,
                    id_fuente=numero,
                    organismo=self.nombre,
                    numero=numero,
                    objeto=objeto,
                    link=self.url,
                    presupuesto_oficial=presupuesto,
                    apertura=apertura,
                    extra=extra,
                    texto_original=texto[:2500],
                    codigo_proceso=numero,
                )
            )
        if tarjetas:
            return resultados

        # Formato anterior (tabla), por si el sitio vuelve a usarlo.
        tabla = soup.find("table")
        if not tabla:
            raise EstructuraCambiada("No se reconoció la estructura de listado en Puerto La Plata.")
        if tabla:
            for tr in tabla.find_all("tr")[1:]:
                tds = [td.get_text(strip=True) for td in tr.find_all("td")]
                if len(tds) < 3:
                    continue
                objeto = tds[1] if len(tds) > 1 else tds[0]
                numero = tds[0]
                a_tag = tr.find("a", href=True)
                link = a_tag["href"] if a_tag else self.url
                if not es_candidato_para_ia(objeto, organismo=self.nombre):
                    continue
                resultados.append(
                    Licitacion(
                        fuente=self.clave,
                        id_fuente=numero,
                        organismo=self.nombre,
                        numero=numero,
                        objeto=objeto,
                        link=link,
                        presupuesto_oficial=NO_INFORMADO,
                        apertura=NO_INFORMADO,
                    )
                )

        return resultados
