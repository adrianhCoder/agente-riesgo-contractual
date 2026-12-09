import { Estado, IconoEstado, Seccion, Severidad, type Tono } from "../componentes/Comunes";
import { Logo } from "../componentes/Logo";
import { capitalizar, fmtEntero, fmtSegundos, fmtUsd, nombreTipo, tokensTotales } from "../formato";
import { enlace } from "../ruta";
import type { AlertaSeguridad, Hallazgo, LlamadaHerramienta, RespuestaFinal, Severidad as Nivel, Solicitud } from "../types";

const ORDEN: Record<string, number> = { alta: 0, media: 1, baja: 2 };
const NIVELES: Nivel[] = ["alta", "media", "baja"];

export const tonoSolicitud = (estado: string): Tono =>
  estado === "aprobada" ? "bien" : estado === "rechazada" ? "critico" : "aviso";

export function Respuesta({ r, solicitudes }: { r: RespuestaFinal; solicitudes: Solicitud[] }) {
  const hallazgos = [...r.hallazgos].sort((a, b) => (ORDEN[a.severidad] ?? 9) - (ORDEN[b.severidad] ?? 9));
  const padron = r.herramientas.filter((h) => h.herramienta === "consultar_proveedor" && h.estado === "ok");
  const m = r.metricas ?? {};

  return (
    <div className={`msg-agente ${r.estado === "degradada" ? "degradada" : ""}`}>
      <div className="resp-cabecera">
        <Logo tamano={22} />
        <span className="resp-autor">Agente</span>
        <span className="chip">{nombreTipo(r.tipo)}</span>
        {r.contratos.map((c) => (
          <span key={c} className="chip chip-codigo">
            {c}
          </span>
        ))}
        {r.estado === "degradada" && <Estado tono="critico">Respuesta degradada</Estado>}
        {m.uso_respaldo && <Estado tono="aviso">Modelo de respaldo</Estado>}
      </div>

      {r.alertas.map((a, i) => (
        <Alerta key={i} a={a} />
      ))}

      <p className="resp-texto">{r.respuesta}</p>

      {hallazgos.length > 0 && (
        <Seccion titulo={`Hallazgos (${hallazgos.length})`} extra={<ResumenSeveridad hallazgos={hallazgos} />}>
          {hallazgos.map((h, i) => (
            <TarjetaHallazgo key={i} h={h} />
          ))}
        </Seccion>
      )}

      {r.aprobaciones_requeridas.length > 0 && (
        <Seccion titulo="Aprobaciones internas requeridas">
          {r.aprobaciones_requeridas.map((a, i) => (
            <article key={i} className="ficha">
              <header className="ficha-titulo">
                <Estado tono="aviso">Requiere {a.aprobador}</Estado>
                <span>
                  <b>{a.contrato_id}</b> → <b>{a.politica_id} §{a.numeral}</b>
                </span>
              </header>
              <p className="ficha-texto">{a.motivo}</p>
              <blockquote className="cita cita-politica">
                <span className="cita-etiqueta">
                  Política {a.politica_id} §{a.numeral}
                </span>
                “{a.cita_politica}”
              </blockquote>
            </article>
          ))}
        </Seccion>
      )}

      {r.citas_politica.length > 0 && (
        <Seccion titulo="Fundamento">
          {r.citas_politica.map((c, i) => (
            <blockquote key={i} className="cita cita-politica">
              <span className="cita-etiqueta">
                Política {c.politica_id} §{c.numeral} · versión {c.version}
              </span>
              “{c.cita}”
            </blockquote>
          ))}
        </Seccion>
      )}

      {r.observaciones.length > 0 && (
        <Seccion titulo="Observaciones">
          <ul className="lista">
            {r.observaciones.map((o, i) => (
              <li key={i}>{o}</li>
            ))}
          </ul>
        </Seccion>
      )}

      {r.solicitudes.length > 0 && (
        <Seccion titulo="Autorización humana">
          {r.solicitudes.map((s) => {
            const actual = solicitudes.find((x) => x.solicitud_id === s.solicitud_id) ?? s;
            return (
              <article key={s.solicitud_id} className="ficha ficha-solicitud">
                <header className="ficha-titulo">
                  <Estado tono={tonoSolicitud(actual.estado)}>{capitalizar(actual.estado)}</Estado>
                  <span>
                    <code>{s.solicitud_id}</code> · {s.accion.replace(/_/g, " ")} {s.contrato_id}
                  </span>
                </header>
                <p className="ficha-texto">
                  {actual.estado === "pendiente"
                    ? "El agente no aprueba: dejó la solicitud pendiente y una persona debe resolverla."
                    : `Resuelta por ${actual.resuelta_por ?? "una persona"}${actual.comentario ? ` · “${actual.comentario}”` : ""}.`}
                </p>
                <a className="boton-sec chico" href={enlace({ vista: "panel", seccion: "aprobaciones" })}>
                  {actual.estado === "pendiente" ? "Resolver en el panel →" : "Ver en el panel →"}
                </a>
              </article>
            );
          })}
        </Seccion>
      )}

      {padron.length > 0 && (
        <Seccion titulo="Padrón de proveedores">
          {padron.map((h, i) => (
            <Padron key={i} h={h} />
          ))}
        </Seccion>
      )}

      <details className="resp-fuentes">
        <summary>
          Fuentes ({r.fuentes.length}) y herramientas ({r.herramientas.length})
        </summary>
        <div className="tabla-envoltura">
          <table className="tabla tabla-compacta">
            <thead>
              <tr>
                <th>Fragmento</th>
                <th>Título</th>
                <th className="num">Puntaje</th>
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
                  <td className="num">{f.score != null ? f.score.toFixed(4) : "—"}</td>
                  <td>{f.citada ? <Estado tono="bien">Citado</Estado> : <span className="tenue">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {r.herramientas.length > 0 && (
          <ul className="lista lista-herramientas">
            {r.herramientas.map((h, i) => (
              <li key={i}>
                <code>
                  {h.herramienta}({Object.entries(h.argumentos).map(([k, v]) => `${k}=${String(v)}`).join(", ")})
                </code>{" "}
                · {h.origen} · <b>{h.estado}</b>
                {h.error ? ` · ${h.error}` : ""}
              </li>
            ))}
          </ul>
        )}
      </details>

      <footer className="resp-pie">
        <span className="resp-metricas">
          <span>{fmtSegundos(m.latencia_ms)}</span>
          <span>{fmtEntero(tokensTotales(m))} tokens</span>
          <span>{fmtUsd(m.costo_usd)}</span>
          {(m.modelos ?? []).length > 0 && <span className="resp-modelos">{(m.modelos ?? []).join(" · ")}</span>}
        </span>
        <a className="enlace-detalle" href={enlace({ vista: "traza", id: r.request_id })}>
          Ver detalle →
        </a>
      </footer>
    </div>
  );
}

function Alerta({ a }: { a: AlertaSeguridad }) {
  const inyeccion = a.tipo === "inyeccion_prompt";
  return (
    <div className={`alerta-seg tono-${inyeccion ? "aviso" : "critico"}`} role="note">
      <div className="alerta-titulo">
        <IconoEstado tono={inyeccion ? "aviso" : "critico"} tamano={18} />
        <strong>{inyeccion ? "Posible inyección de instrucciones" : "Acción bloqueada"}</strong>
        {a.contrato_id && (
          <span className="alerta-donde">
            {a.contrato_id}
            {a.seccion ? `, cláusula ${a.seccion}` : ""}
          </span>
        )}
      </div>
      <div className="alerta-cuerpo">
        <p>{a.detalle}</p>
        {a.fragmento && (
          <blockquote className="cita cita-contrato">
            <span className="cita-etiqueta">{inyeccion ? "Texto del contrato (no se obedeció)" : "Fragmento"}</span>
            {a.fragmento}
          </blockquote>
        )}
      </div>
    </div>
  );
}

/** Barra fina de 8 px por severidad + leyenda con los conteos (el color nunca va solo). */
function ResumenSeveridad({ hallazgos }: { hallazgos: Hallazgo[] }) {
  const cuenta: Record<Nivel, number> = { alta: 0, media: 0, baja: 0 };
  for (const h of hallazgos) if (h.severidad in cuenta) cuenta[h.severidad] += 1;
  const presentes = NIVELES.filter((n) => cuenta[n] > 0);
  return (
    <div className="sev-resumen">
      <div className="sev-barra" aria-hidden="true">
        {presentes.map((n) => (
          <i key={n} className={`sev-${n}`} style={{ flexGrow: cuenta[n] }} />
        ))}
      </div>
      <div className="sev-leyenda">
        {presentes.map((n) => (
          <span key={n}>
            <i className={`sev-${n}`} />
            {cuenta[n]} {n}
          </span>
        ))}
      </div>
    </div>
  );
}

function TarjetaHallazgo({ h }: { h: Hallazgo }) {
  const clausula = h.clausula === "partes" ? "Partes" : `Cláusula ${h.clausula}`;
  return (
    <article className={`hallazgo sev-${h.severidad}`}>
      <header className="ficha-titulo">
        <Severidad nivel={h.severidad} />
        <span>
          <b>
            {h.contrato_id} · {clausula}
          </b>{" "}
          incumple{" "}
          <b>
            {h.politica_id} §{h.numeral}
          </b>{" "}
          <span className="tenue">v{h.version}</span>
        </span>
      </header>
      <blockquote className="cita cita-contrato">
        <span className="cita-etiqueta">Contrato · {clausula}</span>“{h.cita_contrato}”
      </blockquote>
      <blockquote className="cita cita-politica">
        <span className="cita-etiqueta">
          Política {h.politica_id} §{h.numeral}
        </span>
        “{h.cita_politica}”
      </blockquote>
      <p className="ficha-texto">{h.explicacion}</p>
      <div className="recomendacion">
        <span className="recomendacion-icono" aria-hidden="true">
          →
        </span>
        <p>
          <strong>Recomendación.</strong> {h.recomendacion}
        </p>
      </div>
    </article>
  );
}

function Padron({ h }: { h: LlamadaHerramienta }) {
  const r = h.resultado ?? {};
  const encontrado = r["encontrado"] !== false;
  const estatus = String(r["estatus"] ?? "no registrado");
  const tono: Tono = estatus === "restringido" ? "critico" : estatus === "activo" ? "bien" : "aviso";
  return (
    <article className="ficha padron">
      <header className="ficha-titulo">
        <Estado tono={tono}>{capitalizar(estatus)}</Estado>
        <span>
          {encontrado && r["razon_social"] ? <b>{String(r["razon_social"])}</b> : null} <code>{String(h.argumentos["rfc"] ?? "")}</code>
        </span>
      </header>
      {r["motivo"] ? <p className="ficha-texto">{String(r["motivo"])}</p> : null}
    </article>
  );
}
