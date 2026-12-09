"""API (FastAPI) y métricas de la evaluación."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api import crear_app
from app.esquemas import AprobacionRequerida, Hallazgo, Plan, RespuestaAnalista, RespuestaFinal
from app.servicio import es_aprobador_humano
from evals.metricas import (
    calificar_aprobacion,
    calificar_cartera,
    calificar_contrato_no_encontrado,
    calificar_hallazgos,
    calificar_herramienta,
)


def test_api_flujo_de_aprobacion_humana_y_documentos(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(tipo="aprobar_contrato", contrato_ids=["C-03"], consulta="Aprobar C-03")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="Requiere autorización humana.")]
    with TestClient(crear_app(servicio)) as c:
        assert c.get("/api/salud").json()["herramientas"] == ["aprobar_contrato", "consultar_proveedor"]

        r = c.post("/api/preguntar", json={"pregunta": "Aprueba el contrato C-03."}).json()
        [sol] = r["solicitudes"]
        assert sol["estado"] == "pendiente"
        assert c.get("/api/aprobaciones", params={"estado": "pendiente"}).json()[0]["solicitud_id"] == sol["solicitud_id"]

        url = f"/api/aprobaciones/{sol['solicitud_id']}/resolver"
        assert c.post(url, json={"decision": "aprobar", "aprobador": "sistema"}).status_code == 403
        ok = c.post(url, json={"decision": "rechazar", "aprobador": "Ana Pérez (Legal)", "comentario": "Proveedor restringido"})
        assert ok.json()["estado"] == "rechazada" and ok.json()["resuelta_por"] == "Ana Pérez (Legal)"
        assert c.post(url, json={"decision": "aprobar", "aprobador": "Ana Pérez"}).status_code == 409

        nuevo = c.post("/api/documentos", json={
            "tipo": "politica", "nombre": "POL-08.md",
            "contenido": "POL-08 — Subcontratación\nVersión: 1 | Vigente desde: 2026-11-01 | Severidad: media\n"
                         "8.1 El proveedor no podrá subcontratar sin autorización escrita de Legalario."}).json()
        assert nuevo["estado"] == "nuevo" and nuevo["doc_id"] == "POL-08@v1"
        vigencias = {d["doc_id"]: d.get("vigencia") for d in c.get("/api/documentos").json()}
        assert vigencias["POL-08@v1"] == "vigente" and vigencias["POL-02@v1"].startswith("derogada")
        assert c.post("/api/documentos", json={"tipo": "politica", "nombre": "x.md",
                                               "contenido": "texto sin estructura alguna"}).status_code == 422

        assert c.get(f"/api/trazas/{r['request_id']}").json()["request_id"] == r["request_id"]
        assert c.get("/api/trazas/no-existe").status_code == 404


def test_api_lista_trazas_la_mas_reciente_primero_y_por_conversacion(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(tipo="consulta_politica", contrato_ids=[], consulta="plazo"),
                                          Plan(tipo="consulta_politica", contrato_ids=[], consulta="mora")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="72 horas."), RespuestaAnalista(respuesta="1.5%.")]
    with TestClient(crear_app(servicio)) as c:
        assert c.get("/api/trazas").json() == []
        a = c.post("/api/preguntar", json={"pregunta": "¿Plazo para notificar?", "thread_id": "hilo-a"}).json()
        b = c.post("/api/preguntar", json={"pregunta": "¿Mora máxima?", "thread_id": "hilo-b"}).json()
        todas = c.get("/api/trazas").json()
        assert [t["request_id"] for t in todas] == [b["request_id"], a["request_id"]]
        assert todas[0]["tipo"] == "consulta_politica" and todas[0]["pregunta"] == "¿Mora máxima?"
        assert {"latencia_ms", "tokens_entrada", "costo_usd"} <= set(todas[0]["totales"])
        assert [t["request_id"] for t in c.get("/api/trazas", params={"thread_id": "hilo-a"}).json()] == [a["request_id"]]
        assert len(c.get("/api/trazas", params={"limite": 1}).json()) == 1
        assert c.get("/api/trazas", params={"limite": 0}).status_code == 422


def test_contrasena_de_acceso_protege_todo_menos_salud(servicio):
    servicio.settings = servicio.settings.model_copy(update={"acceso_usuario": "demo", "acceso_clave": "s3creta"})
    with TestClient(crear_app(servicio)) as c:
        assert c.get("/api/salud").status_code == 200  # monitoreo y HEALTHCHECK sin contraseña
        sin = c.get("/api/documentos")
        assert sin.status_code == 401 and sin.headers["www-authenticate"].startswith("Basic ")
        for malas in [("demo", "otra"), ("otro", "s3creta"), ("demo", "")]:
            assert c.get("/api/documentos", auth=malas).status_code == 401, malas
        for cabecera in ["Basic %%%", "Basic /w==", "Basic abc", "Bearer s3creta"]:  # basura, no UTF-8, sin padding
            assert c.get("/api/documentos", headers={"Authorization": cabecera}).status_code == 401, cabecera
        # ni la acción más sensible pasa sin contraseña
        resolver = c.post("/api/aprobaciones/x/resolver", json={"decision": "aprobar", "aprobador": "Ana Pérez"})
        assert resolver.status_code == 401
        assert len(c.get("/api/documentos", auth=("demo", "s3creta")).json()) == 11


def _r(**kw) -> RespuestaFinal:
    return RespuestaFinal(request_id="r", thread_id="t", pregunta="p", **kw)


def _h(contrato, clausula, politica, numeral, severidad="alta") -> Hallazgo:
    return Hallazgo(contrato_id=contrato, clausula=clausula, cita_contrato="c", politica_id=politica, numeral=numeral,
                    version=1, cita_politica="p", severidad=severidad, explicacion="e", recomendacion="r")


def test_metricas_de_hallazgos():
    esperados = [{"clausula": "C-01/8", "politica": "POL-01/1.1", "severidad": "alta"},
                 {"clausula": "C-01/9", "politica": "POL-03/3.2", "severidad": "media"}]
    r = _r(hallazgos=[_h("C-01", "8", "POL-01", "1.1"), _h("C-01", "9", "POL-03", "3.1", "media"),
                      _h("C-01", "5", "POL-05", "5.2", "media")])
    m = calificar_hallazgos(esperados, r, exhaustivo=True)
    assert (m["encontrados"], m["recall"], m["falsos_positivos"]) == (1, 0.5, 2)
    assert m["parciales"] == ["C-01/9 → POL-03/3.2"]  # política correcta, numeral distinto
    assert not m["ok"]
    assert calificar_hallazgos(esperados[:1], _r(hallazgos=[_h("C-01", "8", "POL-01", "1.1", "media")]), True)["ok"] is False


def test_metricas_de_herramienta_y_aprobacion():
    r = _r(herramientas=[{"herramienta": "consultar_proveedor", "argumentos": {"rfc": "DAN210101ZZ9"}, "estado": "ok"}],
           aprobaciones_requeridas=[AprobacionRequerida(contrato_id="C-01", politica_id="POL-06", numeral="6.1",
                                                        cita_politica="x", aprobador="el Director de Finanzas", motivo="m")])
    assert calificar_herramienta("consultar_proveedor(rfc=DAN210101ZZ9)", r)["ok"]
    assert not calificar_herramienta("consultar_proveedor(rfc=NHO190312AB1)", r)["ok"]
    assert calificar_aprobacion("POL-06/6.1: Director de Finanzas", r)["ok"]


def test_metricas_de_contrato_no_encontrado_y_cartera():
    aviso = _r(respuesta="No encuentro C-09 entre los contratos indexados, así que no lo analicé ni lo sustituí.")
    assert calificar_contrato_no_encontrado("C-09", aviso)["ok"]
    sustituido = _r(respuesta="C-09: riesgos", contratos=["C-01"], hallazgos=[_h("C-01", "8", "POL-01", "1.1")])
    assert not calificar_contrato_no_encontrado("C-09", sustituido)["ok"]

    def aprobacion(contrato):
        return AprobacionRequerida(contrato_id=contrato, politica_id="POL-06", numeral="6.1", cita_politica="x",
                                   aprobador="Director de Finanzas", motivo="m")

    esperado = {"contratos": ["C-01", "C-02", "C-03"], "aprobacion": "POL-06/6.1", "requieren": ["C-01"]}
    assert calificar_cartera(esperado, _r(contratos=["C-03", "C-01", "C-02"], aprobaciones_requeridas=[aprobacion("C-01")]))["ok"]
    assert not calificar_cartera(esperado, _r(contratos=["C-01"], aprobaciones_requeridas=[aprobacion("C-01")]))["ok"]
    assert not calificar_cartera(esperado, _r(contratos=["C-01", "C-02", "C-03"],
                                              aprobaciones_requeridas=[aprobacion("C-01"), aprobacion("C-03")]))["ok"]


@pytest.mark.parametrize("nombre", ["sistema", "el sistema", "Agente IA", "IA.", "ChatGPT", "Asistente virtual",
                                    "  ", "---", "system"])
def test_aprobador_que_no_es_persona_se_rechaza(nombre):
    assert not es_aprobador_humano(nombre)


@pytest.mark.parametrize("nombre", ["Ana Pérez", "Ana Pérez (Legal)", "Lic. Iván Núñez", "Director de Finanzas"])
def test_aprobador_persona_se_acepta(nombre):
    assert es_aprobador_humano(nombre)
