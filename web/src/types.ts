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

// --------------------------------------------------------------------------- trazas (GET /api/trazas…)
export interface ResumenTraza {
  request_id: string;
  thread_id: string;
  fecha: string;
  pregunta: string;
  tipo: string | null;
  contratos: string[];
  totales: Metricas;
  alertas: number;
  errores: number;
}

export interface PasoTraza {
  nodo: string;
  duracion_ms?: number;
  [dato: string]: unknown;
}

export interface LlamadaModelo {
  nodo: string;
  modelo: string;
  proveedor?: string;
  respaldo?: boolean;
  tokens_entrada?: number;
  tokens_salida?: number;
  costo_usd?: number;
  ok?: boolean;
  latencia_ms?: number;
  error?: string | null;
}

export interface ResultadoBusqueda {
  chunk_id: string;
  score_rrf?: number | null;
  similitud?: number | null;
  rank_vector?: number | null;
  score_texto?: number | null;
  rank_texto?: number | null;
}

export interface ConsultaBusqueda {
  consulta: string;
  texto?: string;
  resultados: ResultadoBusqueda[];
}

export interface PiezaContexto {
  id: string;
  tipo: string;
  tokens: number;
  score?: number | null;
  motivo?: string;
}

export interface ContextoTraza {
  presupuesto_tokens?: number;
  tokens_estimados?: number;
  incluidas?: PiezaContexto[];
  excluidas?: PiezaContexto[];
  excluidas_por_vigencia?: { doc_id: string; motivo: string }[];
}

export interface ValidacionTraza {
  propuestos?: number;
  validos?: number;
  rechazados?: { item: string; motivo: string }[];
  correcciones?: string[];
  tasa_verificable?: number | null;
  propuesta?: {
    hallazgos?: string[];
    aprobaciones?: string[];
    citas_politica?: string[];
    observaciones?: string[];
  };
}

export interface PlanTraza {
  tipo?: string;
  contrato_ids?: string[];
  consulta?: string;
  llamadas?: { herramienta: string; argumentos: Record<string, unknown>; origen: string }[];
  origen?: string;
  notas?: string[];
}

export interface Traza {
  request_id: string;
  thread_id: string;
  fecha: string;
  pregunta: string;
  plan?: PlanTraza | null;
  prompts?: Record<string, string>;
  pasos?: PasoTraza[];
  recuperacion?: ConsultaBusqueda[];
  contexto?: ContextoTraza | null;
  herramientas?: LlamadaHerramienta[];
  llm?: LlamadaModelo[];
  embeddings?: { modelo?: string; tokens_estimados?: number; costo_usd?: number } | null;
  validacion?: ValidacionTraza[];
  alertas?: AlertaSeguridad[];
  errores?: string[];
  totales?: Metricas;
}
