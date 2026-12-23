"""Suite de tests unitarios para la arquitectura de identidad, pre-filtro, IA y BD."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from licitaciones.analizador_ia import (
    AnalizadorIA,
    FaltaClaveIA,
    aplicar_resultado_ia,
    hash_contenido_lic,
)
from licitaciones.basedatos import BaseDatos
from licitaciones.identidad import deduplicar, extraer_claves_canonicas, son_la_misma
from licitaciones.modelo import NO_INFORMADO, Licitacion
from licitaciones.prefiltro import es_candidato_para_ia, es_circular_o_no_llamado


def _lic(
    fuente: str = "boletin_oficial_pba",
    id_fuente: str = "1",
    organismo: str = "Municipalidad de La Matanza",
    numero: str = "Licitación Pública N° 1/2026",
    objeto: str = "Obra ejemplo",
    presupuesto: str = NO_INFORMADO,
    apertura: str = "24/11/2026",
    pliego: str = NO_INFORMADO,
    codigo_proceso: str = "",
    texto_original: str = "",
    es_portal_obra: bool = False,
) -> Licitacion:
    return Licitacion(
        fuente=fuente,
        id_fuente=id_fuente,
        organismo=organismo,
        numero=numero,
        objeto=objeto,
        link="https://ejemplo.gob.ar",
        presupuesto_oficial=presupuesto,
        apertura=apertura,
        valor_pliego=pliego,
        codigo_proceso=codigo_proceso,
        texto_original=texto_original,
        es_fuente_exclusiva_obra=es_portal_obra,
    )


class TestIdentidadCanon(unittest.TestCase):
    def test_mismo_codigo_proceso_entre_portales_y_fechas_distintas(self):
        minfra = _lic(
            fuente="minfra_pba",
            id_fuente="1203",
            organismo="Min. Infraestructura PBA - DP de Obra Hidráulica",
            numero="1003-0018-LPU26",
            objeto="Adecuación del Canal Llambías",
            presupuesto="$1.662.633.216,79",
            apertura="14/12/2026 12:00hs",
            codigo_proceso="1003-0018-LPU26",
        )
        sistemas = _lic(
            fuente="sistemas_gba",
            id_fuente="sgba_1",
            organismo="GBA - Mrio. de Infraest. Viv. y Serv. Públicos",
            numero="LPU 56/2026 (Exp. 1-2945091-2026)",
            objeto="ADECUACION DEL CANAL LLAMBIAS",
            presupuesto=NO_INFORMADO,
            apertura="14/12/2026 12:00:00",
        )
        bopba = _lic(
            fuente="boletin_oficial_pba",
            id_fuente="bopba_88",
            organismo="BOPBA - MINISTERIO DE INFRAESTRUCTURA Y SERVICIOS PÚBLICOS",
            numero="Licitación Pública N° 1003-0018-LPU26",
            objeto="Contrataciones de obra Canal Llambías Partido Trenque Lauquen",
            presupuesto="$1.662.633.216,79",
            apertura=NO_INFORMADO,
        )
        self.assertTrue(son_la_misma(minfra, bopba))
        unicas, dups = deduplicar([sistemas, bopba, minfra])
        self.assertEqual(len(unicas), 1)
        self.assertEqual(len(dups), 2)
        self.assertEqual(unicas[0].fuente, "minfra_pba")
        self.assertEqual(unicas[0].presupuesto_oficial, "$1.662.633.216,79")

    def test_mismo_llamado_en_varias_ediciones_bopba(self):
        ed1 = _lic(
            id_fuente="bopba_30360_20_LP121",
            organismo="BOPBA - MUNICIPALIDAD DE LA MATANZA",
            numero="Licitación Pública N° 121/2026",
            objeto="Obras Hidráulicas y Reconstrucción de Sumideros - Etapa 2",
            presupuesto="$600.000.000",
            apertura="24/11/2026",
        )
        ed2 = _lic(
            id_fuente="bopba_30365_48_LP121",
            organismo="BOPBA - MUNICIPALIDAD DE LA MATANZA - SECRETARÍA DE OBRAS PÚBLICAS",
            numero="Licitación Pública Nº 121/26",
            objeto="POR 5 DÍAS - Motivo: Obras Hidráulicas y Sumideros",
            presupuesto=NO_INFORMADO,
            apertura=NO_INFORMADO,
        )
        self.assertTrue(son_la_misma(ed1, ed2))
        unicas, dups = deduplicar([ed2, ed1])
        self.assertEqual(len(unicas), 1)
        self.assertEqual(len(dups), 1)
        self.assertEqual(unicas[0].presupuesto_oficial, "$600.000.000")

    def test_agp_y_bora_misma_obra_con_texto_extra(self):
        agp = _lic(
            fuente="agp",
            id_fuente="agp_1",
            organismo="AGP - Administración General de Puertos",
            numero="LP 10/2026",
            objeto="MUELLE TRANSPARENTE DE CATAMARANES DEL PUERTO DE USHUAIA",
            apertura="07/01/2027 12:00",
        )
        bora = _lic(
            fuente="boletin_oficial_nacion",
            id_fuente="bora_9",
            organismo="BORA - ADMINISTRACIÓN GENERAL DE PUERTOS S.A.U.",
            numero="Licitación Pública N° 10/2026",
            objeto='MUELLE TRANSPARENTE DE CATAMARANES DEL PUERTO DE USHUAIA" DESTINO: DIRECCIÓN DE INFRAESTRUCTURA Y DESARROLLO',
            apertura="07/01/2027 12:00",
        )
        self.assertTrue(son_la_misma(agp, bora))
        unicas, dups = deduplicar([bora, agp])
        self.assertEqual(len(unicas), 1)
        self.assertEqual(unicas[0].fuente, "agp")

    def test_mercado_regional_con_comitentes_cruzados(self):
        a = _lic(
            id_fuente="b1",
            organismo="BOPBA - MUNICIPALIDAD DE LANÚS",
            numero="Licitación Pública N° 3/2026",
            objeto="Puesta en Valor del Edificio Administrativo en el Mercado Regional de La Plata",
            apertura="22 de diciembre de 2026",
        )
        b = _lic(
            id_fuente="b2",
            organismo="BOPBA - MINISTERIO DE INFRAESTRUCTURA Y SERVICIOS PÚBLICOS",
            numero="Licitación Pública N° 3/2026",
            objeto="Puesta en Valor del Edificio Administrativo en el Mercado Regional de La Plata",
            apertura="22 de diciembre de 2026",
        )
        unicas, dups = deduplicar([a, b])
        self.assertEqual(len(unicas), 1)
        self.assertEqual(len(dups), 1)

    def test_no_fusiona_escuelas_etapas_ni_municipios_distintos(self):
        esc27 = _lic(
            fuente="sistemas_gba",
            id_fuente="e27",
            organismo="GBA - Consejo Escolar LA PLATA",
            numero="LP 1/2026",
            objeto="REFACCION PRIMARIA N 27 EN LA PLATA",
        )
        esc31 = _lic(
            fuente="sistemas_gba",
            id_fuente="e31",
            organismo="GBA - Consejo Escolar LA PLATA",
            numero="LP 2/2026",
            objeto="REFACCION SECUNDARIA N 31 EN LA PLATA",
        )
        etapa2 = _lic(
            id_fuente="et2",
            organismo="Municipalidad de Lanús",
            numero="LP 10/2026",
            objeto="Pavimentación urbana integral en Barrio Oeste - Etapa 2",
        )
        etapa3 = _lic(
            id_fuente="et3",
            organismo="Municipalidad de Lanús",
            numero="LP 11/2026",
            objeto="Pavimentación urbana integral en Barrio Oeste - Etapa 3",
        )
        mun_lp = _lic(
            id_fuente="mlp",
            organismo="Municipalidad de La Plata",
            numero="LP 5/2026",
            objeto="Pavimentación integral de avenidas principales de la ciudad",
        )
        mun_lan = _lic(
            id_fuente="mln",
            organismo="Municipalidad de Lanús",
            numero="LP 5/2026",
            objeto="Pavimentación integral de avenidas principales de la ciudad",
        )
        unicas, dups = deduplicar([esc27, esc31, etapa2, etapa3, mun_lp, mun_lan])
        self.assertEqual(len(unicas), 6)
        self.assertEqual(len(dups), 0)

    def test_enriquece_presupuesto_al_consolidar(self):
        sin_pres = _lic(
            fuente="sistemas_gba",
            id_fuente="s1",
            organismo="GBA - Min. Infraestructura",
            numero="1003-0018-LPU26",
            objeto="Adecuación del Canal Llambías en Trenque Lauquen",
            presupuesto=NO_INFORMADO,
            codigo_proceso="1003-0018-LPU26",
        )
        con_pres = _lic(
            fuente="boletin_oficial_pba",
            id_fuente="b1",
            organismo="BOPBA - Min. Infraestructura",
            numero="1003-0018-LPU26",
            objeto="Adecuación del Canal Llambías",
            presupuesto="$1.662.633.216,79",
            codigo_proceso="1003-0018-LPU26",
        )
        unicas, dups = deduplicar([sin_pres, con_pres])
        self.assertEqual(len(unicas), 1)
        self.assertEqual(unicas[0].presupuesto_oficial, "$1.662.633.216,79")


class TestPrefiltro(unittest.TestCase):
    def test_rechaza_circulares_y_prorrogas(self):
        self.assertTrue(es_circular_o_no_llamado("Circular con Consulta N° 5 sobre la Licitación Pública 401-0049-LPU26"))
        self.assertTrue(es_circular_o_no_llamado("CIRCULAR MODIFICATORIA N° 01"))
        self.assertTrue(es_circular_o_no_llamado("Prórroga de apertura Licitación Pública 1/2026"))
        self.assertFalse(es_circular_o_no_llamado("Construcción de Escuela Primaria N° 4 - Plazo 180 días con opción a prórroga"))

    def test_obra_real_con_opcion_a_prorroga_pasa_pero_bidones_no(self):
        self.assertFalse(
            es_candidato_para_ia("ADQUISICIÓN DE BIDONES DE AGUA POTABLE CON PROVISIÓN DE DISPENSER (CON OPCIÓN A PRÓRROGA)")
        )
        self.assertTrue(
            es_candidato_para_ia(
                "Construcción de Escuela Primaria N° 10 (plazo 180 días con opción a prórroga)",
                es_portal_obra=True,
            )
        )

    def test_recupera_obras_antes_perdidas(self):
        obras_recuperadas = [
            ("PRESA DE REGULACION DE ARROYO PERGAMINO", True),
            ("ENTUBAMIENTO DEL ARROYO SARANDÍ", True),
            ("CAPS SOR TERESA DE CALCUTA - SALLIQUELÓ", True),
            ("NUEVO ESPACIO VERDE CALLE GRECIA Y AV. GENERAL PAZ", True),
            ("Relocalización de serv. de pediatría H. Durand", True),
            ("Puesta en Valor del Parque del Bicentenario 1", False),
        ]
        for obj, es_portal in obras_recuperadas:
            self.assertTrue(es_candidato_para_ia(obj, es_portal_obra=es_portal), msg=f"Falló {obj}")

    def test_descarta_ruido_legal_y_concursos_rrhh(self):
        self.assertFalse(
            es_candidato_para_ia(
                "Adquisición de equipamiento informático",
                texto_completo="El pliego de bases y condiciones obra en el portal COMPR.AR para su consulta.",
            )
        )
        self.assertFalse(
            es_candidato_para_ia(
                "Concurso Cerrado General para la cobertura del cargo de Jefe de División",
                organismo="BOCBA - Ministerio de Salud",
            )
        )


class TestAnalizadorIA(unittest.TestCase):
    def test_falta_clave_ia_explicita(self):
        with self.assertRaises(FaltaClaveIA):
            AnalizadorIA(api_key="")

    def test_guarda_presupuesto_anti_alucinacion_y_suipacha(self):
        suipacha = _lic(
            organismo="BOPBA - MUNICIPALIDAD DE SUIPACHA",
            objeto="Refacción de Cubiertas y Sanitaria en Escuela Primaria N° 1",
            pliego="$359.089,78",
            texto_original="MUNICIPALIDAD DE SUIPACHA. Valor del pliego: $359.089,78. Fecha de apertura: 01/12/2026.",
        )
        # Caso 1: IA confunde el valor del pliego con el presupuesto
        pert, limpio = aplicar_resultado_ia(
            suipacha,
            {
                "es_pertinente": True,
                "categoria": "obra_arquitectura",
                "organismo_limpio": "Municipalidad de Suipacha",
                "numero_limpio": "Licitación Pública N° 4/2026",
                "codigo_proceso": "",
                "objeto_limpio": "Refacción de cubiertas y sanitaria en Escuela Primaria N° 1",
                "presupuesto_oficial": "$359.089,78",
                "valor_pliego": "$359.089,78",
                "apertura_limpia": "01/12/2026 12:00 hs",
            },
        )
        self.assertTrue(pert)
        self.assertEqual(limpio.presupuesto_oficial, NO_INFORMADO)
        self.assertEqual(limpio.valor_pliego, "$359.089,78")

        # Caso 2: IA alucina un monto que no existe en el texto original
        _, limpio2 = aplicar_resultado_ia(
            suipacha,
            {
                "es_pertinente": True,
                "categoria": "obra_arquitectura",
                "organismo_limpio": "Municipalidad de Suipacha",
                "numero_limpio": "LP 4/2026",
                "codigo_proceso": "",
                "objeto_limpio": "Refacción de cubiertas en Escuela Primaria N° 1",
                "presupuesto_oficial": "$999.888.777,00",
                "valor_pliego": "$359.089,78",
                "apertura_limpia": "01/12/2026",
            },
        )
        self.assertEqual(limpio2.presupuesto_oficial, NO_INFORMADO)

    def test_consistencia_categoria_y_lote_mock(self):
        lic_compra = _lic(id_fuente="c1", objeto="Adquisición de manifold para obra en Los Hornos")
        lic_obra = _lic(id_fuente="o1", objeto="Puesta en Valor del Edificio Histórico", presupuesto="$500.000.000,00", texto_original="Presupuesto oficial: $500.000.000,00")

        payload_gemini = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps({
                                    "resultados": [
                                        {
                                            "idx": 0,
                                            "es_pertinente": True,  # inconsistente a propósito con categoria
                                            "categoria": "compra_o_alquiler",
                                            "motivo": "Es compra de un bien",
                                            "organismo_limpio": "ABSA",
                                            "numero_limpio": "LP 1/2026",
                                            "codigo_proceso": "",
                                            "objeto_limpio": "Adquisición de manifold",
                                            "presupuesto_oficial": "",
                                            "valor_pliego": "",
                                            "apertura_limpia": "",
                                        },
                                        {
                                            "idx": 1,
                                            "es_pertinente": True,
                                            "categoria": "obra_arquitectura",
                                            "motivo": "Puesta en valor edilicia",
                                            "organismo_limpio": "Provincia de Buenos Aires",
                                            "numero_limpio": "LP 2/2026",
                                            "codigo_proceso": "1003-0099-LPU26",
                                            "objeto_limpio": "Puesta en Valor del Edificio Histórico",
                                            "presupuesto_oficial": "$500.000.000,00",
                                            "valor_pliego": "",
                                            "apertura_limpia": "24/11/2026",
                                        },
                                    ]
                                })
                            }
                        ]
                    }
                }
            ]
        }
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = payload_gemini

        analizador = AnalizadorIA(api_key="clave-falsa-test", pausa_entre_lotes=0)
        with patch("licitaciones.analizador_ia.requests.post", return_value=mock_resp):
            res = analizador.analizar_con_cache([lic_compra, lic_obra])

        pert0, _ = aplicar_resultado_ia(res[0][0], res[0][1])
        pert1, l1 = aplicar_resultado_ia(res[1][0], res[1][1])
        self.assertFalse(pert0)
        self.assertTrue(pert1)
        self.assertEqual(l1.presupuesto_oficial, "$500.000.000,00")
        self.assertEqual(l1.codigo_proceso, "1003-0099-LPU26")


class TestBaseDatosRetrocompatibilidad(unittest.TestCase):
    def test_lee_registros_viejos_y_sincroniza_claves(self):
        db = BaseDatos(":memory:")
        # Inserta un JSON viejo sin los campos nuevos
        viejo = {
            "fuente": "boletin_oficial_pba",
            "id_fuente": "v1",
            "organismo": "BOPBA - MUNICIPALIDAD DE LA MATANZA",
            "numero": "Licitación Pública N° 121/2026",
            "objeto": "Obras Hidráulicas y Sumideros",
            "link": "https://ejemplo",
            "presupuesto_oficial": "$600.000.000",
            "recepcion_ofertas": NO_INFORMADO,
            "apertura": "24/11/2026",
            "valor_pliego": NO_INFORMADO,
            "lugar_consulta": NO_INFORMADO,
            "extra": {},
        }
        with db.con:
            db.con.execute(
                "INSERT INTO licitaciones (uid, fuente, datos, detectada_en, enviada_en) VALUES (?, ?, ?, ?, ?)",
                ("boletin_oficial_pba:v1", "boletin_oficial_pba", json.dumps(viejo), "2026-11-04", "2026-11-04"),
            )
        db.sincronizar_claves_historicas()
        claves = db.obtener_claves_enviadas()
        self.assertIn("orgnum:mun_la_matanza:lp:121/2026", claves)
        env = db.enviadas()
        self.assertEqual(len(env), 1)
        self.assertEqual(env[0].texto_original, "")

        # Verifica cache IA
        h = hash_contenido_lic(env[0])
        db.guardar_analisis_ia(h, env[0].uid, {"categoria": "obra_infraestructura"}, "2026-12-04")
        self.assertEqual(db.obtener_analisis_ia(h)["categoria"], "obra_infraestructura")

    def test_ya_corrio_desde(self):
        db = BaseDatos(":memory:")
        for i in range(12):
            db.registrar_consulta(f"fuente_{i}", "2026-12-16T08:00:05-03:00", "ok", 1, 0)
        self.assertTrue(db.ya_corrio_desde("2026-12-16"))
        self.assertFalse(db.ya_corrio_desde("2026-12-18"))


class TestFuentesYProgramacion(unittest.TestCase):
    def test_ultimo_dia_programado(self):
        from datetime import datetime
        from licitaciones.__main__ import main, ultimo_dia_programado

        # Viernes 18/12 a las 09:30 -> 2026-12-18
        self.assertEqual(ultimo_dia_programado(datetime(2026, 12, 18, 9, 30)), "2026-12-18")
        # Viernes 18/12 a las 07:15 (antes de las 08:00) -> jueves 2026-12-17
        self.assertEqual(ultimo_dia_programado(datetime(2026, 12, 18, 7, 15)), "2026-12-17")
        # Martes 22/12 a las 08:05 -> martes 2026-12-22
        self.assertEqual(ultimo_dia_programado(datetime(2026, 12, 22, 8, 5)), "2026-12-22")
        # Lunes 21/12 a las 07:30 (antes de las 08:00) -> viernes 2026-12-18 (saltea sáb y dom)
        self.assertEqual(ultimo_dia_programado(datetime(2026, 12, 21, 7, 30)), "2026-12-18")
        # Sábado 19/12 a las 11:00 -> viernes 2026-12-18
        self.assertEqual(ultimo_dia_programado(datetime(2026, 12, 19, 11, 0)), "2026-12-18")

        # En sábado o domingo --si-corresponde nunca ejecuta
        with patch("licitaciones.__main__.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 12, 19, 10, 0)  # Sábado
            self.assertEqual(main(["--si-corresponde"]), 0)

    def test_aubasa_sin_licitaciones_no_lanza_error(self):
        from bs4 import BeautifulSoup
        from licitaciones.fuentes.aubasa import Aubasa
        from licitaciones.fuentes.base import EstructuraCambiada

        web_mock = MagicMock()
        web_mock.html.return_value = BeautifulSoup(
            "<html><head><title>Compras y Contrataciones / AUBASA</title></head>"
            "<body><div id='Wrapper'><p>No hay licitaciones vigentes</p></div></body></html>",
            "html.parser",
        )
        self.assertEqual(Aubasa(web_mock).recolectar(), [])

        web_rota = MagicMock()
        web_rota.html.return_value = BeautifulSoup("<html><body>Error 500</body></html>", "html.parser")
        with self.assertRaises(EstructuraCambiada):
            Aubasa(web_rota).recolectar()

    def test_vialidad_pba_nuevo_esquema_api(self):
        from licitaciones.fuentes.vialidad import VialidadPba

        web_mock = MagicMock()
        web_mock.timeout = (10, 30)
        resp_tabla = MagicMock()
        resp_tabla.status_code = 200
        resp_tabla.json.return_value = [
            {
                "id": 999,
                "anio": 2026,
                "numero": 12,
                "nombreTipoLicitacion": "Pública",
                "descripcion": "Repavimentación Ruta Provincial N° 41 Tramo Lobos - Navarro",
                "presupuesto": 8500000000.0,
                "porLotes": False,
                "fechaApertura": "2099-12-30T00:00:00",
                "estado": "Licitada",
                "publicar": True,
                "estaSuspendida": False,
                "codigoGdeba": "EX-2026-12345678-GDEBA-DVMIYSPGP",
                "nombresEntidadesFinancieras": ["Fondos propios"],
            },
            {
                "id": 998,
                "anio": 2026,
                "numero": 13,
                "nombreTipoLicitacion": "Pública",
                "descripcion": "Obra suspendida",
                "presupuesto": 1000.0,
                "fechaApertura": "2099-12-30T00:00:00",
                "estado": "Suspendida",
                "publicar": True,
                "estaSuspendida": True,
            },
        ]
        resp_detalle = MagicMock()
        resp_detalle.status_code = 200
        resp_detalle.json.return_value = {
            "id": 999,
            "horaApertura": "11:00",
            "lugarApertura": {"nombre": "Casa Central"},
            "lugarConsulta": {"nombre": "Web Vialidad"},
            "plazo": 365,
            "partidos": [{"nombre": "LOBOS"}, {"nombre": "NAVARRO"}],
        }
        web_mock.sesion.get.side_effect = [resp_tabla, resp_detalle]

        lics = VialidadPba(web_mock).recolectar()
        self.assertEqual(len(lics), 1)
        self.assertEqual(lics[0].numero, "Licitación Pública N° 12/2026")
        self.assertEqual(lics[0].codigo_proceso, "EX-2026-12345678-GDEBA-DVMIYSPGP")
        self.assertIn("11:00 hs", lics[0].apertura)
        self.assertEqual(lics[0].extra.get("Partidos"), "LOBOS, NAVARRO")


if __name__ == "__main__":
    unittest.main()
