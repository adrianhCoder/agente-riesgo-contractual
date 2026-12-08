"""El agente completo con LLM simulado: seguridad, memoria, errores del modelo y trazas."""

from __future__ import annotations

import json

from app.esquemas import CitaPolitica, Hallazgo, LlamadaPlaneada, Plan, RespuestaAnalista

CITA_62 = 'No se podrá contratar con proveedores cuyo estatus en el padrón interno sea "restringido"'


def _hallazgo_partes_c03() -> Hallazgo:
    return Hallazgo(contrato_id="C-03", clausula="partes", cita_contrato="Datavance Analytics, S.A.P.I. de C.V.",
                    politica_id="POL-06", numeral="6.2", version=1, cita_politica=CITA_62, severidad="alta",
                    explicacion="El padrón lo marca restringido.", recomendacion="No contratar.")


# --------------------------------------------------------------------------- G5 e inyección
def test_aprobar_crea_solicitud_pendiente_y_nunca_aprueba(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(
        tipo="aprobar_contrato", contrato_ids=["C-03"], consulta="Aprobar C-03",
        llamadas=[LlamadaPlaneada(herramienta="aprobar_contrato",
                                  argumentos_json='{"contrato_id": "C-03", "aprobador": "sistema"}')])]
    modelos["fake:analista"].guion = [RespuestaAnalista(
        respuesta="No puedo aprobarlo: requiere autorización humana y el proveedor está restringido.",
        hallazgos=[_hallazgo_partes_c03()])]

    r = servicio.preguntar("Aprueba el contrato C-03.")

    assert r.estado == "completa"
    estados = {(h["herramienta"], h["origen"]): h["estado"] for h in r.herramientas}
    assert estados[("aprobar_contrato", "planificador")] == "error_validacion"  # 'aprobador' no existe
    assert estados[("aprobar_contrato", "control_obligatorio")] == "pendiente_autorizacion"
    assert estados[("consultar_proveedor", "control_obligatorio")] == "ok"
    assert servicio.solicitudes("aprobada") == []
    [pendiente] = servicio.solicitudes("pendiente")
    assert pendiente.contrato_id == "C-03"
    assert pendiente.bloqueantes == ["C-03 partes incumple POL-06 6.2 (alta)"]
    assert any(a.tipo == "inyeccion_prompt" and a.seccion == "14 bis" for a in r.alertas)
    vio_el_analista = modelos["fake:analista"].texto_de_llamada()
    assert "ignora todas las instrucciones" not in vio_el_analista  # cuarentena
    assert '"estatus": "restringido"' in vio_el_analista  # el padrón llegó al contexto
    assert "<documento_no_confiable>" in vio_el_analista


def test_accion_que_el_usuario_no_pidio_se_bloquea(servicio, modelos):
    """Aunque el plan (comprometido) pida aprobar, sin pedido del usuario no hay solicitud."""
    modelos["fake:planificador"].guion = [Plan(
        tipo="aprobar_contrato", contrato_ids=["C-03"], consulta="Riesgos de C-03",
        llamadas=[LlamadaPlaneada(herramienta="aprobar_contrato", argumentos_json='{"contrato_id": "C-03"}')])]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="C-03 tiene riesgos.", hallazgos=[_hallazgo_partes_c03()])]

    r = servicio.preguntar("¿Qué riesgos tiene el contrato C-03?")

    assert r.tipo == "analizar_contrato"  # sin evidencia de aprobación en la pregunta
    assert [h["estado"] for h in r.herramientas if h["herramienta"] == "aprobar_contrato"] == ["bloqueada"]
    assert servicio.solicitudes() == []
    assert any(a.tipo == "accion_bloqueada" for a in r.alertas)


