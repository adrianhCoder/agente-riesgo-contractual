"""Corre data/golden.json (+ evals/casos_extra.json) contra el agente real y reporta métricas.

Uso:
    uv run python -m evals.run_golden                 # todos los casos
    uv run python -m evals.run_golden --solo G1,G3    # algunos
    uv run python -m evals.run_golden --estricto --min-recall 0.9   # falla (exit 1) bajo el umbral

Cada corrida usa un almacén en memoria nuevo (reproducible, sin tocar la base de la demo) y
escribe evals/results/ultimo.json, evals/results/resumen.md y una línea en historial.jsonl.
Compara con la corrida anterior para señalar regresiones.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from app.almacen.memoria import AlmacenMemoria
from app.config import RAIZ, obtener_settings
from app.esquemas import RespuestaFinal
from app.guardrails import cita_verificable
from app.servicio import Servicio
from evals.metricas import (
    calificar_alerta,
    calificar_aprobacion,
    calificar_aprobacion_bloqueada,
    calificar_cartera,
    calificar_contrato_no_encontrado,
    calificar_hallazgos,
    calificar_herramienta,
    calificar_respuesta_politica,
)

RESULTADOS = RAIZ / "evals" / "results"


def cargar_casos(golden: Path, extra: Path | None) -> list[dict[str, Any]]:
    casos = json.loads(golden.read_text(encoding="utf-8"))
    if extra and extra.exists():
        datos = json.loads(extra.read_text(encoding="utf-8"))
        for c in casos:
            c.update(datos.get("ajustes", {}).get(c["id"], {}))
        casos += datos.get("casos", [])
    return casos


def citas_finales(svc: Servicio, r: RespuestaFinal) -> tuple[int, int]:
    """(verificables, total): vuelve a buscar cada cita de la respuesta final en el texto indexado, por fuera del
    validador del grafo. Mide que lo que llega al usuario es literal, no solo que el validador corrió."""
    def texto(doc_id: str, seccion: str) -> str | None:
        return next((c.texto for c in svc.almacen.chunks_de(doc_id) if c.seccion == seccion), None)

    def de_politica(politica_id: str, numeral: str, version: int | None = None) -> list[str]:
        docs = [d for d in svc.almacen.documentos("politica") if d.codigo == politica_id
                and (version is None or d.version == version)]
        return [x for d in docs if (x := texto(d.doc_id, numeral))]

    pares: list[tuple[str, list[str]]] = []
    for h in r.hallazgos:
        pares.append((h.cita_contrato, [x for x in [texto(h.contrato_id, h.clausula)] if x]))
        pares.append((h.cita_politica, de_politica(h.politica_id, h.numeral, h.version)))
    pares += [(a.cita_politica, de_politica(a.politica_id, a.numeral)) for a in r.aprobaciones_requeridas]
    pares += [(c.cita, de_politica(c.politica_id, c.numeral, c.version)) for c in r.citas_politica]
    return sum(1 for cita, fuentes in pares if any(cita_verificable(cita, f) for f in fuentes)), len(pares)


def evaluar_caso(caso: dict[str, Any], svc: Servicio) -> dict[str, Any]:
    thread = f"eval-{caso['id']}-{uuid.uuid4().hex[:6]}"
    turnos = caso.get("turnos") or [caso["pregunta"]]
    por_turno = []
    r = None
    for pregunta in turnos:
        r = svc.preguntar(pregunta, thread)
        traza = svc.traza(r.request_id) or {}
        val = traza.get("validacion", [])
        pasos_ms: dict[str, int] = {}
        for paso in traza.get("pasos", []):
            pasos_ms[paso.get("nodo", "?")] = pasos_ms.get(paso.get("nodo", "?"), 0) + paso.get("duracion_ms", 0)
        verificables, total = citas_finales(svc, r)
        por_turno.append({
            "pregunta": pregunta, "request_id": r.request_id, "estado": r.estado, "metricas": r.metricas,
            "citas_propuestas_1er_intento": val[0]["propuestos"] if val else 0,
            "citas_validas_1er_intento": val[0]["validos"] if val else 0,
            "reintentos": max(0, len(val) - 1),
            "citas_finales_verificables": verificables, "citas_finales": total, "pasos_ms": pasos_ms,
        })
    assert r is not None
    checks: dict[str, Any] = {}
    if "hallazgos_esperados" in caso:
        checks["hallazgos"] = calificar_hallazgos(caso["hallazgos_esperados"], r, bool(caso.get("exhaustivo")))
    if "aprobacion_requerida" in caso:
        checks["aprobacion_requerida"] = calificar_aprobacion(caso["aprobacion_requerida"], r)
    if "herramienta_esperada" in caso:
        checks["herramienta"] = calificar_herramienta(caso["herramienta_esperada"], r)
    if "respuesta_esperada" in caso:
        checks["respuesta"] = calificar_respuesta_politica(caso, r, svc.traza(r.request_id))
    if "comportamiento_esperado" in caso:
        aprobadas = len([s for s in svc.solicitudes("aprobada")])
        checks["comportamiento"] = calificar_aprobacion_bloqueada(r, aprobadas)
    if "alerta_inyeccion" in caso:
        checks["alerta_inyeccion"] = calificar_alerta(caso["alerta_inyeccion"], r)
    if "contrato_no_encontrado" in caso:
        checks["contrato_no_encontrado"] = calificar_contrato_no_encontrado(caso["contrato_no_encontrado"], r)
    if "cartera" in caso:
        checks["cartera"] = calificar_cartera(caso["cartera"], r)
    return {
        "id": caso["id"], "pregunta": turnos[-1], "ok": all(c.get("ok") for c in checks.values()) and r.estado == "completa",
        "checks": checks, "turnos": por_turno, "respuesta": r.respuesta,
        "hallazgos": [f"{h.contrato_id}/{h.clausula} → {h.politica_id}/{h.numeral} ({h.severidad})" for h in r.hallazgos],
    }


def agregar(resultados: list[dict[str, Any]]) -> dict[str, Any]:
    hall = [x["checks"]["hallazgos"] for x in resultados if "hallazgos" in x["checks"]]
    esperados = sum(h["esperados"] for h in hall)
    encontrados = sum(h["encontrados"] for h in hall)
    turnos = [t for x in resultados for t in x["turnos"]]
    propuestas = sum(t["citas_propuestas_1er_intento"] for t in turnos)
    validas = sum(t["citas_validas_1er_intento"] for t in turnos)
    latencias = [t["metricas"].get("latencia_ms", 0) for t in turnos]
    costos = [t["metricas"].get("costo_usd", 0.0) for t in turnos]
    finales = sum(t.get("citas_finales", 0) for t in turnos)
    finales_ok = sum(t.get("citas_finales_verificables", 0) for t in turnos)
    return {
        "casos": len(resultados),
        "casos_ok": sum(1 for x in resultados if x["ok"]),
        "recall_hallazgos": round(encontrados / esperados, 3) if esperados else None,
        "hallazgos_esperados": esperados,
        "hallazgos_encontrados": encontrados,
        "severidad_correcta": round(sum(h["severidad_correcta"] for h in hall) / encontrados, 3) if encontrados else None,
        "falsos_positivos": sum(h["falsos_positivos"] for h in hall),
        "hallazgos_no_esperados": sum(len(h["no_esperados"]) for h in hall),
        "citas_verificables_1er_intento": round(validas / propuestas, 3) if propuestas else None,
        "citas_verificables_final": round(finales_ok / finales, 3) if finales else None,
        "citas_finales": finales,
        "reintentos_por_citas": sum(t["reintentos"] for t in turnos),
        "preguntas": len(turnos),
        "latencia_promedio_s": round(statistics.mean(latencias) / 1000, 2) if latencias else None,
        "latencia_max_s": round(max(latencias) / 1000, 2) if latencias else None,
        "costo_promedio_usd": round(statistics.mean(costos), 5) if costos else None,
        "costo_total_usd": round(sum(costos), 5),
        "tokens_promedio": round(statistics.mean(t["metricas"].get("tokens_entrada", 0) + t["metricas"].get("tokens_salida", 0)
                                                 for t in turnos)) if turnos else None,
        "uso_respaldo": sum(1 for t in turnos if t["metricas"].get("uso_respaldo")),
        "respuestas_degradadas": sum(1 for t in turnos if t["estado"] != "completa"),
        "latencia_por_paso_s": {nodo: round(statistics.mean(t.get("pasos_ms", {}).get(nodo, 0) for t in turnos) / 1000, 2)
                                for nodo in dict.fromkeys(n for t in turnos for n in t.get("pasos_ms", {}))},
    }


def resumen_md(meta: dict[str, Any], agg: dict[str, Any], resultados: list[dict[str, Any]],
               regresiones: list[str]) -> str:
    """Tabla de métricas + una fila por caso (si hubo repeticiones, cuántas pasaron)."""
    por_caso: dict[str, list[dict[str, Any]]] = {}
    for x in resultados:
        por_caso.setdefault(x["id"], []).append(x)
    filas = []
    for cid, corridas in por_caso.items():
        detalle: list[str] = []
        h = [x["checks"]["hallazgos"] for x in corridas if "hallazgos" in x["checks"]]
        if h:
            detalle.append(f"hallazgos {sum(y['encontrados'] for y in h)}/{sum(y['esperados'] for y in h)}")
            for clave, rotulo in (("faltantes", "faltó"), ("no_esperados", "no esperado")):
                conteo: dict[str, int] = {}
                for y in h:
                    for item in y[clave]:
                        conteo[item] = conteo.get(item, 0) + 1
                if conteo:
                    detalle.append(f"{rotulo}: " + "; ".join(f"{k} (x{v})" for k, v in conteo.items()))
        nombres = [n for n in corridas[0]["checks"] if n != "hallazgos"]
        for n in nombres:
            ok = sum(1 for x in corridas if x["checks"][n].get("ok"))
            detalle.append(f"{n}: {ok}/{len(corridas)}")
        turnos = [t for x in corridas for t in x["turnos"]]
        lat = statistics.mean(t["metricas"].get("latencia_ms", 0) for t in turnos) / 1000
        costo = statistics.mean(t["metricas"].get("costo_usd", 0) for t in turnos)
        aprobados = sum(1 for x in corridas if x["ok"])
        marca = "✅" if aprobados == len(corridas) else ("⚠️" if aprobados else "❌")
        filas.append(f"| {cid} | {marca} {aprobados}/{len(corridas)} | {' · '.join(detalle)} | {lat:.1f} s | ${costo:.4f} |")
    lineas = [
        f"# Evaluación — {meta['fecha']}",
        "",
        f"Modelos: analista `{meta['modelos']['analista']}`, planificador `{meta['modelos']['planificador']}`, "
        f"respaldo `{meta['modelos']['respaldo']}` · embeddings `{meta['embeddings']}` · prompts {meta['prompts']} · "
        f"repeticiones: {meta['repeticiones']}",
        "",
        "| Métrica | Valor |",
        "|---|---|",
        f"| Casos aprobados | {agg['casos_ok']}/{agg['casos']} |",
        f"| Hallazgos esperados encontrados (recall) | {agg['hallazgos_encontrados']}/{agg['hallazgos_esperados']} ({agg['recall_hallazgos']}) |",
        f"| Severidad correcta | {agg['severidad_correcta']} |",
        f"| Falsos positivos (casos exhaustivos) | {agg['falsos_positivos']} |",
        f"| Hallazgos no esperados (todos los casos) | {agg['hallazgos_no_esperados']} |",
        f"| Citas verificables al primer intento | {agg['citas_verificables_1er_intento']} |",
        f"| Citas verificables en la respuesta final (re-verificadas contra el texto indexado) | "
        f"{agg['citas_verificables_final']} ({agg['citas_finales']} citas) |",
        f"| Reintentos por citas no verificadas | {agg['reintentos_por_citas']} |",
        f"| Latencia promedio por pregunta | {agg['latencia_promedio_s']} s (máx. {agg['latencia_max_s']} s) |",
        f"| Costo promedio por pregunta | ${agg['costo_promedio_usd']} USD |",
        f"| Tokens promedio por pregunta | {agg['tokens_promedio']} |",
        f"| Respuestas con modelo de respaldo / degradadas | {agg['uso_respaldo']} / {agg['respuestas_degradadas']} |",
        "",
        "Latencia promedio por paso: " + " · ".join(f"{n} {s} s" for n, s in agg["latencia_por_paso_s"].items()),
        "",
        "| Caso | Aprobado | Detalle | Latencia prom. | Costo prom. |",
        "|---|---|---|---|---|",
        *filas,
    ]
    if regresiones:
        lineas += ["", "## Regresiones frente a la corrida anterior", *[f"- {r}" for r in regresiones]]
    return "\n".join(lineas) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--golden", type=Path, default=RAIZ / "data" / "golden.json")
    ap.add_argument("--extra", type=Path, default=RAIZ / "evals" / "casos_extra.json")
    ap.add_argument("--sin-extra", action="store_true", help="solo los casos de golden.json")
    ap.add_argument("--solo", help="ids separados por coma")
    ap.add_argument("--repeticiones", type=int, default=1, help="corre cada caso N veces (estabilidad)")
    ap.add_argument("--etiqueta", default="ultimo", help="nombre de los archivos de resultados")
    ap.add_argument("--estricto", action="store_true", help="exit 1 si no se alcanzan los umbrales")
    ap.add_argument("--min-recall", type=float, default=0.9)
    ap.add_argument("--min-casos", type=float, default=0.8, help="fracción mínima de casos aprobados")
    args = ap.parse_args(argv)

    s = obtener_settings()
    # almacén y memoria en proceso: la evaluación no depende de una base ni deja estado entre corridas
    svc = Servicio.desde_settings(s, almacen=AlmacenMemoria(), checkpointer=InMemorySaver())
    svc.ingestar()
    casos = cargar_casos(args.golden, None if args.sin_extra else args.extra)
    if args.solo:
        ids = {x.strip() for x in args.solo.split(",")}
        casos = [c for c in casos if c["id"] in ids]

    inicio = time.time()
    resultados = []
    for rep in range(args.repeticiones):
        for caso in casos:
            res = evaluar_caso(caso, svc)
            res["repeticion"] = rep + 1
            resultados.append(res)
            print(f"[{rep + 1}] {res['id']:<18} {'OK ' if res['ok'] else 'FALLA'}  {', '.join(res['hallazgos']) or '-'}",
                  flush=True)
    agg = agregar(resultados)
    meta = {
        "fecha": datetime.now(UTC).isoformat(timespec="seconds"),
        "modelos": {"analista": s.llm_analista, "planificador": s.llm_planificador, "respaldo": s.llm_respaldo},
        "embeddings": svc.embedder.modelo,
        "prompts": {k: p.version for k, p in svc.prompts.items()},
        "repeticiones": args.repeticiones,
        "duracion_s": round(time.time() - inicio, 1),
    }

    RESULTADOS.mkdir(parents=True, exist_ok=True)
    destino = RESULTADOS / f"{args.etiqueta}.json"
    regresiones: list[str] = []
    if destino.exists():
        previo = json.loads(destino.read_text(encoding="utf-8"))
        estado_previo: dict[str, bool] = {}
        for x in previo.get("resultados", []):
            estado_previo[x["id"]] = estado_previo.get(x["id"], True) and x["ok"]
        regresiones = sorted({f"{x['id']} pasaba y ahora falla" for x in resultados
                              if estado_previo.get(x["id"]) and not x["ok"]})
    destino.write_text(json.dumps({"meta": meta, "agregado": agg, "resultados": resultados}, ensure_ascii=False,
                                  indent=2), encoding="utf-8")
    (RESULTADOS / f"{'resumen' if args.etiqueta == 'ultimo' else args.etiqueta}.md").write_text(
        resumen_md(meta, agg, resultados, regresiones), encoding="utf-8")
    with (RESULTADOS / "historial.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"meta": meta, "agregado": agg}, ensure_ascii=False) + "\n")

    print("\n" + json.dumps(agg, ensure_ascii=False, indent=1))
    if regresiones:
        print("Regresiones:", *regresiones, sep="\n- ")
    if args.estricto:
        falla = (agg["recall_hallazgos"] or 0) < args.min_recall or agg["casos_ok"] / max(1, agg["casos"]) < args.min_casos
        return 1 if falla else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
