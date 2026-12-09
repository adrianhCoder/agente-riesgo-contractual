import { useEffect, useState } from "react";

// Rutas por hash (sin dependencias): el mismo index.html sirve todas las pantallas.
//   #/                      chat
//   #/panel                 actividad: costo, tokens y latencia de cada pregunta
//   #/panel/traza/<id>      una pregunta desglosada paso por paso
//   #/panel/aprobaciones    autorización humana
//   #/panel/documentos      políticas y contratos indexados
export type Seccion = "actividad" | "aprobaciones" | "documentos";
export type Ruta = { vista: "chat" } | { vista: "panel"; seccion: Seccion } | { vista: "traza"; id: string };

export function leerRuta(hash: string = window.location.hash): Ruta {
  const partes = hash
    .replace(/^#\/?/, "")
    .split("/")
    .filter(Boolean)
    .map((p) => {
      try {
        return decodeURIComponent(p);
      } catch {
        return p;
      }
    });
  if (partes[0] !== "panel") return { vista: "chat" };
  if (partes[1] === "traza" && partes[2]) return { vista: "traza", id: partes[2] };
  if (partes[1] === "aprobaciones" || partes[1] === "documentos") return { vista: "panel", seccion: partes[1] };
  return { vista: "panel", seccion: "actividad" };
}

export function enlace(r: Ruta): string {
  if (r.vista === "chat") return "#/";
  if (r.vista === "traza") return `#/panel/traza/${encodeURIComponent(r.id)}`;
  return r.seccion === "actividad" ? "#/panel" : `#/panel/${r.seccion}`;
}

export function useRuta(): Ruta {
  const [ruta, setRuta] = useState<Ruta>(() => leerRuta());
  useEffect(() => {
    const alCambiar = () => setRuta(leerRuta());
    window.addEventListener("hashchange", alCambiar);
    return () => window.removeEventListener("hashchange", alCambiar);
  }, []);
  return ruta;
}
