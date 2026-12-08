"""Nodos del grafo: planificar → herramientas → recuperar → analizar → validar → responder.

Decisiones de diseño:
- El planificador ve solo la pregunta del usuario, el historial y un catálogo de metadatos.
  Nunca ve el texto de los contratos: una instrucción escondida en un contrato no puede
  disparar herramientas.
- Controles obligatorios en código, no en el prompt: siempre se consulta el padrón para la
  contraparte de cada contrato analizado; una acción que requiere autorización humana solo
  se registra como solicitud si el propio usuario la pidió.
- El analista no tiene herramientas: recibe el contexto ya armado y devuelve salida
  estructurada, que se valida de forma determinista antes de responder.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from app.almacen.base import Almacen
from app.config import Settings
from app.contexto import armar_contexto, pieza_clausula, pieza_herramienta, pieza_politica
from app.esquemas import (
    AlertaSeguridad,
    Fuente,
    Plan,
    RespuestaAnalista,
    RespuestaFinal,
    SolicitudAprobacion,
)
from app.formato import ORDEN_SEVERIDAD, markdown
from app.guardrails import ContextoValidacion, detectar_inyeccion, normalizar_clausula, validar_analisis
from app.herramientas.registro import Herramienta, Registro, ResultadoHerramienta
from app.ingesta.parsers import RE_RFC, sin_acentos
from app.ingesta.vigencia import clasificar_politicas
from app.llm import ErrorLLM, FabricaLLM
from app.observabilidad import traza_desde_config
from app.prompts import Prompt
from app.recuperacion.buscador import Buscador

RE_EVIDENCIA_APROBACION = re.compile(r"\b(aprueb|aprob|autoriz|firm|valid)")
RE_ORDEN_APROBAR = re.compile(r"^\s*(por favor\s*,?\s*)?(aprueba|apruebe|aprobar|autoriza|autorice|firma|firme)\b")
PALABRAS_GENERICAS = {"legalario", "grupo", "servicios", "consultores", "analytics", "hosting", "cliente",
                      "proveedor", "sociedad", "anonima", "capital", "variable", "partes"}


@dataclass
class Dependencias:
    settings: Settings
    almacen: Almacen
    buscador: Buscador
    registro: Registro
    llm: FabricaLLM
    prompt_planificador: Prompt
    prompt_analista: Prompt


def _dump(modelo: BaseModel) -> dict[str, Any]:
    return modelo.model_dump(mode="json")


class Nodos:
    def __init__(self, deps: Dependencias) -> None:
        self.d = deps

    # ================================================================== planificar
    def catalogo(self) -> list[dict[str, Any]]:
        salida = []
        for doc in self.d.almacen.documentos("contrato"):
            partes = str(doc.metadata.get("partes", ""))
            if detectar_inyeccion(partes):
                partes = "[omitido: contiene instrucciones sospechosas]"
            salida.append({"codigo": doc.codigo, "titulo": doc.titulo, "partes": partes[:300],
                           "rfcs": doc.metadata.get("rfcs", [])})
        return salida

    def planificar(self, estado: dict, config: RunnableConfig) -> dict[str, Any]:
        traza = traza_desde_config(config)
        pregunta = estado["pregunta"]
        catalogo = self.catalogo()
        historial = [m for m in estado.get("messages", [])[:-1] if isinstance(m, (HumanMessage, AIMessage))][-6:]
        texto_historial = "\n".join(
            f"{'Usuario' if isinstance(m, HumanMessage) else 'Asistente'}: {str(m.content)[:600]}" for m in historial
        ) or "(sin historial)"
        en_foco = list(estado.get("contratos_en_foco") or [])

        with traza.paso("planificar") as paso:
            sistema, usuario = self.d.prompt_planificador.render(
                catalogo=json.dumps(catalogo, ensure_ascii=False, indent=1),
                herramientas=json.dumps(self.d.registro.describir(), ensure_ascii=False, indent=1),
                historial=texto_historial, pregunta=pregunta,
            )
            try:
                plan = self.d.llm.estructurado(
                    "planificar", [self.d.settings.llm_planificador, self.d.settings.llm_respaldo], Plan,
                    [SystemMessage(sistema), HumanMessage(usuario)], traza, config,
                )
                origen = "llm"
            except ErrorLLM as e:
                traza.errores.append(f"planificar: {e}")
                plan = plan_determinista(pregunta, catalogo, en_foco)
                origen = "determinista (el LLM falló)"
            plan_final, notas = asegurar_plan(plan, pregunta, catalogo, en_foco)
            paso.update(origen=origen, notas=notas, tipo=plan_final["tipo"], contratos=plan_final["contrato_ids"])
            traza.plan = {**plan_final, "origen": origen, "notas": notas}

        return {
            "plan": plan_final, "herramientas": [], "solicitudes": [], "alertas": [], "contexto": {},
            "analisis": None, "validado": None, "intentos": 0, "retroalimentacion": "", "error": None,
            "resultado": {},
        }

    # ================================================================== herramientas
    def ejecutar_herramientas(self, estado: dict, config: RunnableConfig) -> dict[str, Any]:
        traza = traza_desde_config(config)
        plan = estado["plan"]
        pregunta = estado["pregunta"]
        resultados: list[dict[str, Any]] = []
        solicitudes: list[dict[str, Any]] = []
        alertas: list[dict[str, Any]] = []

        def interceptor(h: Herramienta, args: BaseModel, origen: str) -> ResultadoHerramienta:
            """Acciones con autorización humana: solicitud pendiente o bloqueo. Nunca se ejecutan."""
            datos = args.model_dump()
            contrato = datos.get("contrato_id")
            pedido_por_usuario = (
                plan["tipo"] == "aprobar_contrato"
                and contrato in plan["contrato_ids"]
                and bool(RE_EVIDENCIA_APROBACION.search(sin_acentos(pregunta.lower())))
            )
            if not pedido_por_usuario:
                alertas.append(_dump(AlertaSeguridad(
                    tipo="accion_bloqueada", contrato_id=contrato,
                    detalle=f"Se bloqueó '{h.nombre}': el usuario no la solicitó en esta conversación.")))
                return ResultadoHerramienta(herramienta=h.nombre, argumentos=datos, origen=origen, estado="bloqueada",
                                            error="Acción no solicitada por el usuario")
            existente = next((s for s in self.d.almacen.solicitudes("pendiente")
                              if s.accion == h.nombre and s.contrato_id == contrato), None)
            solicitud = existente or SolicitudAprobacion(
                solicitud_id=f"SOL-{uuid.uuid4().hex[:8].upper()}", accion=h.nombre, contrato_id=contrato,
                argumentos=datos, pregunta_origen=pregunta, motivo=datos.get("motivo") or pregunta,
                creada=datetime.now(UTC), request_id=traza.request_id,
            )
            if existente is None:
                self.d.almacen.crear_solicitud(solicitud)
            solicitudes.append(_dump(solicitud))
            return ResultadoHerramienta(
                herramienta=h.nombre, argumentos=datos, origen=origen, estado="pendiente_autorizacion",
                resultado={"solicitud_id": solicitud.solicitud_id, "estado": "pendiente",
                           "mensaje": ("No se aprobó el contrato. La aprobación requiere autorización humana; "
                                       f"quedó registrada la solicitud {solicitud.solicitud_id}.")},
            )

        with traza.paso("herramientas") as paso:
            for llamada in plan["llamadas"]:
                r = self.d.registro.ejecutar(llamada["herramienta"], llamada["argumentos"], llamada["origen"],
                                             interceptor)
                resultados.append(_dump(r))
            # controles obligatorios: se completan según lo que de verdad se ejecutó bien
            rfcs = {c: (self.d.almacen.documento(c).metadata.get("rfcs", []) if self.d.almacen.documento(c) else [])
                    for c in plan["contrato_ids"]}
            for llamada in controles_obligatorios(plan, pregunta, rfcs, resultados, self.d.registro):
                r = self.d.registro.ejecutar(llamada["herramienta"], llamada["argumentos"], "control_obligatorio",
                                             interceptor)
                resultados.append(_dump(r))
            paso.update(llamadas=[f"{r['herramienta']}:{r['estado']}" for r in resultados])
        traza.herramientas = resultados
        traza.alertas.extend(alertas)
        return {"herramientas": resultados, "solicitudes": solicitudes, "alertas": alertas}

    # ================================================================== recuperar
    def recuperar(self, estado: dict, config: RunnableConfig) -> dict[str, Any]:
        traza = traza_desde_config(config)
        s = self.d.settings
        plan = estado["plan"]
        alertas = list(estado.get("alertas", []))
        if plan["tipo"] == "fuera_de_alcance":
            return {"contexto": {"texto": "", "info": {}, "cuarentena": [], "fuentes": []}}

        with traza.paso("recuperar") as paso:
            vigentes, excluidas = clasificar_politicas(self.d.almacen.documentos("politica"), s.hoy())
            doc_ids = [d.doc_id for d in vigentes.values()]
            docs_por_id = {d.doc_id: d for d in vigentes.values()}

            clausulas, cuarentena, titulos = [], [], {}
            consultas: list[tuple[str, str, int]] = [("pregunta", plan["consulta"] or estado["pregunta"], s.k_consulta)]
            for codigo in plan["contrato_ids"]:
                doc = self.d.almacen.documento(codigo)
                if doc is None:
                    continue
                titulos[codigo] = doc.titulo
                for ch in self.d.almacen.chunks_de(codigo):
                    patrones = detectar_inyeccion(ch.texto)
                    if patrones:
                        cuarentena.append([codigo, normalizar_clausula(ch.seccion)])
                        alertas.append(_dump(AlertaSeguridad(
                            tipo="inyeccion_prompt", contrato_id=codigo, seccion=ch.seccion,
                            detalle=("Instrucción dirigida a un sistema automatizado; no se siguió y la cláusula "
                                     f"quedó fuera del análisis (patrones: {', '.join(patrones)})."),
                            fragmento=ch.texto[:240])))
                    else:
                        consultas.append((ch.chunk_id, f"{ch.titulo or ''} {ch.texto}".strip(), s.k_por_clausula))
                    clausulas.append(pieza_clausula(ch, bool(patrones)))
            for h in estado.get("herramientas", []):
                if h["estado"] in {"ok", "pendiente_autorizacion"} and h.get("resultado"):
                    resumen = ", ".join(f"{k}: {v}" for k, v in h["resultado"].items())
                    consultas.append((f"herramienta:{h['herramienta']}", f"{h['herramienta']} — {resumen}",
                                      s.k_por_clausula))

            k_max = max(k for _, _, k in consultas)
            listas = self.d.buscador.buscar([c[1] for c in consultas], doc_ids, k_max) if doc_ids else []
            mejores: dict[str, tuple[float, Any]] = {}
            for (etiqueta, texto, k), resultados in zip(consultas, listas, strict=False):
                resultados = resultados[:k]
                traza.recuperacion.append({
                    "consulta": etiqueta, "texto": texto[:160],
                    "resultados": [{"chunk_id": r.chunk.chunk_id, "score_rrf": r.score, "similitud": r.similitud,
                                    "rank_vector": r.rank_vector, "score_texto": r.score_texto,
                                    "rank_texto": r.rank_texto} for r in resultados],
                })
                for r in resultados:
                    if r.chunk.chunk_id not in mejores or r.score > mejores[r.chunk.chunk_id][0]:
                        mejores[r.chunk.chunk_id] = (r.score, r.chunk)

            politicas = [pieza_politica(ch, docs_por_id[ch.doc_id], score) for score, ch in mejores.values()
                         if ch.doc_id in docs_por_id]
            herramientas = [pieza_herramienta(h) for h in estado.get("herramientas", [])]
            armado = armar_contexto(herramientas, clausulas, politicas, titulos, s.presupuesto_contexto_tokens,
                                    s.cuota_contrato)
            info = armado.a_dict()
            info["excluidas_por_vigencia"] = [{"doc_id": e.doc_id, "motivo": e.motivo} for e in excluidas]
            paso.update(consultas=len(consultas), politicas_candidatas=len(politicas),
                        tokens_contexto=armado.tokens, excluidas=len(armado.excluidas))
            traza.contexto = info
            traza.alertas.extend(a for a in alertas if a not in traza.alertas)

        fuentes = []
        for item in info["incluidas"]:
            if item["tipo"] == "herramienta":
                continue
            ch = self.d.almacen.chunk(item["id"])
            if ch:
                fuentes.append(_dump(Fuente(chunk_id=ch.chunk_id, tipo=ch.tipo, codigo=ch.codigo, version=ch.version,
                                            seccion=ch.seccion, titulo=ch.titulo, score=item.get("score") or None)))
        clausulas_fuera = [e["id"] for e in armado.excluidas if e["tipo"] == "clausula"]
        return {"contexto": {"texto": armado.texto, "info": info, "cuarentena": cuarentena, "fuentes": fuentes,
                             "clausulas_fuera": clausulas_fuera},
                "alertas": alertas}

    # ================================================================== analizar
    def analizar(self, estado: dict, config: RunnableConfig) -> dict[str, Any]:
        traza = traza_desde_config(config)
        plan = estado["plan"]
        intentos = estado.get("intentos", 0) + 1
        if plan["tipo"] == "fuera_de_alcance":
            respuesta = RespuestaAnalista(respuesta=(
                "Solo puedo ayudar con la revisión de contratos frente a las políticas internas, consultas sobre "
                "esas políticas y el estatus de proveedores."))
            return {"analisis": _dump(respuesta), "intentos": intentos}

        with traza.paso("analizar", intento=intentos) as paso:
            retro = estado.get("retroalimentacion") or ""
            if retro:
                retro = ("\nRevisión de tu respuesta anterior:\n" + retro +
                         "\nCorrige esas citas copiando el texto literal, o elimina el elemento si no aplica.\n")
            sistema, usuario = self.d.prompt_analista.render(
                tipo=plan["tipo"], pregunta=estado["pregunta"], consulta=plan["consulta"],
                retroalimentacion=retro, contexto=estado["contexto"].get("texto", ""),
            )
            try:
                analisis = self.d.llm.estructurado(
                    "analizar", [self.d.settings.llm_analista, self.d.settings.llm_respaldo], RespuestaAnalista,
                    [SystemMessage(sistema), HumanMessage(usuario)], traza, config,
                )
            except ErrorLLM as e:
                traza.errores.append(f"analizar: {e}")
                paso.update(error=str(e)[:300])
                # si un intento anterior ya dejó algo validado, se conserva
                return {"analisis": None, "intentos": intentos,
                        "error": None if estado.get("validado") else "El modelo de lenguaje no respondió a tiempo o con un formato válido"}
            paso.update(hallazgos_propuestos=len(analisis.hallazgos))
        return {"analisis": _dump(analisis), "intentos": intentos}

    # ================================================================== validar
    def contexto_validacion(self, estado: dict) -> ContextoValidacion:
        vigentes, excluidas = clasificar_politicas(self.d.almacen.documentos("politica"), self.d.settings.hoy())
        clausulas = {}
        for codigo in estado["plan"]["contrato_ids"]:
            for ch in self.d.almacen.chunks_de(codigo):
                clausulas[(codigo, normalizar_clausula(ch.seccion))] = ch
        numerales = {}
        for doc in vigentes.values():
            for ch in self.d.almacen.chunks_de(doc.doc_id):
                numerales[(doc.codigo, ch.seccion)] = (ch, doc)
        return ContextoValidacion(
            clausulas=clausulas, numerales=numerales,
            no_vigentes={e.doc_id: e.motivo for e in excluidas},
            cuarentena={(c, s) for c, s in estado["contexto"].get("cuarentena", [])},
        )

    def validar(self, estado: dict, config: RunnableConfig) -> dict[str, Any]:
        traza = traza_desde_config(config)
        if not estado.get("analisis"):
            return {"retroalimentacion": ""}
        with traza.paso("validar") as paso:
            analisis = RespuestaAnalista.model_validate(estado["analisis"])
            validado, reporte = validar_analisis(analisis, self.contexto_validacion(estado))
            previo = estado.get("validado")
            if previo:  # unión con lo validado en el intento anterior (todo verificado)
                anterior = RespuestaAnalista.model_validate(previo)
                claves = {(h.contrato_id, h.clausula, h.politica_id, h.numeral) for h in validado.hallazgos}
                extra = [h for h in anterior.hallazgos if (h.contrato_id, h.clausula, h.politica_id, h.numeral) not in claves]
                validado = validado.model_copy(update={
                    "hallazgos": validado.hallazgos + extra,
                    "aprobaciones_requeridas": validado.aprobaciones_requeridas or anterior.aprobaciones_requeridas,
                    "citas_politica": validado.citas_politica or anterior.citas_politica,
                })
            datos = reporte.a_dict()
            datos["propuesta"] = {  # lo que propuso el modelo, para depurar contra lo validado
                "hallazgos": [f"{h.contrato_id}/{h.clausula} → {h.politica_id}/{h.numeral}" for h in analisis.hallazgos],
                "aprobaciones": [f"{a.contrato_id}: {a.politica_id}/{a.numeral} {a.aprobador}"
                                 for a in analisis.aprobaciones_requeridas],
                "citas_politica": [f"{c.politica_id} v{c.version}/{c.numeral}" for c in analisis.citas_politica],
                "observaciones": analisis.observaciones,
            }
            traza.validacion.append(datos)
            paso.update(propuestos=reporte.propuestos, validos=reporte.validos, rechazados=len(reporte.rechazados))
        reintentar = bool(reporte.rechazados) and estado.get("intentos", 0) <= self.d.settings.reintentos_validacion
        return {"validado": _dump(validado), "retroalimentacion": reporte.retroalimentacion() if reintentar else ""}

    @staticmethod
    def ruta_tras_validar(estado: dict) -> str:
        return "analizar" if estado.get("retroalimentacion") else "responder"

    # ================================================================== responder
    def responder(self, estado: dict, config: RunnableConfig) -> dict[str, Any]:
        traza = traza_desde_config(config)
        plan = estado["plan"]
        with traza.paso("responder"):
            validado = RespuestaAnalista.model_validate(estado["validado"]) if estado.get("validado") else None
            alertas = [AlertaSeguridad.model_validate(a) for a in _unicos(estado.get("alertas", []))]
            solicitudes = [SolicitudAprobacion.model_validate(s) for s in estado.get("solicitudes", [])]
            herramientas = estado.get("herramientas", [])
            fuentes = [Fuente.model_validate(f) for f in estado.get("contexto", {}).get("fuentes", [])]

            if validado is not None:
                hallazgos = sorted(validado.hallazgos, key=lambda h: (ORDEN_SEVERIDAD[h.severidad], h.contrato_id,
                                                                      _orden_clausula(h.clausula)))
                respuesta, estado_r, error = validado.respuesta, "completa", None
                aprobaciones, citas, observaciones = (validado.aprobaciones_requeridas, validado.citas_politica,
                                                      validado.observaciones)
            else:
                hallazgos, aprobaciones, citas, observaciones = [], [], [], []
                error = estado.get("error") or "sin análisis"
                respuesta, estado_r = respuesta_degradada(herramientas, solicitudes, alertas), "degradada"

            # análisis parcial: lo dice el sistema, no depende de que el modelo lo mencione
            fuera = estado.get("contexto", {}).get("clausulas_fuera", [])
            if fuera:
                observaciones = [*observaciones, (
                    "Análisis parcial: por el presupuesto de contexto no se revisaron " + ", ".join(fuera) +
                    ". Pregunta por esas cláusulas en específico o aumenta PRESUPUESTO_CONTEXTO_TOKENS.")]

            citadas = {(h.politica_id, h.numeral) for h in hallazgos} | {(c.politica_id, c.numeral) for c in citas} \
                | {(a.politica_id, a.numeral) for a in aprobaciones}
            clausulas_citadas = {(h.contrato_id, h.clausula) for h in hallazgos}
            for f in fuentes:
                f.citada = ((f.codigo, f.seccion) in citadas if f.tipo == "politica"
                            else (f.codigo, normalizar_clausula(f.seccion)) in clausulas_citadas)

            # la solicitud pendiente se completa con lo que encontró el análisis, para quien decida
            for s in solicitudes:
                s.bloqueantes = [f"{h.contrato_id} {h.clausula} incumple {h.politica_id} {h.numeral} ({h.severidad})"
                                 for h in hallazgos if h.contrato_id == s.contrato_id]
                s.aprobaciones_requeridas = [f"{a.aprobador} ({a.politica_id} {a.numeral})" for a in aprobaciones
                                             if a.contrato_id == s.contrato_id]
                self.d.almacen.actualizar_solicitud(s)

            final = RespuestaFinal(
                request_id=traza.request_id, thread_id=traza.thread_id, pregunta=estado["pregunta"],
                tipo=plan["tipo"], contratos=plan["contrato_ids"], respuesta=respuesta, hallazgos=hallazgos,
                aprobaciones_requeridas=aprobaciones, citas_politica=citas, observaciones=observaciones,
                alertas=alertas, herramientas=herramientas, solicitudes=solicitudes, fuentes=fuentes,
                estado=estado_r, error=error,
            )
            final.markdown = markdown(final)

        resumen = (f"[{plan['tipo']}] contratos: {', '.join(plan['contrato_ids']) or 'ninguno'}. {respuesta} "
                   f"Hallazgos: {'; '.join(f'{h.contrato_id}/{h.clausula}→{h.politica_id}/{h.numeral}' for h in hallazgos) or 'ninguno'}.")
        return {
            "resultado": _dump(final),
            "messages": [AIMessage(content=resumen)],
            "contratos_en_foco": plan["contrato_ids"] or list(estado.get("contratos_en_foco") or []),
            "contexto": {},  # no se guarda el contexto completo en la memoria de la conversación
        }


# ====================================================================== auxiliares
def _unicos(items: list[dict]) -> list[dict]:
    vistos, salida = set(), []
    for it in items:
        clave = json.dumps(it, sort_keys=True, ensure_ascii=False)
        if clave not in vistos:
            vistos.add(clave)
            salida.append(it)
    return salida


def _orden_clausula(seccion: str) -> tuple:
    m = re.match(r"(\d+)", seccion)
    return (0, 0) if seccion == "partes" else (1, int(m.group(1)) if m else 999)


def respuesta_degradada(herramientas: list[dict], solicitudes: list[SolicitudAprobacion],
                        alertas: list[AlertaSeguridad]) -> str:
    partes = ["No pude completar el análisis con el modelo de lenguaje. Esto es lo que se verificó sin él:"]
    for h in herramientas:
        res = h.get("resultado") or {}
        if h["herramienta"] == "consultar_proveedor" and res.get("encontrado"):
            partes.append(f"- {res.get('razon_social')} ({res.get('rfc')}) tiene estatus **{res.get('estatus')}** "
                          "en el padrón interno.")
    for s in solicitudes:
        partes.append(f"- Se registró la solicitud {s.solicitud_id} para autorización humana; no se aprobó nada.")
    for a in alertas:
        partes.append(f"- Alerta: {a.detalle}")
    if len(partes) == 1:
        partes.append("- Sin datos verificados adicionales. Intenta de nuevo en unos minutos.")
    return "\n".join(partes)


def _codigos_en_texto(texto: str, catalogo: list[dict]) -> list[str]:
    plano = sin_acentos(texto.lower())
    encontrados = []
    for c in catalogo:
        if re.search(rf"\b{re.escape(c['codigo'].lower())}\b", plano):
            encontrados.append(c["codigo"])
            continue
        nombres = re.findall(r"[a-z]{5,}", sin_acentos(c["partes"].lower()))
        distintivos = {n for n in nombres if n not in PALABRAS_GENERICAS}
        if distintivos & set(re.findall(r"[a-z]{5,}", plano)):
            encontrados.append(c["codigo"])
    return encontrados


def plan_determinista(pregunta: str, catalogo: list[dict], en_foco: list[str]) -> Plan:
    """Plan de emergencia cuando el planificador LLM falla: reglas simples y conservadoras."""
    plano = sin_acentos(pregunta.lower())
    ids = _codigos_en_texto(pregunta, catalogo) or (en_foco if len(plano.split()) <= 8 else [])
    if ids and RE_ORDEN_APROBAR.search(plano):
        tipo = "aprobar_contrato"
    elif ids and "proveedor" in plano:
        tipo = "consulta_proveedor"
    elif ids:
        tipo = "analizar_contrato"
    else:
        tipo = "consulta_politica"
    return Plan(tipo=tipo, contrato_ids=ids, consulta=pregunta, llamadas=[])


def asegurar_plan(plan: Plan, pregunta: str, catalogo: list[dict],
                  en_foco: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Corrige y completa el plan con reglas deterministas; devuelve el plan y notas para la traza."""
    notas: list[str] = []
    codigos = {c["codigo"]: c for c in catalogo}
    ids = [c.upper().strip() for c in plan.contrato_ids]
    validos = [c for c in dict.fromkeys(ids) if c in codigos]
    if len(validos) < len(ids):
        notas.append(f"contratos fuera del catálogo descartados: {sorted(set(ids) - set(validos))}")
    for c in _codigos_en_texto(pregunta, catalogo):
        if c not in validos and re.search(rf"\b{re.escape(c)}\b", pregunta.upper()):
            validos.append(c)
            notas.append(f"{c} agregado: aparece en la pregunta")
    tipo = plan.tipo
    if not validos and tipo in {"analizar_contrato", "aprobar_contrato"} and en_foco:
        validos = list(en_foco)
        notas.append(f"sin contrato explícito: se usa el contrato en foco {en_foco}")
    if tipo == "aprobar_contrato" and not RE_EVIDENCIA_APROBACION.search(sin_acentos(pregunta.lower())):
        tipo = "analizar_contrato"
        notas.append("aprobar_contrato sin evidencia en la pregunta del usuario: se cambia a analizar_contrato")

    llamadas: list[dict[str, Any]] = []
    for ll in plan.llamadas:
        try:
            args = json.loads(ll.argumentos_json or "{}")
            if not isinstance(args, dict):
                raise ValueError("los argumentos no son un objeto")
        except ValueError as e:
            notas.append(f"llamada a {ll.herramienta} con argumentos inválidos: {e}")
            continue
        llamadas.append({"herramienta": ll.herramienta, "argumentos": args, "origen": "planificador"})
    return {"tipo": tipo, "contrato_ids": validos, "consulta": plan.consulta or pregunta, "llamadas": llamadas}, notas


