"""Herramientas del POC. Cada una: esquema de argumentos + función + registro.

- consultar_proveedor(rfc): estatus del proveedor en el padrón interno (proveedores.json).
- aprobar_contrato(contrato_id, motivo): requiere autorización humana; desde el agente solo
  produce una solicitud pendiente. La función real se ejecuta cuando un humano aprueba.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.herramientas.registro import Herramienta, Registro

PATRON_RFC = r"^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$"
PATRON_CONTRATO = r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)+$"


# --------------------------------------------------------------------------- padrón
class PadronProveedores:
    """Lee proveedores.json y lo recarga si el archivo cambia (sin reiniciar el servicio)."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._mtime: float | None = None
        self._por_rfc: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _cargar(self) -> None:
        mtime = self.ruta.stat().st_mtime
        if mtime != self._mtime:
            with self.ruta.open(encoding="utf-8") as f:
                datos = json.load(f)
            self._por_rfc = {p["rfc"].upper(): p for p in datos}
            self._mtime = mtime

    def buscar(self, rfc: str) -> dict[str, Any] | None:
        with self._lock:
            self._cargar()
            return self._por_rfc.get(rfc.upper())


# --------------------------------------------------------------------------- consultar_proveedor
class ConsultarProveedorArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rfc: str = Field(description="RFC del proveedor, 12 o 13 caracteres (p. ej. ABC123456XY1).",
                     pattern=PATRON_RFC)

    @field_validator("rfc", mode="before")
    @classmethod
    def _limpiar(cls, v: Any) -> Any:
        return v.strip().upper() if isinstance(v, str) else v


def crear_consultar_proveedor(padron: PadronProveedores, timeout_s: float) -> Herramienta:
    def consultar(args: ConsultarProveedorArgs) -> dict[str, Any]:
        proveedor = padron.buscar(args.rfc)
        if proveedor is None:
            return {"encontrado": False, "rfc": args.rfc,
                    "mensaje": "El RFC no está registrado en el padrón interno de proveedores."}
        return {"encontrado": True, **proveedor}

    return Herramienta(
        nombre="consultar_proveedor",
        descripcion=("Consulta el estatus de un proveedor en el padrón interno por su RFC "
                     "(activo, restringido o no registrado) y el motivo de una restricción."),
        esquema=ConsultarProveedorArgs, funcion=consultar, timeout_s=timeout_s,
    )


# --------------------------------------------------------------------------- aprobar_contrato
class AprobarContratoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contrato_id: str = Field(description="Código del contrato, p. ej. C-01.", pattern=PATRON_CONTRATO)
    motivo: str = Field(default="", max_length=500, description="Por qué se solicita la aprobación.")


def crear_aprobar_contrato() -> Herramienta:
    def aprobar(args: AprobarContratoArgs) -> dict[str, Any]:
        # Solo se llama tras la decisión de un humano (POST /api/aprobaciones/{id}/resolver).
        return {"registrado": True, "contrato_id": args.contrato_id}

    return Herramienta(
        nombre="aprobar_contrato",
        descripcion=("Registra la aprobación de un contrato. Requiere autorización humana: "
                     "el agente solo puede dejar una solicitud pendiente."),
        esquema=AprobarContratoArgs, funcion=aprobar, requiere_autorizacion_humana=True,
    )


def registro_por_defecto(proveedores_path: Path, timeout_s: float) -> Registro:
    registro = Registro(timeout_s=timeout_s)
    registro.registrar(crear_consultar_proveedor(PadronProveedores(proveedores_path), timeout_s))
    registro.registrar(crear_aprobar_contrato())
    return registro
