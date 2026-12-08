"""Integración con PostgreSQL + pgvector (se salta si no hay TEST_DATABASE_URL).

    TEST_DATABASE_URL=postgresql://riesgo:riesgo@localhost:5432/riesgo_test uv run pytest -m postgres

Usa una base dedicada: borra y recrea las tablas del almacén en cada corrida.
"""

from __future__ import annotations

import os
import uuid
from datetime import date

import psycopg
import pytest

from app.almacen.memoria import AlmacenMemoria
from app.esquemas import Plan, RespuestaAnalista
from app.ingesta.pipeline import ingestar_directorio
from app.ingesta.vigencia import clasificar_politicas
from app.recuperacion.embeddings import EmbedderHash

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = [pytest.mark.postgres, pytest.mark.skipif(not DSN, reason="sin TEST_DATABASE_URL")]


@pytest.fixture
def almacen_pg():
    from app.almacen.postgres import AlmacenPostgres

    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, documentos, solicitudes_aprobacion CASCADE")
    almacen = AlmacenPostgres(DSN, 256)
    almacen.inicializar()
    yield almacen
    almacen.cerrar()


def test_postgres_equivale_al_almacen_de_referencia(almacen_pg, data_dir):
    memoria, emb = AlmacenMemoria(), EmbedderHash(256)
    ingestar_directorio(data_dir, memoria, emb)
    primera = ingestar_directorio(data_dir, almacen_pg, emb)
    assert {r.estado for r in primera} == {"nuevo"}
    assert {r.estado for r in ingestar_directorio(data_dir, almacen_pg, emb)} == {"sin_cambios"}

    assert [d.doc_id for d in almacen_pg.documentos()] == [d.doc_id for d in memoria.documentos()]
    c03 = almacen_pg.documento("C-03")
    assert c03.metadata["rfcs"] == ["DAN210101ZZ9"]
    assert almacen_pg.documento("POL-02@v1").vigente_desde == date(2024, 2, 1)
    assert [c.seccion for c in almacen_pg.chunks_de("C-03")] == [c.seccion for c in memoria.chunks_de("C-03")]

    vigentes, _ = clasificar_politicas(almacen_pg.documentos("politica"), date(2026, 12, 8))
    ids = [d.doc_id for d in vigentes.values()]
    assert "POL-02@v1" not in ids
    # búsqueda vectorial: mismo resultado que la búsqueda exacta en memoria, aun con el filtro de vigencia
    for consulta in ["plazo máximo para notificar una vulneración de seguridad", "intereses moratorios",
                     "jurisdicción tribunales Ciudad de México", "proveedor restringido en el padrón"]:
        [v] = emb.consultas([consulta])
        pg, mem = almacen_pg.buscar_vector(v, ids, 10), memoria.buscar_vector(v, ids, 10)
        # mismos puntajes; mismo orden en todo lo que tiene similitud > 0 (los empates en 0 del
        # embedder de prueba se desempatan distinto en cada almacén)
        assert [round(x, 5) for _, x in pg] == [round(x, 5) for _, x in mem], consulta
        assert [c for c, x in pg if x > 1e-6] == [c for c, x in mem if x > 1e-6], consulta
        assert any(x > 1e-6 for _, x in pg), consulta
    # búsqueda léxica (FTS 'spanish'): encuentra el numeral y respeta el filtro
    lex = [cid for cid, _ in almacen_pg.buscar_texto("vulneración de seguridad en 72 horas", ids, 5)]
    assert lex[0] == "POL-02@v2#2.2"
    todas = [cid for cid, _ in almacen_pg.buscar_texto("vulneración de seguridad", [d.doc_id for d in almacen_pg.documentos()], 10)]
    assert "POL-02@v1#2.1" in todas  # sin filtro sí aparecería: el filtro es el que la excluye

    # cambio en un contrato: solo ese documento se reindexa; borrar el archivo lo elimina
    ruta = data_dir / "contratos/C-02.md"
    ruta.write_text(ruta.read_text().replace("90 días", "20 días"))
    cambios = {r.doc_id: r.estado for r in ingestar_directorio(data_dir, almacen_pg, emb) if r.estado != "sin_cambios"}
    assert cambios == {"C-02": "actualizado"}
    (data_dir / "contratos/C-01.md").unlink()
    assert {r.doc_id: r.estado for r in ingestar_directorio(data_dir, almacen_pg, emb)}["C-01"] == "eliminado"
    assert almacen_pg.chunks_de("C-01") == []


def test_cambiar_modelo_de_embeddings_obliga_a_reindexar(almacen_pg, data_dir):
    class OtroModelo(EmbedderHash):
        modelo = "otro-modelo"

        def __init__(self) -> None:
            super().__init__(256)
            self.modelo = "otro-modelo"

    ingestar_directorio(data_dir, almacen_pg, EmbedderHash(256))
    estados = {r.estado for r in ingestar_directorio(data_dir, almacen_pg, OtroModelo())}
    assert estados == {"actualizado"}


def test_dimension_distinta_da_error_claro(almacen_pg):
    from app.almacen.postgres import AlmacenPostgres

    with pytest.raises(RuntimeError, match="vector\\(256\\)"):
        AlmacenPostgres(DSN, 768).inicializar()


def test_solicitudes_y_memoria_sobreviven_un_reinicio(almacen_pg, settings, modelos):
    """Dos instancias del servicio sobre la misma base: lo pendiente y la conversación persisten."""
    from app.config import cargar_config_modelos
    from app.llm import FabricaLLM
    from app.servicio import Servicio, _checkpointer

    s = settings.model_copy(update={"database_url": DSN, "memoria_conversacion": "postgres"})

    instancias: list[Servicio] = []

    def servicio():
        llm = FabricaLLM(s, cargar_config_modelos(s.config_modelos), modelos_fijos=modelos)
        svc = Servicio.desde_settings(s, embedder=EmbedderHash(256), llm=llm, checkpointer=_checkpointer(s))
        svc.ingestar()
        instancias.append(svc)
        return svc

    hilo = f"pg-{uuid.uuid4().hex[:8]}"
    modelos["fake:planificador"].guion = [Plan(tipo="aprobar_contrato", contrato_ids=["C-03"], consulta="Aprobar C-03")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="Requiere autorización humana.")]
    r = servicio().preguntar("Aprueba el contrato C-03.", hilo)
    assert type(servicio().almacen).__name__ == "AlmacenPostgres"
    [sol] = r.solicitudes

    reiniciado = servicio()
    assert [x.solicitud_id for x in reiniciado.solicitudes("pendiente")] == [sol.solicitud_id]
    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=[], consulta="¿y los riesgos?")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="ok")]
    seguimiento = reiniciado.preguntar("¿Y qué riesgos tiene?", hilo)
    assert seguimiento.contratos == ["C-03"]  # el contrato en foco vino del checkpoint en Postgres

    resuelta = reiniciado.resolver_solicitud(sol.solicitud_id, "rechazar", "Ana Pérez (Legal)", "proveedor restringido")
    assert resuelta.estado == "rechazada"
    assert servicio().solicitudes("rechazada")[0].resuelta_por == "Ana Pérez (Legal)"
    for svc in instancias:
        svc.cerrar()
