import type { ReactNode } from "react";
import type { Severidad as NivelSeveridad } from "../types";

// Los colores de estado nunca van solos: siempre ícono + texto.
export type Tono = "bien" | "aviso" | "critico" | "neutro" | "info";

export function IconoEstado({ tono, tamano = 14 }: { tono: Tono; tamano?: number }) {
  const comun = { width: tamano, height: tamano, viewBox: "0 0 16 16", "aria-hidden": true, focusable: false } as const;
  switch (tono) {
    case "bien":
      return (
        <svg {...comun}>
          <circle cx="8" cy="8" r="7" fill="currentColor" />
          <path d="M4.9 8.2l2.1 2.1 4.2-4.5" stroke="#fff" strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      );
    case "aviso":
      return (
        <svg {...comun}>
          <path d="M8 1.6c.4 0 .8.2 1 .6l6 10.7c.4.8-.1 1.7-1 1.7H2c-.9 0-1.4-.9-1-1.7L7 2.2c.2-.4.6-.6 1-.6z" fill="currentColor" />
          <path d="M8 5.6v3.8" stroke="#1f2233" strokeWidth="1.7" strokeLinecap="round" />
          <circle cx="8" cy="11.7" r="1" fill="#1f2233" />
        </svg>
      );
    case "critico":
      return (
        <svg {...comun}>
          <path d="M5.1 1h5.8L15 5.1v5.8L10.9 15H5.1L1 10.9V5.1z" fill="currentColor" />
          <path d="M5.7 5.7l4.6 4.6M10.3 5.7l-4.6 4.6" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      );
    case "info":
      return (
        <svg {...comun}>
          <circle cx="8" cy="8" r="7" fill="currentColor" />
          <path d="M8 7.2v4.2" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />
          <circle cx="8" cy="4.8" r="1.05" fill="#fff" />
        </svg>
      );
    default:
      return (
        <svg {...comun}>
          <circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" strokeWidth="1.8" />
          <path d="M5 8h6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      );
  }
}

export function Estado({ tono, children, titulo }: { tono: Tono; children: ReactNode; titulo?: string }) {
  return (
    <span className={`estado tono-${tono}`} title={titulo}>
      <IconoEstado tono={tono} />
      {children}
    </span>
  );
}

const ETIQUETA_SEVERIDAD: Record<NivelSeveridad, string> = { alta: "Alta", media: "Media", baja: "Baja" };
const BARRAS: Record<NivelSeveridad, number> = { alta: 3, media: 2, baja: 1 };

/** Severidad con un ícono de 3 barras (3 = alta), legible sin color. */
export function IconoSeveridad({ nivel }: { nivel: NivelSeveridad }) {
  const llenas = BARRAS[nivel] ?? 0;
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true" focusable="false" className="icono-severidad">
      {[0, 1, 2].map((i) => (
        <rect key={i} x={1 + i * 4.5} y={9 - i * 3.5} width="3.2" height={4 + i * 3.5} rx="1" className={i < llenas ? "lleno" : "vacio"} />
      ))}
    </svg>
  );
}

export function Severidad({ nivel }: { nivel: NivelSeveridad }) {
  return (
    <span className={`severidad sev-${nivel}`}>
      <IconoSeveridad nivel={nivel} />
      {ETIQUETA_SEVERIDAD[nivel] ?? nivel}
    </span>
  );
}

export function Seccion({ titulo, extra, children }: { titulo: string; extra?: ReactNode; children: ReactNode }) {
  return (
    <section className="resp-seccion">
      <header className="resp-seccion-cabecera">
        <h3>{titulo}</h3>
        {extra}
      </header>
      {children}
    </section>
  );
}

/** Mosaico de cifra: etiqueta en minúsculas normales, valor en seminegrita, nota opcional. */
export function Kpi({ etiqueta, valor, nota }: { etiqueta: string; valor: ReactNode; nota?: ReactNode }) {
  return (
    <div className="kpi">
      <div className="kpi-etiqueta">{etiqueta}</div>
      <div className="kpi-valor">{valor}</div>
      {nota && <div className="kpi-nota">{nota}</div>}
    </div>
  );
}

export const pct = (x: number) => `${Math.max(0, Math.min(1, x)) * 100}%`;

export function Puntos() {
  return (
    <span className="puntos" aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}

export function IconoChat() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path
        d="M3 2.5h10a1.5 1.5 0 0 1 1.5 1.5v6A1.5 1.5 0 0 1 13 11.5H7.2L4 14v-2.5H3A1.5 1.5 0 0 1 1.5 10V4A1.5 1.5 0 0 1 3 2.5z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function IconoPanel() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path d="M2.5 13.5h11" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <rect x="3" y="8" width="2.4" height="4" rx="0.8" fill="currentColor" />
      <rect x="6.8" y="4.5" width="2.4" height="7.5" rx="0.8" fill="currentColor" />
      <rect x="10.6" y="2.5" width="2.4" height="9.5" rx="0.8" fill="currentColor" />
    </svg>
  );
}
