"""Memoria del sistema (SQLite, un solo archivo local, costo cero).

Guarda:
- Cada licitación vista y si ya fue enviada por mail (o descartada).
- Identidades canónicas de licitaciones ya enviadas (`claves_enviadas`) para no repetir jamás.
- Caché de análisis estructurados de IA (`analisis_ia`) para ahorrar cuota ante reintentos.
- Cada consulta a cada fuente, para detectar fuentes caídas o rediseñadas.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .identidad import extraer_claves_canonicas
from .modelo import Licitacion

ESQUEMA = """
CREATE TABLE IF NOT EXISTS licitaciones (
    uid TEXT PRIMARY KEY,
    fuente TEXT NOT NULL,
    datos TEXT NOT NULL,
    detectada_en TEXT NOT NULL,
    enviada_en TEXT
);
CREATE TABLE IF NOT EXISTS consultas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fuente TEXT NOT NULL,
    fecha TEXT NOT NULL,
    estado TEXT NOT NULL,          -- 'ok' o 'error'
    visibles INTEGER NOT NULL,     -- licitaciones que mostraba la página
    nuevas INTEGER NOT NULL,
    mensaje TEXT
);
CREATE TABLE IF NOT EXISTS analisis_ia (
    hash_contenido TEXT PRIMARY KEY,
    uid TEXT,
    resultado_json TEXT NOT NULL,
    fecha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS claves_enviadas (
    clave TEXT PRIMARY KEY,
    uid TEXT NOT NULL,
    fecha TEXT NOT NULL
);
"""


class BaseDatos:
    def __init__(self, ruta: str | Path) -> None:
        if str(ruta) != ":memory:":
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(ruta)
        self.con.executescript(ESQUEMA)

    def guardar(self, lic: Licitacion, ahora: str) -> bool:
        """Guarda la licitación. Devuelve True si es nueva.

        Si ya existía y todavía no se envió, actualiza sus datos (por si la fuente o IA los mejoró).
        """
        datos = json.dumps(lic.a_dict(), ensure_ascii=False)
        with self.con:
            cur = self.con.execute(
                "INSERT OR IGNORE INTO licitaciones (uid, fuente, datos, detectada_en) VALUES (?, ?, ?, ?)",
                (lic.uid, lic.fuente, datos, ahora),
            )
            if cur.rowcount == 1:
                return True
            self.con.execute(
                "UPDATE licitaciones SET datos = ? WHERE uid = ? AND enviada_en IS NULL",
                (datos, lic.uid),
            )
            return False

    def ya_cerrado_uid(self, uid: str) -> bool:
        """True si el UID ya fue enviado o descartado en una corrida anterior."""
        row = self.con.execute(
            "SELECT 1 FROM licitaciones WHERE uid = ? AND enviada_en IS NOT NULL",
            (uid,),
        ).fetchone()
        return row is not None

    def pendientes(self) -> list[Licitacion]:
        filas = self.con.execute(
            "SELECT datos FROM licitaciones WHERE enviada_en IS NULL ORDER BY fuente, detectada_en"
        ).fetchall()
        return [Licitacion.desde_dict(json.loads(f[0])) for f in filas]

    def enviadas(self, limite: int | None = None) -> list[Licitacion]:
        """Licitaciones ya enviadas por mail (sin las descartadas por filtro o duplicado)."""
        sql = (
            "SELECT datos FROM licitaciones WHERE enviada_en IS NOT NULL "
            "AND enviada_en NOT LIKE '%_no_pertinente' AND enviada_en NOT LIKE '%_duplicada' "
            "ORDER BY enviada_en DESC"
        )
        if limite is not None and limite > 0:
            filas = self.con.execute(f"{sql} LIMIT ?", (int(limite),)).fetchall()
        else:
            filas = self.con.execute(sql).fetchall()
        return [Licitacion.desde_dict(json.loads(f[0])) for f in filas]

    def obtener_claves_enviadas(self) -> set[str]:
        filas = self.con.execute("SELECT clave FROM claves_enviadas").fetchall()
        return {f[0] for f in filas}

    def sincronizar_claves_historicas(self) -> int:
        """Indexa las claves canónicas de todas las licitaciones ya enviadas en la DB."""
        filas = self.con.execute(
            "SELECT uid, datos, enviada_en FROM licitaciones WHERE enviada_en IS NOT NULL "
            "AND enviada_en NOT LIKE '%_no_pertinente' AND enviada_en NOT LIKE '%_duplicada'"
        ).fetchall()
        nuevas = 0
        with self.con:
            for uid, raw, fecha in filas:
                lic = Licitacion.desde_dict(json.loads(raw))
                for clave in extraer_claves_canonicas(lic):
                    cur = self.con.execute(
                        "INSERT OR IGNORE INTO claves_enviadas (clave, uid, fecha) VALUES (?, ?, ?)",
                        (clave, uid, fecha or ""),
                    )
                    nuevas += cur.rowcount
        return nuevas

    def marcar_enviadas(self, uids: list[str], ahora: str) -> None:
        if not uids:
            return
        es_envio_real = not (ahora.endswith("_no_pertinente") or ahora.endswith("_duplicada"))
        with self.con:
            self.con.executemany(
                "UPDATE licitaciones SET enviada_en = ? WHERE uid = ?", [(ahora, u) for u in uids]
            )
            if es_envio_real:
                for u in uids:
                    row = self.con.execute("SELECT datos FROM licitaciones WHERE uid = ?", (u,)).fetchone()
                    if row:
                        lic = Licitacion.desde_dict(json.loads(row[0]))
                        for clave in extraer_claves_canonicas(lic):
                            self.con.execute(
                                "INSERT OR IGNORE INTO claves_enviadas (clave, uid, fecha) VALUES (?, ?, ?)",
                                (clave, u, ahora),
                            )

    def obtener_analisis_ia(self, hash_contenido: str) -> dict | None:
        row = self.con.execute(
            "SELECT resultado_json FROM analisis_ia WHERE hash_contenido = ?",
            (hash_contenido,),
        ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0])
        except Exception:
            return None

    def guardar_analisis_ia(self, hash_contenido: str, uid: str, resultado: dict, ahora: str) -> None:
        with self.con:
            self.con.execute(
                "INSERT OR REPLACE INTO analisis_ia (hash_contenido, uid, resultado_json, fecha) VALUES (?, ?, ?, ?)",
                (hash_contenido, uid, json.dumps(resultado, ensure_ascii=False), ahora),
            )

    def registrar_consulta(self, fuente: str, ahora: str, estado: str, visibles: int, nuevas: int,
                           mensaje: str = "") -> None:
        with self.con:
            self.con.execute(
                "INSERT INTO consultas (fuente, fecha, estado, visibles, nuevas, mensaje) VALUES (?, ?, ?, ?, ?, ?)",
                (fuente, ahora, estado, visibles, nuevas, mensaje),
            )

    def racha_sin_resultados(self, fuente: str) -> int:
        """Cuántas consultas seguidas (las más recientes) terminaron en error o con 0 visibles."""
        filas = self.con.execute(
            "SELECT estado, visibles FROM consultas WHERE fuente = ? ORDER BY id DESC LIMIT 50", (fuente,)
        ).fetchall()
        racha = 0
        for estado, visibles in filas:
            if estado == "ok" and visibles > 0:
                break
            racha += 1
        return racha

    def ya_corrio_desde(self, fecha_iso: str, min_fuentes: int = 10) -> bool:
        """True si ya se registró una corrida completa en o después de `fecha_iso` (YYYY-MM-DD)."""
        row = self.con.execute(
            "SELECT COUNT(DISTINCT fuente) FROM consultas WHERE substr(fecha, 1, 10) >= ?",
            (fecha_iso,),
        ).fetchone()
        return bool(row and row[0] >= min_fuentes)
