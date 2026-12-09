"""Ingesta: corte por estructura, metadata, vigencia e indexación incremental por hash."""

from __future__ import annotations

import os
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


# --------------------------------------------------------------------------- formatos que llegó a romper la revisión
PARTES = "Partes: Legalario, S.A.P.I. de C.V. y Lexia Voz Servicios, S.A. de C.V., RFC LVS200615QW4\n"


def test_contrato_numerado_sin_la_palabra_clausula_conserva_partes():
    doc, chunks = parsear_contrato("C-04 — Servicios de call center\n" + PARTES +
                                   "1. Objeto. El Proveedor prestará servicios.\n2.- Pago. El Cliente pagará a 20 días.\n"
                                   "3) Jurisdicción. Tribunales de la Ciudad de México.", "C-04.md")
    assert [c.seccion for c in chunks] == ["partes", "1", "2", "3"]
    assert "LVS200615QW4" in chunks[0].texto  # de aquí sale el RFC para el padrón
    assert chunks[2].texto == "Pago. El Cliente pagará a 20 días."


def test_subclausulas_ordinales_masculinos_y_encabezado_con_la_palabra_contrato():
    doc, chunks = parsear_contrato("Contrato C-04 — Servicios\n" + PARTES +
                                   "Cláusula 2.1 Pago. A 20 días.\nCláusula 2.2 Facturas. Mensuales.\n"
                                   "Cláusula 5 de este contrato no aplica a pedidos urgentes.\n"
                                   "CLÁUSULA TERCERO.- Vigencia. Un año.", "nuevo.md")
    assert doc.doc_id == "C-04"
    assert [c.seccion for c in chunks] == ["partes", "2.1", "2.2", "3"]
    assert chunks[1].texto == "Pago. A 20 días."
    assert chunks[2].texto.endswith("Cláusula 5 de este contrato no aplica a pedidos urgentes.")  # referencia, no cláusula


def test_fecha_de_vigencia_en_texto_y_politica_futura():
    doc, _ = parsear_politica("POL-08 — Seguros\nVersión: 1 | Vigente desde: 1 de enero de 2027 | Severidad: alta\n"
                              "8.1 El proveedor contará con un seguro de responsabilidad civil.", "POL-08.md")
    assert doc.vigente_desde == date(2027, 1, 1)
    vigentes, excluidas = clasificar_politicas([doc], date(2026, 12, 8))
    assert vigentes == {} and excluidas[0].motivo.startswith("aún no vigente")
    pasada, _ = parsear_politica("POL-08 — Seguros\nVersión: 1 | Vigente desde: 1º de marzo del 2025 | Severidad: alta\n"
                                 "8.1 El proveedor contará con un seguro.", "POL-08.md")
    assert pasada.vigente_desde == date(2025, 3, 1)


def test_fecha_de_vigencia_ilegible_es_error_y_ausente_es_aviso():
    with pytest.raises(ErrorDeFormato, match="No entendí la fecha 'Vigente desde'"):
        parsear_politica("POL-08 — Seguros\nVersión: 1 | Vigente desde: el próximo trimestre | Severidad: alta\n"
                         "8.1 El proveedor contará con un seguro.", "POL-08.md")
    doc, _ = parsear_politica("POL-08 — Seguros\nVersión: 1 | Severidad: alta\n8.1 El proveedor contará con un seguro.",
                              "POL-08.md")
    assert doc.vigente_desde is None and any("Vigente desde" in a for a in doc.metadata["advertencias"])


@pytest.mark.parametrize("estado, esperado", [
    ("Estado: Abrogada", "derogada"), ("Abrogada: 2026-01-15", "derogada"), ("Estado: Sin efecto", "derogada"),
    ("Estado: Reemplazada por POL-08 v2", "derogada"), ("Estado: Borrador", "no_vigente"),
    ("Estado: Suspendida", "no_vigente"), ("Estado: Vigente (actualizada)", "vigente"), ("Estado: En vigor", "vigente"),
])
def test_estados_de_politica(estado, esperado):
    doc, _ = parsear_politica(f"POL-08 — Seguros\nVersión: 1 | Vigente desde: 2026-01-01 | {estado} | Severidad: alta\n"
                              "8.1 El proveedor contará con un seguro.", "POL-08.md")
    assert doc.estado == esperado
    vigentes, _ = clasificar_politicas([doc], date(2026, 12, 8))
    assert ("POL-08" in vigentes) == (esperado == "vigente")


def test_estado_desconocido_se_avisa():
    doc, _ = parsear_politica("POL-08 — Seguros\nVersión: 1 | Vigente desde: 2026-01-01 | Estado: Revisada | "
                              "Severidad: alta\n8.1 El proveedor contará con un seguro.", "POL-08.md")
    assert doc.estado == "vigente" and any("Estado no reconocido" in a for a in doc.metadata["advertencias"])


