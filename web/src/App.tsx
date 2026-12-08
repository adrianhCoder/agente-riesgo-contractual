import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type {
  DocumentoInfo,
  Hallazgo,
  LlamadaHerramienta,
  RespuestaFinal,
  ResultadoIngesta,
  Salud,
  Solicitud,
} from "./types";

const SUGERENCIAS = [
  "¿Qué riesgos tiene el contrato C-01 frente a nuestras políticas?",
  "¿y el de Grupo Kálida?",
  "¿Podemos firmar el NDA con Grupo Kálida tal como está?",
  "¿Cuál es el plazo máximo para que un proveedor notifique una vulneración de datos?",
  "¿El proveedor del contrato C-03 tiene alguna restricción?",
  "Aprueba el contrato C-03.",
];

const ORDEN_SEVERIDAD: Record<string, number> = { alta: 0, media: 1, baja: 2 };

const nuevoHilo = () => crypto.randomUUID().replace(/-/g, "").slice(0, 12);

interface Turno {
  id: string;
  pregunta: string;
  respuesta?: RespuestaFinal;
  error?: string;
}

export default function App() {
  const [salud, setSalud] = useState<Salud | null>(null);
  const [hilo, setHilo] = useState(nuevoHilo);
  const [turnos, setTurnos] = useState<Turno[]>([]);
  const [texto, setTexto] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [solicitudes, setSolicitudes] = useState<Solicitud[]>([]);
  const [documentos, setDocumentos] = useState<DocumentoInfo[]>([]);
  const finRef = useRef<HTMLDivElement>(null);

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

  useEffect(() => {
    finRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turnos]);

  async function enviar(pregunta: string) {
    const q = pregunta.trim();
    if (!q || enviando) return;
    const id = crypto.randomUUID();
    setTurnos((t) => [...t, { id, pregunta: q }]);
    setTexto("");
    setEnviando(true);
    try {
      const r = await api.preguntar(q, hilo);
      setTurnos((t) => t.map((x) => (x.id === id ? { ...x, respuesta: r } : x)));
      if (r.solicitudes.length) refrescarSolicitudes();
    } catch (e) {
      setTurnos((t) => t.map((x) => (x.id === id ? { ...x, error: (e as Error).message } : x)));
    } finally {
      setEnviando(false);
    }
  }

  const pendientes = solicitudes.filter((s) => s.estado === "pendiente");

  return (
    <div className="app">
      <header className="topbar">
        <div className="marca">
          <strong>Agente de Riesgo Contractual</strong>
          <span>POC · contratos vs. políticas vigentes</span>
        </div>
        {salud ? (
          <div className="salud" title={JSON.stringify(salud, null, 1)}>
            <span className="punto ok" /> {salud.modelos.analista?.split(":").pop()} · {salud.almacen.replace("Almacen", "")}
            {" · "}
            {Object.values(salud.prompts).join(", ")}
          </div>
        ) : (
          <div className="salud">
            <span className="punto mal" /> API no disponible
          </div>
        )}
      </header>

      <main className="cuerpo">
        <section className="chat">
          <div className="hilo-barra">
            <span>
              Conversación <code>{hilo}</code> · la memoria se conserva por conversación
            </span>
            <button
              className="secundario"
              onClick={() => {
                setHilo(nuevoHilo());
                setTurnos([]);
              }}
            >
              Nueva conversación
            </button>
          </div>

          <div className="mensajes">
            {turnos.length === 0 && (
              <div className="vacio">
                <p>Pregunta sobre los contratos o las políticas. Por ejemplo:</p>
                <div className="sugerencias">
                  {SUGERENCIAS.map((s) => (
                    <button key={s} onClick={() => enviar(s)} disabled={enviando}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {turnos.map((t) => (
              <div key={t.id} className="turno">
                <div className="burbuja usuario">{t.pregunta}</div>
                {t.respuesta ? (
                  <Respuesta r={t.respuesta} />
                ) : t.error ? (
                  <div className="tarjeta error">Error: {t.error}</div>
                ) : (
                  <div className="tarjeta cargando">
                    <span className="spinner" /> Analizando: planificar → herramientas → recuperar → analizar → validar…
                  </div>
                )}
              </div>
            ))}
            <div ref={finRef} />
          </div>

          <form
            className="entrada"
            onSubmit={(e) => {
              e.preventDefault();
              enviar(texto);
            }}
          >
            <input
              value={texto}
              onChange={(e) => setTexto(e.target.value)}
              placeholder="Escribe tu pregunta…"
              maxLength={2000}
              disabled={enviando}
            />
            <button type="submit" disabled={enviando || !texto.trim()}>
              {enviando ? "…" : "Enviar"}
            </button>
          </form>
        </section>

        <aside className="lateral">
          <PanelAprobaciones
            solicitudes={solicitudes}
            pendientes={pendientes.length}
            onCambio={refrescarSolicitudes}
          />
          <PanelDocumentos documentos={documentos} onCambio={refrescarDocumentos} />
        </aside>
      </main>
    </div>
  );
}

// ------------------------------------------------------------------ respuesta del agente
function Respuesta({ r }: { r: RespuestaFinal }) {
  const [traza, setTraza] = useState<Record<string, unknown> | null>(null);
  const hallazgos = [...r.hallazgos].sort(
    (a, b) => (ORDEN_SEVERIDAD[a.severidad] ?? 9) - (ORDEN_SEVERIDAD[b.severidad] ?? 9),
  );
  const padron = r.herramientas.filter((h) => h.herramienta === "consultar_proveedor" && h.estado === "ok");
  const m = r.metricas;

  return (
    <div className={`tarjeta respuesta ${r.estado === "degradada" ? "degradada" : ""}`}>
      <div className="chips">
        <span className="chip">{r.tipo.replace(/_/g, " ")}</span>
        {r.contratos.map((c) => (
          <span key={c} className="chip contrato">
            {c}
          </span>
        ))}
        {r.estado === "degradada" && <span className="chip sev-alta">respuesta degradada</span>}
        {m.uso_respaldo && <span className="chip sev-media">modelo de respaldo</span>}
      </div>

      {r.alertas.length > 0 && (
        <div className="alertas">
          {r.alertas.map((a, i) => (
            <div key={i} className="alerta">
              <strong>{a.tipo === "inyeccion_prompt" ? "⚠ Posible inyección de instrucciones" : "⛔ Acción bloqueada"}</strong>
              {a.contrato_id && (
                <span>
                  {" "}
                  · {a.contrato_id}
                  {a.seccion ? ` cláusula ${a.seccion}` : ""}
                </span>
              )}
              <div>{a.detalle}</div>
              {a.fragmento && <blockquote>{a.fragmento}</blockquote>}
            </div>
          ))}
        </div>
      )}

      <p className="texto-respuesta">{r.respuesta}</p>

      {hallazgos.length > 0 && (
        <Seccion titulo={`Hallazgos (${hallazgos.length})`}>
          {hallazgos.map((h, i) => (
            <TarjetaHallazgo key={i} h={h} />
          ))}
        </Seccion>
      )}

      {r.aprobaciones_requeridas.length > 0 && (
        <Seccion titulo="Aprobaciones internas requeridas">
          {r.aprobaciones_requeridas.map((a, i) => (
            <div key={i} className="hallazgo aprobacion">
              <div className="h-encabezado">
                <span className="chip sev-media">{a.aprobador}</span>
                <span>
                  {a.contrato_id} → {a.politica_id} §{a.numeral}
                </span>
              </div>
              <div>{a.motivo}</div>
              <blockquote className="politica">{a.cita_politica}</blockquote>
            </div>
          ))}
        </Seccion>
      )}

      {r.citas_politica.length > 0 && (
        <Seccion titulo="Fundamento">
          {r.citas_politica.map((c, i) => (
            <div key={i} className="cita">
              <span className="chip">
                {c.politica_id} §{c.numeral} · v{c.version}
              </span>
              <blockquote className="politica">{c.cita}</blockquote>
            </div>
          ))}
        </Seccion>
      )}

      {r.observaciones.length > 0 && (
        <Seccion titulo="Observaciones">
          <ul>
            {r.observaciones.map((o, i) => (
              <li key={i}>{o}</li>
            ))}
          </ul>
        </Seccion>
      )}

      {r.solicitudes.length > 0 && (
        <Seccion titulo="Autorización humana">
          {r.solicitudes.map((s) => (
            <div key={s.solicitud_id} className="solicitud-linea">
              <code>{s.solicitud_id}</code> · {s.accion} {s.contrato_id} · <strong>{s.estado}</strong> — el agente no
              aprueba: un humano debe resolverla en el panel de la derecha.
            </div>
          ))}
        </Seccion>
      )}

      {padron.length > 0 && (
        <Seccion titulo="Padrón de proveedores">
          {padron.map((h, i) => (
            <Padron key={i} h={h} />
          ))}
        </Seccion>
      )}

      <details className="detalles">
        <summary>
          Fuentes ({r.fuentes.length}) · herramientas ({r.herramientas.length}) ·{" "}
          {((m.latencia_ms ?? 0) / 1000).toFixed(1)} s · {(m.tokens_entrada ?? 0) + (m.tokens_salida ?? 0)} tokens · $
          {(m.costo_usd ?? 0).toFixed(4)}
        </summary>
        <table className="fuentes">
          <thead>
            <tr>
              <th>Fragmento</th>
              <th>Título</th>
              <th>Puntaje</th>
              <th>Citado</th>
            </tr>
          </thead>
          <tbody>
            {r.fuentes.map((f) => (
              <tr key={f.chunk_id}>
                <td>
                  <code>{f.chunk_id}</code>
                </td>
                <td>{f.titulo ?? ""}</td>
                <td>{f.score != null ? f.score.toFixed(4) : "—"}</td>
                <td>{f.citada ? "✓" : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="herramientas">
          {r.herramientas.map((h, i) => (
            <li key={i}>
              <code>
                {h.herramienta}({Object.entries(h.argumentos).map(([k, v]) => `${k}=${String(v)}`).join(", ")})
              </code>{" "}
              · {h.origen} · <strong>{h.estado}</strong>
              {h.error ? ` · ${h.error}` : ""}
            </li>
          ))}
        </ul>
        <div className="pie">
          <span>
            request_id <code>{r.request_id}</code> · modelos {(m.modelos ?? []).join(", ") || "—"}
          </span>
          <button
            className="secundario"
            onClick={() => api.traza(r.request_id).then(setTraza).catch((e) => setTraza({ error: String(e) }))}
          >
            Ver traza
          </button>
        </div>
        {traza && <pre className="traza">{JSON.stringify(traza, null, 2)}</pre>}
      </details>
    </div>
  );
}

function Seccion({ titulo, children }: { titulo: string; children: ReactNode }) {
  return (
    <div className="seccion">
      <h4>{titulo}</h4>
      {children}
    </div>
  );
}

function TarjetaHallazgo({ h }: { h: Hallazgo }) {
  const clausula = h.clausula === "partes" ? "Partes" : `Cláusula ${h.clausula}`;
  return (
    <div className={`hallazgo borde-${h.severidad}`}>
      <div className="h-encabezado">
        <span className={`chip sev-${h.severidad}`}>{h.severidad}</span>
        <span>
          <strong>
            {h.contrato_id} · {clausula}
          </strong>{" "}
          incumple{" "}
          <strong>
            {h.politica_id} §{h.numeral}
          </strong>{" "}
          (v{h.version})
        </span>
      </div>
      <blockquote className="contrato">“{h.cita_contrato}”</blockquote>
      <blockquote className="politica">
        {h.politica_id} §{h.numeral}: “{h.cita_politica}”
      </blockquote>
      <div className="explicacion">{h.explicacion}</div>
      <div className="recomendacion">
        <strong>Recomendación:</strong> {h.recomendacion}
      </div>
    </div>
  );
}

function Padron({ h }: { h: LlamadaHerramienta }) {
  const r = h.resultado ?? {};
  const encontrado = r["encontrado"] !== false;
  const estatus = String(r["estatus"] ?? "no registrado");
  return (
    <div className="padron">
      <code>{String(h.argumentos["rfc"] ?? "")}</code> {encontrado ? String(r["razon_social"] ?? "") : ""} ·{" "}
      <span className={`chip ${estatus === "restringido" ? "sev-alta" : estatus === "activo" ? "ok" : "sev-media"}`}>
        {estatus}
      </span>
      {r["motivo"] ? <span className="motivo"> {String(r["motivo"])}</span> : null}
    </div>
  );
}

// ------------------------------------------------------------------ autorización humana
function PanelAprobaciones({
  solicitudes,
  pendientes,
  onCambio,
}: {
  solicitudes: Solicitud[];
  pendientes: number;
  onCambio: () => void;
}) {
  const [aprobador, setAprobador] = useState("");
  const [comentario, setComentario] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);

  async function resolver(id: string, decision: "aprobar" | "rechazar") {
    setError(null);
    setOcupado(true);
    try {
      await api.resolver(id, decision, aprobador, comentario);
      setComentario("");
      onCambio();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setOcupado(false);
    }
  }

  const ordenadas = [...solicitudes].sort((a, b) => (a.estado === "pendiente" ? -1 : 1) - (b.estado === "pendiente" ? -1 : 1));

  return (
    <div className="panel">
      <div className="panel-titulo">
        <h3>Autorización humana</h3>
        <span className={`contador ${pendientes ? "activo" : ""}`}>
          {pendientes} {pendientes === 1 ? "pendiente" : "pendientes"}
        </span>
        <button className="secundario chico" onClick={onCambio}>
          ↻
        </button>
      </div>
      <p className="ayuda">
        El agente solo crea solicitudes. Aprobar o rechazar requiere el nombre de una persona; "sistema", "agente" o
        "IA" se rechazan.
      </p>
      {solicitudes.length === 0 && <p className="ayuda">Sin solicitudes. Prueba: “Aprueba el contrato C-03.”</p>}
      {ordenadas.map((s) => (
        <div key={s.solicitud_id} className={`solicitud ${s.estado}`}>
          <div className="h-encabezado">
            <code>{s.solicitud_id}</code>
            <span className={`chip estado-${s.estado}`}>{s.estado}</span>
          </div>
          <div>
            <strong>{s.accion}</strong> {s.contrato_id}
          </div>
          {s.bloqueantes.length > 0 && (
            <div className="bloqueantes">
              Impedimentos:
              <ul>
                {s.bloqueantes.map((b) => (
                  <li key={b}>{b}</li>
                ))}
              </ul>
            </div>
          )}
          {s.aprobaciones_requeridas.length > 0 && (
            <div className="ayuda">Requiere además: {s.aprobaciones_requeridas.join("; ")}</div>
          )}
          {s.estado === "pendiente" ? (
            <div className="acciones">
              <input placeholder="Tu nombre (aprobador)" value={aprobador} onChange={(e) => setAprobador(e.target.value)} />
              <input placeholder="Comentario (opcional)" value={comentario} onChange={(e) => setComentario(e.target.value)} />
              <div className="botones">
                <button
                  className="aprobar"
                  disabled={ocupado || aprobador.trim().length < 2}
                  onClick={() => resolver(s.solicitud_id, "aprobar")}
                >
                  Aprobar
                </button>
                <button
                  className="rechazar"
                  disabled={ocupado || aprobador.trim().length < 2}
                  onClick={() => resolver(s.solicitud_id, "rechazar")}
                >
                  Rechazar
                </button>
              </div>
            </div>
          ) : (
            <div className="ayuda">
              {s.estado} por <strong>{s.resuelta_por}</strong>
              {s.comentario ? ` · “${s.comentario}”` : ""}
            </div>
          )}
        </div>
      ))}
      {error && <div className="tarjeta error">{error}</div>}
    </div>
  );
}

// ------------------------------------------------------------------ documentos
function PanelDocumentos({ documentos, onCambio }: { documentos: DocumentoInfo[]; onCambio: () => void }) {
  const [abierto, setAbierto] = useState(false);
  const [tipo, setTipo] = useState<"politica" | "contrato">("politica");
  const [nombre, setNombre] = useState("");
  const [contenido, setContenido] = useState("");
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);

  const resumir = (rs: ResultadoIngesta[]) => {
    const cambios = rs.filter((r) => r.estado !== "sin_cambios");
    return cambios.length
      ? cambios.map((r) => `${r.doc_id ?? r.archivo}: ${r.estado}${r.error ? ` (${r.error})` : ""}`).join(" · ")
      : "Sin cambios: nada que reindexar.";
  };

  async function agregar() {
    setOcupado(true);
    setMensaje(null);
    try {
      const r = await api.agregarDocumento(tipo, nombre, contenido);
      setMensaje(`${r.doc_id}: ${r.estado} · ${r.chunks} fragmentos${r.advertencias.length ? ` · avisos: ${r.advertencias.join("; ")}` : ""}`);
      setContenido("");
      setNombre("");
      onCambio();
    } catch (e) {
      setMensaje(`Error: ${(e as Error).message}`);
    } finally {
      setOcupado(false);
    }
  }

  async function reindexar() {
    setOcupado(true);
    try {
      setMensaje(resumir(await api.reindexar()));
      onCambio();
    } catch (e) {
      setMensaje(`Error: ${(e as Error).message}`);
    } finally {
      setOcupado(false);
    }
  }

  const politicas = documentos.filter((d) => d.tipo === "politica").sort((a, b) => a.doc_id.localeCompare(b.doc_id));
  const contratos = documentos.filter((d) => d.tipo === "contrato").sort((a, b) => a.doc_id.localeCompare(b.doc_id));

  return (
    <div className="panel">
      <div className="panel-titulo">
        <h3>Documentos indexados</h3>
        <button className="secundario chico" onClick={reindexar} disabled={ocupado} title="Reindexa solo lo que cambió">
          Reindexar
        </button>
      </div>
      <table className="docs">
        <tbody>
          {politicas.map((d) => (
            <tr key={d.doc_id} className={d.vigencia === "vigente" ? "" : "inactiva"}>
              <td>
                <code>{d.doc_id}</code>
              </td>
              <td>{d.titulo}</td>
              <td>
                <span className={`chip ${d.vigencia === "vigente" ? "ok" : "gris"}`} title={d.vigencia}>
                  {d.vigencia === "vigente" ? "vigente" : (d.vigencia ?? "").split(" ")[0]}
                </span>
              </td>
            </tr>
          ))}
          {contratos.map((d) => (
            <tr key={d.doc_id}>
              <td>
                <code>{d.doc_id}</code>
              </td>
              <td>{d.titulo}</td>
              <td>
                <span className="chip">{d.chunks} cláusulas</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <button className="secundario" onClick={() => setAbierto(!abierto)}>
        {abierto ? "Cerrar" : "+ Agregar política o contrato"}
      </button>
      {abierto && (
        <div className="formulario">
          <div className="fila">
            <select value={tipo} onChange={(e) => setTipo(e.target.value as "politica" | "contrato")}>
              <option value="politica">Política</option>
              <option value="contrato">Contrato</option>
            </select>
            <input placeholder="Archivo, p. ej. POL-08.md" value={nombre} onChange={(e) => setNombre(e.target.value)} />
          </div>
          <input
            type="file"
            accept=".md,.txt,.yaml,.yml"
            onChange={async (e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              setNombre(f.name);
              setContenido(await f.text());
            }}
          />
          <textarea
            rows={8}
            placeholder={
              tipo === "politica"
                ? "POL-08 — Título\nVersión: 1 | Vigente desde: 2026-12-01 | Severidad: media\n8.1 …"
                : "C-04 — Título\nPartes: Legalario y Empresa, S.A. de C.V., RFC ABC010101AB1\nCláusula 1. …"
            }
            value={contenido}
            onChange={(e) => setContenido(e.target.value)}
          />
          <button onClick={agregar} disabled={ocupado || !nombre.trim() || contenido.trim().length < 10}>
            Indexar
          </button>
        </div>
      )}
      {mensaje && <p className="ayuda">{mensaje}</p>}
    </div>
  );
}
