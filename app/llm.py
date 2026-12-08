"""Modelos de lenguaje: proveedor y modelo por configuración, con respaldo y costo por llamada.

`spec` = "proveedor:modelo" (p. ej. "google_genai:gemini-3.8-flash", "anthropic:claude-sonnet-5-5",
"ollama:llama3"). `init_chat_model` de LangChain construye el cliente; los parámetros por
modelo salen de config/modelos.yaml. Cada llamada estructurada prueba el modelo principal y,
si falla (error, timeout o salida que no cumple el esquema), el de respaldo. Todo queda en la
traza: modelo que respondió, tokens, costo estimado, latencia y errores.
"""

from __future__ import annotations

import time
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from app.config import Settings
from app.observabilidad import Traza


class ErrorLLM(RuntimeError):
    """Ningún modelo (principal ni respaldo) produjo una salida válida."""


class FabricaLLM:
    def __init__(self, settings: Settings, config_modelos: dict[str, Any],
                 modelos_fijos: dict[str, BaseChatModel] | None = None,
                 callbacks: list[Any] | None = None) -> None:
        self.settings = settings
        self.config = config_modelos
        self.modelos_fijos = modelos_fijos or {}  # para pruebas: spec → modelo simulado
        self.callbacks = callbacks or []
        self._cache: dict[str, BaseChatModel] = {}

    # ------------------------------------------------------------------ construcción
    def disponible(self, spec: str | None) -> bool:
        if not spec:
            return False
        if spec in self.modelos_fijos:
            return True
        proveedor = spec.split(":", 1)[0]
        if proveedor == "anthropic":
            return bool(self.settings.anthropic_api_key)
        if proveedor == "google_genai":
            return bool(self.settings.gemini_api_key)
        return True  # ollama, bedrock, etc.: credenciales por su propio mecanismo

    def crear(self, spec: str) -> BaseChatModel:
        if spec in self.modelos_fijos:
            return self.modelos_fijos[spec]
        if spec not in self._cache:
            proveedor, modelo = spec.split(":", 1)
            kwargs: dict[str, Any] = dict(self.config["modelos"].get(modelo, {}))
            kwargs.update(timeout=self.settings.llm_timeout_s, max_retries=self.settings.llm_reintentos)
            if proveedor == "google_genai":
                kwargs["api_key"] = self.settings.gemini_api_key
            elif proveedor == "anthropic":
                kwargs["api_key"] = self.settings.anthropic_api_key
            self._cache[spec] = init_chat_model(modelo, model_provider=proveedor, **kwargs)
        return self._cache[spec]

    def costo(self, modelo: str, entrada: int, salida: int) -> float:
        precio = self.config["precios_usd_por_millon"].get(modelo)
        if not precio:
            return 0.0
        return round((entrada * precio["entrada"] + salida * precio["salida"]) / 1_000_000, 6)

    # ------------------------------------------------------------------ llamada estructurada
    def estructurado(self, nodo: str, specs: list[str | None], esquema: type[BaseModel],
                     mensajes: list[BaseMessage], traza: Traza, config: dict | None = None) -> BaseModel:
        """`config` es el RunnableConfig del nodo: así la llamada queda anidada en la traza del
        grafo (Langfuse); sin él se usan los callbacks propios de la fábrica."""
        candidatos = [s for s in dict.fromkeys(specs) if self.disponible(s)]
        base = dict(config) if config else {"callbacks": self.callbacks}
        if not candidatos:
            raise ErrorLLM("No hay modelos configurados con credenciales")
        ultimo: Exception | None = None
        for i, spec in enumerate(candidatos):
            proveedor, modelo = spec.split(":", 1)
            t0 = time.perf_counter()
            registro: dict[str, Any] = {"nodo": nodo, "modelo": modelo, "proveedor": proveedor, "respaldo": i > 0}
            try:
                opciones = {"method": "json_schema"} if proveedor == "anthropic" else {}
                runnable = self.crear(spec).with_structured_output(esquema, include_raw=True, **opciones)
                r = runnable.invoke(mensajes, config={**base, "run_name": f"{nodo}:{modelo}"})
                raw = r.get("raw")
                uso = getattr(raw, "usage_metadata", None) or {}
                entrada, salida = int(uso.get("input_tokens", 0)), int(uso.get("output_tokens", 0))
                registro.update(
                    tokens_entrada=entrada, tokens_salida=salida, costo_usd=self.costo(modelo, entrada, salida),
                    modelo=(getattr(raw, "response_metadata", {}) or {}).get("model_name") or modelo,
                )
                if r.get("parsed") is None:
                    raise ValueError(f"Salida que no cumple el esquema: {r.get('parsing_error')}")
                registro.update(ok=True, latencia_ms=int((time.perf_counter() - t0) * 1000))
                traza.registrar_llm(**registro)
                return r["parsed"]
            except Exception as e:  # se registra y se pasa al siguiente modelo
                ultimo = e
                registro.update(ok=False, latencia_ms=int((time.perf_counter() - t0) * 1000),
                                error=f"{type(e).__name__}: {str(e)[:300]}")
                registro.setdefault("tokens_entrada", 0)
                registro.setdefault("tokens_salida", 0)
                registro.setdefault("costo_usd", 0.0)
                traza.registrar_llm(**registro)
        raise ErrorLLM(f"Todos los modelos fallaron en '{nodo}': {ultimo}")