# --------------------------------------------------------------------------- altas desde la API
class SinEmbeddings(EmbedderHash):
    def documentos(self, textos):
        raise ConnectionError("503 embeddings no disponibles")


def test_alta_fallida_no_deja_archivo_ni_indice_a_medias(data_dir):
    almacen, emb = AlmacenMemoria(), EmbedderHash(64)
    ingestar_directorio(data_dir, almacen, emb)
    antes = sorted(p.name for p in (data_dir / "contratos").iterdir())

    r = guardar_e_ingestar("Texto sin encabezado ni cláusulas.", "contrato", "contrato_nuevo.txt", data_dir, almacen, emb)
    assert r.estado == "error" and "encabezado" in r.error
    assert sorted(p.name for p in (data_dir / "contratos").iterdir()) == antes

    nuevo = "C-04 — Servicios\n" + PARTES + "Cláusula 1. Objeto. Servicios de voz."
    r = guardar_e_ingestar(nuevo, "contrato", "C-04.md", data_dir, almacen, SinEmbeddings(64))
    assert r.estado == "error" and "embeddings" in r.error
    assert sorted(p.name for p in (data_dir / "contratos").iterdir()) == antes and almacen.documento("C-04") is None

    # si falla la corrección de un documento existente, su archivo vuelve al texto anterior
    original = (data_dir / "contratos/C-02.md").read_text()
    r = guardar_e_ingestar(original.replace("90 días", "20 días"), "contrato", "C-02.md", data_dir, almacen,
                           SinEmbeddings(64))
    assert r.estado == "error" and (data_dir / "contratos/C-02.md").read_text() == original


def test_correccion_con_otro_nombre_reemplaza_al_archivo_original(data_dir):
    almacen, emb = AlmacenMemoria(), EmbedderHash(64)
    ingestar_directorio(data_dir, almacen, emb)
    corregida = (data_dir / "politicas/POL-04.md").read_text().replace("30 días", "45 días")

    r = guardar_e_ingestar(corregida, "politica", "POL-04 corregida.md", data_dir, almacen, emb)

    assert r.estado == "actualizado" and any("Reemplazó a politicas/POL-04.md" in a for a in r.advertencias)
    assert not (data_dir / "politicas/POL-04_corregida.md").exists()
    assert {x.estado for x in ingestar_directorio(data_dir, almacen, emb)} == {"sin_cambios"}  # no regresa a 30 días
    assert "45 días" in almacen.chunks_de("POL-04@v1")[0].texto


def test_version_nueva_con_el_mismo_nombre_no_pisa_la_anterior(data_dir):
    almacen, emb = AlmacenMemoria(), EmbedderHash(64)
    ingestar_directorio(data_dir, almacen, emb)
    v2 = ("POL-04 — Renovación automática\nVersión: 2 | Vigente desde: 2027-03-01 | Severidad: media\n"
          "4.1 La renovación automática solo se acepta con aviso de 15 días naturales o menos.")

    r = guardar_e_ingestar(v2, "politica", "POL-04.md", data_dir, almacen, emb)

    assert r.doc_id == "POL-04@v2" and any("Se guardó como politicas/POL-04-v2.md" in a for a in r.advertencias)
    assert "Versión: 1" in (data_dir / "politicas/POL-04.md").read_text()  # la v1 rige hasta marzo
    vigentes, _ = clasificar_politicas(almacen.documentos(), date(2026, 12, 8))
    assert vigentes["POL-04"].doc_id == "POL-04@v1"


def test_dos_archivos_con_el_mismo_documento_gana_el_mas_reciente(data_dir):
    almacen, emb = AlmacenMemoria(), EmbedderHash(64)
    original = data_dir / "politicas/POL-04.md"
    copia = data_dir / "politicas/0-POL-04-corregida.md"  # ordena antes que el original
    copia.write_text(original.read_text().replace("30 días", "45 días"))
    os.utime(original, (1_700_000_000, 1_700_000_000))

    primera = {r.archivo: r.estado for r in ingestar_directorio(data_dir, almacen, emb)}
    segunda = {r.archivo: r.estado for r in ingestar_directorio(data_dir, almacen, emb)}

    assert primera["politicas/POL-04.md"] == segunda["politicas/POL-04.md"] == "duplicado"
    assert segunda["politicas/0-POL-04-corregida.md"] == "sin_cambios"  # no alterna entre los dos
    assert "45 días" in almacen.chunks_de("POL-04@v1")[0].texto


