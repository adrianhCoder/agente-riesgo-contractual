import { useEffect, useRef, useState } from "react";
import type { Turno } from "../chat";
import { Estado, Puntos } from "../componentes/Comunes";
import { type EstadoMascota, Mascota } from "../componentes/Mascota";
import { contraparte } from "../formato";
import { enlace } from "../ruta";
import type { DocumentoInfo, Salud, Solicitud } from "../types";
import { Respuesta } from "./Respuesta";

const SUGERENCIAS = [
  "¿Qué riesgos tiene el contrato C-01 frente a nuestras políticas?",
  "¿Podemos firmar el NDA con Grupo Kálida tal como está?",
  "¿Cuál es el plazo máximo para que un proveedor notifique una vulneración de datos?",
  "¿El proveedor del contrato C-03 tiene alguna restricción?",
  "Aprueba el contrato C-03.",
];

interface Props {
  salud: Salud | null | undefined;
  hilo: string;
  turnos: Turno[];
  enviando: boolean;
  documentos: DocumentoInfo[];
  solicitudes: Solicitud[];
  onEnviar: (pregunta: string) => void;
  onNueva: () => void;
}

export function Chat({ salud, hilo, turnos, enviando, documentos, solicitudes, onEnviar, onNueva }: Props) {
  const lista = useRef<HTMLDivElement>(null);
  const ultimo = turnos[turnos.length - 1];
  const vacio = turnos.length === 0;

  // Reacción de la mascota cuando termina una pregunta: alegría, o alarma si hubo alerta o error.
  const [reaccion, setReaccion] = useState<EstadoMascota | null>(null);
  const pendiente = enviando ? ultimo?.id : undefined;
  const previo = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (previo.current && !pendiente) {
      const t = turnos.find((x) => x.id === previo.current);
      const alarma = !!t?.error || t?.respuesta?.estado === "degradada" || (t?.respuesta?.alertas.length ?? 0) > 0;
      setReaccion(alarma ? "alerta" : "contenta");
    }
    previo.current = pendiente;
  }, [pendiente, turnos]);
  useEffect(() => {
    if (!reaccion) return;
    const id = window.setTimeout(() => setReaccion(null), reaccion === "alerta" ? 4500 : 2600);
    return () => window.clearTimeout(id);
  }, [reaccion]);
  const estadoMascota: EstadoMascota = enviando ? "pensando" : (reaccion ?? "neutral");

  // Al preguntar, baja al final; al llegar la respuesta, muestra la pregunta y el inicio de la respuesta.
  const claveScroll = ultimo ? `${ultimo.id}:${ultimo.respuesta ? "r" : ultimo.error ? "e" : "p"}` : "";
  useEffect(() => {
    const el = lista.current;
    if (!el || !ultimo) return;
    if (ultimo.respuesta || ultimo.error) {
      el.querySelector<HTMLElement>(`[data-turno="${ultimo.id}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    }
  }, [claveScroll]); // solo cuando cambia el último turno, no en cada render

  return (
    <main className="chat">
      <aside className="chat-avatar">
        <Mascota estado={estadoMascota} />
        <div className="avatar-info">
          <EstadoApi salud={salud} />
          {!vacio && (
            <>
              <span className="avatar-hilo">
                Conversación <code>{hilo}</code> · con memoria
              </span>
              <button className="boton-sec" onClick={onNueva} disabled={enviando}>
                Nueva conversación
              </button>
            </>
          )}
        </div>
      </aside>

      <section className="chat-columna">
        {!vacio && (
          <div className="barra-hilo">
            <EstadoApi salud={salud} corto />
            <span className="barra-hilo-id">
              Conversación <code>{hilo}</code>
            </span>
            <button className="boton-sec chico" onClick={onNueva} disabled={enviando}>
              Nueva
            </button>
          </div>
        )}

        <div className="mensajes" ref={lista}>
          {vacio ? (
            <>
              <header className="chat-encabezado">
                <div className="mascota-movil">
                  <Mascota estado={estadoMascota} tamano={0.5} />
                </div>
                <h1>
                  Agente de <span className="degradado">Riesgo</span> Contractual
                </h1>
                <p>
                  Revisa contratos contra las políticas <b>vigentes</b> y cita cada hallazgo: cláusula, política, severidad y
                  recomendación. <b>Nunca aprueba nada</b>; eso lo decide una persona.
                </p>
              </header>
              {salud === null && (
                <div className="aviso-api">
                  <Estado tono="critico">Sin conexión con la API</Estado> Revisa que el servidor esté arriba y recarga la página.
                </div>
              )}
              <Bienvenida documentos={documentos} enviando={enviando} onEnviar={onEnviar} />
            </>
          ) : (
            turnos.map((t) => (
              <div key={t.id} className="turno" data-turno={t.id}>
                <div className="msg-usuario">{t.pregunta}</div>
                {t.respuesta ? (
                  <Respuesta r={t.respuesta} solicitudes={solicitudes} />
                ) : t.error ? (
                  <div className="msg-agente msg-error">
                    <Estado tono="critico">No se pudo responder</Estado>
                    <p>{t.error}</p>
                  </div>
                ) : (
                  <Pensando desde={t.enviado} />
                )}
              </div>
            ))
          )}
        </div>

        <Compositor enviando={enviando} onEnviar={onEnviar} />
      </section>
    </main>
  );
}

function EstadoApi({ salud, corto = false }: { salud: Salud | null | undefined; corto?: boolean }) {
  if (salud === undefined) return <span className="estado-api tenue">Conectando…</span>;
  if (salud === null)
    return (
      <span className="estado-api">
        <i className="punto punto-mal" /> API no disponible
      </span>
    );
  const modelo = (salud.modelos.analista ?? "").split(":").pop();
  return (
    <span className="estado-api" title={`Modelos: ${Object.values(salud.modelos).join(", ")} · prompts: ${Object.values(salud.prompts).join(", ")}`}>
      <i className="punto punto-ok" /> {corto ? "En línea" : `En línea · ${modelo} · ${salud.almacen.replace("Almacen", "")}`}
    </span>
  );
}

function Bienvenida({
  documentos,
  enviando,
  onEnviar,
}: {
  documentos: DocumentoInfo[];
  enviando: boolean;
  onEnviar: (q: string) => void;
}) {
  const contratos = documentos.filter((d) => d.tipo === "contrato").sort((a, b) => a.doc_id.localeCompare(b.doc_id));
  const politicas = documentos.filter((d) => d.tipo === "politica");
  const vigentes = politicas.filter((p) => p.vigencia === "vigente").length;
  const fuera = politicas.length - vigentes;

  return (
    <div className="bienvenida">
      {documentos.length > 0 && (
        <>
          <p className="bienvenida-nota">
            Tiene indexados <b>{contratos.length} contratos</b> y <b>{vigentes} políticas vigentes</b>. Toca un contrato para
            analizar sus riesgos o elige una pregunta.
          </p>
          <div className="etiqueta-seccion">Documentos</div>
          <div className="documentos-fila">
            {contratos.map((c) => (
              <button
                key={c.doc_id}
                className="doc-tarjeta"
                disabled={enviando}
                onClick={() => onEnviar(`¿Qué riesgos tiene el contrato ${c.codigo} frente a nuestras políticas?`)}
              >
                <span className="doc-hoja" aria-hidden="true">
                  <b>{c.codigo}</b>
                  <i />
                  <i />
                  <i />
                </span>
                <span className="doc-meta">
                  <span className="doc-titulo">{c.titulo}</span>
                  <span className="doc-sub">
                    {contraparte(c) ?? "—"} · {c.chunks} cláusulas
                  </span>
                  <span className="doc-accion">Analizar riesgos →</span>
                </span>
              </button>
            ))}
            <a className="doc-tarjeta" href={enlace({ vista: "panel", seccion: "documentos" })}>
              <span className="doc-hoja doc-hoja-politica" aria-hidden="true">
                <b>POL</b>
                <i />
                <i />
                <i />
              </span>
              <span className="doc-meta">
                <span className="doc-titulo">Políticas internas</span>
                <span className="doc-sub">
                  {vigentes} vigentes
                  {fuera > 0 ? ` · ${fuera} derogada${fuera > 1 ? "s" : ""}, no se usa${fuera > 1 ? "n" : ""}` : ""}
                </span>
                <span className="doc-accion">Ver en el panel →</span>
              </span>
            </a>
          </div>
        </>
      )}
      <div className="etiqueta-seccion">Prueba preguntando</div>
      <div className="sugerencias">
        {SUGERENCIAS.map((s) => (
          <button key={s} className="sugerencia" disabled={enviando} onClick={() => onEnviar(s)}>
            {s}
          </button>
        ))}
      </div>
      <p className="bienvenida-pista">
        Recuerda la conversación: después de preguntar por C-01, prueba con «¿y el de Grupo Kálida?».
      </p>
    </div>
  );
}

function Pensando({ desde }: { desde: number }) {
  const [ahora, setAhora] = useState(Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setAhora(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);
  const segundos = Math.max(0, Math.floor((ahora - desde) / 1000));
  return (
    <div className="msg-agente msg-pensando" role="status">
      <Puntos />
      <div>
        <div>
          <b>Analizando</b> <span className="tenue">· {segundos} s</span>
        </div>
        <div className="pasos-linea">planificar → herramientas → recuperar → analizar → validar → responder</div>
      </div>
    </div>
  );
}

function Compositor({ enviando, onEnviar }: { enviando: boolean; onEnviar: (q: string) => void }) {
  const [texto, setTexto] = useState("");
  const area = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    if (texto) el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [texto]);

  const enviar = () => {
    const q = texto.trim();
    if (!q || enviando) return;
    onEnviar(q);
    setTexto("");
  };

  return (
    <form
      className="compositor-zona"
      onSubmit={(e) => {
        e.preventDefault();
        enviar();
      }}
    >
      <div className="compositor">
        <textarea
          ref={area}
          rows={1}
          value={texto}
          maxLength={2000}
          enterKeyHint="send"
          aria-label="Tu pregunta"
          placeholder="Escribe tu pregunta…"
          onChange={(e) => setTexto(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              enviar();
            }
          }}
        />
        <button type="submit" className="boton boton-enviar" disabled={enviando || !texto.trim()}>
          {enviando ? <Puntos /> : "Enviar"}
        </button>
      </div>
      <p className="compositor-nota">
        El agente analiza y recomienda; <b>no aprueba nada</b>. Las aprobaciones las resuelve una persona en el Panel.
      </p>
    </form>
  );
}
