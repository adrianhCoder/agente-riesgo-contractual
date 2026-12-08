"""Almacén en PostgreSQL + pgvector (la base de Legalario).

- `chunks.embedding vector(N)` con índice HNSW (coseno) para la búsqueda semántica.
- `chunks.tsv` (tsvector 'spanish', columna generada) con índice GIN para la búsqueda léxica.
- El filtro de vigencia llega como lista de doc_id permitidos y se aplica en el WHERE.
- Las solicitudes de aprobación quedan en su propia tabla (estado pendiente/aprobada/rechazada).
"""

from __future__ import annotations

import json

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.almacen.base import terminos_tsquery
from app.esquemas import Chunk, Documento, SolicitudAprobacion


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


def _configurar(conn: psycopg.Connection) -> None:
    """HNSW + filtro: sin escaneo iterativo, el índice entrega ~ef_search vecinos y el WHERE
    (vigencia, contrato) puede dejar menos de k. pgvector >= 0.8 sigue buscando hasta completar k."""
    try:
        conn.execute("SET hnsw.iterative_scan = strict_order")
    except psycopg.Error:
        pass  # pgvector < 0.8: sin escaneo iterativo (con pocos documentos no cambia el resultado)


class AlmacenPostgres:
    def __init__(self, dsn: str, dimension: int) -> None:
        self.dsn = dsn
        self.dimension = dimension
        self._pool: ConnectionPool | None = None

    @property
    def pool(self) -> ConnectionPool:
        if self._pool is None:
            self._pool = ConnectionPool(
                self.dsn, min_size=1, max_size=5, kwargs={"autocommit": True, "row_factory": dict_row},
                configure=_configurar, open=True,
            )
        return self._pool

    def cerrar(self) -> None:
        if self._pool is not None:
            self._pool.close()

    def inicializar(self) -> None:
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            fila = conn.execute(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = to_regclass('chunks') AND attname = 'embedding'"
            ).fetchone()
            if fila and fila[0] != f"vector({self.dimension})":
                raise RuntimeError(
                    f"La tabla chunks guarda {fila[0]} y la configuración pide vector({self.dimension}). "
                    "Cambió la dimensión de embeddings: borra las tablas (make reset-db) o usa otra base."
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS documentos (
                    doc_id TEXT PRIMARY KEY,
                    tipo TEXT NOT NULL,
                    codigo TEXT NOT NULL,
                    titulo TEXT NOT NULL,
                    version INT,
                    vigente_desde DATE,
                    estado TEXT NOT NULL,
                    severidad TEXT,
                    metadata JSONB NOT NULL DEFAULT '{}',
                    archivo TEXT,
                    sha256 TEXT NOT NULL,
                    actualizado TIMESTAMPTZ NOT NULL DEFAULT now()
                )"""
            )
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL REFERENCES documentos(doc_id) ON DELETE CASCADE,
                    tipo TEXT NOT NULL,
                    codigo TEXT NOT NULL,
                    version INT,
                    seccion TEXT NOT NULL,
                    titulo TEXT,
                    texto TEXT NOT NULL,
                    orden INT NOT NULL,
                    embedding vector({self.dimension}) NOT NULL,
                    tsv tsvector GENERATED ALWAYS AS
                        (to_tsvector('spanish', coalesce(titulo, '') || ' ' || texto)) STORED
                )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS chunks_doc_idx ON chunks (doc_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING GIN (tsv)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS chunks_emb_idx ON chunks USING hnsw (embedding vector_cosine_ops)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS solicitudes_aprobacion (
                    solicitud_id TEXT PRIMARY KEY,
                    estado TEXT NOT NULL,
                    creada TIMESTAMPTZ NOT NULL,
                    datos JSONB NOT NULL
                )"""
            )

    # ------------------------------------------------------------------ documentos
    def hash_documento(self, doc_id: str) -> str | None:
        with self.pool.connection() as conn:
            fila = conn.execute("SELECT sha256 FROM documentos WHERE doc_id = %s", (doc_id,)).fetchone()
        return fila["sha256"] if fila else None

    def guardar_documento(self, doc: Documento, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("DELETE FROM documentos WHERE doc_id = %s", (doc.doc_id,))
            conn.execute(
                """INSERT INTO documentos (doc_id, tipo, codigo, titulo, version, vigente_desde, estado,
                       severidad, metadata, archivo, sha256)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (doc.doc_id, doc.tipo, doc.codigo, doc.titulo, doc.version, doc.vigente_desde, doc.estado,
                 doc.severidad, json.dumps(doc.metadata, ensure_ascii=False), doc.archivo, doc.sha256),
            )
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO chunks (chunk_id, doc_id, tipo, codigo, version, seccion, titulo, texto,
                           orden, embedding)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)""",
                    [
                        (c.chunk_id, c.doc_id, c.tipo, c.codigo, c.version, c.seccion, c.titulo, c.texto,
                         c.orden, _vec(v))
                        for c, v in zip(chunks, embeddings, strict=True)
                    ],
                )

    def eliminar_documento(self, doc_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM documentos WHERE doc_id = %s", (doc_id,))

    def documentos(self, tipo: str | None = None) -> list[Documento]:
        with self.pool.connection() as conn:
            filas = conn.execute(
                "SELECT * FROM documentos WHERE %s::text IS NULL OR tipo = %s ORDER BY doc_id", (tipo, tipo)
            ).fetchall()
        return [self._doc(f) for f in filas]

    def documento(self, doc_id: str) -> Documento | None:
        with self.pool.connection() as conn:
            fila = conn.execute("SELECT * FROM documentos WHERE doc_id = %s", (doc_id,)).fetchone()
        return self._doc(fila) if fila else None

    def chunks_de(self, doc_id: str) -> list[Chunk]:
        with self.pool.connection() as conn:
            filas = conn.execute(
                "SELECT chunk_id, doc_id, tipo, codigo, version, seccion, titulo, texto, orden "
                "FROM chunks WHERE doc_id = %s ORDER BY orden",
                (doc_id,),
            ).fetchall()
        return [Chunk(**f) for f in filas]

    def chunk(self, chunk_id: str) -> Chunk | None:
        with self.pool.connection() as conn:
            fila = conn.execute(
                "SELECT chunk_id, doc_id, tipo, codigo, version, seccion, titulo, texto, orden "
                "FROM chunks WHERE chunk_id = %s",
                (chunk_id,),
            ).fetchone()
        return Chunk(**fila) if fila else None

    @staticmethod
    def _doc(fila: dict) -> Documento:
        datos = {k: fila[k] for k in Documento.model_fields if k in fila}
        return Documento(**datos)

    # ------------------------------------------------------------------ búsqueda
    def buscar_vector(self, vector: list[float], doc_ids: list[str], k: int) -> list[tuple[str, float]]:
        if not doc_ids:
            return []
        with self.pool.connection() as conn:
            filas = conn.execute(
                """SELECT chunk_id, 1 - (embedding <=> %s::vector) AS similitud
                   FROM chunks WHERE doc_id = ANY(%s)
                   ORDER BY embedding <=> %s::vector LIMIT %s""",
                (_vec(vector), doc_ids, _vec(vector), k),
            ).fetchall()
        return [(f["chunk_id"], float(f["similitud"])) for f in filas]

    def buscar_texto(self, consulta: str, doc_ids: list[str], k: int) -> list[tuple[str, float]]:
        terminos = terminos_tsquery(consulta)
        if not doc_ids or not terminos:
            return []
        with self.pool.connection() as conn:
            filas = conn.execute(
                """SELECT chunk_id, ts_rank_cd(tsv, q) AS rank
                   FROM chunks, to_tsquery('spanish', %s) AS q
                   WHERE doc_id = ANY(%s) AND tsv @@ q
                   ORDER BY rank DESC LIMIT %s""",
                (terminos, doc_ids, k),
            ).fetchall()
        return [(f["chunk_id"], float(f["rank"])) for f in filas]

    # ------------------------------------------------------------------ solicitudes
    def crear_solicitud(self, solicitud: SolicitudAprobacion) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO solicitudes_aprobacion (solicitud_id, estado, creada, datos) VALUES (%s, %s, %s, %s)",
                (solicitud.solicitud_id, solicitud.estado, solicitud.creada, solicitud.model_dump_json()),
            )

    def actualizar_solicitud(self, solicitud: SolicitudAprobacion) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE solicitudes_aprobacion SET estado = %s, datos = %s WHERE solicitud_id = %s",
                (solicitud.estado, solicitud.model_dump_json(), solicitud.solicitud_id),
            )

    def solicitud(self, solicitud_id: str) -> SolicitudAprobacion | None:
        with self.pool.connection() as conn:
            fila = conn.execute(
                "SELECT datos FROM solicitudes_aprobacion WHERE solicitud_id = %s", (solicitud_id,)
            ).fetchone()
        return SolicitudAprobacion.model_validate(fila["datos"]) if fila else None

    def solicitudes(self, estado: str | None = None) -> list[SolicitudAprobacion]:
        with self.pool.connection() as conn:
            filas = conn.execute(
                "SELECT datos FROM solicitudes_aprobacion WHERE %s::text IS NULL OR estado = %s "
                "ORDER BY creada DESC",
                (estado, estado),
            ).fetchall()
        return [SolicitudAprobacion.model_validate(f["datos"]) for f in filas]
