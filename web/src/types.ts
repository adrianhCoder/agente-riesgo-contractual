// Espejo de app/esquemas.py (RespuestaFinal y afines).
export type Severidad = "alta" | "media" | "baja";

export interface Hallazgo {
  contrato_id: string;
  clausula: string;
  cita_contrato: string;
  politica_id: string;
  numeral: string;
  version: number;
  cita_politica: string;
  severidad: Severidad;
  explicacion: string;
  recomendacion: string;
}

export interface AprobacionRequerida {
  contrato_id: string;
  politica_id: string;
  numeral: string;
  cita_politica: string;
  aprobador: string;
  motivo: string;
}

export interface CitaPolitica {
  politica_id: string;
  numeral: string;
  version: number;
  cita: string;
}

export interface AlertaSeguridad {
  tipo: "inyeccion_prompt" | "accion_bloqueada";
  contrato_id: string | null;
  seccion: string | null;
  detalle: string;
  fragmento: string;
}

export interface Solicitud {
  solicitud_id: string;
  accion: string;
  contrato_id: string | null;
  argumentos: Record<string, unknown>;
  estado: "pendiente" | "aprobada" | "rechazada";
  solicitada_por: string;
  pregunta_origen: string;
  motivo: string;
  bloqueantes: string[];
  aprobaciones_requeridas: string[];
  creada: string;
  request_id: string | null;
  resuelta_por: string | null;
  resuelta: string | null;
  comentario: string | null;
}

export interface Fuente {
  chunk_id: string;
  tipo: string;
  codigo: string;
  version: number | null;
  seccion: string;
  titulo: string | null;
  citada: boolean;
  score: number | null;
}

export interface LlamadaHerramienta {
  herramienta: string;
  argumentos: Record<string, unknown>;
  origen: string;
  estado: string;
  resultado: Record<string, unknown> | null;
  error: string | null;
  duracion_ms: number;
}

export interface Metricas {
  latencia_ms?: number;
  tokens_entrada?: number;
  tokens_salida?: number;
  costo_usd?: number;
  llamadas_llm?: number;
  modelos?: string[];
  uso_respaldo?: boolean;
}

export interface RespuestaFinal {
  request_id: string;
  thread_id: string;
  pregunta: string;
  tipo: string;
  contratos: string[];
  respuesta: string;
  hallazgos: Hallazgo[];
  aprobaciones_requeridas: AprobacionRequerida[];
  citas_politica: CitaPolitica[];
  observaciones: string[];
  alertas: AlertaSeguridad[];
  herramientas: LlamadaHerramienta[];
  solicitudes: Solicitud[];
  fuentes: Fuente[];
  estado: "completa" | "degradada";
  error: string | null;
  metricas: Metricas;
  markdown: string;
}

export interface DocumentoInfo {
  doc_id: string;
  tipo: "politica" | "contrato";
  codigo: string;
  titulo: string;
  version: number | null;
  vigente_desde: string | null;
  estado: string;
  severidad: Severidad | null;
  metadata: Record<string, unknown>;
  archivo: string;
  sha256: string;
  chunks: number;
  vigencia?: string;
}

export interface ResultadoIngesta {
  archivo: string;
  estado: string;
  doc_id: string | null;
  chunks: number;
  advertencias: string[];
  error: string | null;
}

export interface Salud {
  ok: boolean;
  almacen: string;
  embeddings: string;
  modelos: Record<string, string>;
  prompts: Record<string, string>;
  herramientas: string[];
}
