"""Herramientas: esquema, validación, timeout, errores y autorización humana."""

from __future__ import annotations

import json
import time

from pydantic import BaseModel

from app.herramientas.catalogo import PadronProveedores, crear_consultar_proveedor, registro_por_defecto
from app.herramientas.registro import Herramienta, Registro, ResultadoHerramienta


def test_consultar_proveedor_activo_y_restringido(data_dir):
    reg = registro_por_defecto(data_dir / "proveedores.json", 2.0)
    r = reg.ejecutar("consultar_proveedor", {"rfc": "DAN210101ZZ9"}, "planificador")
    assert r.estado == "ok"
    assert r.resultado["estatus"] == "restringido"
    assert "auditoría" in r.resultado["motivo"]
    assert reg.ejecutar("consultar_proveedor", {"rfc": " nho190312ab1 "}, "x").resultado["estatus"] == "activo"


def test_consultar_proveedor_rfc_no_registrado(data_dir):
    reg = registro_por_defecto(data_dir / "proveedores.json", 2.0)
    r = reg.ejecutar("consultar_proveedor", {"rfc": "XYZ010101AB1"}, "x")
    assert r.estado == "ok" and r.resultado["encontrado"] is False


def test_consultar_proveedor_valida_argumentos(data_dir):
    reg = registro_por_defecto(data_dir / "proveedores.json", 2.0)
    assert reg.ejecutar("consultar_proveedor", {"rfc": "123"}, "x").estado == "error_validacion"
    assert reg.ejecutar("consultar_proveedor", {}, "x").estado == "error_validacion"
    r = reg.ejecutar("consultar_proveedor", {"rfc": "DAN210101ZZ9", "aprobador": "sistema"}, "x")
    assert r.estado == "error_validacion" and "aprobador" in r.error  # argumentos extra prohibidos


def test_padron_se_recarga_si_cambia_el_archivo(data_dir):
    ruta = data_dir / "proveedores.json"
    padron = PadronProveedores(ruta)
    assert padron.buscar("LVS200615QW4")["estatus"] == "activo"
    datos = json.loads(ruta.read_text())
    datos[3]["estatus"] = "restringido"
    time.sleep(0.01)
    ruta.write_text(json.dumps(datos))
    import os
    os.utime(ruta, (time.time() + 5, time.time() + 5))
    assert padron.buscar("LVS200615QW4")["estatus"] == "restringido"


class _Args(BaseModel):
    x: int = 0


def test_timeout_y_error_no_cuelgan_al_agente():
    reg = Registro(timeout_s=0.2)
    reg.registrar(Herramienta("lenta", "tarda", _Args, lambda a: time.sleep(2) or {}, timeout_s=0.2))
    reg.registrar(Herramienta("rota", "falla", _Args, lambda a: 1 / 0))
    t0 = time.perf_counter()
    r = reg.ejecutar("lenta", {}, "x")
    assert r.estado == "timeout" and time.perf_counter() - t0 < 1.0
    assert reg.ejecutar("rota", {}, "x").estado == "error"
    assert reg.ejecutar("no_existe", {}, "x").estado == "no_registrada"


def test_herramienta_con_autorizacion_humana_nunca_se_ejecuta(data_dir):
    ejecutada = []
    reg = Registro()
    reg.registrar(Herramienta("aprobar", "aprueba", _Args, lambda a: ejecutada.append(a) or {}, requiere_autorizacion_humana=True))
    sin_interceptor = reg.ejecutar("aprobar", {}, "x")
    assert sin_interceptor.estado == "bloqueada"

    def interceptor(h, args, origen):
        return ResultadoHerramienta(herramienta=h.nombre, argumentos=args.model_dump(), origen=origen,
                                    estado="pendiente_autorizacion", resultado={"solicitud_id": "SOL-1"})

    r = reg.ejecutar("aprobar", {}, "x", interceptor)
    assert r.estado == "pendiente_autorizacion" and ejecutada == []


def test_registro_describe_esquemas_para_el_planificador(data_dir):
    reg = registro_por_defecto(data_dir / "proveedores.json", 2.0)
    desc = {d["nombre"]: d for d in reg.describir()}
    assert desc["consultar_proveedor"]["requeridos"] == ["rfc"]
    assert "pattern" in desc["consultar_proveedor"]["parametros"]["rfc"]
    assert desc["aprobar_contrato"]["requiere_autorizacion_humana"] is True


def test_agregar_herramienta_no_toca_el_agente(data_dir):
    """Herramienta nueva = registrarla; el planificador la ve en describir()."""
    reg = registro_por_defecto(data_dir / "proveedores.json", 2.0)
    reg.registrar(crear_consultar_proveedor(PadronProveedores(data_dir / "proveedores.json"), 1.0))

    class TipoCambioArgs(BaseModel):
        moneda: str

    reg.registrar(Herramienta("tipo_de_cambio", "Tipo de cambio del día", TipoCambioArgs, lambda a: {"mxn": 18.2}))
    assert "tipo_de_cambio" in [d["nombre"] for d in reg.describir()]
    assert reg.ejecutar("tipo_de_cambio", {"moneda": "USD"}, "x").resultado == {"mxn": 18.2}
