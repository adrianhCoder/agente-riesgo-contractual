"""Búsqueda híbrida: vectorial (pgvector) + léxica (full-text), fusionadas con RRF.

Por qué híbrida: la búsqueda vectorial encuentra paráfrasis ("incidente de seguridad" ≈
"vulneración de seguridad") y la léxica no falla con términos exactos ("NOM-151", "factura",
"30 días"). Reciprocal Rank Fusion combina ambas listas por posición, sin calibrar escalas:
score = Σ 1 / (60 + rank). Cada resultado conserva sus puntajes originales para la traza.
"""

from __future__ import annotations

import logging

from app.almacen.base import Almacen
from app.esquemas import ResultadoBusqueda
from app.recuperacion.embeddings import Embedder

K_RRF = 60
logger = logging.getLogger("agente")


def fusionar_rrf(
    vectorial: list[tuple[str, float]], lexica: list[tuple[str, float]], k: int = K_RRF
) -> list[tuple[str, float, dict]]:
    """Devuelve [(chunk_id, score_rrf, detalle)] ordenado de mayor a menor."""
    detalle: dict[str, dict] = {}
    for nombre, lista in (("vector", vectorial), ("texto", lexica)):
        for rank, (cid, puntaje) in enumerate(lista, start=1):
            d = detalle.setdefault(cid, {"score": 0.0})
            d["score"] += 1.0 / (k + rank)
            d[f"rank_{nombre}"] = rank
            d[f"puntaje_{nombre}"] = puntaje
    return sorted(((cid, d["score"], d) for cid, d in detalle.items()), key=lambda x: x[1], reverse=True)


class Buscador:
    def __init__(self, almacen: Almacen, embedder: Embedder, k_candidatos: int = 20) -> None:
        self.almacen = almacen
        self.embedder = embedder
        self.k_candidatos = k_candidatos

    def buscar(self, consultas: list[str], doc_ids: list[str], k: int,
               avisos: list[str] | None = None) -> list[list[ResultadoBusqueda]]:
        """Una lista de resultados por consulta. Los embeddings de todas las consultas se
        piden en un solo lote (una llamada a la API aunque sean 12 cláusulas).

        Si la API de embeddings falla, la búsqueda sigue solo con texto completo y lo anota
        en `avisos`: la respuesta pierde paráfrasis, pero no se cae ni pierde lo demás."""
        if not consultas or not doc_ids:
            return [[] for _ in consultas]
        try:
            vectores: list[list[float] | None] = list(self.embedder.consultas(consultas))
        except Exception as e:  # red, cuota, llave inválida: cualquier falla del proveedor
            logger.warning("Embeddings no disponibles; búsqueda solo por texto: %s", e)
            if avisos is not None:
                avisos.append(f"embeddings no disponibles ({type(e).__name__}): búsqueda solo por texto completo")
            vectores = [None] * len(consultas)
        cache_chunks: dict = {}
        salida: list[list[ResultadoBusqueda]] = []
        for consulta, vector in zip(consultas, vectores, strict=True):
            vec = self.almacen.buscar_vector(vector, doc_ids, self.k_candidatos) if vector is not None else []
            lex = self.almacen.buscar_texto(consulta, doc_ids, self.k_candidatos)
            resultados = []
            for cid, score, d in fusionar_rrf(vec, lex)[:k]:
                if cid not in cache_chunks:
                    cache_chunks[cid] = self.almacen.chunk(cid)
                chunk = cache_chunks[cid]
                if chunk is None:
                    continue
                resultados.append(
                    ResultadoBusqueda(
                        chunk=chunk, score=round(score, 5),
                        rank_vector=d.get("rank_vector"), similitud=_r(d.get("puntaje_vector")),
                        rank_texto=d.get("rank_texto"), score_texto=_r(d.get("puntaje_texto")),
                    )
                )
            salida.append(resultados)
        return salida


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)
