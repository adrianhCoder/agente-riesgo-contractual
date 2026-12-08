"""Almacén en memoria: misma interfaz que pgvector, para pruebas y para correr sin Docker.

Vector: similitud coseno (los embeddings llegan normalizados). Texto: BM25 sobre tokens
normalizados. Pensado para decenas o cientos de chunks, no para producción.
"""

from __future__ import annotations

import math
import threading
from collections import Counter

from app.almacen.base import tokens
from app.esquemas import Chunk, Documento, SolicitudAprobacion


class AlmacenMemoria:
    def __init__(self) -> None:
        self._docs: dict[str, Documento] = {}
        self._chunks: dict[str, Chunk] = {}
        self._vectores: dict[str, list[float]] = {}
        self._solicitudes: dict[str, SolicitudAprobacion] = {}
        self._lock = threading.Lock()

    def inicializar(self) -> None:
        return None

    # ------------------------------------------------------------------ documentos
    def hash_documento(self, doc_id: str) -> str | None:
        doc = self._docs.get(doc_id)
        return doc.sha256 if doc else None

    def guardar_documento(self, doc: Documento, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        with self._lock:
            self._borrar(doc.doc_id)
            self._docs[doc.doc_id] = doc
            for chunk, vec in zip(chunks, embeddings, strict=True):
                self._chunks[chunk.chunk_id] = chunk
                self._vectores[chunk.chunk_id] = vec

    def eliminar_documento(self, doc_id: str) -> None:
        with self._lock:
            self._borrar(doc_id)

    def _borrar(self, doc_id: str) -> None:
        self._docs.pop(doc_id, None)
        for cid in [c for c, ch in self._chunks.items() if ch.doc_id == doc_id]:
            self._chunks.pop(cid, None)
            self._vectores.pop(cid, None)

    def documentos(self, tipo: str | None = None) -> list[Documento]:
        return sorted((d for d in self._docs.values() if tipo in (None, d.tipo)), key=lambda d: d.doc_id)

    def documento(self, doc_id: str) -> Documento | None:
        return self._docs.get(doc_id)

    def chunks_de(self, doc_id: str) -> list[Chunk]:
        return sorted((c for c in self._chunks.values() if c.doc_id == doc_id), key=lambda c: c.orden)

    def chunk(self, chunk_id: str) -> Chunk | None:
        return self._chunks.get(chunk_id)

    # ------------------------------------------------------------------ búsqueda
    def buscar_vector(self, vector: list[float], doc_ids: list[str], k: int) -> list[tuple[str, float]]:
        permitidos = set(doc_ids)
        puntajes = [
            (cid, sum(a * b for a, b in zip(vector, vec, strict=False)))
            for cid, vec in self._vectores.items()
            if self._chunks[cid].doc_id in permitidos
        ]
        return sorted(puntajes, key=lambda x: x[1], reverse=True)[:k]

    def buscar_texto(self, consulta: str, doc_ids: list[str], k: int) -> list[tuple[str, float]]:
        """BM25 (k1=1.2, b=0.75) sobre los chunks permitidos."""
        permitidos = [c for c in self._chunks.values() if c.doc_id in set(doc_ids)]
        terminos = set(tokens(consulta))
        if not permitidos or not terminos:
            return []
        docs_tokens = {c.chunk_id: tokens(f"{c.titulo or ''} {c.texto}") for c in permitidos}
        n = len(docs_tokens)
        promedio = sum(len(t) for t in docs_tokens.values()) / n
        df = Counter(t for toks in docs_tokens.values() for t in set(toks))
        puntajes = []
        for cid, toks in docs_tokens.items():
            tf = Counter(toks)
            score = 0.0
            for t in terminos:
                if tf[t] == 0:
                    continue
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf[t] * 2.2 / (tf[t] + 1.2 * (0.25 + 0.75 * len(toks) / promedio))
            if score > 0:
                puntajes.append((cid, score))
        return sorted(puntajes, key=lambda x: x[1], reverse=True)[:k]

    # ------------------------------------------------------------------ solicitudes
    def crear_solicitud(self, solicitud: SolicitudAprobacion) -> None:
        self._solicitudes[solicitud.solicitud_id] = solicitud

    def actualizar_solicitud(self, solicitud: SolicitudAprobacion) -> None:
        self._solicitudes[solicitud.solicitud_id] = solicitud

    def solicitud(self, solicitud_id: str) -> SolicitudAprobacion | None:
        return self._solicitudes.get(solicitud_id)

    def solicitudes(self, estado: str | None = None) -> list[SolicitudAprobacion]:
        return sorted(
            (s for s in self._solicitudes.values() if estado in (None, s.estado)),
            key=lambda s: s.creada,
            reverse=True,
        )
