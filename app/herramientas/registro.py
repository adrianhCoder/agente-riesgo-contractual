"""Registro declarativo de herramientas: nombre, descripción, esquema Pydantic, función y timeout.

Agregar una herramienta = escribir su función y registrarla. El planificador ve la lista y
sus esquemas en el prompt; el ejecutor valida los argumentos, aplica el timeout y devuelve
un resultado uniforme. El grafo no cambia.

Las herramientas marcadas `requiere_autorizacion_humana` nunca se ejecutan desde el agente:
el registro se las entrega a un interceptor (definido por el grafo) que crea una solicitud
pendiente o bloquea la acción. Solo un humano, por la API, dispara la función real.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TimeoutFuturo
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

EstadoHerramienta = Literal[
    "ok", "error_validacion", "timeout", "error", "no_registrada", "pendiente_autorizacion", "bloqueada"
]


@dataclass(frozen=True)
class Herramienta:
    nombre: str
    descripcion: str
    esquema: type[BaseModel]
    funcion: Callable[[BaseModel], dict[str, Any]]
    timeout_s: float | None = None
    requiere_autorizacion_humana: bool = False


class ResultadoHerramienta(BaseModel):
    herramienta: str
    argumentos: dict[str, Any]
    origen: str  # planificador | control_obligatorio | humano
    estado: EstadoHerramienta
    resultado: dict[str, Any] | None = None
    error: str | None = None
    duracion_ms: int = 0


Interceptor = Callable[[Herramienta, BaseModel, str], ResultadoHerramienta]


class Registro:
    def __init__(self, timeout_s: float = 3.0) -> None:
        self.timeout_s = timeout_s
        self._herramientas: dict[str, Herramienta] = {}
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="herramienta")

    def registrar(self, herramienta: Herramienta) -> None:
        self._herramientas[herramienta.nombre] = herramienta

    def obtener(self, nombre: str) -> Herramienta | None:
        return self._herramientas.get(nombre)

    def nombres(self) -> list[str]:
        return sorted(self._herramientas)

    def describir(self) -> list[dict[str, Any]]:
        """Lo que ve el planificador: nombre, para qué sirve y qué argumentos acepta."""
        salida = []
        for h in self._herramientas.values():
            esquema = h.esquema.model_json_schema()
            parametros = {
                nombre: {k: v for k, v in prop.items() if k in {"type", "description", "pattern"}}
                for nombre, prop in esquema.get("properties", {}).items()
            }
            salida.append({
                "nombre": h.nombre,
                "descripcion": h.descripcion,
                "parametros": parametros,
                "requeridos": esquema.get("required", []),
                "requiere_autorizacion_humana": h.requiere_autorizacion_humana,
            })
        return salida

    def ejecutar(self, nombre: str, argumentos: dict[str, Any], origen: str,
                 interceptor: Interceptor | None = None) -> ResultadoHerramienta:
        inicio = time.perf_counter()

        def resultado(estado: EstadoHerramienta, **kw: Any) -> ResultadoHerramienta:
            return ResultadoHerramienta(
                herramienta=nombre, argumentos=argumentos, origen=origen, estado=estado,
                duracion_ms=int((time.perf_counter() - inicio) * 1000), **kw,
            )

        h = self._herramientas.get(nombre)
        if h is None:
            return resultado("no_registrada", error=f"La herramienta '{nombre}' no existe")
        try:
            args = h.esquema.model_validate(argumentos)
        except ValidationError as e:
            errores = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
            return resultado("error_validacion", error=errores)

        if h.requiere_autorizacion_humana:
            if interceptor is None:
                return resultado("bloqueada", error="Acción que requiere autorización humana sin interceptor")
            r = interceptor(h, args, origen)
            r.duracion_ms = int((time.perf_counter() - inicio) * 1000)
            return r

        futuro = self._pool.submit(h.funcion, args)
        try:
            salida = futuro.result(timeout=h.timeout_s or self.timeout_s)
        except TimeoutFuturo:
            futuro.cancel()
            return resultado("timeout", error=f"Sin respuesta en {h.timeout_s or self.timeout_s} s")
        except Exception as e:  # la herramienta falló: el agente sigue y lo reporta
            return resultado("error", error=f"{type(e).__name__}: {e}")
        return resultado("ok", resultado=salida)
