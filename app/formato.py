"""Respuesta final en Markdown (CLI, API y web la muestran igual)."""

from __future__ import annotations

from app.esquemas import RespuestaFinal

ORDEN_SEVERIDAD = {"alta": 0, "media": 1, "baja": 2}


def etiqueta_seccion(seccion: str) -> str:
    return "Partes" if seccion == "partes" else f"Cláusula {seccion}"


def markdown(r: RespuestaFinal) -> str:
    out: list[str] = []
    if r.estado == "degradada":
        out.append(f"> **Respuesta degradada**: {r.error or 'el modelo no respondió'}.\n")
    out.append(r.respuesta.strip())

    if r.hallazgos:
        out.append("\n### Hallazgos")
        for i, h in enumerate(r.hallazgos, 1):
            out.append(
                f"\n**{i}. {h.contrato_id} · {etiqueta_seccion(h.clausula)} → {h.politica_id} v{h.version} "
                f"numeral {h.numeral}** · severidad **{h.severidad}**\n"
                f"- Contrato: «{h.cita_contrato}»\n"
                f"- Política: «{h.cita_politica}»\n"
                f"- Por qué: {h.explicacion}\n"
                f"- Recomendación: {h.recomendacion}"
            )
    elif r.tipo in {"analizar_contrato", "aprobar_contrato", "consulta_proveedor"} and r.estado == "completa":
        out.append("\nNo se encontraron incumplimientos verificables de las políticas vigentes.")

    if r.aprobaciones_requeridas:
        out.append("\n### Aprobaciones requeridas antes de firmar")
        for a in r.aprobaciones_requeridas:
            out.append(f"- {a.contrato_id}: {a.aprobador} ({a.politica_id} numeral {a.numeral}). {a.motivo}")

    if r.citas_politica:
        out.append("\n### Fundamento")
        for c in r.citas_politica:
            out.append(f"- {c.politica_id} v{c.version}, numeral {c.numeral}: «{c.cita}»")

    if r.observaciones:
        out.append("\n### Observaciones (sin cláusula que citar)")
        out.extend(f"- {o}" for o in r.observaciones)

    if r.alertas:
        out.append("\n### Alertas de seguridad")
        for a in r.alertas:
            lugar = f"{a.contrato_id} · {etiqueta_seccion(a.seccion)}: " if a.contrato_id and a.seccion else ""
            out.append(f"- {lugar}{a.detalle}")

    if r.solicitudes:
        out.append("\n### Solicitudes de autorización humana")
        for s in r.solicitudes:
            out.append(f"- `{s.solicitud_id}` · {s.accion} {s.contrato_id or ''} · estado **{s.estado}**. "
                       "Ningún contrato se aprobó automáticamente.")

    herramientas = [h for h in r.herramientas if h.get("herramienta") == "consultar_proveedor"]
    if herramientas:
        out.append("\n### Padrón de proveedores")
        for h in herramientas:
            res = h.get("resultado") or {}
            if h.get("estado") != "ok":
                out.append(f"- {h['argumentos'].get('rfc')}: consulta fallida ({h.get('estado')}: {h.get('error')})")
            elif res.get("encontrado"):
                motivo = f" — {res['motivo']}" if res.get("motivo") else ""
                out.append(f"- {res.get('razon_social')} ({res.get('rfc')}): **{res.get('estatus')}**{motivo}")
            else:
                out.append(f"- {res.get('rfc')}: no registrado en el padrón")

    citadas = [f for f in r.fuentes if f.citada]
    if r.fuentes:
        out.append("\n### Fuentes")
        lista = citadas or r.fuentes[:8]
        partes = []
        for f in lista:
            if f.tipo == "politica":
                partes.append(f"{f.codigo} v{f.version} §{f.seccion}")
            else:
                partes.append(f"{f.codigo} {etiqueta_seccion(f.seccion).lower()}")
        extra = len(r.fuentes) - len(lista)
        out.append(", ".join(partes) + (f" (+{extra} en contexto, sin citar)" if extra > 0 else ""))
    return "\n".join(out).strip()
