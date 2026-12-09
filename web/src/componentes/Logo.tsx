import { useId } from "react";

// La mascota en miniatura: el mismo rombo con cara, en el degradado de la marca.
// public/favicon.svg es una copia estática de este dibujo.
export function Logo({ tamano = 28, pensando = false }: { tamano?: number; pensando?: boolean }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg
      className={`logo ${pensando ? "logo-pensando" : ""}`}
      width={tamano}
      height={tamano}
      viewBox="0 0 32 32"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id={`g${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#6366f1" />
          <stop offset="0.55" stopColor="#a855f7" />
          <stop offset="1" stopColor="#ec4899" />
        </linearGradient>
      </defs>
      <g transform="translate(16 16) scale(1 1.12) rotate(45)">
        <rect x="-10" y="-10" width="20" height="20" rx="5.2" fill={`url(#g${id})`} />
      </g>
      <rect x="11.7" y="12.4" width="2.6" height="4.3" rx="1.3" fill="#fff" />
      <rect x="17.7" y="12.4" width="2.6" height="4.3" rx="1.3" fill="#fff" />
      <path d="M13.9 19.5q2.1 1.8 4.2 0" stroke="#fff" strokeWidth="1.5" strokeLinecap="round" fill="none" />
    </svg>
  );
}
