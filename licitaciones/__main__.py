"""Punto de entrada: `python -m licitaciones`."""

from __future__ import annotations

import argparse
import collections
from contextlib import contextmanager
import logging
import os
import shutil
import socket
import sys
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from . import correo, reporte
from .analizador_ia import AnalizadorIA, FaltaClaveIA, aplicar_resultado_ia
from .basedatos import BaseDatos
from .filtro import cumple_filtro_monto
from .fuentes import REGISTRO, EstructuraCambiada
from .identidad import deduplicar, extraer_claves_canonicas
from .modelo import Licitacion
from .prefiltro import es_circular_o_no_llamado
from .web import ClienteWeb

RAIZ = Path(__file__).resolve().parent.parent
log = logging.getLogger("licitaciones")


def _configurar_log(carpeta: Path) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.FileHandler(carpeta / "ejecucion.log", encoding="utf-8")
    ]
    if sys.stdout is not None:
        handlers.insert(0, logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )
    logging.getLogger("fontTools").setLevel(logging.WARNING)


def ultimo_dia_programado(
    ahora: datetime,
    dias_semana: tuple[int, ...] = (0, 1, 2, 3, 4),
    hora_programada: int = 8,
) -> str:
    """Devuelve YYYY-MM-DD del último ciclo programado (por defecto Lun=0..Vie=4 a las 08:00) ya vencido."""
    candidato = ahora.date()
    if candidato.weekday() in dias_semana and ahora.hour < hora_programada:
        candidato -= timedelta(days=1)
    while candidato.weekday() not in dias_semana:
        candidato -= timedelta(days=1)
    return candidato.isoformat()


def _esperar_red(max_espera: int = 60) -> bool:
    """Espera conectividad a Internet tras despertar de suspensión (hasta `max_espera` segundos)."""
    limite = time.monotonic() + max(0, max_espera)
    while True:
        for host in ("1.1.1.1", "8.8.8.8"):
            try:
                with socket.create_connection((host, 443), timeout=3):
                    return True
            except OSError:
                continue
        if time.monotonic() >= limite:
            return False
        time.sleep(3)


@contextmanager
def _bloqueo_corrida(ruta_lock: Path, vigencia_seg: int = 1800):
    """Evita corridas simultáneas si coinciden dos disparadores del Programador de tareas."""
    ruta_lock.parent.mkdir(parents=True, exist_ok=True)
    if ruta_lock.exists():
        try:
            edad = time.time() - ruta_lock.stat().st_mtime
            if edad < vigencia_seg:
                yield False
                return
        except OSError:
            pass
    try:
        ruta_lock.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    try:
        yield True
    finally:
        try:
            ruta_lock.unlink(missing_ok=True)
        except OSError:
            pass


def _crear_analizador(cfg: dict) -> AnalizadorIA:
    cfg_ia = cfg.get("ia", {})
    return AnalizadorIA(
        modelo_principal=str(cfg_ia.get("modelo_principal", "gemini-3.5-flash")),
        modelo_respaldo=str(cfg_ia.get("modelo_respaldo", "gemini-3.5-flash-lite")),
        tamano_lote=int(cfg_ia.get("tamano_lote", 6)),
        pausa_entre_lotes=float(cfg_ia.get("pausa_entre_lotes", 2.0)),
        timeout=int(cfg_ia.get("timeout_segundos", 90)),
    )


