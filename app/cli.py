"""Interfaz de línea de comandos.

    uv run python -m app.cli ingestar
    uv run python -m app.cli preguntar "¿Qué riesgos tiene el contrato C-01?" [--thread demo] [--json]
    uv run python -m app.cli chat                       # conversación con memoria
    uv run python -m app.cli aprobaciones [--estado pendiente]
    uv run python -m app.cli resolver SOL-XXXX aprobar --aprobador "Nombre Apellido"
    uv run python -m app.cli traza <request_id>
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
import warnings

from app.servicio import Servicio


def _servicio() -> Servicio:
    svc = Servicio.desde_settings()
    svc.ingestar()  # incremental: con pgvector no reindexa nada si no hubo cambios
    return svc


def _imprimir(r, como_json: bool) -> None:
    if como_json:
        print(json.dumps(r.model_dump(mode="json"), ensure_ascii=False, indent=1))
        return
    print(r.markdown)
    m = r.metricas
    print(f"\n— request_id {r.request_id} · {m.get('latencia_ms', 0) / 1000:.1f} s · "
          f"{m.get('tokens_entrada', 0)}+{m.get('tokens_salida', 0)} tokens · ${m.get('costo_usd', 0):.4f} · "
          f"modelos {', '.join(m.get('modelos', []))}")


def main(argv: list[str] | None = None) -> int:
    warnings.filterwarnings("ignore")
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(prog="agente", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="comando", required=True)
    sub.add_parser("ingestar", help="indexa data/ (solo lo que cambió)")
    p = sub.add_parser("preguntar")
    p.add_argument("pregunta")
    p.add_argument("--thread")
    p.add_argument("--json", action="store_true")
    sub.add_parser("chat")
    a = sub.add_parser("aprobaciones")
    a.add_argument("--estado", choices=["pendiente", "aprobada", "rechazada"])
    r = sub.add_parser("resolver")
    r.add_argument("solicitud_id")
    r.add_argument("decision", choices=["aprobar", "rechazar"])
    r.add_argument("--aprobador", required=True)
    r.add_argument("--comentario")
    t = sub.add_parser("traza")
    t.add_argument("request_id")
    args = ap.parse_args(argv)

    if args.comando == "ingestar":
        svc = Servicio.desde_settings()
        for x in svc.ingestar():
            extra = f" · {x['error']}" if x.get("error") else ""
            avisos = f" · avisos: {x['advertencias']}" if x.get("advertencias") else ""
            print(f"{x['estado']:<12} {x['doc_id'] or '-':<12} {x['archivo']}{extra}{avisos}")
    elif args.comando == "preguntar":
        _imprimir(_servicio().preguntar(args.pregunta, args.thread), args.json)
    elif args.comando == "chat":
        svc, thread = _servicio(), uuid.uuid4().hex[:8]
        print(f"Conversación {thread}. Escribe 'salir' para terminar.")
        while True:
            try:
                q = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if q.lower() in {"salir", "exit", "quit"}:
                break
            if q:
                _imprimir(svc.preguntar(q, thread), False)
    elif args.comando == "aprobaciones":
        for s in Servicio.desde_settings().solicitudes(args.estado):
            print(f"{s.solicitud_id}  {s.estado:<10} {s.accion} {s.contrato_id}  bloqueantes={s.bloqueantes} "
                  f"resuelta_por={s.resuelta_por}")
    elif args.comando == "resolver":
        try:
            s = Servicio.desde_settings().resolver_solicitud(args.solicitud_id, args.decision, args.aprobador,
                                                              args.comentario)
        except (LookupError, PermissionError, ValueError) as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(f"{s.solicitud_id}: {s.estado} por {s.resuelta_por}")
    elif args.comando == "traza":
        datos = Servicio.desde_settings().traza(args.request_id)
        print(json.dumps(datos, ensure_ascii=False, indent=1) if datos else "Traza no encontrada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
