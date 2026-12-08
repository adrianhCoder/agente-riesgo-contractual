"""Ingesta incremental: solo se reindexa lo que cambió (hash SHA-256 del texto normalizado).

Flujo por archivo: parsear → comparar hash con el almacén → si cambió, vectorizar sus chunks
y reemplazar el documento completo (borrar + insertar en una transacción). Un archivo que
desaparece de data/ se elimina del índice. Lo usan `make ingest`, el arranque de la API y
`POST /api/documentos` (la política o el contrato nuevos de la sesión en vivo).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.almacen.base import Almacen
from app.ingesta.parsers import ErrorDeFormato, parsear_documento, sha256_texto, texto_para_embedding
from app.recuperacion.embeddings import Embedder

CARPETAS = {"politica": "politicas", "contrato": "contratos"}
EXTENSIONES = {".md", ".txt"}


@dataclass
class ResultadoIngesta:
    archivo: str
    estado: str  # nuevo | actualizado | sin_cambios | eliminado | error
    doc_id: str | None = None
    chunks: int = 0
    advertencias: list[str] = field(default_factory=list)
    error: str | None = None

    def a_dict(self) -> dict:
        return asdict(self)


def huella_indexacion(sha_contenido: str, embedder: Embedder) -> str:
    return sha256_texto(f"{sha_contenido}|{embedder.modelo}|{getattr(embedder, 'dimension', '')}")


def ingestar_texto(texto: str, archivo: str, tipo: str | None, almacen: Almacen, embedder: Embedder) -> ResultadoIngesta:
    try:
        doc, chunks = parsear_documento(texto, archivo, tipo)
    except ErrorDeFormato as e:
        return ResultadoIngesta(archivo=archivo, estado="error", error=str(e))
    # huella = contenido + modelo de embeddings: si cambia el modelo o la dimensión, se reindexa
    # (si no, quedarían mezclados vectores de dos espacios distintos sin ningún aviso)
    doc = doc.model_copy(update={"sha256": huella_indexacion(doc.sha256, embedder)})
    previo = almacen.hash_documento(doc.doc_id)
    advertencias = list(doc.metadata.get("advertencias", []))
    if previo == doc.sha256:
        return ResultadoIngesta(archivo, "sin_cambios", doc.doc_id, len(chunks), advertencias)
    vectores = embedder.documentos([texto_para_embedding(c, doc) for c in chunks])
    almacen.guardar_documento(doc, chunks, vectores)
    return ResultadoIngesta(archivo, "nuevo" if previo is None else "actualizado", doc.doc_id, len(chunks), advertencias)


def ingestar_directorio(data_dir: Path, almacen: Almacen, embedder: Embedder) -> list[ResultadoIngesta]:
    resultados: list[ResultadoIngesta] = []
    vistos: dict[str, str] = {}
    for tipo, carpeta in CARPETAS.items():
        for ruta in sorted((data_dir / carpeta).glob("*")):
            if ruta.suffix.lower() not in EXTENSIONES:
                continue
            relativo = f"{carpeta}/{ruta.name}"
            r = ingestar_texto(ruta.read_text(encoding="utf-8"), relativo, tipo, almacen, embedder)
            if r.doc_id and r.doc_id in vistos:
                r.advertencias.append(f"{r.doc_id} también está en {vistos[r.doc_id]}; prevalece este archivo")
            if r.doc_id:
                vistos[r.doc_id] = relativo
            resultados.append(r)
    # documentos cuyo archivo ya no existe
    for doc in almacen.documentos():
        if doc.archivo and doc.doc_id not in vistos and not (data_dir / doc.archivo).exists():
            almacen.eliminar_documento(doc.doc_id)
            resultados.append(ResultadoIngesta(doc.archivo, "eliminado", doc.doc_id))
    return resultados


def guardar_e_ingestar(texto: str, tipo: str, nombre: str, data_dir: Path, almacen: Almacen,
                       embedder: Embedder) -> ResultadoIngesta:
    """Para la API: guarda el texto en data/<carpeta>/<nombre> (queda versionable) e ingesta."""
    if tipo not in CARPETAS:
        return ResultadoIngesta(archivo=nombre, estado="error", error=f"tipo inválido: {tipo}")
    base = re.sub(r"[^A-Za-z0-9._-]", "_", Path(nombre).name) or "documento"
    if Path(base).suffix.lower() not in EXTENSIONES:
        base += ".md"
    ruta = data_dir / CARPETAS[tipo] / base
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto.strip() + "\n", encoding="utf-8")
    return ingestar_texto(ruta.read_text(encoding="utf-8"), f"{CARPETAS[tipo]}/{base}", tipo, almacen, embedder)
