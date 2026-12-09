"""Trazas por solicitud: un JSON por línea en logs/trazas.jsonl (y Langfuse si hay llaves).

Cada traza registra: pasos del grafo con su duración, documentos recuperados con puntaje,
qué quedó dentro y fuera del contexto, llamadas a herramientas, uso de cada LLM (tokens,
costo estimado, latencia, si hubo respaldo), versión de los prompts, validación de citas,
alertas y errores. Los nodos encuentran su traza por `request_id` (va en el config de
LangGraph, no en el estado, para que no se guarde en la memoria de la conversación).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("agente.trazas")

_TRAZAS: dict[str, Traza] = {}
_LOCK = threading.Lock()


class Traza:
    def __init__(self, pregunta: str, thread_id: str, request_id: str | None = None) -> None:
        self.request_id = request_id or uuid.uuid4().hex[:12]
        self.thread_id = thread_id
        self.pregunta = pregunta
        self.inicio = time.perf_counter()
        self.fecha = datetime.now(UTC).isoformat(timespec="seconds")
        self.pasos: list[dict[str, Any]] = []
        self.recuperacion: list[dict[str, Any]] = []
        self.contexto: dict[str, Any] = {}
        self.herramientas: list[dict[str, Any]] = []
        self.llm: list[dict[str, Any]] = []
        self.embeddings: dict[str, Any] = {}
        self.prompts: dict[str, str] = {}
        self.validacion: list[dict[str, Any]] = []
        self.alertas: list[dict[str, Any]] = []
        self.plan: dict[str, Any] = {}
        self.errores: list[str] = []
        self.latencia_ms: int | None = None

    @contextmanager
    def paso(self, nombre: str, **detalle: Any):
        t0 = time.perf_counter()
        registro = {"nodo": nombre, **detalle}
        try:
            yield registro
        finally:
            registro["duracion_ms"] = int((time.perf_counter() - t0) * 1000)
            self.pasos.append(registro)

    def registrar_llm(self, **datos: Any) -> None:
        self.llm.append(datos)

    def totales(self) -> dict[str, Any]:
        entrada = sum(x.get("tokens_entrada", 0) for x in self.llm)
        salida = sum(x.get("tokens_salida", 0) for x in self.llm)
        costo = sum(x.get("costo_usd", 0.0) for x in self.llm) + self.embeddings.get("costo_usd", 0.0)
        return {
            "latencia_ms": self.latencia_ms if self.latencia_ms is not None else int((time.perf_counter() - self.inicio) * 1000),
            "tokens_entrada": entrada,
            "tokens_salida": salida,
            "costo_usd": round(costo, 6),
            "llamadas_llm": len(self.llm),
            "modelos": sorted({x["modelo"] for x in self.llm if x.get("ok")}),
            "uso_respaldo": any(x.get("respaldo") and x.get("ok") for x in self.llm),
        }

    def finalizar(self) -> dict[str, Any]:
        self.latencia_ms = int((time.perf_counter() - self.inicio) * 1000)
        return self.a_dict()

    def a_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id, "thread_id": self.thread_id, "fecha": self.fecha,
            "pregunta": self.pregunta, "plan": self.plan, "prompts": self.prompts, "pasos": self.pasos,
            "recuperacion": self.recuperacion, "contexto": self.contexto, "herramientas": self.herramientas,
            "llm": self.llm, "embeddings": self.embeddings, "validacion": self.validacion,
            "alertas": self.alertas, "errores": self.errores, "totales": self.totales(),
        }


def registrar(traza: Traza) -> None:
    with _LOCK:
        _TRAZAS[traza.request_id] = traza
        if len(_TRAZAS) > 500:  # memoria acotada: se conservan las más recientes
            for clave in list(_TRAZAS)[:100]:
                _TRAZAS.pop(clave, None)


def obtener(request_id: str | None) -> Traza:
    """La traza del request en curso; si no hay (llamada directa en pruebas), una descartable."""
    if request_id and request_id in _TRAZAS:
        return _TRAZAS[request_id]
    return Traza(pregunta="(sin traza)", thread_id="-")


def traza_desde_config(config: dict | None) -> Traza:
    return obtener(((config or {}).get("configurable") or {}).get("request_id"))


def escribir_jsonl(datos: dict[str, Any], ruta: Path) -> None:
    """Una línea JSON por solicitud. Si el disco falla, la respuesta al usuario no se pierde: la traza queda en
    memoria (GET /api/trazas/{request_id}, aunque no en la lista de Actividad) y el error en el log."""
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, ruta.open("a", encoding="utf-8") as f:
            f.write(json.dumps(datos, ensure_ascii=False, default=str) + "\n")
    except OSError:
        logger.exception("No se pudo escribir la traza en %s", ruta)
    t = datos.get("totales", {})
    logger.info(json.dumps({"evento": "solicitud", "request_id": datos["request_id"], **t}, ensure_ascii=False))


def buscar_en_jsonl(ruta: Path, request_id: str) -> dict[str, Any] | None:
    if not ruta.exists():
        return None
    with ruta.open(encoding="utf-8") as f:
        for linea in f:
            if f'"request_id": "{request_id}"' in linea:
                return json.loads(linea)
    return None


def recientes_de_jsonl(ruta: Path, maximo: int = 5000) -> list[dict[str, Any]]:
    """Las últimas `maximo` trazas, la más reciente primero. Una línea dañada se omite."""
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8") as f:
        lineas = deque((linea for linea in f if linea.strip()), maxlen=maximo)
    trazas = []
    for linea in reversed(lineas):
        try:
            trazas.append(json.loads(linea))
        except json.JSONDecodeError:
            logger.warning("Línea de traza ilegible en %s", ruta)
    return trazas


# --------------------------------------------------------------------------- Langfuse (opcional)
_langfuse_falla = False


def callbacks_langfuse(public_key: str | None, secret_key: str | None, host: str) -> list[Any]:
    """CallbackHandler de Langfuse si hay llaves; si no (o falla), lista vacía y el sistema sigue."""
    global _langfuse_falla
    if not (public_key and secret_key) or _langfuse_falla:
        return []
    try:
        import os

        os.environ.setdefault("LANGFUSE_PUBLIC_KEY", public_key)
        os.environ.setdefault("LANGFUSE_SECRET_KEY", secret_key)
        os.environ.setdefault("LANGFUSE_HOST", host)
        from langfuse.langchain import CallbackHandler

        return [CallbackHandler()]
    except Exception:
        _langfuse_falla = True
        logger.exception("Langfuse no disponible; se siguen escribiendo las trazas JSON")
        return []
