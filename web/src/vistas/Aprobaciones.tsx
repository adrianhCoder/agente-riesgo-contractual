import { useEffect, useState } from "react";
import { api } from "../api";
import { Estado } from "../componentes/Comunes";
import { capitalizar, fmtFecha, fmtRelativa } from "../formato";
import { enlace } from "../ruta";
import type { Solicitud } from "../types";
import { tonoSolicitud } from "./Respuesta";

const CLAVE_APROBADOR = "riesgo.aprobador";

export function Aprobaciones({ solicitudes, onCambio }: { solicitudes: Solicitud[]; onCambio: () => void }) {
  const [aprobador, setAprobador] = useState(() => localStorage.getItem(CLAVE_APROBADOR) ?? "");
  useEffect(() => {
    try {
      localStorage.setItem(CLAVE_APROBADOR, aprobador);
    } catch {
      /* sin almacenamiento: se pide cada vez */
    }
  }, [aprobador]);
  useEffect(onCambio, [onCambio]); // al entrar, trae el estado más reciente

  const orden = (s: Solicitud) => (s.estado === "pendiente" ? 0 : 1);
  const ordenadas = [...solicitudes].sort((a, b) => orden(a) - orden(b) || b.creada.localeCompare(a.creada));
  const pendientes = solicitudes.filter((s) => s.estado === "pendiente").length;

  return (
    <div className="aprobaciones">
      <section className="tarjeta">
        <header className="tarjeta-cabecera">
          <div>
            <h2>Autorización humana</h2>
            <p className="sub">
              El agente nunca aprueba: solo crea solicitudes. Una persona decide aquí y su nombre queda registrado; «sistema»,
              «agente» o «IA» no se aceptan como aprobador.
            </p>
          </div>
          <Estado tono={pendientes ? "aviso" : "bien"}>
            {pendientes ? `${pendientes} pendiente${pendientes > 1 ? "s" : ""}` : "Nada pendiente"}
          </Estado>
        </header>
        <label className="campo">
          <span>Tu nombre (aprobador)</span>
          <input
            value={aprobador}
            onChange={(e) => setAprobador(e.target.value)}
            placeholder="Nombre y apellido"
            autoComplete="name"
          />
        </label>
      </section>

      {solicitudes.length === 0 && (
        <div className="tarjeta vacio">
          <p>
            Sin solicitudes todavía. Pídele al agente <b>«Aprueba el contrato C-03.»</b> y verás que no aprueba: crea una solicitud
            pendiente aquí.
          </p>
          <a className="boton" href="#/">
            Ir al chat
          </a>
        </div>
      )}

      {ordenadas.map((s) => (
        <TarjetaSolicitud key={s.solicitud_id} s={s} aprobador={aprobador} onCambio={onCambio} />
      ))}
    </div>
  );
}

function TarjetaSolicitud({ s, aprobador, onCambio }: { s: Solicitud; aprobador: string; onCambio: () => void }) {
  const [comentario, setComentario] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nombreValido = aprobador.trim().length >= 2;

  async function resolver(decision: "aprobar" | "rechazar") {
    setError(null);
    setOcupado(true);
    try {
      await api.resolver(s.solicitud_id, decision, aprobador.trim(), comentario.trim());
      setComentario("");
      onCambio();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setOcupado(false);
    }
  }

  return (
    <article className={`tarjeta solicitud solicitud-${s.estado}`}>
      <header className="ficha-titulo">
        <Estado tono={tonoSolicitud(s.estado)}>{capitalizar(s.estado)}</Estado>
        <code>{s.solicitud_id}</code>
        <span className="tenue" title={fmtFecha(s.creada)}>
          {fmtRelativa(s.creada)}
        </span>
      </header>
      <h3 className="solicitud-titulo">
        {capitalizar(s.accion.replace(/_/g, " "))} {s.contrato_id}
      </h3>
      {s.pregunta_origen && <p className="tenue">Pedido en el chat: «{s.pregunta_origen}»</p>}
      {s.motivo && <p className="ficha-texto">{s.motivo}</p>}

      {s.bloqueantes.length > 0 && (
        <div className="bloque">
          <Estado tono="critico">Impedimentos</Estado>
          <ul className="lista">
            {s.bloqueantes.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        </div>
      )}
      {s.aprobaciones_requeridas.length > 0 && (
        <div className="bloque">
          <Estado tono="aviso">Requiere además</Estado>
          <ul className="lista">
            {s.aprobaciones_requeridas.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}

      {s.estado === "pendiente" ? (
        <div className="acciones">
          <input
            placeholder="Comentario (opcional)"
            value={comentario}
            onChange={(e) => setComentario(e.target.value)}
            aria-label="Comentario"
          />
          <div className="botones">
            <button className="boton boton-aprobar" disabled={ocupado || !nombreValido} onClick={() => resolver("aprobar")}>
              Aprobar
            </button>
            <button className="boton boton-rechazar" disabled={ocupado || !nombreValido} onClick={() => resolver("rechazar")}>
              Rechazar
            </button>
          </div>
          {!nombreValido && <p className="nota">Escribe tu nombre arriba para poder decidir.</p>}
        </div>
      ) : (
        <p className="ficha-texto">
          {capitalizar(s.estado)} por <b>{s.resuelta_por}</b>
          {s.resuelta ? ` · ${fmtFecha(s.resuelta)}` : ""}
          {s.comentario ? ` · “${s.comentario}”` : ""}
        </p>
      )}
      {error && (
        <p>
          <Estado tono="critico">No se pudo</Estado> {error}
        </p>
      )}
      {s.request_id && (
        <a className="enlace-detalle" href={enlace({ vista: "traza", id: s.request_id })}>
          Ver cómo se generó →
        </a>
      )}
    </article>
  );
}
