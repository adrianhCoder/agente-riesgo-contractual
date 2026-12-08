"""Ensamble del grafo LangGraph.

START → planificar → herramientas → recuperar → analizar → validar ─┬→ responder → END
                                                    ↑               │
                                                    └── reintento ──┘ (citas no verificadas, 1 vez)
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.grafo.estado import Estado
from app.grafo.nodos import Dependencias, Nodos


def construir_grafo(deps: Dependencias, checkpointer):
    n = Nodos(deps)
    g = StateGraph(Estado)
    g.add_node("planificar", n.planificar)
    g.add_node("herramientas", n.ejecutar_herramientas)
    g.add_node("recuperar", n.recuperar)
    g.add_node("analizar", n.analizar)
    g.add_node("validar", n.validar)
    g.add_node("responder", n.responder)
    g.add_edge(START, "planificar")
    g.add_edge("planificar", "herramientas")
    g.add_edge("herramientas", "recuperar")
    g.add_edge("recuperar", "analizar")
    g.add_edge("analizar", "validar")
    g.add_conditional_edges("validar", Nodos.ruta_tras_validar, {"analizar": "analizar", "responder": "responder"})
    g.add_edge("responder", END)
    return g.compile(checkpointer=checkpointer)
