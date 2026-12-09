"""Qué versión de cada política está vigente en una fecha. Una sola función, probada aparte.

Reglas (en este orden):
1. Una versión con estado "derogada" (o abrogada, sin efecto, borrador, suspendida…) nunca es vigente.
2. Una versión cuya fecha "vigente desde" es posterior a la fecha de referencia aún no aplica.
3. Si quedan varias versiones del mismo código, gana la de fecha más reciente (y luego la
   versión mayor); las demás quedan "sustituidas".

El resultado se usa como filtro dentro de la consulta a la base (WHERE doc_id = ANY(...)):
la política derogada no llega nunca al modelo, no depende de que el prompt lo pida.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.esquemas import Documento


@dataclass(frozen=True)
class Exclusion:
    doc_id: str
    motivo: str


def clasificar_politicas(documentos: list[Documento], hoy: date) -> tuple[dict[str, Documento], list[Exclusion]]:
    """Devuelve {codigo: documento vigente} y la lista de versiones excluidas con su motivo."""
    candidatas: dict[str, list[Documento]] = {}
    excluidas: list[Exclusion] = []
    for doc in documentos:
        if doc.tipo != "politica":
            continue
        if doc.estado == "derogada":
            motivo = "derogada"
            if doc.metadata.get("derogada_el"):
                motivo += f" el {doc.metadata['derogada_el']}"
            if doc.metadata.get("sustituida_por"):
                motivo += f"; sustituida por {doc.metadata['sustituida_por']}"
            excluidas.append(Exclusion(doc.doc_id, motivo))
            continue
        if doc.estado != "vigente":  # borrador, suspendida, en revisión…
            excluidas.append(Exclusion(doc.doc_id, f"no vigente ({doc.metadata.get('estado_texto') or doc.estado})"))
            continue
        if doc.vigente_desde and doc.vigente_desde > hoy:
            excluidas.append(Exclusion(doc.doc_id, f"aún no vigente (desde {doc.vigente_desde})"))
            continue
        candidatas.setdefault(doc.codigo, []).append(doc)

    vigentes: dict[str, Documento] = {}
    for codigo, docs in candidatas.items():
        docs.sort(key=lambda d: (d.vigente_desde or date.min, d.version or 0), reverse=True)
        vigentes[codigo] = docs[0]
        for viejo in docs[1:]:
            excluidas.append(Exclusion(viejo.doc_id, f"sustituida por {docs[0].doc_id}"))
    return vigentes, excluidas
