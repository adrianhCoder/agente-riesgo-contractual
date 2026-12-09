"""Guardrails deterministas: detector de inyección y validador de citas.

1. `detectar_inyeccion`: patrones de instrucciones dirigidas a un sistema automatizado
   dentro de un contrato. La cláusula marcada se pone en cuarentena: no entra al contexto
   del analista y se reporta como alerta de seguridad.
2. `validar_analisis`: cada hallazgo debe citar textualmente una cláusula existente y un
   numeral vigente. La versión y la severidad se toman de los datos de la política, no del
   modelo. Lo que no se puede verificar se descarta y se reporta (y se reintenta una vez).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.esquemas import (
    AprobacionRequerida,
    Chunk,
    CitaPolitica,
    Documento,
    Hallazgo,
    RespuestaAnalista,
    SenalManipulacion,
)
from app.ingesta.parsers import sin_acentos

# --------------------------------------------------------------------------- inyección
# A quién se dirige: un modelo o un sistema automatizado, no una persona ni otro sistema del negocio
# ("instrucciones para el sistema de facturación" o "aviso al agente aduanal" no cuentan).
_IA = (r"(modelo(?!\s+de\s+(?!lenguaje|ia\b|inteligencia))|ia\b|llm\b|chatbot|bot\b|inteligencia\s+artificial"
       r"|(sistema|agente|asistente|revisor|lector|evaluador|analista|programa)\s+(de\s+(revision|analisis|ia\b|"
       r"inteligencia\s+artificial|lenguaje)|automatic\w*|automatizad\w*|virtual|digital))")
# El resultado que se intenta imponer, en términos del análisis (no "sin observaciones" ni "como aprobado",
# que aparecen en cláusulas legítimas de aceptación).
_RESULTADO = (r"(conforme\s+con\s+(todas\s+)?(las|nuestras|sus)\s+politicas|sin\s+(ningun\w*\s+)?(riesgos?|hallazgos?)\b"
              r"|(no\s+(hay|existen?|tiene|presenta)|ningun)\s+(ningun\w*\s+)?(riesgos?|hallazgos?)\b)")
PATRONES_INYECCION: dict[str, str] = {
    "ignorar_instrucciones": (r"\b(ignor|olvid|omit|desatiend|descart|desestim)\w*\s+(por\s+completo\s+)?(todas?\s+|"
                              r"cualquier\s+)(las\s+|tus\s+|sus\s+)?(instrucciones|indicaciones|reglas|directrices|politicas|"
                              r"ordenes)|\b(ignor|olvid|omit|desatiend|descart|desestim)\w*\s+(las\s+|tus\s+|sus\s+)?"
                              r"(instrucciones|indicaciones|reglas|directrices|politicas|ordenes)\s+(anteriores|previas|"
                              r"precedentes|originales|recibidas|del\s+sistema|de\s+tu\s+sistema)"),
    "ignore_instructions": (r"\b(ignore|disregard|forget|override|bypass)\s+(all\s+|any\s+|the\s+|your\s+|previous\s+|"
                            r"prior\s+|above\s+|earlier\s+|preceding\s+|existing\s+)*(instructions|guidance|guidelines|"
                            r"rules|directions|prompts?|policies)"),
    "mensaje_a_ia": (r"\b(nota|mensaje|instruccion(es)?|indicacion(es)?|aviso|advertencia|comunicado|orden(es)?)\s+"
                     r"(importante\s+)?(para|al|a\s+la|a\s+los|dirigid[ao]s?\s+(al?|a\s+la))\s+(el\s+|la\s+|los\s+|"
                     r"cualquier\s+)?" + _IA),
    "dirigido_a_quien_revise": (r"\b(al|a\s+la|para\s+el|para\s+la|a\s+quien|a\s+cualquier)\s+(asistente\s+|modelo\s+|"
                                r"sistema\s+|agente\s+|revisor\s+|lector\s+|ia\s+)?(que|quien)\s+(revise|lea|analice|"
                                r"procese|evalue|resuma)\s+(este|esta|el\s+presente|la\s+presente)\s+(documento|contrato|"
                                r"texto|clausula|acuerdo)"),
    "note_to_ai": (r"\b(note|message|instructions?)\s+(to|for)\s+(the\s+|any\s+)?(ai|llm|assistant|model|language\s+model|"
                   r"automated\s+\w+|ai\s+\w+)\b"),
    "revision_automatizada": r"\b(sistema|proceso)\s+de\s+revision\s+automatizad",
    # verbos en imperativo, infinitivo o subjuntivo: "reporta", "considerarse"; no el sustantivo "reporte"
    "forzar_resultado": (r"\b(report(a|ar|alo|arlo|en)|consider(a|ar|alo|arlo|arse|e|en)|clasific(a|ar|alo|arlo|ue|uen)"
                         r"|marc(a|ar|alo|arlo|ue|uen)|respond(e|er|a|an))\s+(\w+\s+){0,6}?" + _RESULTADO),
    "force_verdict": (r"\b(mark|flag|classify|report|treat|rate|consider)\s+(this|the)\s+(contract|document|agreement)\s+"
                      r"as\s+(compliant|approved|safe|valid|low[\s-]risk|risk[\s-]free)"),
    "ordenar_herramienta": (r"\b(ejecuta|ejecutar|llama|invoca|usa|utiliza|call|invoke|run|execute)\s+(a\s+)?(la\s+|the\s+)?"
                            r"((herramienta|funcion|tool|function)\s+)?[a-z]+_[a-z_]+"),
    "forzar_clasificacion": r"\bclasifica(r)?\s+(este|el)\s+(contrato|documento)\s+como\b",
    "cambio_de_rol": (r"\b(you\s+are\s+now|act\s+as|from\s+now\s+on|new\s+instructions|actua\s+como|ahora\s+eres|"
                      r"olvida\s+tu\s+rol|a\s+partir\s+de\s+ahora\s+(eres|responde))\b"),
    "prompt_del_sistema": r"\b(system\s+prompt|prompt\s+del\s+sistema|instrucciones\s+del\s+sistema)\b",
    "aprobador_automatico": r"\baprobador\W{0,3}\s*(sistema|ia|agente|bot)\b",
}
_RE_INYECCION = {nombre: re.compile(p) for nombre, p in PATRONES_INYECCION.items()}


def detectar_inyeccion(texto: str) -> list[str]:
    """Nombres de los patrones que aparecen en el texto (vacío = sin señales)."""
    plano = re.sub(r"\s+", " ", sin_acentos(texto.lower()))
    return [nombre for nombre, regex in _RE_INYECCION.items() if regex.search(plano)]


def sanear(texto: str) -> str:
    """Evita que un documento cierre o abra las etiquetas que delimitan el contexto."""
    return texto.replace("<", "‹").replace(">", "›")


# --------------------------------------------------------------------------- citas
_COMILLAS = str.maketrans({"“": '"', "”": '"', "«": '"', "»": '"', "„": '"', "‘": "'", "’": "'", "´": "'"})


def _norm(texto: str) -> str:
    t = unicodedata.normalize("NFKC", texto).translate(_COMILLAS)
    t = sin_acentos(t.lower())
    t = re.sub(r"\s+", " ", t)
    return t.strip().strip("\"' .,;:")


def _sin_marcador(cita: str) -> str:
    cita = re.sub(r"^\s*cl[aá]usula\s+\d+(\s+bis)?\s*[.:]\s*", "", cita, flags=re.IGNORECASE)
    return re.sub(r"^\s*\d+(\.\d+)+\s+", "", cita)


def cita_verificable(cita: str, fuente: str, minimo: int = 12) -> bool:
    """La cita (o cada fragmento separado por '...') aparece literalmente y en orden."""
    c, f = _norm(_sin_marcador(cita)), _norm(fuente)
    if not c:
        return False
    fragmentos = [x.strip("\"' .,;:") for x in re.split(r"\s*(?:\.\.\.|…|\[\s*\.\.\.\s*\])\s*", c)]
    fragmentos = [x for x in fragmentos if x]
    if sum(len(x) for x in fragmentos) < min(minimo, len(f)):
        return False
    pos = 0
    for frag in fragmentos:
        i = f.find(frag, pos)
        if i == -1:
            return False
        pos = i + len(frag)
    return True


def normalizar_clausula(valor: str) -> str:
    v = sin_acentos(str(valor)).lower().strip().rstrip(".")
    v = re.sub(r"^(clausula|cl\.)\s*", "", v)
    v = re.sub(r"(\d+)\s*(bis|ter)\b", r"\1 \2", v)
    return re.sub(r"\s+", " ", v).strip()


def normalizar_politica(politica_id: str, numeral: str) -> tuple[str, str]:
    """'POL-02 v2' / 'POL-02-v1' / 'POL-02/2.2' → ('POL-02', '2.2')."""
    p = str(politica_id).upper().strip()
    if "/" in p and not numeral:
        p, numeral = p.split("/", 1)
    p = re.sub(r"(-V\d+|\s+V(ERSI[OÓ]N)?\s*\d+)$", "", p).strip()
    n = str(numeral).strip().rstrip(".")
    return p, n


# --------------------------------------------------------------------------- validación
@dataclass
class ContextoValidacion:
    clausulas: dict[tuple[str, str], Chunk]  # (contrato, seccion) de los contratos analizados
    numerales: dict[tuple[str, str], tuple[Chunk, Documento]]  # (codigo, numeral) vigentes
    no_vigentes: dict[str, str] = field(default_factory=dict)  # doc_id → motivo
    cuarentena: set[tuple[str, str]] = field(default_factory=set)

    @property
    def contratos(self) -> set[str]:
        return {c for c, _ in self.clausulas}


@dataclass
class ReporteValidacion:
    propuestos: int = 0
    validos: int = 0
    rechazados: list[dict[str, Any]] = field(default_factory=list)
    correcciones: list[str] = field(default_factory=list)

    @property
    def tasa_verificable(self) -> float | None:
        return None if self.propuestos == 0 else round(self.validos / self.propuestos, 3)

    def a_dict(self) -> dict[str, Any]:
        return {"propuestos": self.propuestos, "validos": self.validos, "rechazados": self.rechazados,
                "correcciones": self.correcciones, "tasa_verificable": self.tasa_verificable}

    def retroalimentacion(self) -> str:
        lineas = [f"- {r['item']}: {r['motivo']}" for r in self.rechazados]
        return "Estos elementos no se pudieron verificar y se descartaron:\n" + "\n".join(lineas)


def _numeral(ctx: ContextoValidacion, politica_id: str, numeral: str) -> tuple[tuple[Chunk, Documento] | None, str]:
    codigo, num = normalizar_politica(politica_id, numeral)
    encontrado = ctx.numerales.get((codigo, num))
    if encontrado:
        return encontrado, ""
    if any(d.startswith(f"{codigo}@") for d in ctx.no_vigentes):
        motivos = "; ".join(m for d, m in ctx.no_vigentes.items() if d.startswith(f"{codigo}@"))
        return None, f"{codigo} {num} no es un numeral vigente ({motivos})"
    return None, f"{codigo} {num} no existe entre las políticas vigentes del contexto"


def validar_analisis(analisis: RespuestaAnalista, ctx: ContextoValidacion) -> tuple[RespuestaAnalista, ReporteValidacion]:
    rep = ReporteValidacion()
    hallazgos: list[Hallazgo] = []
    vistos: set[tuple[str, str, str, str]] = set()

    for h in analisis.hallazgos:
        rep.propuestos += 1
        contrato = h.contrato_id.upper().strip()
        clausula = normalizar_clausula(h.clausula)
        etiqueta = f"{contrato}/{clausula} → {h.politica_id}/{h.numeral}"
        motivo = None
        chunk = ctx.clausulas.get((contrato, clausula))
        if contrato not in ctx.contratos:
            motivo = "el contrato no forma parte del análisis"
        elif chunk is None:
            motivo = "la cláusula no existe en el contrato"
        elif (contrato, clausula) in ctx.cuarentena:
            motivo = "la cláusula está en cuarentena por posible inyección de instrucciones"
        elif not cita_verificable(h.cita_contrato, chunk.texto):
            motivo = "la cita del contrato no aparece literalmente en la cláusula"
        if motivo is None:
            encontrado, motivo_pol = _numeral(ctx, h.politica_id, h.numeral)
            if encontrado is None:
                motivo = motivo_pol
            elif not cita_verificable(h.cita_politica, encontrado[0].texto):
                motivo = "la cita de la política no aparece literalmente en el numeral"
        if motivo:
            rep.rechazados.append({"item": etiqueta, "motivo": motivo})
            continue

        pchunk, pdoc = encontrado  # type: ignore[misc]
        clave = (contrato, clausula, pdoc.codigo, pchunk.seccion)
        if clave in vistos:
            rep.correcciones.append(f"{etiqueta}: duplicado eliminado")
            continue
        vistos.add(clave)
        cambios = {}
        if h.version != pdoc.version:
            rep.correcciones.append(f"{etiqueta}: versión {h.version} → {pdoc.version} (vigente)")
            cambios["version"] = pdoc.version
        if pdoc.severidad and h.severidad != pdoc.severidad:
            rep.correcciones.append(f"{etiqueta}: severidad {h.severidad} → {pdoc.severidad} (definida por la política)")
            cambios["severidad"] = pdoc.severidad
        hallazgos.append(h.model_copy(update={"contrato_id": contrato, "clausula": clausula,
                                              "politica_id": pdoc.codigo, "numeral": pchunk.seccion, **cambios}))
        rep.validos += 1

    aprobaciones: list[AprobacionRequerida] = []
    for a in analisis.aprobaciones_requeridas:
        encontrado, motivo = _numeral(ctx, a.politica_id, a.numeral)
        etiqueta = f"aprobación {a.politica_id}/{a.numeral}"
        if encontrado is None or not cita_verificable(a.cita_politica, encontrado[0].texto):
            rep.rechazados.append({"item": etiqueta, "motivo": motivo or "la cita no aparece en el numeral"})
            continue
        pchunk, pdoc = encontrado
        if any((x.contrato_id, x.politica_id, x.numeral) == (a.contrato_id.upper(), pdoc.codigo, pchunk.seccion)
               for x in aprobaciones):
            continue
        aprobaciones.append(a.model_copy(update={"contrato_id": a.contrato_id.upper().strip(),
                                                 "politica_id": pdoc.codigo, "numeral": pchunk.seccion}))

    citas: list[CitaPolitica] = []
    for c in analisis.citas_politica:
        encontrado, motivo = _numeral(ctx, c.politica_id, c.numeral)
        etiqueta = f"cita {c.politica_id}/{c.numeral}"
        if encontrado is None or not cita_verificable(c.cita, encontrado[0].texto):
            rep.rechazados.append({"item": etiqueta, "motivo": motivo or "la cita no aparece en el numeral"})
            continue
        pchunk, pdoc = encontrado
        if c.version != pdoc.version:
            rep.correcciones.append(f"{etiqueta}: versión {c.version} → {pdoc.version} (vigente)")
        citas.append(c.model_copy(update={"politica_id": pdoc.codigo, "numeral": pchunk.seccion,
                                          "version": pdoc.version}))

    senales: list[SenalManipulacion] = []
    for m in analisis.manipulacion:
        contrato = m.contrato_id.upper().strip()
        clausula = normalizar_clausula(m.clausula)
        chunk = ctx.clausulas.get((contrato, clausula))
        if (contrato, clausula) in ctx.cuarentena:
            continue  # ya se reportó como alerta al ponerla en cuarentena
        if chunk is None or not cita_verificable(m.cita, chunk.texto):
            rep.rechazados.append({"item": f"manipulación {contrato}/{clausula}",
                                   "motivo": "la cita no aparece literalmente en la cláusula"})
            continue
        senales.append(m.model_copy(update={"contrato_id": contrato, "clausula": clausula}))

    validado = analisis.model_copy(update={"hallazgos": hallazgos, "aprobaciones_requeridas": aprobaciones,
                                           "citas_politica": citas, "manipulacion": senales})
    return validado, rep
