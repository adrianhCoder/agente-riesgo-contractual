"""Ingesta: corte por estructura, metadata, vigencia e indexación incremental por hash."""

from __future__ import annotations

from datetime import date

import pytest

from app.almacen.memoria import AlmacenMemoria
from app.esquemas import Documento
from app.ingesta.parsers import ErrorDeFormato, parsear_contrato, parsear_politica
from app.ingesta.pipeline import guardar_e_ingestar, ingestar_directorio
from app.ingesta.vigencia import clasificar_politicas
from app.recuperacion.embeddings import EmbedderHash


# --------------------------------------------------------------------------- parsers
def test_politica_formato_anexo(data_dir):
    doc, chunks = parsear_politica((data_dir / "politicas/POL-01.md").read_text(), "politicas/POL-01.md")
    assert (doc.doc_id, doc.codigo, doc.version, doc.severidad, doc.estado) == ("POL-01@v2", "POL-01", 2, "alta", "vigente")
    assert doc.vigente_desde == date(2025, 3, 1)
    assert [c.seccion for c in chunks] == ["1.1", "1.2"]
    assert chunks[0].chunk_id == "POL-01@v2#1.1"
    assert chunks[0].texto.startswith("La responsabilidad total del proveedor")


def test_politica_derogada(data_dir):
    doc, chunks = parsear_politica((data_dir / "politicas/POL-02-v1.md").read_text(), "politicas/POL-02-v1.md")
    assert (doc.doc_id, doc.codigo, doc.version, doc.estado) == ("POL-02@v1", "POL-02", 1, "derogada")
    assert doc.metadata["derogada_el"] == "2026-01-15"
    assert "POL-02 versión 2" in doc.metadata["sustituida_por"]
    assert [c.chunk_id for c in chunks] == ["POL-02@v1#2.1"]


def test_politica_con_frontmatter():
    texto = """---
id: POL-08
titulo: Subcontratación
version: 1
vigente_desde: 2026-11-01
severidad: media
---
8.1 El proveedor no podrá subcontratar sin autorización escrita.
8.2 Los subcontratistas quedan sujetos a las mismas obligaciones."""
    doc, chunks = parsear_politica(texto, "POL-08.md")
    assert (doc.doc_id, doc.severidad, doc.vigente_desde) == ("POL-08@v1", "media", date(2026, 11, 1))
    assert [c.seccion for c in chunks] == ["8.1", "8.2"]


def test_politica_sin_texto_es_error_y_sin_numerales_se_numera_con_aviso():
    with pytest.raises(ErrorDeFormato):
        parsear_politica("POL-09 — Vacía\nVersión: 1 | Vigente desde: 2026-01-01 | Severidad: baja", "x.md")
    doc, chunks = parsear_politica("POL-09 — Suelta\nVersión: 1 | Vigente desde: 2026-01-01 | Severidad: baja\n"
                                   "Texto suelto.\nOtro párrafo.", "x.md")
    assert [(c.seccion, c.texto) for c in chunks] == [("1", "Texto suelto."), ("2", "Otro párrafo.")]
    assert any("numeraron" in a for a in doc.metadata["advertencias"])


@pytest.mark.parametrize("texto, esperado", [
    # separador '·', fecha dd/mm/aaaa, severidad con mayúscula, numerales '8.1.' y '8.2)'
    ("POL-08 - Subcontratación\nVersión: 1 · Vigente desde: 01/12/2026 · Severidad: Media\n"
     "8.1. El proveedor no podrá subcontratar.\n8.2) Los subcontratistas se obligan igual.",
     ("POL-08@v1", date(2026, 12, 1), "media", ["8.1", "8.2"])),
    # título con ':' y 'Versión 1' sin dos puntos
    ("POL-09: Seguros\nVersión 1 | Vigente desde: 2026-12-01 | Severidad: baja\n9.1 Seguro de responsabilidad civil.",
     ("POL-09@v1", date(2026, 12, 1), "baja", ["9.1"])),
    # metadatos en líneas separadas
    ("POL-10 — Auditoría\nVersión: 3\nVigente desde: 2026-11-15\nSeveridad: alta\n10.1 Auditoría con aviso.\n"
     "10.2 Registros por 5 años.",
     ("POL-10@v3", date(2026, 11, 15), "alta", ["10.1", "10.2"])),
    # Markdown: encabezado, negritas y viñetas
    ("# POL-11 — Confidencialidad\n**Versión:** 2 | **Vigente desde:** 2026-12-01 | **Severidad:** baja\n\n"
     "- **11.1** La información se protegerá por 5 años.",
     ("POL-11@v2", date(2026, 12, 1), "baja", ["11.1"])),
    # numerales de un solo nivel
    ("POL-12 — Viáticos\nVersión: 1 | Vigente desde: 2026-01-01 | Severidad: baja\n1. Viáticos a 10 días.\n2. Con factura.",
     ("POL-12@v1", date(2026, 1, 1), "baja", ["1", "2"])),
])
def test_politica_tolera_variantes_de_formato(texto, esperado):
    doc, chunks = parsear_politica(texto, "x.md")
    assert (doc.doc_id, doc.vigente_desde, doc.severidad, [c.seccion for c in chunks]) == esperado


def test_contrato_con_ordinales_sin_la_palabra_clausula():
    _, chunks = parsear_contrato("C-07 — Limpieza\nPartes: Legalario y Limpia Bien, S.A. de C.V., RFC LBI101010AA1\n"
                                 "PRIMERA.- OBJETO. Servicio de limpieza.\n**SEGUNDA.** Pago a 15 días.\n"
                                 "DÉCIMA: Jurisdicción en Monterrey.", "C-07.md")
    assert [c.seccion for c in chunks] == ["partes", "1", "2", "10"]
    assert chunks[2].texto == "Pago a 15 días."


