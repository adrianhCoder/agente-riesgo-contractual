import type { DocumentoInfo, RespuestaFinal, ResultadoIngesta, Salud, Solicitud } from "./types";

// Mismo origen: en producción FastAPI sirve este build; en desarrollo Vite redirige /api a :8000.
async function pedir<T>(ruta: string, init?: RequestInit): Promise<T> {
  const r = await fetch(ruta, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!r.ok) {
    let detalle = `${r.status} ${r.statusText}`;
    try {
      const cuerpo = await r.json();
      if (cuerpo?.detail) detalle = typeof cuerpo.detail === "string" ? cuerpo.detail : JSON.stringify(cuerpo.detail);
    } catch {
      /* respuesta sin JSON */
    }
    throw new Error(detalle);
  }
  return r.json() as Promise<T>;
}

export const api = {
  salud: () => pedir<Salud>("/api/salud"),
  preguntar: (pregunta: string, thread_id: string) =>
    pedir<RespuestaFinal>("/api/preguntar", { method: "POST", body: JSON.stringify({ pregunta, thread_id }) }),
  documentos: () => pedir<DocumentoInfo[]>("/api/documentos"),
  agregarDocumento: (tipo: "politica" | "contrato", nombre: string, contenido: string) =>
    pedir<ResultadoIngesta>("/api/documentos", { method: "POST", body: JSON.stringify({ tipo, nombre, contenido }) }),
  reindexar: () => pedir<ResultadoIngesta[]>("/api/reindexar", { method: "POST" }),
  aprobaciones: (estado?: string) => pedir<Solicitud[]>(`/api/aprobaciones${estado ? `?estado=${estado}` : ""}`),
  resolver: (id: string, decision: "aprobar" | "rechazar", aprobador: string, comentario: string) =>
    pedir<Solicitud>(`/api/aprobaciones/${encodeURIComponent(id)}/resolver`, {
      method: "POST",
      body: JSON.stringify({ decision, aprobador, comentario: comentario || null }),
    }),
  traza: (requestId: string) => pedir<Record<string, unknown>>(`/api/trazas/${encodeURIComponent(requestId)}`),
};
