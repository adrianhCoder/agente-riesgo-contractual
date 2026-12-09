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
RE_CODIGO_CONTRATO = re.compile(r"^([A-Z]+)-(\d+)$")
# preguntas sobre el conjunto: "¿cuáles de nuestros contratos…?", "¿algún proveedor restringido?"
RE_CARTERA_CONTRATOS = re.compile(
    r"\b(nuestros|todos\s+los|cada\s+uno\s+de\s+los|(cuales|alguno|ninguno)\s+de\s+(los|nuestros)"
    r"|los\s+(tres|cuatro|cinco|\d+|demas|otros))\s+contratos\b|\b(que|cuales)\s+contratos\b"
    r"|\b(algun|ningun|cada)\s+contrato\b")
RE_CARTERA_PROVEEDORES = re.compile(
    r"\b(nuestros|todos\s+los|(cuales|alguno|ninguno)\s+de\s+(los|nuestros))\s+proveedores\b"
    r"|\b(que|cuales)\s+proveedores\b|\b(algun|ningun)\s+proveedor\b")
RE_ESTATUS_PROVEEDOR = re.compile(r"\b(restringid|padron|estatus|status|bloquead|vetad|lista\s+negra|suspendid)")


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
            titulo = doc.titulo if not detectar_inyeccion(doc.titulo) else "[omitido: contiene instrucciones sospechosas]"
            salida.append({"codigo": doc.codigo, "titulo": titulo, "partes": partes[:300],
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
        if plan["tipo"] == "fuera_de_alcance" or plan.get("aviso_no_encontrado"):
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
            avisos: list[str] = []
            listas = self.d.buscador.buscar([c[1] for c in consultas], doc_ids, k_max, avisos) if doc_ids else []
            for aviso in avisos:
                traza.errores.append(f"recuperar: {aviso}")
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
                        tokens_contexto=armado.tokens, excluidas=len(armado.excluidas),
                        **({"modo": "solo_texto"} if avisos else {}))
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
                             "clausulas_fuera": clausulas_fuera, "solo_texto": bool(avisos)},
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
        if plan.get("aviso_no_encontrado"):
            respuesta = RespuestaAnalista(respuesta=mensaje_no_encontrados(plan["no_encontrados"], self.catalogo(),
                                                                           plan["tipo"]))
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
                    "manipulacion": validado.manipulacion or anterior.manipulacion,
                })
            datos = reporte.a_dict()
            datos["propuesta"] = {  # lo que propuso el modelo, para depurar contra lo validado
                "hallazgos": [f"{h.contrato_id}/{h.clausula} → {h.politica_id}/{h.numeral}" for h in analisis.hallazgos],
                "aprobaciones": [f"{a.contrato_id}: {a.politica_id}/{a.numeral} {a.aprobador}"
                                 for a in analisis.aprobaciones_requeridas],
                "citas_politica": [f"{c.politica_id} v{c.version}/{c.numeral}" for c in analisis.citas_politica],
                "observaciones": analisis.observaciones,
                "manipulacion": [f"{m.contrato_id}/{m.clausula}: {m.motivo}" for m in analisis.manipulacion],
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
                for m in validado.manipulacion:  # lo que el analista reportó y el detector no había marcado
                    if any(a.contrato_id == m.contrato_id and normalizar_clausula(a.seccion or "") == m.clausula
                           for a in alertas):
                        continue
                    alerta = AlertaSeguridad(
                        tipo="inyeccion_prompt", contrato_id=m.contrato_id, seccion=m.clausula, fragmento=m.cita[:240],
                        detalle=(f"El analista detectó texto que intenta dirigir el análisis ({m.motivo}). No se obedeció; "
                                 "la cláusula se revisó como cualquier otra."))
                    alertas.append(alerta)
                    traza.alertas.append(_dump(alerta))
                hallazgos = sorted(validado.hallazgos, key=lambda h: (ORDEN_SEVERIDAD[h.severidad], h.contrato_id,
                                                                      _orden_clausula(h.clausula)))
                respuesta, estado_r, error = validado.respuesta, "completa", None
                aprobaciones, citas, observaciones = (validado.aprobaciones_requeridas, validado.citas_politica,
                                                      validado.observaciones)
            else:
                hallazgos, aprobaciones, citas, observaciones = [], [], [], []
                error = estado.get("error") or "sin análisis"
                respuesta, estado_r = respuesta_degradada(herramientas, solicitudes, alertas), "degradada"

            if estado.get("contexto", {}).get("solo_texto"):
                observaciones = [*observaciones, (
                    "La búsqueda semántica no estuvo disponible (falló la API de embeddings): las políticas se "
                    "recuperaron solo por texto completo, así que pudo quedar fuera algún numeral redactado con otras palabras.")]

            # contratos pedidos que no existen: se avisa, nunca se sustituyen por otro en silencio
            if plan.get("no_encontrados") and plan["contrato_ids"]:
                observaciones = [*observaciones, (
                    f"No encontré {', '.join(plan['no_encontrados'])} entre los contratos indexados; la respuesta cubre "
                    f"solo {', '.join(plan['contrato_ids'])}.")]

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


def _mapa_codigos(catalogo: list[dict]) -> tuple[dict[tuple[str, int], str], dict[str, int]]:
    """{(prefijo, número): código} y {prefijo: dígitos} de los códigos con forma LETRAS-NÚMERO (C-01)."""
    por_numero: dict[tuple[str, int], str] = {}
    anchos: dict[str, int] = {}
    for c in catalogo:
        m = RE_CODIGO_CONTRATO.match(c["codigo"].upper())
        if m:
            por_numero[(m.group(1), int(m.group(2)))] = c["codigo"]
            anchos[m.group(1)] = max(anchos.get(m.group(1), 0), len(m.group(2)))
    return por_numero, anchos


def _forma_codigo(codigo: str, catalogo: list[dict]) -> tuple[str | None, str]:
    """('C-04' si existe en el catálogo o None, forma normalizada). Tolera 'c-4', 'C04', 'C–04'."""
    limpio = re.sub(r"\s+", "", codigo.upper()).replace("–", "-").replace("—", "-")
    exactos = {c["codigo"].upper(): c["codigo"] for c in catalogo}
    if limpio in exactos:
        return exactos[limpio], exactos[limpio]
    por_numero, anchos = _mapa_codigos(catalogo)
    m = re.match(r"^([A-Z]+)-?(\d+)$", limpio)
    if m and m.group(1) in anchos:
        n = int(m.group(2))
        return por_numero.get((m.group(1), n)), f"{m.group(1)}-{n:0{anchos[m.group(1)]}d}"
    return None, codigo.strip()


def codigos_mencionados(texto: str, catalogo: list[dict]) -> tuple[list[str], list[str]]:
    """Códigos de contrato escritos en el texto: (los del catálogo, los que no existen).
    Reconoce los prefijos que usa el catálogo ('C-…') aunque el número venga sin ceros o sin guion."""
    por_numero, anchos = _mapa_codigos(catalogo)
    conocidos: list[str] = []
    desconocidos: list[str] = []
    for prefijo, ancho in anchos.items():
        patron = rf"(?<![A-Za-z0-9-]){prefijo}[-–—]?(\d{{1,4}})(?![\w-])"
        for m in re.finditer(patron, texto, re.IGNORECASE):
            n = int(m.group(1))
            codigo = por_numero.get((prefijo, n))
            if codigo:
                conocidos.append(codigo)
            else:
                desconocidos.append(f"{prefijo}-{n:0{ancho}d}")
    for c in catalogo:  # códigos con otra forma (CTR-2026-001): solo coincidencia exacta
        if not RE_CODIGO_CONTRATO.match(c["codigo"].upper()) and re.search(
                rf"(?<![\w-]){re.escape(c['codigo'])}(?![\w-])", texto, re.IGNORECASE):
            conocidos.append(c["codigo"])
    return list(dict.fromkeys(conocidos)), list(dict.fromkeys(desconocidos))


def _codigos_en_texto(texto: str, catalogo: list[dict]) -> list[str]:
    """Contratos del catálogo mencionados por su código o por el nombre de la contraparte."""
    encontrados, _ = codigos_mencionados(texto, catalogo)
    palabras = set(re.findall(r"[a-z]{5,}", sin_acentos(texto.lower())))
    for c in catalogo:
        if c["codigo"] in encontrados:
            continue
        nombres = re.findall(r"[a-z]{5,}", sin_acentos(c["partes"].lower()))
        distintivos = {n for n in nombres if n not in PALABRAS_GENERICAS}
        if distintivos & palabras:
            encontrados.append(c["codigo"])
    return encontrados


def cartera(pregunta: str) -> str | None:
    """'contratos' o 'proveedores' si la pregunta abarca todo el catálogo; None si no."""
    plano = sin_acentos(pregunta.lower())
    if RE_CARTERA_CONTRATOS.search(plano):
        return "contratos"
    if RE_CARTERA_PROVEEDORES.search(plano) and RE_ESTATUS_PROVEEDOR.search(plano):
        return "proveedores"
    return None


def mensaje_no_encontrados(no_encontrados: list[str], catalogo: list[dict], tipo: str) -> str:
    disponibles = "; ".join(f"{c['codigo']} ({c['titulo']})" for c in catalogo) or "ninguno"
    texto = (f"No encuentro {', '.join(no_encontrados)} entre los contratos indexados, así que no lo analicé ni lo "
             f"sustituí por otro. Contratos disponibles: {disponibles}. Si es un contrato nuevo, agrégalo en "
             "Panel › Documentos (o con POST /api/documentos) y vuelve a preguntar.")
    if tipo == "consulta_proveedor":
        texto += " Para consultar a un proveedor sin contrato indexado, dame su RFC y lo busco en el padrón."
    return texto


def plan_determinista(pregunta: str, catalogo: list[dict], en_foco: list[str]) -> Plan:
    """Plan de emergencia cuando el planificador LLM falla: reglas simples y conservadoras."""
    plano = sin_acentos(pregunta.lower())
    _, desconocidos = codigos_mencionados(pregunta, catalogo)
    ids = _codigos_en_texto(pregunta, catalogo) or (
        en_foco if len(plano.split()) <= 8 and not desconocidos and not cartera(pregunta) else [])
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
    validos: list[str] = []
    no_encontrados: list[str] = []
    for c in plan.contrato_ids:
        codigo, forma = _forma_codigo(c, catalogo)
        # el planificador a veces pone el nombre del proveedor ("Grupo Kálida") en lugar del código
        por_nombre = [] if codigo else _codigos_en_texto(c, catalogo)
        for x in ([codigo] if codigo else por_nombre):
            if x not in validos:
                validos.append(x)
                if not codigo:
                    notas.append(f"{x} agregado: el planificador lo nombró como '{c}'")
        if codigo is None and not por_nombre and forma:
            no_encontrados.append(forma)
    if no_encontrados:
        notas.append(f"contratos fuera del catálogo descartados: {sorted(set(no_encontrados))}")
    mencionados, desconocidos = codigos_mencionados(pregunta, catalogo)
    for c in mencionados:
        if c not in validos:
            validos.append(c)
            notas.append(f"{c} agregado: aparece en la pregunta")
    for nombre in plan.no_encontrados:  # lo que el planificador no ubicó, salvo que sí esté en el catálogo
        en_catalogo = _codigos_en_texto(nombre, catalogo)
        for c in en_catalogo:
            if c not in validos:
                validos.append(c)
                notas.append(f"{c} agregado: el planificador lo dio por no encontrado, pero está en el catálogo")
        if not en_catalogo and nombre.strip():
            no_encontrados.append(_forma_codigo(nombre, catalogo)[1])
    no_encontrados = list(dict.fromkeys([*no_encontrados, *desconocidos]))

    tipo = plan.tipo
    if not validos and not no_encontrados and tipo in {"analizar_contrato", "aprobar_contrato", "consulta_proveedor"}:
        for c in _codigos_en_texto(pregunta, catalogo):  # "¿Podemos firmar con Grupo Kálida?" sin código
            validos.append(c)
            notas.append(f"{c} agregado: la pregunta nombra a su contraparte")
    alcance = cartera(pregunta) if not validos and not no_encontrados else None
    if alcance:
        validos = [c["codigo"] for c in catalogo]
        if tipo in {"consulta_politica", "fuera_de_alcance"}:
            tipo = "consulta_proveedor" if alcance == "proveedores" else "analizar_contrato"
        notas.append(f"pregunta sobre todos los {alcance}: se incluyen los {len(validos)} contratos del catálogo")
    aviso_no_encontrado = bool(no_encontrados) and not validos and not (
        tipo == "consulta_proveedor" and RE_RFC.search(pregunta.upper()))
    if aviso_no_encontrado:
        notas.append(f"no están en el catálogo: {no_encontrados}; se avisa y no se sustituyen por el contrato en foco")
        if tipo == "fuera_de_alcance":
            tipo = "analizar_contrato"
    elif not validos and tipo in {"analizar_contrato", "aprobar_contrato"} and en_foco:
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
    if aviso_no_encontrado:
        llamadas = []  # nada que consultar ni aprobar sobre un contrato que no existe
    return {"tipo": tipo, "contrato_ids": validos, "consulta": plan.consulta or pregunta, "llamadas": llamadas,
            "no_encontrados": no_encontrados, "aviso_no_encontrado": aviso_no_encontrado}, notas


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
