from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.almacen.memoria import AlmacenMemoria
from app.config import RAIZ, Settings, cargar_config_modelos
from app.llm import FabricaLLM
from app.recuperacion.embeddings import EmbedderHash
from app.servicio import Servicio
from tests.fakes import ModeloGuionado


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    destino = tmp_path / "data"
    shutil.copytree(RAIZ / "data", destino)
    return destino


@pytest.fixture
def settings(data_dir: Path, tmp_path: Path) -> Settings:
    # todo explícito y sin leer el .env de quien corre las pruebas (llaves, base, contraseña de acceso)
    return Settings(
        _env_file=None,
        data_dir=data_dir, proveedores_path=data_dir / "proveedores.json", trazas_path=tmp_path / "trazas.jsonl",
        database_url=None, memoria_conversacion="memoria", gemini_api_key=None, anthropic_api_key=None,
        embeddings_proveedor="hash", embeddings_dim=256,
        llm_analista="fake:analista", llm_planificador="fake:planificador", llm_respaldo="fake:respaldo",
        langfuse_public_key=None, langfuse_secret_key=None, fecha_referencia=date(2026, 12, 8),
        prompt_analista="analista.v3", acceso_clave=None,
    )


@pytest.fixture
def modelos() -> dict[str, ModeloGuionado]:
    return {
        "fake:planificador": ModeloGuionado(nombre="planificador-simulado"),
        "fake:analista": ModeloGuionado(nombre="analista-simulado"),
        "fake:respaldo": ModeloGuionado(nombre="respaldo-simulado"),
    }


@pytest.fixture
def servicio(settings: Settings, modelos: dict[str, ModeloGuionado]) -> Servicio:
    llm = FabricaLLM(settings, cargar_config_modelos(settings.config_modelos), modelos_fijos=modelos)
    svc = Servicio.desde_settings(settings, almacen=AlmacenMemoria(), embedder=EmbedderHash(256), llm=llm,
                                  checkpointer=InMemorySaver())
    svc.ingestar()
    return svc
