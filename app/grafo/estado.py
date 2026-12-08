"""Estado del grafo. `messages` y `contratos_en_foco` persisten entre turnos (memoria de la
conversación, por thread_id); el resto se reinicia en cada pregunta."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class Estado(TypedDict, total=False):
    # memoria (persiste por thread_id)
    messages: Annotated[list[AnyMessage], add_messages]
    contratos_en_foco: list[str]
    # por turno
    pregunta: str
    plan: dict[str, Any]
    herramientas: list[dict[str, Any]]
    solicitudes: list[dict[str, Any]]
    alertas: list[dict[str, Any]]
    contexto: dict[str, Any]
    analisis: dict[str, Any] | None
    validado: dict[str, Any] | None
    intentos: int
    retroalimentacion: str
    error: str | None
    resultado: dict[str, Any]