def _ejecutar_auditoria_historico(
    ruta_db_real: Path,
    salida: Path,
    analizador: AnalizadorIA,
    limite: int,
    marca: str,
) -> int:
    """Audita las últimas N licitaciones enviadas de la DB real sin modificarla ni enviar mail."""
    salida.mkdir(parents=True, exist_ok=True)
    db_origen = BaseDatos(ruta_db_real)
    historico = db_origen.enviadas(limite=limite)
    if not historico:
        log.info("No hay licitaciones enviadas en %s para auditar.", ruta_db_real)
        return 0

    # Caché aislado en salida/ para no tocar datos/licitaciones.db
    db_cache = BaseDatos(salida / "auditoria_cache.db")

    # 1) Detección de circulares obvias + deduplicación canónica previa
    no_circulares: list[Licitacion] = []
    circulares_pre = 0
    for lic in historico:
        if es_circular_o_no_llamado(lic.objeto):
            circulares_pre += 1
        else:
            no_circulares.append(lic)

    unicas_pre, dups_pre = deduplicar(no_circulares)
    log.info(
        "Auditoría histórica (últimas %d): %d circulares obvias, %d repetidas, %d únicas a evaluar con IA.",
        len(historico), circulares_pre, len(dups_pre), len(unicas_pre),
    )

    evaluadas = analizador.analizar_con_cache(
        unicas_pre,
        cache_getter=db_cache.obtener_analisis_ia,
        cache_setter=lambda h, u, r: db_cache.guardar_analisis_ia(h, u, r, marca),
    )

    aceptadas: list[tuple[Licitacion, str]] = []
    descartadas: list[tuple[Licitacion, str, str]] = []
    cats = collections.Counter()

    for lic, res in evaluadas:
        pert, lic_limpia = aplicar_resultado_ia(lic, res)
        cat = lic_limpia.categoria_obra or "sin_categoria"
        motivo = str(res.get("motivo") or "")
        cats[cat] += 1
        if pert:
            aceptadas.append((lic_limpia, motivo))
        else:
            descartadas.append((lic_limpia, cat, motivo))

    unicas_post, dups_post = deduplicar([a[0] for a in aceptadas])
    motivos_por_uid = {a[0].uid: a[1] for a in aceptadas}

    lineas = [
        f"# Auditoría Histórica con Nueva Arquitectura IA ({marca})",
        "",
        f"- **Muestra analizada:** {len(historico)} últimas licitaciones enviadas",
        f"- **Circulares/prórrogas detectadas en pre-filtro:** {circulares_pre}",
        f"- **Duplicadas eliminadas (pre + post IA):** {len(dups_pre) + len(dups_post)}",
        f"- **Descartadas por IA (compras, servicios, refacciones chicas, circulares):** {len(descartadas)}",
        f"- **Obras finales pertinentes y únicas:** **{len(unicas_post)}** ({round(100 * len(unicas_post) / len(historico), 1)}%)",
        "",
        "## Distribución por Categoría IA",
        "",
    ]
    for cat, n in cats.most_common():
        lineas.append(f"- `{cat}`: {n}")

    lineas += ["", f"## Obras que SÍ pasan ({len(unicas_post)})", ""]
    for lic in unicas_post:
        pres = lic.presupuesto_oficial
        lineas.append(f"- **[{lic.categoria_obra}]** `{lic.organismo}` — {lic.objeto} | Pres: {pres} | Motivo: {motivos_por_uid.get(lic.uid, '')}")

    lineas += ["", f"## Descartadas por IA ({len(descartadas)})", ""]
    for lic, cat, motivo in descartadas:
        lineas.append(f"- **[{cat}]** `{lic.organismo}` — {lic.objeto[:130]} | _{motivo}_")

    destino_md = salida / "auditoria_historico.md"
    destino_md.write_text("\n".join(lineas), encoding="utf-8")
    log.info(
        "Auditoría completada: de %d enviadas quedarían %d obras únicas (%d%% descartado). Reporte: %s",
        len(historico),
        len(unicas_post),
        round(100 * (len(historico) - len(unicas_post)) / len(historico)),
        destino_md,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resumen automático de licitaciones")
    parser.add_argument("--sin-enviar", action="store_true",
                        help="Genera el reporte pero no envía el mail ni marca licitaciones como enviadas")
    parser.add_argument("--si-corresponde", action="store_true",
                        help="Ejecuta solo en días programados (Lun a Vie) si el ciclo del día aún no corrió")
    parser.add_argument("--auditar-historico", nargs="?", const=60, type=int, default=0,
                        help="Audita las últimas N licitaciones enviadas contra el nuevo filtro IA sin modificar la DB")
    args = parser.parse_args(argv)

    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cfg = tomllib.loads((RAIZ / "config.toml").read_text(encoding="utf-8"))
    load_dotenv(RAIZ / ".env")

    ruta_db_real = RAIZ / cfg["general"]["base_de_datos"]
    zona = ZoneInfo(cfg["general"]["zona_horaria"])
    ahora = datetime.now(zona)
    cfg_prog = cfg.get("programacion", {})
    dias_prog = tuple(int(d) for d in cfg_prog.get("dias_semana", [0, 1, 2, 3, 4]))
    hora_prog = int(cfg_prog.get("hora", 8))

    if args.si_corresponde and not args.sin_enviar and not args.auditar_historico:
        # Nunca ejecutar automáticamente sábados ni domingos (ni días fuera de dias_semana)
        if ahora.weekday() not in dias_prog:
            return 0
        objetivo = ultimo_dia_programado(ahora, dias_semana=dias_prog, hora_programada=hora_prog)
        if ruta_db_real.exists() and BaseDatos(ruta_db_real).ya_corrio_desde(objetivo):
            return 0

    _configurar_log(ruta_db_real.parent)
    marca = ahora.isoformat(timespec="seconds")
    fecha_legible = ahora.strftime("%d/%m/%Y %H:%M")
    salida = RAIZ / cfg["general"]["carpeta_salida"]

    with _bloqueo_corrida(ruta_db_real.parent / ".ejecucion.lock") as adquirido:
        if not adquirido:
            log.info("Ya hay otra corrida de licitaciones en ejecución; se omite este disparo.")
            return 0

        if args.si_corresponde:
            log.info(
                "Disparo automático activado: ciclo pendiente desde %s. Verificando conexión de red...",
                ultimo_dia_programado(ahora, dias_semana=dias_prog, hora_programada=hora_prog),
            )
            if not _esperar_red(max_espera=60):
                log.warning("Sin conexión a Internet tras esperar 60s; se reintentará en el próximo chequeo.")
                return 1

        return _ejecutar_flujo(args, cfg, ruta_db_real, salida, ahora, marca, fecha_legible)


def _ejecutar_flujo(
    args: argparse.Namespace,
    cfg: dict,
    ruta_db_real: Path,
    salida: Path,
    ahora: datetime,
    marca: str,
    fecha_legible: str,
) -> int:

    try:
        analizador = _crear_analizador(cfg)
    except FaltaClaveIA as exc:
        log.error("%s", exc)
        return 2

    if args.auditar_historico and args.auditar_historico > 0:
        return _ejecutar_auditoria_historico(ruta_db_real, salida, analizador, args.auditar_historico, marca)

    if args.sin_enviar:
        salida.mkdir(parents=True, exist_ok=True)
        ruta_db = salida / "test_temp.db"
        if ruta_db_real.exists():
            shutil.copy2(ruta_db_real, ruta_db)
        elif ruta_db.exists():
            ruta_db.unlink()
    else:
        ruta_db = ruta_db_real

    db = BaseDatos(ruta_db)
    db.sincronizar_claves_historicas()
    claves_hist = db.obtener_claves_enviadas()

    web = ClienteWeb()
    cfg_filtros = cfg.get("filtros", {})
    presupuesto_minimo = float(cfg_filtros.get("presupuesto_minimo_pesos", 0))
    descartar_sin_presupuesto = bool(cfg_filtros.get("descartar_si_sin_presupuesto", False))

    # 1) Recolectar candidatos crudos por fuente
    estados: list[reporte.EstadoFuente] = []
    candidatos_por_fuente: list[tuple[reporte.EstadoFuente, list[Licitacion]]] = []
    uids_vistos_corrida: set[str] = set()
    cola_ia: list[tuple[reporte.EstadoFuente, Licitacion]] = []

    for clave in cfg["fuentes"]["activas"]:
        clase = REGISTRO.get(clave)
        if clase is None:
            log.error("Fuente '%s' en config.toml no existe en el código", clave)
            continue
        fuente = clase(web)
        estado = reporte.EstadoFuente(clave=clave, nombre=fuente.nombre, url=fuente.url, estado="ok")
        nuevos_candidatos: list[Licitacion] = []
        try:
            encontradas = fuente.recolectar()
            estado.visibles = len(encontradas)
            for lic in encontradas:
                if db.ya_cerrado_uid(lic.uid) or lic.uid in uids_vistos_corrida:
                    continue
                if extraer_claves_canonicas(lic) & claves_hist:
                    continue
                uids_vistos_corrida.add(lic.uid)
                nuevos_candidatos.append(lic)
                cola_ia.append((estado, lic))
        except EstructuraCambiada as exc:
            estado.estado, estado.mensaje = "error", str(exc)
            log.error("%s: %s", clave, estado.mensaje)
        except Exception as exc:
            if "Timeout" in type(exc).__name__ and "Connect" in type(exc).__name__:
                estado.mensaje = (
                    "El portal no aceptó la conexión desde este equipo (posible bloqueo geográfico de "
                    "servidores en el exterior, como los de GitHub). Funciona al ejecutar desde la PC local."
                )
            else:
                estado.mensaje = f"Servidor no disponible ({type(exc).__name__}: {exc})"
            estado.estado = "error"
            log.exception("%s: error al recolectar", clave)
        estados.append(estado)
        candidatos_por_fuente.append((estado, nuevos_candidatos))

    # 2) Análisis estructurado y clasificación con IA (con caché SQLite)
    if cola_ia:
        evaluados = analizador.analizar_con_cache(
            [item[1] for item in cola_ia],
            cache_getter=db.obtener_analisis_ia,
            cache_setter=lambda h, u, r: db.guardar_analisis_ia(h, u, r, marca),
        )
        for (estado, _), (lic_cruda, res_ia) in zip(cola_ia, evaluados):
            pertinente, lic_limpia = aplicar_resultado_ia(lic_cruda, res_ia)
            cumple_monto = cumple_filtro_monto(
                lic_limpia.presupuesto_oficial, presupuesto_minimo, descartar_sin_presupuesto
            )
            if pertinente and cumple_monto:
                if db.guardar(lic_limpia, marca):
                    estado.nuevas += 1
            else:
                db.guardar(lic_limpia, marca)
                db.marcar_enviadas([lic_limpia.uid], f"{marca}_no_pertinente")
                log.info(
                    "Descartada [%s | %s]: %s (%s)",
                    lic_limpia.fuente,
                    lic_limpia.categoria_obra or "no_pertinente",
                    lic_limpia.objeto[:90],
                    res_ia.get("motivo", "fuera de perfil"),
                )

    for estado in estados:
        db.registrar_consulta(estado.clave, marca, estado.estado, estado.visibles, estado.nuevas, estado.mensaje)
        estado.racha = db.racha_sin_resultados(estado.clave)
        estado.alerta = estado.estado == "error"
        if estado.estado == "ok":
            log.info("%s: %d visibles, %d nuevas", estado.clave, estado.visibles, estado.nuevas)

    # 3) Consolidación de pendientes, validación IA de legados si los hubiera y deduplicación canónica
    pendientes_raw = db.pendientes()
    sin_ia = [lic for lic in pendientes_raw if not lic.categoria_obra]
    con_ia = [lic for lic in pendientes_raw if lic.categoria_obra]

    pendientes_evaluadas: list[Licitacion] = list(con_ia)
    if sin_ia:
        re_eval = analizador.analizar_con_cache(
            sin_ia,
            cache_getter=db.obtener_analisis_ia,
            cache_setter=lambda h, u, r: db.guardar_analisis_ia(h, u, r, marca),
        )
        descartadas_legado: list[str] = []
        for lic_cruda, res_ia in re_eval:
            pertinente, lic_limpia = aplicar_resultado_ia(lic_cruda, res_ia)
            if pertinente and cumple_filtro_monto(
                lic_limpia.presupuesto_oficial, presupuesto_minimo, descartar_sin_presupuesto
            ):
                db.guardar(lic_limpia, marca)
                pendientes_evaluadas.append(lic_limpia)
            else:
                descartadas_legado.append(lic_limpia.uid)
        if descartadas_legado:
            db.marcar_enviadas(descartadas_legado, f"{marca}_no_pertinente")

    pendientes, duplicadas = deduplicar(pendientes_evaluadas, db.enviadas(), db.obtener_claves_enviadas())
    if duplicadas:
        db.marcar_enviadas([lic.uid for lic in duplicadas], f"{marca}_duplicada")
        log.info("Descartadas %d licitaciones duplicadas (misma obra en otra edición o portal)", len(duplicadas))

    hay_problemas = any(s.estado == "error" or s.alerta for s in estados)
    if not pendientes and not hay_problemas and not cfg["mail"]["enviar_si_no_hay_novedades"]:
        log.info("Sin novedades; no se envía mail (según config.toml)")
        return 0

    salida.mkdir(parents=True, exist_ok=True)
    nombre = f"licitaciones_{ahora.strftime('%Y-%m-%d_%H%M')}"
    html = reporte.generar_html(pendientes, estados, fecha_legible)
    texto = reporte.generar_texto(pendientes, estados, fecha_legible)
    (salida / f"{nombre}.html").write_text(html, encoding="utf-8")
    pdf = reporte.generar_pdf(pendientes, estados, fecha_legible, salida / f"{nombre}.pdf")
    log.info("Reporte generado: %s (%d licitaciones)", pdf, len(pendientes))

    # 4) Enviar. Solo si el envío sale bien se marcan como enviadas.
    if args.sin_enviar:
        log.info("Modo --sin-enviar: no se envió el mail ni se marcó nada como enviado")
        return 0
    destinatarios = [d.strip() for d in os.getenv("MAIL_DESTINATARIOS", "").split(",") if d.strip()]
    try:
        correo.enviar(
            usuario=os.getenv("GMAIL_USUARIO", "").strip(),
            clave=os.getenv("GMAIL_CLAVE_APLICACION", "").strip(),
            destinatarios=destinatarios,
            asunto=cfg["mail"]["asunto"].format(fecha=ahora.strftime("%d/%m/%Y")),
            texto=texto, html=html, pdf=pdf,
        )
    except correo.FaltanCredenciales as exc:
        log.warning("%s. El reporte quedó guardado en %s", exc, salida)
        return 2
    except Exception:
        log.exception("Falló el envío del mail; las licitaciones quedan pendientes para el próximo envío")
        return 1
    db.marcar_enviadas([lic.uid for lic in pendientes], marca)
    log.info("Mail enviado a %s", ", ".join(destinatarios))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
