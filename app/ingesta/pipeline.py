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
    estado: str  # nuevo | actualizado | sin_cambios | eliminado | duplicado | error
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
    try:
        vectores = embedder.documentos([texto_para_embedding(c, doc) for c in chunks])
    except Exception as e:  # el índice queda como estaba: no se guarda un documento a medias
        return ResultadoIngesta(archivo, "error", doc.doc_id, len(chunks), advertencias,
                                error=f"No se pudieron calcular los embeddings ({type(e).__name__}: {e})")
    almacen.guardar_documento(doc, chunks, vectores)
    return ResultadoIngesta(archivo, "nuevo" if previo is None else "actualizado", doc.doc_id, len(chunks), advertencias)


def ingestar_directorio(data_dir: Path, almacen: Almacen, embedder: Embedder) -> list[ResultadoIngesta]:
    resultados: list[ResultadoIngesta] = []
    vistos: dict[str, str] = {}
    for tipo, carpeta in CARPETAS.items():
        archivos = [r for r in sorted((data_dir / carpeta).glob("*")) if r.suffix.lower() in EXTENSIONES]
        # Si dos archivos traen el mismo documento (mismo código y versión), gana el modificado más
        # recientemente, no el que ordena último por nombre; el otro se reporta y no se indexa.
        # Así reindexar no alterna entre los dos ni regresa a un texto viejo.
        por_doc: dict[str, list[Path]] = {}
        for ruta in archivos:
            try:
                doc_id = parsear_documento(ruta.read_text(encoding="utf-8"), ruta.name, tipo)[0].doc_id
            except ErrorDeFormato:
                continue
            por_doc.setdefault(doc_id, []).append(ruta)
        ignorar: dict[Path, str] = {}
        for doc_id, rutas in por_doc.items():
            if len(rutas) > 1:
                ganador = max(rutas, key=lambda r: (r.stat().st_mtime, r.name))
                for r in rutas:
                    if r != ganador:
                        ignorar[r] = f"{doc_id} también está en {carpeta}/{ganador.name}, más reciente; se usó ese"
        for ruta in archivos:
            relativo = f"{carpeta}/{ruta.name}"
            if ruta in ignorar:
                resultados.append(ResultadoIngesta(relativo, "duplicado", None, 0, [ignorar[ruta]]))
                continue
            r = ingestar_texto(ruta.read_text(encoding="utf-8"), relativo, tipo, almacen, embedder)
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
    """Para la API: guarda el texto en data/<carpeta>/<nombre> (queda versionable) e ingesta.

    - Se parsea antes de escribir: un documento con formato inválido no deja archivo en data/.
    - Una corrección del mismo documento (mismo código y versión) reemplaza su archivo, aunque
      llegue con otro nombre; si no, al reindexar podría volver el texto viejo.
    - Si la ingesta falla (por ejemplo, sin embeddings), data/ queda como estaba."""
    if tipo not in CARPETAS:
        return ResultadoIngesta(archivo=nombre, estado="error", error=f"tipo inválido: {tipo}")
    base = re.sub(r"[^A-Za-z0-9._-]", "_", Path(nombre).name) or "documento"
    if Path(base).suffix.lower() not in EXTENSIONES:
        base += ".md"
    relativo = f"{CARPETAS[tipo]}/{base}"
    contenido = texto.strip() + "\n"
    try:
        doc, _ = parsear_documento(contenido, relativo, tipo)
    except ErrorDeFormato as e:
        return ResultadoIngesta(archivo=relativo, estado="error", error=str(e))
    aviso = None
    previo = almacen.documento(doc.doc_id)
    if previo and previo.archivo and previo.archivo != relativo and (data_dir / previo.archivo).exists():
        aviso = f"Reemplazó a {previo.archivo}: es el mismo documento ({doc.doc_id})"
        relativo = previo.archivo
    elif (otro := _doc_id_en_archivo(data_dir / relativo, relativo, tipo)) and otro != doc.doc_id:
        # mismo nombre, otro documento (p. ej. la v2 de una política subida como POL-04.md):
        # no se pisa la v1, que sigue rigiendo hasta que la v2 entre en vigor
        base_doc = re.sub(r"[^A-Za-z0-9._-]", "_", doc.doc_id.replace("@", "-"))
        candidato, n = f"{CARPETAS[tipo]}/{base_doc}.md", 2
        while (data_dir / candidato).exists():
            candidato, n = f"{CARPETAS[tipo]}/{base_doc}-{n}.md", n + 1
        aviso = f"Se guardó como {candidato}: {relativo} ya contiene {otro}"
        relativo = candidato
    ruta = data_dir / relativo
    anterior = ruta.read_text(encoding="utf-8") if ruta.exists() else None
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(contenido, encoding="utf-8")
    except OSError as e:  # p. ej. data/ montado con otro dueño en Linux: mejor un mensaje claro que un 500
        return ResultadoIngesta(archivo=relativo, estado="error", doc_id=doc.doc_id,
                                error=f"No pude guardar {relativo} ({type(e).__name__}): revisa los permisos de data/. "
                                      "En Linux con Docker: sudo chown -R 1000:1000 data logs")
    resultado = ingestar_texto(contenido, relativo, tipo, almacen, embedder)
    if resultado.estado == "error":
        if anterior is None:
            ruta.unlink(missing_ok=True)
        else:
            ruta.write_text(anterior, encoding="utf-8")
    elif aviso:
        resultado.advertencias.append(aviso)
    return resultado


def _doc_id_en_archivo(ruta: Path, relativo: str, tipo: str) -> str | None:
    if not ruta.exists():
        return None
    try:
        return parsear_documento(ruta.read_text(encoding="utf-8"), relativo, tipo)[0].doc_id
    except ErrorDeFormato:
        return None
