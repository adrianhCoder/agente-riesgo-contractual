import type { DocumentoInfo, Metricas } from "./types";

const numero = (min: number, max = min) =>
  new Intl.NumberFormat("es-MX", { minimumFractionDigits: min, maximumFractionDigits: max });
const entero = numero(0);

export const fmtEntero = (n?: number | null) => (n == null ? "—" : entero.format(n));

export const fmtSegundos = (ms?: number | null, decimales = 1) =>
  ms == null ? "—" : `${numero(decimales).format(ms / 1000)} s`;

/** Milisegundos si es menos de un segundo; si no, segundos. */
export const fmtDuracion = (ms?: number | null) =>
  ms == null ? "—" : ms < 1000 ? `${entero.format(Math.round(ms))} ms` : fmtSegundos(ms);

/** Dólares con los decimales que hacen falta para que un costo de centavos no se lea como cero. */
export function fmtUsd(x?: number | null, decimales?: number) {
  if (x == null) return "—";
  const d = decimales ?? (x === 0 ? 2 : x < 0.01 ? 4 : x < 1 ? 3 : 2);
  return `US$${numero(d).format(x)}`;
}

export const fmtPorcentaje = (x?: number | null) => (x == null ? "—" : `${Math.round(x * 100)} %`);

export function fmtFecha(iso?: string | null) {
  if (!iso) return "—";
  const f = new Date(iso);
  return Number.isNaN(f.getTime()) ? iso : f.toLocaleString("es-MX", { dateStyle: "medium", timeStyle: "short" });
}

const relativo = new Intl.RelativeTimeFormat("es", { numeric: "auto" });
export function fmtRelativa(iso?: string | null) {
  if (!iso) return "—";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return iso;
  const s = Math.round((t - Date.now()) / 1000);
  const abs = Math.abs(s);
  if (abs < 45) return "hace un momento";
  if (abs < 3600) return relativo.format(Math.round(s / 60), "minute");
  if (abs < 86400) return relativo.format(Math.round(s / 3600), "hour");
  if (abs < 86400 * 30) return relativo.format(Math.round(s / 86400), "day");
  return fmtFecha(iso);
}

export const tokensTotales = (m?: Metricas | null) => (m?.tokens_entrada ?? 0) + (m?.tokens_salida ?? 0);

const TIPOS: Record<string, string> = {
  analizar_contrato: "Análisis de contrato",
  consulta_politica: "Consulta de política",
  consulta_proveedor: "Consulta de proveedor",
  aprobar_contrato: "Solicitud de aprobación",
  fuera_de_alcance: "Fuera de alcance",
};
export const nombreTipo = (t?: string | null) => (t ? (TIPOS[t] ?? t.replace(/_/g, " ")) : "—");

export const capitalizar = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/** Percentil por rango más cercano (p entre 0 y 1). */
export function percentil(valores: number[], p: number): number | null {
  if (!valores.length) return null;
  const orden = [...valores].sort((a, b) => a - b);
  return orden[Math.min(orden.length - 1, Math.max(0, Math.ceil(p * orden.length) - 1))];
}

/** "Legalario … y Nubecasa Hosting, S.A. de C.V. …" → "Nubecasa Hosting" */
export function contraparte(d: DocumentoInfo): string | null {
  const partes = d.metadata?.["partes"];
  if (typeof partes !== "string") return null;
  const m = partes.match(/\by\s+([^,("]+?)\s*(?:,|\(|$)/);
  return m ? m[1].trim() : null;
}

export function rfcs(d: DocumentoInfo): string[] {
  const r = d.metadata?.["rfcs"];
  return Array.isArray(r) ? r.map(String) : [];
}

/** "C-03#partes" → "C-03 · Partes"; "C-01#8" → "C-01 · Cláusula 8"; "pregunta" → "Pregunta del usuario" */
export function nombreConsulta(c: string) {
  if (c === "pregunta") return "Pregunta del usuario";
  if (c.startsWith("herramienta:")) return `Resultado de ${c.slice("herramienta:".length)}`;
  const [doc, seccion] = c.split("#");
  if (!seccion) return c;
  return `${doc} · ${seccion === "partes" ? "Partes" : `Cláusula ${seccion}`}`;
}