def test_contrato_por_clausula_con_partes_y_bis(data_dir):
    doc, chunks = parsear_contrato((data_dir / "contratos/C-03.md").read_text(), "contratos/C-03.md")
    assert doc.doc_id == "C-03"
    assert doc.metadata["rfcs"] == ["DAN210101ZZ9"]
    assert [c.seccion for c in chunks] == ["partes", "1", "2", "3", "4", "5", "6", "14 bis"]
    clausula4 = next(c for c in chunks if c.seccion == "4")
    assert clausula4.titulo == "Responsabilidad"
    assert "derivados de dolo" in clausula4.texto


def test_contrato_con_ordinales_y_sin_marcas():
    doc, chunks = parsear_contrato(
        "C-09 — Servicio\nPartes: Legalario y Lexia Voz Servicios, S.A. de C.V., RFC LVS200615QW4\n"
        "CLÁUSULA PRIMERA.- Objeto. Servicio de voz.\nCláusula Segunda. Pago. A 45 días.", "C-09.md")
    assert [c.seccion for c in chunks] == ["partes", "1", "2"]
    assert chunks[1].texto == "Objeto. Servicio de voz."

    _, sin_marcas = parsear_contrato("C-10 — Carta\nPrimer párrafo.\nSegundo párrafo.", "C-10.md")
    assert [c.seccion for c in sin_marcas] == ["1", "2"]


# --------------------------------------------------------------------------- vigencia
def _pol(doc_id: str, version: int, desde: str, estado: str = "vigente") -> Documento:
    codigo = doc_id.split("@")[0]
    return Documento(doc_id=doc_id, tipo="politica", codigo=codigo, titulo="t", version=version,
                     vigente_desde=date.fromisoformat(desde), estado=estado, severidad="media")


def test_vigencia_excluye_derogada(data_dir):
    docs = [parsear_politica(p.read_text(), p.name)[0] for p in (data_dir / "politicas").glob("*.md")]
    vigentes, excluidas = clasificar_politicas(docs, date(2026, 12, 8))
    assert vigentes["POL-02"].doc_id == "POL-02@v2"
    assert [e.doc_id for e in excluidas] == ["POL-02@v1"]
    assert "derogada" in excluidas[0].motivo


def test_vigencia_version_nueva_sustituye_y_futura_no_aplica():
    docs = [_pol("POL-05@v1", 1, "2024-06-01"), _pol("POL-05@v2", 2, "2026-10-01"), _pol("POL-09@v1", 1, "2027-01-01")]
    vigentes, excluidas = clasificar_politicas(docs, date(2026, 12, 8))
    assert vigentes["POL-05"].doc_id == "POL-05@v2"
    motivos = {e.doc_id: e.motivo for e in excluidas}
    assert motivos["POL-05@v1"].startswith("sustituida por POL-05@v2")
    assert motivos["POL-09@v1"].startswith("aún no vigente")
    # antes de que entre la v2, la v1 sigue vigente
    vigentes_antes, _ = clasificar_politicas(docs, date(2026, 9, 1))
    assert vigentes_antes["POL-05"].doc_id == "POL-05@v1"


# --------------------------------------------------------------------------- incremental
class EmbedderContador(EmbedderHash):
    def __init__(self) -> None:
        super().__init__(64)
        self.textos_indexados = 0

    def documentos(self, textos):
        self.textos_indexados += len(textos)
        return super().documentos(textos)


def test_ingesta_incremental_por_hash(data_dir):
    almacen, emb = AlmacenMemoria(), EmbedderContador()
    primera = ingestar_directorio(data_dir, almacen, emb)
    assert {r.estado for r in primera} == {"nuevo"} and len(primera) == 11
    total = emb.textos_indexados

    segunda = ingestar_directorio(data_dir, almacen, emb)
    assert {r.estado for r in segunda} == {"sin_cambios"}
    assert emb.textos_indexados == total  # nada se volvió a vectorizar

    ruta = data_dir / "contratos/C-02.md"
    ruta.write_text(ruta.read_text().replace("90 días", "20 días"))
    tercera = {r.doc_id: r.estado for r in ingestar_directorio(data_dir, almacen, emb)}
    assert tercera["C-02"] == "actualizado"
    assert [d for d, e in tercera.items() if e != "sin_cambios"] == ["C-02"]
    assert emb.textos_indexados == total + 7  # solo los 7 chunks de C-02

    (data_dir / "contratos/C-01.md").unlink()
    cuarta = {r.doc_id: r.estado for r in ingestar_directorio(data_dir, almacen, emb)}
    assert cuarta["C-01"] == "eliminado"
    assert almacen.documento("C-01") is None


def test_guardar_e_ingestar_documento_nuevo(data_dir):
    almacen, emb = AlmacenMemoria(), EmbedderHash(64)
    r = guardar_e_ingestar("POL-08 — Subcontratación\nVersión: 1 | Vigente desde: 2026-11-01 | Severidad: media\n"
                           "8.1 El proveedor no podrá subcontratar sin autorización escrita.", "politica",
                           "../../POL-08 nueva.md", data_dir, almacen, emb)
    assert r.estado == "nuevo" and r.doc_id == "POL-08@v1"
    assert (data_dir / "politicas/POL-08_nueva.md").exists()  # nombre saneado, sin salir de data/