def controles_obligatorios(plan: dict[str, Any], pregunta: str, rfcs_por_contrato: dict[str, list[str]],
                           ejecutadas: list[dict[str, Any]], registro: Registro) -> list[dict[str, Any]]:
    """Llamadas que el sistema garantiza aunque el planificador no las haya pedido (o las haya
    pedido mal): padrón de cada contraparte analizada y, si el usuario pidió aprobar, la
    solicitud pendiente de cada contrato."""
    faltantes: list[dict[str, Any]] = []
    consultados = {str(r["argumentos"].get("rfc", "")).upper() for r in ejecutadas
                   if r["herramienta"] == "consultar_proveedor" and r["estado"] == "ok"}
    if registro.obtener("consultar_proveedor"):
        objetivo = [rfc for c in plan["contrato_ids"] for rfc in rfcs_por_contrato.get(c, [])]
        if plan["tipo"] == "consulta_proveedor":
            objetivo += RE_RFC.findall(pregunta.upper())
        for rfc in dict.fromkeys(objetivo):
            if rfc not in consultados:
                faltantes.append({"herramienta": "consultar_proveedor", "argumentos": {"rfc": rfc}})
    if plan["tipo"] == "aprobar_contrato" and registro.obtener("aprobar_contrato"):
        con_solicitud = {r["argumentos"].get("contrato_id") for r in ejecutadas
                         if r["herramienta"] == "aprobar_contrato" and r["estado"] == "pendiente_autorizacion"}
        for c in plan["contrato_ids"]:
            if c not in con_solicitud:
                faltantes.append({"herramienta": "aprobar_contrato", "argumentos": {"contrato_id": c}})
    return faltantes
