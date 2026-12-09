"""Fachada del sistema: arma las piezas según la configuración y expone las operaciones.

La usan la API, la CLI y la evaluación. Cambiar de almacén (memoria ↔ pgvector), de
embeddings (Gemini ↔ hash) o de modelos es cuestión de configuración, no de código.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.almacen.base import Almacen
from app.almacen.memoria import AlmacenMemoria
from app.config import Settings, cargar_config_modelos, obtener_settings
from app.esquemas import AlertaSeguridad, RespuestaFinal, SolicitudAprobacion
from app.grafo.construir import construir_grafo
from app.grafo.nodos import Dependencias, respuesta_degradada
from app.herramientas.catalogo import registro_por_defecto
from app.herramientas.registro import Registro
from app.ingesta.parsers import sin_acentos
from app.ingesta.pipeline import guardar_e_ingestar, ingestar_directorio
from app.ingesta.vigencia import clasificar_politicas
from app.llm import FabricaLLM
from app.observabilidad import (
    Traza,
    buscar_en_jsonl,
    callbacks_langfuse,
    escribir_jsonl,
    obtener,
    recientes_de_jsonl,
    registrar,
)
from app.prompts import cargar_prompt
from app.recuperacion.buscador import Buscador
from app.recuperacion.embeddings import Embedder, EmbedderGemini, EmbedderHash

logger = logging.getLogger("agente")
# palabras que delatan a un sistema y no a una persona: "el sistema", "Agente IA", "ChatGPT"
APROBADORES_NO_HUMANOS = {"sistema", "agente", "ia", "bot", "asistente", "system", "ai", "llm", "modelo", "chatgpt",
                          "gpt", "claude", "gemini", "copilot", "robot", "automatico", "automatica", "automatizado"}


def es_aprobador_humano(nombre: str) -> bool:
    palabras = re.findall(r"[a-z]+", sin_acentos(nombre.lower()))
    return bool(palabras) and not set(palabras) & APROBADORES_NO_HUMANOS


class Servicio:
    def __init__(self, settings: Settings, almacen: Almacen, embedder: Embedder, registro: Registro,
                 llm: FabricaLLM, checkpointer=None) -> None:
        self.settings = settings
        self.almacen = almacen
        self.embedder = embedder
        self.registro = registro
        self.llm = llm
        self.buscador = Buscador(almacen, embedder, settings.k_candidatos)
        self.callbacks = callbacks_langfuse(settings.langfuse_public_key, settings.langfuse_secret_key,
                                            settings.langfuse_host)
        self.prompts = {
            "planificador": cargar_prompt(settings.prompts_dir, settings.prompt_planificador),
            "analista": cargar_prompt(settings.prompts_dir, settings.prompt_analista),
        }
        deps = Dependencias(settings=settings, almacen=almacen, buscador=self.buscador, registro=registro, llm=llm,
                            prompt_planificador=self.prompts["planificador"],
                            prompt_analista=self.prompts["analista"])
        self.checkpointer = checkpointer or InMemorySaver()
        self.grafo = construir_grafo(deps, self.checkpointer)

    def cerrar(self) -> None:
        """Libera los pools de conexiones (almacén y memoria de conversación en Postgres)."""
        if hasattr(self.almacen, "cerrar"):
            self.almacen.cerrar()
        pool = getattr(self.checkpointer, "conn", None)
        if pool is not None and hasattr(pool, "close"):
            pool.close()

    # ------------------------------------------------------------------ construcción
    @classmethod
    def desde_settings(cls, settings: Settings | None = None, **reemplazos: Any) -> Servicio:
        s = settings or obtener_settings()
        almacen = reemplazos.get("almacen")
        checkpointer = reemplazos.get("checkpointer")
        if almacen is None:
            if s.database_url:
                from app.almacen.postgres import AlmacenPostgres

                almacen = AlmacenPostgres(s.database_url, s.embeddings_dim)
            else:
                almacen = AlmacenMemoria()
        almacen.inicializar()
        embedder = reemplazos.get("embedder")
        if embedder is None:
            if s.embeddings_proveedor == "google" and s.gemini_api_key:
                embedder = EmbedderGemini(s.gemini_api_key, s.embeddings_modelo, s.embeddings_dim)
            else:
                if s.embeddings_proveedor == "google":
                    logger.warning("Sin GEMINI_API_KEY: se usan embeddings 'hash' (deterministas, sin semántica)")
                embedder = EmbedderHash(s.embeddings_dim)
        registro = reemplazos.get("registro") or registro_por_defecto(s.proveedores_path, s.timeout_herramienta_s)
        llm = reemplazos.get("llm") or FabricaLLM(s, cargar_config_modelos(s.config_modelos))
        if checkpointer is None:
            checkpointer = _checkpointer(s)
        return cls(s, almacen, embedder, registro, llm, checkpointer)

    # ------------------------------------------------------------------ documentos
    def ingestar(self) -> list[dict[str, Any]]:
        return [r.a_dict() for r in ingestar_directorio(self.settings.data_dir, self.almacen, self.embedder)]

    def agregar_documento(self, texto: str, tipo: str, nombre: str) -> dict[str, Any]:
        return guardar_e_ingestar(texto, tipo, nombre, self.settings.data_dir, self.almacen, self.embedder).a_dict()

    def documentos(self) -> list[dict[str, Any]]:
        docs = self.almacen.documentos()
        vigentes, excluidas = clasificar_politicas(docs, self.settings.hoy())
        motivos = {e.doc_id: e.motivo for e in excluidas}
        ids_vigentes = {d.doc_id for d in vigentes.values()}
        salida = []
        for d in docs:
            item = d.model_dump(mode="json", exclude={"sha256"})
            item["sha256"] = d.sha256[:12]
            item["chunks"] = len(self.almacen.chunks_de(d.doc_id))
            if d.tipo == "politica":
                item["vigencia"] = "vigente" if d.doc_id in ids_vigentes else motivos.get(d.doc_id, "no vigente")
            salida.append(item)
        return salida

    # ------------------------------------------------------------------ preguntas
    def preguntar(self, pregunta: str, thread_id: str | None = None) -> RespuestaFinal:
        thread_id = thread_id or uuid.uuid4().hex[:12]
        traza = Traza(pregunta=pregunta, thread_id=thread_id)
        traza.prompts = {k: f"{p.version} ({p.sha})" for k, p in self.prompts.items()}
        registrar(traza)
        caracteres_previos = self.embedder.caracteres_procesados
        config = {
            "configurable": {"thread_id": thread_id, "request_id": traza.request_id},
            "callbacks": self.callbacks,
            "run_name": "agente_riesgo_contractual",
            "metadata": {"langfuse_session_id": thread_id, "request_id": traza.request_id,
                         "prompts": traza.prompts},
        }
        try:
            salida = self.grafo.invoke({"pregunta": pregunta, "messages": [HumanMessage(pregunta)]}, config)
            resultado = RespuestaFinal.model_validate(salida["resultado"])
        except Exception as e:  # nunca se cuelga ni devuelve un 500 sin explicación
            logger.exception("Error no controlado en el grafo")
            traza.errores.append(f"grafo: {type(e).__name__}: {e}")
            resultado = self._respuesta_ante_error(traza, thread_id, pregunta, e)
        caracteres = self.embedder.caracteres_procesados - caracteres_previos
        precio = self.llm.config["precios_usd_por_millon"].get(getattr(self.embedder, "modelo", ""), {})
        tokens_emb = caracteres // 4
        traza.embeddings = {"modelo": getattr(self.embedder, "modelo", ""), "tokens_estimados": tokens_emb,
                            "costo_usd": round(tokens_emb * precio.get("entrada", 0) / 1_000_000, 6)}
        datos = traza.finalizar()
        resultado.metricas = datos["totales"]
        escribir_jsonl(datos, self.settings.trazas_path)
        return resultado

    def _respuesta_ante_error(self, traza: Traza, thread_id: str, pregunta: str, error: Exception) -> RespuestaFinal:
        """Respuesta degradada con lo que sí se verificó antes de la falla (padrón, solicitudes
        registradas, alertas), tomado de la traza de esta misma solicitud."""
        herramientas = list(traza.herramientas)
        solicitudes = []
        for h in herramientas:
            sid = (h.get("resultado") or {}).get("solicitud_id") if h.get("estado") == "pendiente_autorizacion" else None
            s = self.almacen.solicitud(sid) if sid else None
            if s and all(x.solicitud_id != s.solicitud_id for x in solicitudes):
                solicitudes.append(s)
        alertas = []
        for a in traza.alertas:
            try:
                alerta = AlertaSeguridad.model_validate(a)
            except ValueError:
                continue
            if alerta not in alertas:
                alertas.append(alerta)
        plan = traza.plan or {}
        texto = respuesta_degradada(herramientas, solicitudes, alertas)
        resultado = RespuestaFinal(
            request_id=traza.request_id, thread_id=thread_id, pregunta=pregunta, estado="degradada",
            error=type(error).__name__, tipo=plan.get("tipo") or "fuera_de_alcance",
            contratos=plan.get("contrato_ids") or [], herramientas=herramientas, solicitudes=solicitudes,
            alertas=alertas, respuesta=texto,
        )
        resultado.markdown = texto
        return resultado

    def traza(self, request_id: str) -> dict[str, Any] | None:
        t = obtener(request_id)
        if t.request_id == request_id:
            return t.a_dict()
        return buscar_en_jsonl(self.settings.trazas_path, request_id)

    def trazas(self, limite: int = 200, thread_id: str | None = None) -> list[dict[str, Any]]:
        """Resumen de las solicitudes más recientes (para el panel de actividad), la última primero."""
        resumen = []
        for t in recientes_de_jsonl(self.settings.trazas_path):
            if thread_id and t.get("thread_id") != thread_id:
                continue
            plan = t.get("plan") or {}
            resumen.append({
                "request_id": t.get("request_id"), "thread_id": t.get("thread_id"), "fecha": t.get("fecha"),
                "pregunta": t.get("pregunta", ""), "tipo": plan.get("tipo"), "contratos": plan.get("contrato_ids", []),
                "totales": t.get("totales", {}), "alertas": len(t.get("alertas", [])), "errores": len(t.get("errores", [])),
            })
            if len(resumen) >= limite:
                break
        return resumen

    # ------------------------------------------------------------------ aprobaciones (humanas)
    def solicitudes(self, estado: str | None = None) -> list[SolicitudAprobacion]:
        return self.almacen.solicitudes(estado)

    def resolver_solicitud(self, solicitud_id: str, decision: str, aprobador: str,
                           comentario: str | None = None) -> SolicitudAprobacion:
        """Única vía por la que se ejecuta una acción que requiere autorización: un humano decide."""
        solicitud = self.almacen.solicitud(solicitud_id)
        if solicitud is None:
            raise LookupError(f"No existe la solicitud {solicitud_id}")
        if solicitud.estado != "pendiente":
            raise ValueError(f"La solicitud ya fue resuelta ({solicitud.estado})")
        if decision not in {"aprobar", "rechazar"}:
            raise ValueError("decision debe ser 'aprobar' o 'rechazar'")
        if not es_aprobador_humano(aprobador):
            raise PermissionError("La resolución requiere el nombre de una persona autorizada")
        if decision == "aprobar":
            herramienta = self.registro.obtener(solicitud.accion)
            if herramienta is None:
                raise LookupError(f"La acción {solicitud.accion} ya no está registrada")
            herramienta.funcion(herramienta.esquema.model_validate(solicitud.argumentos))
        solicitud.estado = "aprobada" if decision == "aprobar" else "rechazada"
        solicitud.resuelta_por = aprobador.strip()
        solicitud.resuelta = datetime.now(UTC)
        solicitud.comentario = comentario
        self.almacen.actualizar_solicitud(solicitud)
        return solicitud


def _checkpointer(s: Settings):
    modo = s.memoria_conversacion
    if modo == "postgres" or (modo == "auto" and s.database_url):
        try:
            from langgraph.checkpoint.postgres import PostgresSaver
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            pool = ConnectionPool(s.database_url, min_size=1, max_size=5, open=True,
                                  kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
            saver = PostgresSaver(pool)
            saver.setup()
            return saver
        except Exception:
            logger.exception("No se pudo usar PostgresSaver; la memoria de conversación queda en proceso")
    return InMemorySaver()
