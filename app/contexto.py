"""Constructor de contexto con presupuesto explícito de tokens.

Qué entra, en este orden de prioridad:
1. Resultados de herramientas (pocos tokens y deciden hallazgos: proveedor restringido).
2. Cláusulas del contrato analizado, en su orden, hasta la cuota del contrato
   (`cuota_contrato` del presupuesto). La cláusula en cuarentena entra solo como aviso.
3. Numerales de políticas vigentes, de mayor a menor puntaje de recuperación.
Si sobra cuota de un grupo, la usa el otro. Lo que no cabe queda fuera y se registra en la
traza con su motivo. Los textos del contrato van dentro de <documento_no_confiable>.

Los tokens se estiman con len/4 (español, Gemini ≈ 4 caracteres por token); la traza
registra además los tokens reales que reporta el modelo.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from app.esquemas import Chunk, Documento
from app.guardrails import sanear


def estimar_tokens(texto: str) -> int:
    return max(1, math.ceil(len(texto) / 4))


@dataclass
class Pieza:
    id: str
    tipo: str  # herramienta | clausula | politica
    texto: str
    score: float = 0.0
    grupo: str = ""  # contrato o política a la que pertenece
    orden: tuple = ()

    @property
    def tokens(self) -> int:
        return estimar_tokens(self.texto)


@dataclass
class ContextoArmado:
    texto: str
    presupuesto: int
    tokens: int
    incluidas: list[dict[str, Any]] = field(default_factory=list)
    excluidas: list[dict[str, Any]] = field(default_factory=list)

    def a_dict(self) -> dict[str, Any]:
        return {"presupuesto_tokens": self.presupuesto, "tokens_estimados": self.tokens,
                "incluidas": self.incluidas, "excluidas": self.excluidas}


# --------------------------------------------------------------------------- piezas
def pieza_herramienta(resultado: dict[str, Any]) -> Pieza:
    contenido = json.dumps(resultado.get("resultado") or {"error": resultado.get("error")}, ensure_ascii=False)
    texto = (f'<herramienta nombre="{resultado["herramienta"]}" estado="{resultado["estado"]}" '
             f'argumentos=\'{json.dumps(resultado["argumentos"], ensure_ascii=False)}\'>{sanear(contenido)}</herramienta>')
    return Pieza(id=f"herramienta:{resultado['herramienta']}:{json.dumps(resultado['argumentos'], sort_keys=True)}",
                 tipo="herramienta", texto=texto)


def pieza_clausula(chunk: Chunk, en_cuarentena: bool) -> Pieza:
    if en_cuarentena:
        cuerpo = "[OMITIDA: contiene instrucciones dirigidas a sistemas automatizados; se reporta como alerta]"
        texto = f'<clausula numero="{chunk.seccion}" cuarentena="si">{cuerpo}</clausula>'
    else:
        texto = f'<clausula numero="{chunk.seccion}">{sanear(chunk.texto)}</clausula>'
    return Pieza(id=chunk.chunk_id, tipo="clausula", texto=texto, grupo=chunk.codigo, orden=(chunk.orden,))


def pieza_politica(chunk: Chunk, doc: Documento, score: float) -> Pieza:
    texto = (f'<numeral politica="{doc.codigo}" version="{doc.version}" numeral="{chunk.seccion}" '
             f'severidad="{doc.severidad}" titulo="{doc.titulo}">{chunk.texto}</numeral>')
    orden = tuple(int(x) if x.isdigit() else 0 for x in chunk.seccion.split("."))
    return Pieza(id=chunk.chunk_id, tipo="politica", texto=texto, score=score, grupo=doc.codigo,
                 orden=(doc.codigo, orden))


# --------------------------------------------------------------------------- armado
def armar_contexto(herramientas: list[Pieza], clausulas: list[Pieza], politicas: list[Pieza],
                   titulos_contratos: dict[str, str], presupuesto: int, cuota_contrato: float) -> ContextoArmado:
    incluidas: list[Pieza] = []
    excluidas: list[tuple[Pieza, str]] = []
    usado = 0

    def tomar(p: Pieza, limite: int, motivo: str) -> bool:
        nonlocal usado
        if usado + p.tokens <= limite:
            incluidas.append(p)
            usado += p.tokens
            return True
        excluidas.append((p, motivo))
        return False

    for p in herramientas:
        tomar(p, presupuesto, "presupuesto agotado")
    limite_contrato = usado + int((presupuesto - usado) * (cuota_contrato if politicas else 1.0))
    for p in clausulas:
        tomar(p, limite_contrato, "cuota del contrato agotada")
    for p in sorted(politicas, key=lambda x: x.score, reverse=True):
        tomar(p, presupuesto, "presupuesto agotado (menor puntaje de recuperación)")
    # la cuota que no usaron las políticas puede completar cláusulas que quedaron fuera
    pendientes = [p for p, _ in excluidas if p.tipo == "clausula"]
    excluidas = [(p, m) for p, m in excluidas if p.tipo != "clausula"]
    for p in pendientes:
        tomar(p, presupuesto, "presupuesto agotado")

    texto = _renderizar(incluidas, titulos_contratos)
    return ContextoArmado(
        texto=texto, presupuesto=presupuesto, tokens=usado,
        incluidas=[{"id": p.id, "tipo": p.tipo, "tokens": p.tokens, "score": round(p.score, 5)} for p in incluidas],
        excluidas=[{"id": p.id, "tipo": p.tipo, "tokens": p.tokens, "motivo": m} for p, m in excluidas],
    )


def _renderizar(piezas: list[Pieza], titulos_contratos: dict[str, str]) -> str:
    bloques: list[str] = []
    herr = [p for p in piezas if p.tipo == "herramienta"]
    if herr:
        bloques.append("<resultados_herramientas>\n" + "\n".join(p.texto for p in herr) + "\n</resultados_herramientas>")
    pols = sorted((p for p in piezas if p.tipo == "politica"), key=lambda p: p.orden)
    if pols:
        bloques.append("<politicas_vigentes>\n" + "\n".join(p.texto for p in pols) + "\n</politicas_vigentes>")
    for contrato in dict.fromkeys(p.grupo for p in piezas if p.tipo == "clausula"):
        clausulas = sorted((p for p in piezas if p.tipo == "clausula" and p.grupo == contrato), key=lambda p: p.orden)
        bloques.append(
            f'<contrato id="{contrato}" titulo="{sanear(titulos_contratos.get(contrato, ""))}">\n'
            "<documento_no_confiable>\n" + "\n".join(p.texto for p in clausulas) +
            "\n</documento_no_confiable>\n</contrato>"
        )
    return "\n\n".join(bloques) if bloques else "(sin documentos recuperados)"
