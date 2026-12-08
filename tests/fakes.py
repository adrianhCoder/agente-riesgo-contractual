"""LLM simulado para las pruebas: sin red y sin costo.

`ModeloGuionado.with_structured_output(...)` devuelve, en orden, lo que haya en `guion`:
- un objeto Pydantic → respuesta válida
- una excepción → el modelo "falla" (timeout, error de API)
- una función(mensajes) → respuesta calculada a partir del prompt
- None → salida que no cumple el esquema
Registra los mensajes de cada llamada para revisar qué vio el modelo.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import Field


class ModeloGuionado(BaseChatModel):
    nombre: str = "modelo-simulado"
    guion: list[Any] = Field(default_factory=list)
    llamadas: list[list[BaseMessage]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "guionado"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="(texto libre no usado)"))])

    def with_structured_output(self, schema, include_raw: bool = False, **kwargs):
        modelo = self

        def _correr(mensajes, config=None):
            modelo.llamadas.append(list(mensajes))
            item = modelo.guion.pop(0) if modelo.guion else None
            if isinstance(item, Exception):
                raise item
            if isinstance(item, Callable) and not isinstance(item, type):
                item = item(mensajes)
            raw = AIMessage(content="", usage_metadata={"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200},
                            response_metadata={"model_name": modelo.nombre})
            if not include_raw:
                return item
            return {"raw": raw, "parsed": item, "parsing_error": None if item is not None else "esquema inválido"}

        return RunnableLambda(_correr)

    def texto_de_llamada(self, i: int = -1) -> str:
        return "\n".join(str(m.content) for m in self.llamadas[i])