# --------------------------------------------------------------------------- formatos de la sesión en vivo
@pytest.mark.parametrize("metadatos", [
    "Versión: 1 | Vigente desde: 2027-02-01 | Severidad: alta",
    "Versión 1 | Vigente desde 2027-02-01 | Severidad alta",
    "Versión: 1 - Vigente desde: 01/02/2027 - Severidad: Alta",
    "Versión: 1, vigente a partir del 1 de febrero de 2027, severidad alta",
    "Versión: 1 | Fecha de entrada en vigor: 2027-02-01 | Nivel de riesgo: alto",
])
def test_metadatos_de_politica_en_otros_formatos(metadatos):
    doc, _ = parsear_politica(f"POL-09 — Seguros\n{metadatos}\n9.1 Póliza de responsabilidad civil.", "POL-09.md")
    assert (doc.version, doc.vigente_desde, doc.severidad) == (1, date(2027, 2, 1), "alta")


def test_metadatos_en_la_linea_del_titulo():
    doc, chunks = parsear_politica("POL-09 — Seguros Versión: 1 | Vigente desde: 2027-02-01 | Severidad: alta\n"
                                   "9.1 Póliza de responsabilidad civil.", "POL-09.md")
    assert (doc.titulo, doc.version, doc.vigente_desde, doc.severidad) == ("Seguros", 1, date(2027, 2, 1), "alta")
    assert [c.seccion for c in chunks] == ["9.1"]


def test_metadatos_sin_dos_puntos_no_se_leen_de_la_prosa():
    doc, _ = parsear_politica("POL-10 — Incidentes\nLos incidentes de severidad alta se notifican al comité.\n"
                              "10.1 Notificar en 24 horas.", "POL-10.md")
    assert doc.severidad == "media" and any("Sin severidad" in a for a in doc.metadata["advertencias"])
    doc, _ = parsear_politica("POL-02 — Datos\nVersión: 1 | Vigente desde: 2024-02-01 | Estado: derogada el "
                              "2026-01-15, sustituida por la versión 2 vigente desde 2026-01-15\n2.1 Algo.", "POL-02.md")
    assert (doc.version, doc.vigente_desde, doc.estado) == (1, date(2024, 2, 1), "derogada")


def test_fecha_de_vigencia_sin_dos_puntos_que_no_se_entiende_es_error():
    with pytest.raises(ErrorDeFormato, match="No entendí la fecha"):
        parsear_politica("POL-14 — X\nVersión 1 | Vigente a partir de su publicación | Severidad alta\n14.1 Algo.",
                         "POL-14.md")


def test_clausulas_con_ordinal_de_dos_palabras():
    doc, chunks = parsear_contrato(
        "C-09 — Mantenimiento\nPartes: Legalario y Mantenimientos del Centro, RFC MCE190101AB1\n"
        "CLÁUSULA DÉCIMA.- Firma. Autógrafa.\nCLÁUSULA DÉCIMA PRIMERA.- Pago. A 10 días naturales.\n"
        "CLÁUSULA DECIMOSEGUNDA.- Responsabilidad. Limitada.\nCLÁUSULA VIGÉSIMA OCTAVA BIS.- Otra.\n"
        "DÉCIMO TERCERO.- Sin la palabra cláusula.", "C-09.md")
    assert [c.seccion for c in chunks] == ["partes", "10", "11", "12", "28 bis", "13"]
    assert chunks[2].texto == "Pago. A 10 días naturales." and doc.metadata["advertencias"] == []


def test_renglon_con_forma_de_clausula_no_reconocida_se_avisa():
    doc, chunks = parsear_contrato("C-09 — X\nPartes: A y B\nCláusula 1. Objeto. Algo.\n"
                                   "CLÁUSULA ÚNICA BIS BIS.- Otra cosa.", "C-09.md")
    assert [c.seccion for c in chunks] == ["partes", "1"]
    assert any("forma de cláusula" in a for a in doc.metadata["advertencias"])


@pytest.mark.parametrize("partes", [
    "Partes: Legalario y Lexia Voz Servicios, RFC LVS200615QW4",
    "PARTES\nLegalario y Lexia Voz Servicios, RFC LVS200615QW4",
    "Partes del contrato: Legalario y Lexia Voz Servicios, RFC LVS200615QW4",
    "Las partes: Legalario y Lexia Voz Servicios, RFC LVS200615QW4",
    "Contratantes: Legalario y Lexia Voz Servicios, RFC LVS200615QW4",
])
def test_renglon_de_partes_en_otros_formatos(partes):
    doc, chunks = parsear_contrato(f"C-05 — Transcripción\n{partes}\nCláusula 1. Objeto. Transcribir.", "C-05.md")
    assert doc.metadata["partes"] == "Legalario y Lexia Voz Servicios, RFC LVS200615QW4"
    assert [c.seccion for c in chunks] == ["partes", "1"] and doc.metadata["advertencias"] == []


def test_contrato_sin_partes_se_avisa():
    doc, _ = parsear_contrato("C-05 — Transcripción\nCláusula 1. Objeto. Transcribir.", "C-05.md")
    assert any("Sin renglón de partes" in a for a in doc.metadata["advertencias"])
