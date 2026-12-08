"""Contrato común de los almacenes (memoria y PostgreSQL + pgvector) y utilidades léxicas.

El resto del sistema solo conoce esta interfaz: el buscador híbrido, la ingesta y las
herramientas funcionan igual con la base en memoria (pruebas, sin Docker) y con pgvector.
"""

from __future__ import annotations

import re
from typing import Protocol

from app.esquemas import Chunk, Documento, SolicitudAprobacion
from app.ingesta.parsers import sin_acentos

STOPWORDS = set(
    """a al algo algun alguna algunas alguno algunos ante antes como con contra cual cuando de del desde
    donde durante e el ella ellas ello ellos en entre era es esa esas ese eso esos esta estas este esto estos
    fue fueron ha han hasta hay la las le les lo los mas me mi mis mucho muy nada ni no nos nuestra nuestro
    nuestras nuestros o otra otras otro otros para pero poco por porque que quien se sea segun ser si sin
    sobre su sus tal tambien te tiene tienen todo todos tu un una unas uno unos y ya cualquier cada""".split()
)


def tokens(texto: str) -> list[str]:
    """Tokens normalizados para búsqueda léxica en memoria: sin acentos, sin stopwords y
    recortados a 6 letras (raíz aproximada: notificar/notificará → 'notifi')."""
    palabras = re.findall(r"[a-z0-9ñ]+", sin_acentos(texto.lower()))
    return [p[:6] for p in palabras if len(p) > 2 and p not in STOPWORDS]


def terminos_tsquery(texto: str) -> str:
    """Términos para to_tsquery('spanish', …) unidos con OR; solo letras y dígitos."""
    vistos: list[str] = []
    for p in re.findall(r"\w+", texto.lower()):
        if len(p) > 2 and sin_acentos(p) not in STOPWORDS and p not in vistos:
            vistos.append(p)
    return " | ".join(vistos[:64])


class Almacen(Protocol):
    def inicializar(self) -> None: ...

    def hash_documento(self, doc_id: str) -> str | None: ...

    def guardar_documento(self, doc: Documento, chunks: list[Chunk], embeddings: list[list[float]]) -> None: ...

    def eliminar_documento(self, doc_id: str) -> None: ...

    def documentos(self, tipo: str | None = None) -> list[Documento]: ...

    def documento(self, doc_id: str) -> Documento | None: ...

    def chunks_de(self, doc_id: str) -> list[Chunk]: ...

    def buscar_vector(self, vector: list[float], doc_ids: list[str], k: int) -> list[tuple[str, float]]: ...

    def buscar_texto(self, consulta: str, doc_ids: list[str], k: int) -> list[tuple[str, float]]: ...

    def chunk(self, chunk_id: str) -> Chunk | None: ...

    def crear_solicitud(self, solicitud: SolicitudAprobacion) -> None: ...

    def actualizar_solicitud(self, solicitud: SolicitudAprobacion) -> None: ...

    def solicitud(self, solicitud_id: str) -> SolicitudAprobacion | None: ...

    def solicitudes(self, estado: str | None = None) -> list[SolicitudAprobacion]: ...