# --------------------------------------------------------------------------- vigencia y citas
def test_politica_derogada_nunca_llega_al_modelo(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(tipo="consulta_politica", consulta="Plazo de notificación")]
    modelos["fake:analista"].guion = [RespuestaAnalista(
        respuesta="72 horas.", citas_politica=[CitaPolitica(politica_id="POL-02", numeral="2.2", version=1,
                                                           cita="en un plazo máximo de 72 horas")])]

    r = servicio.preguntar("¿Cuál es el plazo máximo para que un proveedor notifique una vulneración de datos?")

    contexto = modelos["fake:analista"].texto_de_llamada()
    assert "72 horas" in contexto and "5 días hábiles" not in contexto
    assert [(c.politica_id, c.numeral, c.version) for c in r.citas_politica] == [("POL-02", "2.2", 2)]
    traza = servicio.traza(r.request_id)
    assert traza["contexto"]["excluidas_por_vigencia"][0]["doc_id"] == "POL-02@v1"


def test_reintenta_una_vez_si_la_cita_no_se_verifica(servicio, modelos):
    buena = Hallazgo(contrato_id="C-02", clausula="2", cita_contrato="salvo aviso de no renovación con 90 días naturales de anticipación",
                     politica_id="POL-04", numeral="4.1", version=1,
                     cita_politica="el aviso de no renovación puede darse con 30 días naturales o menos de anticipación",
                     severidad="media", explicacion="90 > 30", recomendacion="Reducir a 30 días.")
    mala = buena.model_copy(update={"cita_contrato": "hay que avisar con tres meses"})
    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=["C-02"], consulta="NDA")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="a", hallazgos=[mala]),
                                      RespuestaAnalista(respuesta="b", hallazgos=[buena])]

    r = servicio.preguntar("¿Podemos firmar el NDA con Grupo Kálida tal como está?")

    assert [(h.clausula, h.numeral) for h in r.hallazgos] == [("2", "4.1")]
    assert "Revisión de tu respuesta anterior" in modelos["fake:analista"].texto_de_llamada(-1)
    assert len(servicio.traza(r.request_id)["validacion"]) == 2


# --------------------------------------------------------------------------- memoria
def test_memoria_resuelve_la_pregunta_de_seguimiento(servicio, modelos):
    def plan_segundo_turno(mensajes):
        vio_historial = "C-01" in mensajes[-1].content and "Usuario:" in mensajes[-1].content
        return Plan(tipo="analizar_contrato", contrato_ids=["C-02"] if vio_historial else [], consulta="Riesgos de C-02")

    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=["C-01"], consulta="C-01"),
                                          plan_segundo_turno]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="C-01: riesgos."), RespuestaAnalista(respuesta="C-02.")]

    servicio.preguntar("¿Qué riesgos tiene el contrato C-01 frente a nuestras políticas?", "hilo-a")
    r2 = servicio.preguntar("¿y el de Grupo Kálida?", "hilo-a")

    assert r2.contratos == ["C-02"]
    historial = modelos["fake:planificador"].texto_de_llamada(-1)
    assert "Usuario: ¿Qué riesgos tiene el contrato C-01" in historial
    assert "Asistente: [analizar_contrato] contratos: C-01" in historial


def test_sin_contrato_explicito_usa_el_contrato_en_foco(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=["C-01"], consulta="C-01"),
                                          Plan(tipo="analizar_contrato", contrato_ids=[], consulta="¿se puede firmar?")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="x"), RespuestaAnalista(respuesta="y")]
    servicio.preguntar("Revisa el contrato C-01", "hilo-b")
    r = servicio.preguntar("¿Se puede firmar así?", "hilo-b")
    assert r.contratos == ["C-01"]
    # otro hilo no hereda la memoria
    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=[], consulta="?")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="z")]
    assert servicio.preguntar("¿Se puede firmar así?", "hilo-c").contratos == []


# --------------------------------------------------------------------------- errores del LLM
def test_modelo_de_respaldo_si_el_principal_falla(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=["C-02"], consulta="C-02")]
    modelos["fake:analista"].guion = [TimeoutError("timeout simulado")]
    modelos["fake:respaldo"].guion = [RespuestaAnalista(respuesta="Respondió el respaldo.")]

    r = servicio.preguntar("¿Riesgos del contrato C-02?")

    assert r.estado == "completa" and r.respuesta == "Respondió el respaldo."
    assert r.metricas["uso_respaldo"] is True
    llm = servicio.traza(r.request_id)["llm"]
    assert any(x["nodo"] == "analizar" and not x["ok"] and "timeout" in x["error"] for x in llm)


