"""Formato único de licitación.

Cada fuente, sin importar cómo sea su página, entrega objetos de este tipo.
Así el resto del sistema (base de datos, PDF, mail) no necesita saber de dónde vino cada dato.

Regla de precisión: los textos se guardan tal cual aparecen en la fuente.
Nunca se calculan, convierten ni redondean montos o fechas.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

NO_INFORMADO = "No informado en la web"
MAX_TEXTO_ORIGINAL = 4000


@dataclass
class Licitacion:
    fuente: str              # clave interna de la fuente, ej. "aubasa"
    id_fuente: str           # identificador estable dentro de esa fuente
    organismo: str
    numero: str              # número de licitación / expediente, tal cual figura
    objeto: str
    link: str                # enlace a la publicación o documentación oficial
    presupuesto_oficial: str = NO_INFORMADO
    recepcion_ofertas: str = NO_INFORMADO
    apertura: str = NO_INFORMADO
    valor_pliego: str = NO_INFORMADO
    lugar_consulta: str = NO_INFORMADO
    extra: dict[str, str] = field(default_factory=dict)  # campos que la fuente publica y no mapeamos
    texto_original: str = ""
    es_fuente_exclusiva_obra: bool = False
    codigo_proceso: str = ""
    categoria_obra: str = ""

    @property
    def uid(self) -> str:
        """Identificador único global, usado para no repetir envíos."""
        return f"{self.fuente}:{self.id_fuente}"

    @property
    def firma(self) -> str:
        """Huella de contenido (objeto + fecha de apertura), independiente de la fuente y de la edición."""
        from .identidad import _fecha_clave, _normalizar
        return f"{_normalizar(self.objeto)[:150]}|{_fecha_clave(self.apertura)}"

    def a_dict(self) -> dict:
        datos = asdict(self)
        if datos.get("texto_original"):
            datos["texto_original"] = datos["texto_original"][:MAX_TEXTO_ORIGINAL]
        return datos

    @classmethod
    def desde_dict(cls, datos: dict) -> "Licitacion":
        validos = {f.name for f in fields(cls)}
        filtrados = {k: v for k, v in datos.items() if k in validos}
        return cls(**filtrados)


def deduplicar(
    licitaciones: list[Licitacion],
    ya_vistas: list[Licitacion] | None = None,
    claves_historicas: set[str] | None = None,
) -> tuple[list[Licitacion], list[Licitacion]]:
    """Delega en el motor de identidad canónica."""
    from .identidad import deduplicar as _dedup
    return _dedup(licitaciones, ya_vistas=ya_vistas, claves_historicas=claves_historicas)


def son_la_misma(a: Licitacion, b: Licitacion) -> bool:
    """Delega en el motor de identidad canónica."""
    from .identidad import son_la_misma as _misma
    return _misma(a, b)
