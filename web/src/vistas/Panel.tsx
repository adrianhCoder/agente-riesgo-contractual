import type { Turno } from "../chat";
import { enlace, type Ruta, type Seccion } from "../ruta";
import type { DocumentoInfo, Solicitud } from "../types";
import { Actividad } from "./Actividad";
import { Aprobaciones } from "./Aprobaciones";
import { DetalleTraza } from "./DetalleTraza";
import { Documentos } from "./Documentos";

interface Props {
  ruta: Exclude<Ruta, { vista: "chat" }>;
  hilo: string;
  turnos: Turno[];
  solicitudes: Solicitud[];
  documentos: DocumentoInfo[];
  onSolicitudes: () => void;
  onDocumentos: () => void;
}

export function Panel({ ruta, hilo, turnos, solicitudes, documentos, onSolicitudes, onDocumentos }: Props) {
  const seccion: Seccion = ruta.vista === "traza" ? "actividad" : ruta.seccion;
  const pendientes = solicitudes.filter((s) => s.estado === "pendiente").length;
  const pestanas: { clave: Seccion; etiqueta: string; cuenta?: number; aviso?: boolean }[] = [
    { clave: "actividad", etiqueta: "Actividad" },
    { clave: "aprobaciones", etiqueta: "Aprobaciones", cuenta: pendientes, aviso: pendientes > 0 },
    { clave: "documentos", etiqueta: "Documentos", cuenta: documentos.length },
  ];

  return (
    // la clave reinicia el desplazamiento al cambiar de pantalla
    <main className="panel" key={enlace(ruta)}>
      <div className="panel-contenido">
        <header className="panel-cabecera">
          <div>
            <h1>
              <span className="degradado">Panel</span> del agente
            </h1>
            <p>Todo desglosado: costo, tokens y latencia de cada pregunta, sus pasos, fuentes y decisiones.</p>
          </div>
          <nav className="pestanas" aria-label="Secciones del panel">
            {pestanas.map((p) => (
              <a key={p.clave} href={enlace({ vista: "panel", seccion: p.clave })} aria-current={p.clave === seccion ? "page" : undefined}>
                {p.etiqueta}
                {p.cuenta ? <span className={`cuenta ${p.aviso ? "cuenta-aviso" : ""}`}>{p.cuenta}</span> : null}
              </a>
            ))}
          </nav>
        </header>

        {ruta.vista === "traza" ? (
          <DetalleTraza id={ruta.id} />
        ) : seccion === "actividad" ? (
          <Actividad hilo={hilo} conversacionConTurnos={turnos.length > 0} />
        ) : seccion === "aprobaciones" ? (
          <Aprobaciones solicitudes={solicitudes} onCambio={onSolicitudes} />
        ) : (
          <Documentos documentos={documentos} onCambio={onDocumentos} />
        )}
      </div>
    </main>
  );
}
