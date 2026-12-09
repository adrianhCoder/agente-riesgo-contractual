import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { cargarChat, guardarChat, nuevoHilo, type Turno } from "./chat";
import { IconoChat, IconoPanel } from "./componentes/Comunes";
import { Logo } from "./componentes/Logo";
import { type Ruta, useRuta } from "./ruta";
import type { DocumentoInfo, Salud, Solicitud } from "./types";
import { Chat } from "./vistas/Chat";
import { Panel } from "./vistas/Panel";

// Dos pantallas en la misma página: el chat (#/) y el panel con todo desglosado (#/panel…).
// La conversación, las solicitudes y los documentos viven aquí para sobrevivir al cambio de pantalla.
export default function App() {
  const ruta = useRuta();
  const [salud, setSalud] = useState<Salud | null | undefined>(undefined);
  const [documentos, setDocumentos] = useState<DocumentoInfo[]>([]);
  const [solicitudes, setSolicitudes] = useState<Solicitud[]>([]);
  const [chat, setChat] = useState(cargarChat);
  const { hilo, turnos } = chat;
  const enviando = turnos.some((t) => !t.respuesta && !t.error);

  const refrescarSolicitudes = useCallback(() => {
    api.aprobaciones().then(setSolicitudes).catch(() => undefined);
  }, []);
  const refrescarDocumentos = useCallback(() => {
    api.documentos().then(setDocumentos).catch(() => undefined);
  }, []);

  useEffect(() => {
    api.salud().then(setSalud).catch(() => setSalud(null));
    refrescarSolicitudes();
    refrescarDocumentos();
  }, [refrescarSolicitudes, refrescarDocumentos]);

  useEffect(() => guardarChat(hilo, turnos), [hilo, turnos]);

  const actualizarTurno = (id: string, cambio: Partial<Turno>) =>
    setChat((c) => ({ ...c, turnos: c.turnos.map((t) => (t.id === id ? { ...t, ...cambio } : t)) }));

  async function enviar(pregunta: string) {
    const q = pregunta.trim();
    if (!q || enviando) return;
    const id = crypto.randomUUID();
    setChat((c) => ({ ...c, turnos: [...c.turnos, { id, pregunta: q, enviado: Date.now() }] }));
    try {
      const r = await api.preguntar(q, hilo);
      actualizarTurno(id, { respuesta: r });
      if (r.solicitudes.length) refrescarSolicitudes();
    } catch (e) {
      actualizarTurno(id, { error: (e as Error).message });
    }
  }

  const pendientes = solicitudes.filter((s) => s.estado === "pendiente").length;

  return (
    <div className="app">
      <BarraSuperior ruta={ruta} pendientes={pendientes} pensando={enviando} />
      {ruta.vista === "chat" ? (
        <Chat
          salud={salud}
          hilo={hilo}
          turnos={turnos}
          enviando={enviando}
          documentos={documentos}
          solicitudes={solicitudes}
          onEnviar={enviar}
          onNueva={() => setChat({ hilo: nuevoHilo(), turnos: [] })}
        />
      ) : (
        <Panel
          ruta={ruta}
          hilo={hilo}
          turnos={turnos}
          solicitudes={solicitudes}
          documentos={documentos}
          onSolicitudes={refrescarSolicitudes}
          onDocumentos={refrescarDocumentos}
        />
      )}
    </div>
  );
}

function BarraSuperior({ ruta, pendientes, pensando }: { ruta: Ruta; pendientes: number; pensando: boolean }) {
  const enChat = ruta.vista === "chat";
  return (
    <header className="barra">
      <a className="marca" href="#/" aria-label="Agente de Riesgo Contractual: ir al chat">
        <Logo tamano={30} pensando={pensando} />
        <span className="marca-texto">Riesgo Contractual</span>
        <small>POC</small>
      </a>
      <nav className="nav" aria-label="Pantallas">
        <a href="#/" aria-current={enChat ? "page" : undefined}>
          <IconoChat />
          Chat
        </a>
        <a href="#/panel" aria-current={enChat ? undefined : "page"}>
          <IconoPanel />
          Panel
          {pendientes > 0 && (
            <span className="insignia" title={`${pendientes} aprobación(es) pendiente(s)`}>
              {pendientes}
              <span className="solo-lector"> aprobaciones pendientes</span>
            </span>
          )}
        </a>
      </nav>
    </header>
  );
}
