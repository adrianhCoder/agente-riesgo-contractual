"""Embeddings: Gemini (gemini-embedding-001, 768 dimensiones) o un hash determinista sin red.

Gemini distingue la tarea: RETRIEVAL_DOCUMENT para lo que se indexa y RETRIEVAL_QUERY para
lo que se busca. Con 768 dimensiones (en vez de 3072) el vector no viene normalizado, así
que se normaliza aquí: el producto punto es entonces la similitud coseno.

`EmbedderHash` existe para pruebas y para correr sin llave: no entiende sinónimos, pero es
determinista y gratuito, así que las pruebas automáticas no dependen de la red.
"""

from __future__ import annotations

import hashlib
import math
from collections import OrderedDict
from typing import Protocol

from app.almacen.base import tokens


class Embedder(Protocol):
    modelo: str
    dimension: int
    caracteres_procesados: int

    def documentos(self, textos: list[str]) -> list[list[float]]: ...

    def consultas(self, textos: list[str]) -> list[list[float]]: ...


def _normalizar(v: list[float]) -> list[float]:
    norma = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norma for x in v]


class EmbedderGemini:
    LOTE = 100

    def __init__(self, api_key: str, modelo: str = "gemini-embedding-001", dimension: int = 768,
                 timeout_s: float = 30.0) -> None:
        from google import genai
        from google.genai import types

        self._types = types
        self._cliente = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
        self.modelo = modelo
        self.dimension = dimension
        self.caracteres_procesados = 0
        self._cache: OrderedDict[str, list[float]] = OrderedDict()

    def _embed(self, textos: list[str], tarea: str) -> list[list[float]]:
        salida: list[list[float]] = []
        for i in range(0, len(textos), self.LOTE):
            lote = textos[i : i + self.LOTE]
            r = self._cliente.models.embed_content(
                model=self.modelo,
                contents=lote,
                config=self._types.EmbedContentConfig(task_type=tarea, output_dimensionality=self.dimension),
            )
            salida.extend(_normalizar(list(e.values)) for e in r.embeddings)
            self.caracteres_procesados += sum(len(t) for t in lote)
        return salida

    def documentos(self, textos: list[str]) -> list[list[float]]:
        return self._embed(textos, "RETRIEVAL_DOCUMENT") if textos else []

    def consultas(self, textos: list[str]) -> list[list[float]]:
        """Con caché LRU: la misma cláusula consultada dos veces no se vuelve a pagar."""
        faltantes = [t for t in dict.fromkeys(textos) if t not in self._cache]
        if faltantes:
            for texto, vec in zip(faltantes, self._embed(faltantes, "RETRIEVAL_QUERY"), strict=True):
                self._cache[texto] = vec
        for t in textos:
            self._cache.move_to_end(t)
        while len(self._cache) > 2000:
            self._cache.popitem(last=False)
        return [self._cache[t] for t in textos]


class EmbedderHash:
    """Bolsa de raíces y bigramas proyectada con hashing a `dimension` posiciones."""

    def __init__(self, dimension: int = 256) -> None:
        self.modelo = "hash"
        self.dimension = dimension
        self.caracteres_procesados = 0

    def _uno(self, texto: str) -> list[float]:
        v = [0.0] * self.dimension
        toks = tokens(texto)
        for t in toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]:
            h = int(hashlib.md5(t.encode()).hexdigest(), 16)
            v[h % self.dimension] += 1.0 if (h >> 8) % 2 else -1.0
        return _normalizar(v)

    def documentos(self, textos: list[str]) -> list[list[float]]:
        return [self._uno(t) for t in textos]

    def consultas(self, textos: list[str]) -> list[list[float]]:
        return [self._uno(t) for t in textos]
