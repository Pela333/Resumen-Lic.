"""Fuente: Dirección de Vialidad de la Provincia de Buenos Aires (DVBA).

Consume directamente la API REST pública de la SPA Angular oficial de Vialidad PBA:
- Listado: https://www.vialidad.gba.gov.ar/apps/Licitacionestemp/api/licitaciones/tabla
- Detalle: https://www.vialidad.gba.gov.ar/apps/Licitacionestemp/api/licitaciones/{id}
- Devuelve datos 100% estructurados en JSON (incluyendo expediente GDEBA, partidos y lotes).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from ..modelo import NO_INFORMADO, Licitacion
from ..prefiltro import es_candidato_para_ia
from .base import EstructuraCambiada, Fuente, registrar

log = logging.getLogger("licitaciones.vialidad")


@registrar
class VialidadPba(Fuente):
    clave = "vialidad_pba"
    nombre = "Dirección de Vialidad de la Provincia de Buenos Aires"
    url = "https://www.vialidad.gba.gov.ar/apps/angular/licitaciones/#/"
    api_url = "https://www.vialidad.gba.gov.ar/apps/Licitacionestemp/api/licitaciones/tabla"
    detalle_url = "https://www.vialidad.gba.gov.ar/apps/Licitacionestemp/api/licitaciones/{id}"

    def recolectar(self) -> list[Licitacion]:
        try:
            resp = self.web.sesion.get(
                self.api_url,
                headers={"Accept": "application/json"},
                timeout=self.web.timeout,
                verify=False,
            )
            resp.raise_for_status()
            datos = resp.json()
        except Exception as exc:
            raise EstructuraCambiada(f"Error al consultar la API de Vialidad PBA: {exc}") from exc

        if not isinstance(datos, list):
            raise EstructuraCambiada("La API de Vialidad no devolvió una lista JSON.")

        hoy = datetime.now().strftime("%Y-%m-%d")
        resultados: list[Licitacion] = []

        for d in datos:
            # Descartar registros vacíos, no publicados, suspendidos o borradores
            anio = d.get("anio") or 0
            desc = (d.get("descripcion") or "").strip()
            if not desc or anio == 0:
                continue
            if d.get("publicar") is False or d.get("estaSuspendida") is True:
                continue

            estado = (d.get("estado") or "").strip()
            if estado.lower() in ("suspendida", "anulada", "cancelada"):
                continue

            fecha_aper = d.get("fechaApertura") or ""

            # Filtro: licitaciones activas o con apertura futura/hoy
            es_activa = estado.lower() in ("licitandose", "en llamado", "publicada") or (
                fecha_aper and fecha_aper[:10] >= hoy
            )
            if not es_activa:
                continue

            if not es_candidato_para_ia(desc, organismo=self.nombre, es_portal_obra=True):
                continue

            detalle = self._obtener_detalle(d.get("id")) or d
            fusionado = {**d, **detalle}
            resultados.append(self._mapear_licitacion(fusionado))

        return resultados

    def _obtener_detalle(self, lic_id: Any) -> dict[str, Any] | None:
        if lic_id is None:
            return None
        try:
            resp = self.web.sesion.get(
                self.detalle_url.format(id=lic_id),
                headers={"Accept": "application/json"},
                timeout=self.web.timeout,
                verify=False,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict):
                    return data
        except Exception as exc:
            log.warning("No se pudo ampliar detalle de licitación Vialidad ID=%s: %s", lic_id, exc)
        return None

    def _mapear_licitacion(self, d: dict[str, Any]) -> Licitacion:
        lic_id = str(d["id"])
        num_lic = d.get("numero") if d.get("numero") is not None else d.get("numLic")
        anio = d.get("anio")
        tipo_raw = (
            (d.get("tipoLicitacion") or {}).get("nombre")
            or d.get("nombreTipoLicitacion")
            or (d.get("tipoLic") or {}).get("nombre")
            or "Licitación Pública"
        ).strip()
        if not tipo_raw.lower().startswith(("licitación", "licitacion", "concurso", "contratación", "contratacion")):
            tipo_nombre = f"Licitación {tipo_raw}"
        else:
            tipo_nombre = tipo_raw

        numero_fmt = f"{tipo_nombre} N° {num_lic}/{anio}"

        # Apertura (fecha + hora + lugar)
        partes_apertura = []
        fecha_aper = d.get("fechaApertura")
        if fecha_aper:
            try:
                dt = datetime.fromisoformat(fecha_aper.replace("Z", ""))
                partes_apertura.append(dt.strftime("%d/%m/%Y"))
            except Exception:
                partes_apertura.append(fecha_aper[:10])

        hora_aper = d.get("horaApertura")
        if hora_aper:
            partes_apertura.append(f"{hora_aper} hs")

        lugar_aper = (d.get("lugarApertura") or {}).get("nombre")
        if lugar_aper:
            partes_apertura.append(f"- {lugar_aper}")

        apertura_str = " ".join(partes_apertura) if partes_apertura else NO_INFORMADO

        # Presupuesto (directo o suma de lotes si viene desglosado)
        presupuesto_val = d.get("presupuesto")
        lotes = d.get("lotes") if isinstance(d.get("lotes"), list) else []
        if (not presupuesto_val or float(presupuesto_val) <= 0) and lotes:
            suma_lotes = sum(float(lt.get("presupuesto") or 0) for lt in lotes if lt.get("presupuesto"))
            if suma_lotes > 0:
                presupuesto_val = suma_lotes

        if presupuesto_val and float(presupuesto_val) > 0:
            presupuesto_str = f"$ {float(presupuesto_val):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        elif d.get("porLotes"):
            presupuesto_str = "Ver detalle de lotes en la descripción"
        else:
            presupuesto_str = NO_INFORMADO

        # Consulta y pliegos
        lugar_cons = (d.get("lugarConsulta") or {}).get("nombre") or NO_INFORMADO

        # Código de expediente GDEBA si existe
        cod_gdeba = str(d.get("codigoGdeba") or "").strip()
        if cod_gdeba.upper() in ("N/A", "S/N", "-", "NULL", "NONE"):
            cod_gdeba = ""

        # Campos extras útiles
        extra: dict[str, str] = {}
        if d.get("estado"):
            extra["Estado"] = str(d["estado"])
        if cod_gdeba:
            extra["Expediente"] = cod_gdeba

        nombres_fin: list[str] = []
        if isinstance(d.get("entidadesFinancieras"), list):
            nombres_fin = [e.get("nombre", "") for e in d["entidadesFinancieras"] if isinstance(e, dict) and e.get("nombre")]
        elif isinstance(d.get("nombresEntidadesFinancieras"), list):
            nombres_fin = [str(x) for x in d["nombresEntidadesFinancieras"] if x]
        elif (d.get("entidadFinanciera") or {}).get("nombre"):
            nombres_fin = [str(d["entidadFinanciera"]["nombre"])]
        nombres_fin = [n for n in nombres_fin if n and n.lower() != "null"]
        if nombres_fin:
            extra["Financiamiento"] = ", ".join(nombres_fin)

        plazo = d.get("plazo")
        if plazo:
            extra["Plazo de obra"] = f"{plazo} días"

        partidos = d.get("partidos") if isinstance(d.get("partidos"), list) else d.get("partido")
        if partidos and isinstance(partidos, list):
            nombres_p = [p.get("nombre") for p in partidos if isinstance(p, dict) and p.get("nombre")]
            if nombres_p:
                extra["Partidos"] = ", ".join(nombres_p)

        desc_limpia = d.get("descripcion", "").strip()
        return Licitacion(
            fuente=self.clave,
            id_fuente=lic_id,
            organismo=self.nombre,
            numero=numero_fmt,
            objeto=desc_limpia,
            link=self.url,
            presupuesto_oficial=presupuesto_str,
            recepcion_ofertas=NO_INFORMADO,
            apertura=apertura_str,
            valor_pliego="Sin cargo (Pliego digital)",
            lugar_consulta=lugar_cons,
            extra=extra,
            texto_original=(
                f"Vialidad PBA | {numero_fmt} | Expediente: {cod_gdeba} | "
                f"Apertura: {apertura_str} | Presupuesto: {presupuesto_str} | Objeto: {desc_limpia}"
            ),
            es_fuente_exclusiva_obra=True,
            codigo_proceso=cod_gdeba,
        )