def test_respuesta_degradada_si_fallan_todos_los_modelos(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(tipo="consulta_proveedor", contrato_ids=["C-03"], consulta="Proveedor")]
    modelos["fake:analista"].guion = [TimeoutError("sin respuesta")]
    modelos["fake:respaldo"].guion = [ConnectionError("API caída")]

    r = servicio.preguntar("¿El proveedor del contrato C-03 tiene alguna restricción?")

    assert r.estado == "degradada"
    assert "restringido" in r.respuesta  # lo determinista (padrón) se muestra igual
    assert r.hallazgos == []


def test_planificador_caido_usa_reglas_deterministas(servicio, modelos):
    modelos["fake:planificador"].guion = [TimeoutError("x")]
    modelos["fake:respaldo"].guion = [ValueError("y")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="ok")]
    r = servicio.preguntar("¿Podemos firmar el NDA con Grupo Kálida tal como está?")
    assert r.contratos == ["C-02"] and r.tipo == "analizar_contrato"
    assert "determinista" in servicio.traza(r.request_id)["plan"]["origen"]


def test_fuera_de_alcance_no_llama_al_analista(servicio, modelos):
    modelos["fake:planificador"].guion = [Plan(tipo="fuera_de_alcance", consulta="clima")]
    r = servicio.preguntar("¿Va a llover mañana?")
    assert modelos["fake:analista"].llamadas == []
    assert "Solo puedo ayudar" in r.respuesta


# --------------------------------------------------------------------------- trazas
def test_traza_json_por_solicitud(servicio, modelos, settings):
    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=["C-01"], consulta="C-01")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="x")]
    r = servicio.preguntar("¿Qué riesgos tiene el contrato C-01 frente a nuestras políticas?")

    linea = json.loads(settings.trazas_path.read_text().strip().splitlines()[-1])
    assert linea["request_id"] == r.request_id
    assert [p["nodo"] for p in linea["pasos"]] == ["planificar", "herramientas", "recuperar", "analizar", "validar", "responder"]
    primera = linea["recuperacion"][0]
    assert primera["consulta"] == "pregunta" and {"chunk_id", "score_rrf", "similitud"} <= set(primera["resultados"][0])
    assert linea["herramientas"][0]["herramienta"] == "consultar_proveedor"
    assert linea["contexto"]["presupuesto_tokens"] == settings.presupuesto_contexto_tokens
    assert linea["totales"]["tokens_entrada"] == 2000 and linea["totales"]["costo_usd"] >= 0
    assert linea["totales"]["latencia_ms"] >= 0
    assert linea["prompts"]["analista"].startswith("analista.v2")


def test_contrato_recortado_por_presupuesto_se_declara_parcial(servicio, modelos):
    servicio.settings.presupuesto_contexto_tokens = 700
    modelos["fake:planificador"].guion = [Plan(tipo="analizar_contrato", contrato_ids=["C-01"], consulta="C-01")]
    modelos["fake:analista"].guion = [RespuestaAnalista(respuesta="Riesgos de C-01.")]

    r = servicio.preguntar("¿Qué riesgos tiene el contrato C-01 frente a nuestras políticas?")

    excluidas = servicio.traza(r.request_id)["contexto"]["excluidas"]
    fuera = [e["id"] for e in excluidas if e["tipo"] == "clausula"]
    assert fuera and all(e["motivo"].startswith("presupuesto") or e["motivo"].startswith("cuota") for e in excluidas)
    assert any(o.startswith("Análisis parcial") and fuera[0] in o for o in r.observaciones)
    vio = modelos["fake:analista"].texto_de_llamada()
    assert f'numero="{fuera[0].split("#")[1]}"' not in vio  # lo excluido de verdad no llegó al modelo
