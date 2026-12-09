"""API HTTP (FastAPI). Sirve también la interfaz web compilada (web/dist) en "/".

Endpoints:
  POST /api/preguntar                     pregunta en lenguaje natural (thread_id = memoria)
  GET  /api/documentos                    documentos indexados y su vigencia
  POST /api/documentos                    agrega o actualiza una política o un contrato (ingesta incremental)
  POST /api/reindexar                     re-escanea data/ y reindexa solo lo que cambió
  GET  /api/aprobaciones?estado=pendiente solicitudes de autorización humana
  POST /api/aprobaciones/{id}/resolver    un humano aprueba o rechaza (única vía de ejecución)
  GET  /api/trazas?limite=&thread_id=     resumen de las últimas solicitudes (costo, tokens, latencia)
  GET  /api/trazas/{request_id}           traza completa de una solicitud
  GET  /api/salud

Con ACCESO_CLAVE definida, todo (interfaz, API y /docs) pide usuario y contraseña, salvo /api/salud.
"""

from __future__ import annotations

import base64
import binascii
import logging
import secrets
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import RAIZ
from app.servicio import Servicio

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

# Monitoreo y HEALTHCHECK de Docker: nunca piden contraseña (no exponen datos ni gastan la llave).
RUTAS_ABIERTAS = {"/api/salud"}


def credenciales_validas(cabecera: str | None, usuario: str, clave: str) -> bool:
    """Valida `Authorization: Basic …` comparando en tiempo constante usuario y clave."""
    if not cabecera or not cabecera.lower().startswith("basic "):
        return False
    try:
        u, _, c = base64.b64decode(cabecera[6:].strip()).decode("utf-8").partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    usuario_ok = secrets.compare_digest(u.encode(), usuario.encode())
    clave_ok = secrets.compare_digest(c.encode(), clave.encode())
    return usuario_ok and clave_ok


class PreguntaIn(BaseModel):
    pregunta: str = Field(min_length=2, max_length=2000)
    thread_id: str | None = Field(default=None, max_length=64)


class DocumentoIn(BaseModel):
    tipo: Literal["politica", "contrato"]
    nombre: str = Field(min_length=1, max_length=120, description="Nombre de archivo, p. ej. POL-08.md")
    contenido: str = Field(min_length=10, max_length=200_000)


class ResolucionIn(BaseModel):
    decision: Literal["aprobar", "rechazar"]
    aprobador: str = Field(min_length=2, max_length=120)
    comentario: str | None = Field(default=None, max_length=1000)


def crear_app(servicio: Servicio | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        svc = servicio or Servicio.desde_settings()
        if servicio is None and svc.settings.ingesta_al_iniciar:
            resumen = svc.ingestar()
            logging.getLogger("agente").info("Ingesta inicial: %s",
                                             {r["doc_id"] or r["archivo"]: r["estado"] for r in resumen})
        app.state.svc = svc
        yield
        if servicio is None:
            svc.cerrar()

    app = FastAPI(title="Agente de Riesgo Contractual (POC)", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def pedir_contrasena(request: Request, call_next):
        s = request.app.state.svc.settings
        if (not s.acceso_clave or request.method == "OPTIONS" or request.url.path in RUTAS_ABIERTAS
                or credenciales_validas(request.headers.get("authorization"), s.acceso_usuario, s.acceso_clave)):
            return await call_next(request)
        # el navegador muestra su cuadro de usuario y contraseña y luego la reenvía en cada llamada a /api
        return PlainTextResponse("Se requiere usuario y contraseña.", status_code=401,
                                 headers={"WWW-Authenticate": 'Basic realm="Agente de Riesgo Contractual", charset="UTF-8"'})

    def svc(request: Request) -> Servicio:
        return request.app.state.svc

    @app.get("/api/salud")
    def salud(request: Request) -> dict:
        s = svc(request)
        return {"ok": True, "almacen": type(s.almacen).__name__, "embeddings": s.embedder.modelo,
                "modelos": {"analista": s.settings.llm_analista, "planificador": s.settings.llm_planificador,
                            "respaldo": s.settings.llm_respaldo},
                "prompts": {k: p.version for k, p in s.prompts.items()},
                "herramientas": s.registro.nombres()}

    @app.post("/api/preguntar")
    def preguntar(datos: PreguntaIn, request: Request) -> dict:
        return svc(request).preguntar(datos.pregunta, datos.thread_id).model_dump(mode="json")

    @app.get("/api/documentos")
    def documentos(request: Request) -> list[dict]:
        return svc(request).documentos()

    @app.post("/api/documentos")
    def agregar_documento(datos: DocumentoIn, request: Request) -> dict:
        r = svc(request).agregar_documento(datos.contenido, datos.tipo, datos.nombre)
        if r["estado"] == "error":
            raise HTTPException(422, r["error"])
        return r

    @app.post("/api/reindexar")
    def reindexar(request: Request) -> list[dict]:
        return svc(request).ingestar()

    @app.get("/api/aprobaciones")
    def aprobaciones(request: Request, estado: str | None = None) -> list[dict]:
        return [s.model_dump(mode="json") for s in svc(request).solicitudes(estado)]

    @app.post("/api/aprobaciones/{solicitud_id}/resolver")
    def resolver(solicitud_id: str, datos: ResolucionIn, request: Request) -> dict:
        try:
            s = svc(request).resolver_solicitud(solicitud_id, datos.decision, datos.aprobador, datos.comentario)
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except PermissionError as e:
            raise HTTPException(403, str(e)) from e
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        return s.model_dump(mode="json")

    @app.get("/api/trazas")
    def trazas(request: Request, limite: int = Query(200, ge=1, le=1000), thread_id: str | None = None) -> list[dict]:
        return svc(request).trazas(limite, thread_id)

    @app.get("/api/trazas/{request_id}")
    def traza(request_id: str, request: Request) -> dict:
        t = svc(request).traza(request_id)
        if t is None:
            raise HTTPException(404, "Traza no encontrada")
        return t

    web = RAIZ / "web" / "dist"
    if web.exists():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app


app = crear_app()
