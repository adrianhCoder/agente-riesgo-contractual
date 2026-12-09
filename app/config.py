"""Configuración del sistema: todo lo que cambia entre entornos vive aquí o en config/*.yaml.

Regla del POC: ningún modelo, presupuesto, ruta o umbral está escrito dentro de la lógica.
Se leen de variables de entorno (.env) y de `config/modelos.yaml` (parámetros y precios
por modelo). Así un modelo, una política o un contrato nuevos no requieren cambiar código.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=RAIZ / ".env", extra="ignore")

    # --- datos y prompts
    data_dir: Path = RAIZ / "data"
    prompts_dir: Path = RAIZ / "prompts"
    config_modelos: Path = RAIZ / "config" / "modelos.yaml"
    proveedores_path: Path = RAIZ / "data" / "proveedores.json"

    # --- almacenamiento: con DATABASE_URL usa PostgreSQL + pgvector; sin ella, memoria
    database_url: str | None = None
    memoria_conversacion: str = "auto"  # auto | memoria | postgres

    # --- modelos: "proveedor:modelo" (cualquier proveedor de init_chat_model)
    llm_analista: str = "google_genai:gemini-3.8-flash"
    llm_planificador: str = "google_genai:gemini-3.1-flash-lite"
    # respaldo: se usa si el principal falla (error, timeout o salida inválida)
    llm_respaldo: str | None = "google_genai:gemini-3.1-flash-lite"
    llm_timeout_s: float = 45.0
    llm_reintentos: int = 1
    gemini_api_key: str | None = None
    anthropic_api_key: str | None = None

    # --- embeddings: google (gemini-embedding-001) u hash (determinista, sin red, para pruebas)
    embeddings_proveedor: str = "google"
    embeddings_modelo: str = "gemini-embedding-001"
    embeddings_dim: int = 768

    # --- recuperación y contexto
    presupuesto_contexto_tokens: int = 6000
    cuota_contrato: float = 0.55  # parte del presupuesto reservada a cláusulas del contrato
    k_por_clausula: int = 3  # numerales de política recuperados por cada cláusula
    k_consulta: int = 6  # numerales recuperados para la pregunta en sí
    k_candidatos: int = 20  # candidatos por lista antes de fusionar (RRF)
    reintentos_validacion: int = 1  # reintentos del analista si sus citas no se verifican

    # --- herramientas
    timeout_herramienta_s: float = 3.0

    # --- prompts versionados (archivo prompts/<nombre>.md)
    prompt_planificador: str = "planificador.v1"
    prompt_analista: str = "analista.v2"

    # --- vigencia: fecha contra la que se evalúa (None = hoy)
    fecha_referencia: date | None = None

    # --- observabilidad
    trazas_path: Path = RAIZ / "logs" / "trazas.jsonl"
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    # --- acceso: con ACCESO_CLAVE definida, toda la app pide usuario y contraseña (HTTP Basic),
    #     salvo /api/salud. Obligatoria antes de publicar un enlace (make tunel).
    acceso_usuario: str = "demo"
    acceso_clave: str | None = None

    # --- arranque
    ingesta_al_iniciar: bool = True

    def hoy(self) -> date:
        return self.fecha_referencia or date.today()


@lru_cache(maxsize=1)
def obtener_settings() -> Settings:
    return Settings()


def cargar_config_modelos(ruta: Path) -> dict[str, Any]:
    """Parámetros y precios por modelo. Un modelo nuevo = una entrada en el YAML."""
    if not ruta.exists():
        return {"modelos": {}, "precios_usd_por_millon": {}}
    with ruta.open(encoding="utf-8") as f:
        datos = yaml.safe_load(f) or {}
    datos.setdefault("modelos", {})
    datos.setdefault("precios_usd_por_millon", {})
    return datos
