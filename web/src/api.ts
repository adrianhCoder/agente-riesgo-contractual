import type { DocumentoInfo, RespuestaFinal, ResultadoIngesta, ResumenTraza, Salud, Solicitud, Traza } from "./types";

// Mismo origen: en producción FastAPI sirve este build; en desarrollo Vite redirige /api a :8000.
// Si la app pide contraseña (ACCESO_CLAVE), el navegador reenvía la que ya se escribió.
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

const consulta = (params: Record<string, string | number | undefined>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
};

export const api = {
  salud: () => pedir<Salud>("/api/salud"),
  preguntar: (pregunta: string, thread_id: string) =>
    pedir<RespuestaFinal>("/api/preguntar", { method: "POST", body: JSON.stringify({ pregunta, thread_id }) }),
  documentos: () => pedir<DocumentoInfo[]>("/api/documentos"),
  agregarDocumento: (tipo: "politica" | "contrato", nombre: string, contenido: string) =>
    pedir<ResultadoIngesta>("/api/documentos", { method: "POST", body: JSON.stringify({ tipo, nombre, contenido }) }),
  reindexar: () => pedir<ResultadoIngesta[]>("/api/reindexar", { method: "POST" }),
  aprobaciones: (estado?: string) => pedir<Solicitud[]>(`/api/aprobaciones${consulta({ estado })}`),
  resolver: (id: string, decision: "aprobar" | "rechazar", aprobador: string, comentario: string) =>
    pedir<Solicitud>(`/api/aprobaciones/${encodeURIComponent(id)}/resolver`, {
      method: "POST",
      body: JSON.stringify({ decision, aprobador, comentario: comentario || null }),
    }),
  trazas: (limite = 200, thread_id?: string) => pedir<ResumenTraza[]>(`/api/trazas${consulta({ limite, thread_id })}`),
  traza: (requestId: string) => pedir<Traza>(`/api/trazas/${encodeURIComponent(requestId)}`),
};
