import type { RespuestaFinal } from "./types";

// La conversación vive en el navegador (localStorage) para que sobreviva a cambiar de pantalla
// y a recargar. La memoria del agente vive en el servidor, por thread_id ("hilo").
export interface Turno {
  id: string;
  pregunta: string;
  enviado: number; // Date.now() al enviar
  respuesta?: RespuestaFinal;
  error?: string;
}

const CLAVE = "riesgo.chat.v1";
const MAX_TURNOS = 30;

export const nuevoHilo = () => crypto.randomUUID().replace(/-/g, "").slice(0, 12);

export function cargarChat(): { hilo: string; turnos: Turno[] } {
  try {
    const datos = JSON.parse(localStorage.getItem(CLAVE) ?? "null");
    if (typeof datos?.hilo === "string" && Array.isArray(datos.turnos)) {
      const turnos = (datos.turnos as Turno[]).map((t) =>
        t.respuesta || t.error ? t : { ...t, error: "La página se recargó antes de recibir la respuesta." },
      );
      return { hilo: datos.hilo, turnos };
    }
  } catch {
    /* almacenamiento vacío o dañado: se empieza de cero */
  }
  return { hilo: nuevoHilo(), turnos: [] };
}

export function guardarChat(hilo: string, turnos: Turno[]) {
  try {
    localStorage.setItem(CLAVE, JSON.stringify({ hilo, turnos: turnos.slice(-MAX_TURNOS) }));
  } catch {
    /* sin espacio o modo privado: la conversación sigue en memoria */
  }
}
