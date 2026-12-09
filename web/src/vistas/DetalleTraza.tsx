import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { Estado, Kpi, pct, Puntos, type Tono } from "../componentes/Comunes";
import {
  fmtDuracion,
  fmtEntero,
  fmtFecha,
  fmtPorcentaje,
  fmtSegundos,
  fmtUsd,
  nombreConsulta,
  nombreTipo,
  tokensTotales,
} from "../formato";
import type { ConsultaBusqueda, PasoTraza, Traza } from "../types";

// Paletas validadas con dataviz/scripts/validate_palette.js (modo claro, superficie blanca):
// orden fijo de la paleta categórica; el contraste bajo de naranja y aqua se compensa con
// leyenda con valores y tablas (cada valor se lee sin pasar el puntero).
const SERIE = { azul: "#257de0", naranja: "#f47230", aqua: "#00b894" };
const TINTA_SOBRE: Record<string, string> = { [SERIE.azul]: "#ffffff", [SERIE.naranja]: "#1f2233", [SERIE.aqua]: "#1f2233" };

const NOMBRE_PASO: Record<string, string> = {
  planificar: "Planificar",
  herramientas: "Herramientas",
  recuperar: "Recuperar",
  analizar: "Analizar",
  validar: "Validar",
  responder: "Responder",
};

const TIPOS_PIEZA = [
  { clave: "herramienta", etiqueta: "Herramientas", color: SERIE.azul },
  { clave: "clausula", etiqueta: "Cláusulas", color: SERIE.naranja },
  { clave: "politica", etiqueta: "Políticas", color: SERIE.aqua },
];
const NOMBRE_PIEZA: Record<string, string> = { herramienta: "Herramienta", clausula: "Cláusula", politica: "Política" };

const args = (a: Record<string, unknown>) =>
  Object.entries(a)
    .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`)
    .join(", ");

const decimales = (x: number | null | undefined, d: number) => (x == null ? "—" : x.toFixed(d));

export function DetalleTraza({ id }: { id: string }) {
  const [t, setT] = useState<Traza | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let vivo = true;
    setT(null);
    setError(null);
    api
      .traza(id)
      .then((x) => vivo && setT(x))
      .catch((e: Error) => vivo && setError(e.message));
    return () => {
      vivo = false;
    };
  }, [id]);

  if (error)
    return (
      <div className="detalle">
        <a className="volver" href="#/panel">
          ← Actividad
        </a>
        <div className="tarjeta">
          <Estado tono="critico">No se encontró la traza</Estado> <code>{id}</code> · {error}
        </div>
      </div>
    );
  if (!t)
    return (
      <div className="tarjeta cargando">
        <Puntos /> Cargando la traza…
      </div>
    );

  const tot = t.totales ?? {};
  const llm = t.llm ?? [];
  const costoModelo = llm.reduce((s, x) => s + (x.costo_usd ?? 0), 0);

  return (
    <div className="detalle">
      <a className="volver" href="#/panel">
        ← Actividad
      </a>

      <section className="tarjeta detalle-cabecera">
        <div className="etiqueta-seccion">Pregunta</div>
        <h2 className="detalle-pregunta">“{t.pregunta}”</h2>
        <div className="chips-fila">
          <span className="chip">{nombreTipo(t.plan?.tipo)}</span>
          {(t.plan?.contrato_ids ?? []).map((c) => (
            <span key={c} className="chip chip-codigo">
              {c}
            </span>
          ))}
          {(t.alertas ?? []).length > 0 && (
            <Estado tono="aviso">{(t.alertas ?? []).length === 1 ? "1 alerta" : `${(t.alertas ?? []).length} alertas`}</Estado>
          )}
          {(t.errores ?? []).length > 0 && <Estado tono="critico">Con errores</Estado>}
          {tot.uso_respaldo && <Estado tono="aviso">Modelo de respaldo</Estado>}
        </div>
        <dl className="datos">
          <div>
            <dt>Fecha</dt>
            <dd>{fmtFecha(t.fecha)}</dd>
          </div>
          <div>
            <dt>request_id</dt>
            <dd>
              <code>{t.request_id}</code>
            </dd>
          </div>
          <div>
            <dt>Conversación</dt>
            <dd>
              <code>{t.thread_id}</code>
            </dd>
          </div>
          {Object.entries(t.prompts ?? {}).map(([k, v]) => (
            <div key={k}>
              <dt>Prompt del {k}</dt>
              <dd>
                <code>{v}</code>
              </dd>
            </div>
          ))}
          <div className="ancho">
            <dt>Modelos</dt>
            <dd>{(tot.modelos ?? []).join(", ") || "—"}</dd>
          </div>
        </dl>
      </section>

      <div className="kpis">
        <Kpi etiqueta="Latencia total" valor={fmtSegundos(tot.latencia_ms)} nota={`${(t.pasos ?? []).length} pasos`} />
        <Kpi
          etiqueta="Tokens"
          valor={fmtEntero(tokensTotales(tot))}
          nota={`${fmtEntero(tot.tokens_entrada)} de entrada · ${fmtEntero(tot.tokens_salida)} de salida`}
        />
        <Kpi
          etiqueta="Costo"
          valor={fmtUsd(tot.costo_usd)}
          nota={`modelo ${fmtUsd(costoModelo, 6)} · embeddings ${fmtUsd(t.embeddings?.costo_usd ?? 0, 6)}`}
        />
        <Kpi
          etiqueta="Llamadas al modelo"
          valor={fmtEntero(tot.llamadas_llm ?? llm.length)}
          nota={tot.uso_respaldo ? "usó el modelo de respaldo" : "sin usar el respaldo"}
        />
      </div>

      <Cascada t={t} />
      <TablaModelos t={t} />
      <div className="dos-columnas">
        <Plan t={t} />
        <Herramientas t={t} />
      </div>
      <Contexto t={t} />
      <Recuperacion consultas={t.recuperacion ?? []} />
      <Validacion t={t} />
      <AlertasErrores t={t} />
      <JsonCrudo t={t} />
    </div>
  );
}

// ------------------------------------------------------------------ dónde se fue el tiempo
function detallePaso(p: PasoTraza): string {
  const n = (k: string) => (typeof p[k] === "number" ? (p[k] as number) : 0);
  switch (p.nodo) {
    case "planificar":
      return [p["origen"] === "llm" ? "con el modelo" : p["origen"] ? `por ${String(p["origen"])}` : "", nombreTipo(p["tipo"] as string)]
        .filter(Boolean)
        .join(" · ");
    case "herramientas": {
      const l = Array.isArray(p["llamadas"]) ? (p["llamadas"] as string[]) : [];
      return l.length ? l.join(", ") : "ninguna";
    }
    case "recuperar":
      return `${n("consultas")} búsquedas · ${n("politicas_candidatas")} numerales candidatos · ${fmtEntero(n("tokens_contexto"))} tokens`;
    case "analizar":
      return `intento ${n("intento") || 1} · ${n("hallazgos_propuestos")} hallazgos propuestos`;
    case "validar":
      return `${n("validos")} de ${n("propuestos")} válidos`;
    default:
      return "";
  }
}

function Cascada({ t }: { t: Traza }) {
  const pasos = t.pasos ?? [];
  const llm = t.llm ?? [];
  const suma = pasos.reduce((s, p) => s + (p.duracion_ms ?? 0), 0);
  const total = Math.max(t.totales?.latencia_ms ?? 0, suma, 1);

  // Tiempo de modelo por nodo, repartido entre los pasos de ese nodo según su duración.
  const modeloPorNodo = new Map<string, number>();
  for (const x of llm) modeloPorNodo.set(x.nodo, (modeloPorNodo.get(x.nodo) ?? 0) + (x.latencia_ms ?? 0));
  const duracionPorNodo = new Map<string, number>();
  for (const p of pasos) duracionPorNodo.set(p.nodo, (duracionPorNodo.get(p.nodo) ?? 0) + (p.duracion_ms ?? 0));

  let inicio = 0;
  const filas = pasos.map((p, i) => {
    const dur = p.duracion_ms ?? 0;
    const fraccion = Math.min(1, (modeloPorNodo.get(p.nodo) ?? 0) / Math.max(1, duracionPorNodo.get(p.nodo) ?? 0));
    const fila = { clave: `${p.nodo}-${i}`, nombre: NOMBRE_PASO[p.nodo] ?? p.nodo, detalle: detallePaso(p), inicio, dur, modelo: dur * fraccion };
    inicio += dur;
    return fila;
  });
  const enModelo = filas.reduce((s, f) => s + f.modelo, 0);

  return (
    <section className="tarjeta">
      <header className="tarjeta-cabecera">
        <div>
          <h2>Dónde se fue el tiempo</h2>
          <p className="sub">
            {fmtSegundos(total)} en total: {fmtPorcentaje(enModelo / total)} esperando al modelo de lenguaje; el resto es búsqueda
            (embeddings y base de datos), herramientas y código.
          </p>
        </div>
        <div className="leyenda">
          <span>
            <i style={{ background: SERIE.azul }} />
            Modelo de lenguaje
          </span>
          <span>
            <i style={{ background: SERIE.naranja }} />
            Búsqueda, herramientas y código
          </span>
        </div>
      </header>
      <div className="cascada">
        {filas.map((f) => {
          const codigo = f.dur - f.modelo;
          return (
            <div className="cascada-fila" key={f.clave}>
              <div className="cascada-etiqueta">
                <b>{f.nombre}</b>
                {f.detalle && <span className="tenue">{f.detalle}</span>}
              </div>
              <div className="cascada-pista">
                <div className="cascada-barra" style={{ left: pct(f.inicio / total), width: pct(Math.max(f.dur / total, 0.004)) }}>
                  {f.modelo / Math.max(f.dur, 1) >= 0.02 && <i style={{ flexGrow: f.modelo, background: SERIE.azul }} />}
                  {(codigo / Math.max(f.dur, 1) >= 0.02 || f.modelo === 0) && <i style={{ flexGrow: Math.max(codigo, 1), background: SERIE.naranja }} />}
                </div>
              </div>
              <div className="cascada-valor">
                {fmtDuracion(f.dur)}
                {f.modelo > 0 && <span className="tenue">modelo {fmtDuracion(f.modelo)}</span>}
              </div>
            </div>
          );
        })}
      </div>
      <div className="cascada-fila cascada-eje" aria-hidden="true">
        <span />
        <span className="eje-pista">
          <span>0 s</span>
          <span>{fmtSegundos(total)}</span>
        </span>
        <span />
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ llamadas al modelo
function TablaModelos({ t }: { t: Traza }) {
  const llm = t.llm ?? [];
  const tot = t.totales ?? {};
  const emb = t.embeddings;
  return (
    <section className="tarjeta">
      <header className="tarjeta-cabecera">
        <div>
          <h2>Llamadas al modelo</h2>
          <p className="sub">Tokens que reporta el proveedor; el costo sale de la tabla de precios de la configuración.</p>
        </div>
      </header>
      <div className="tabla-envoltura">
        <table className="tabla responsiva tabla-3">
          <thead>
            <tr>
              <th>Paso</th>
              <th>Modelo</th>
              <th className="num">Entrada</th>
              <th className="num">Salida</th>
              <th className="num">Costo</th>
              <th className="num">Latencia</th>
              <th>Estado</th>
            </tr>
          </thead>
          <tbody>
            {llm.map((x, i) => (
              <tr key={i}>
                <td data-k="Paso">{NOMBRE_PASO[x.nodo] ?? x.nodo}</td>
                <td data-k="Modelo" className="dos">
                  <code>{x.modelo}</code> {x.respaldo && <Estado tono="aviso">Respaldo</Estado>}
                </td>
                <td data-k="Entrada" className="num">
                  {fmtEntero(x.tokens_entrada)}
                </td>
                <td data-k="Salida" className="num">
                  {fmtEntero(x.tokens_salida)}
                </td>
                <td data-k="Costo" className="num">
                  {fmtUsd(x.costo_usd, 6)}
                </td>
                <td data-k="Latencia" className="num">
                  {fmtDuracion(x.latencia_ms)}
                </td>
                <td data-k="Estado" className="dos">
                  {x.ok ? <Estado tono="bien">Correcta</Estado> : <Estado tono="critico">Falló</Estado>}
                  {!x.ok && x.error && <div className="tenue celda-error">{x.error}</div>}
                </td>
              </tr>
            ))}
            {emb?.modelo && (
              <tr>
                <td data-k="Paso">Embeddings</td>
                <td data-k="Modelo" className="dos">
                  <code>{emb.modelo}</code>
                </td>
                <td data-k="Entrada" className="num">
                  {fmtEntero(emb.tokens_estimados)} <span className="tenue">est.</span>
                </td>
                <td data-k="Salida" className="num">
                  —
                </td>
                <td data-k="Costo" className="num">
                  {fmtUsd(emb.costo_usd ?? 0, 6)}
                </td>
                <td data-k="Latencia" className="num">
                  —
                </td>
                <td data-k="Estado" className="dos">
                  {emb.tokens_estimados ? (
                    <Estado tono="bien">Correcta</Estado>
                  ) : (
                    <Estado tono="info" titulo="Las consultas repetidas se responden desde la caché de embeddings">
                      Desde caché
                    </Estado>
                  )}
                </td>
              </tr>
            )}
          </tbody>
          <tfoot>
            <tr>
              <td data-k="">Total</td>
              <td data-k="" className="dos" />
              <td data-k="Entrada" className="num">
                {fmtEntero(tot.tokens_entrada)}
              </td>
              <td data-k="Salida" className="num">
                {fmtEntero(tot.tokens_salida)}
              </td>
              <td data-k="Costo" className="num">
                {fmtUsd(tot.costo_usd, 6)}
              </td>
              <td data-k="Latencia" className="num">
                {fmtDuracion(tot.latencia_ms)}
              </td>
              <td data-k="" className="dos" />
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ plan y herramientas
function Plan({ t }: { t: Traza }) {
  const p = t.plan;
  if (!p) return null;
  return (
    <section className="tarjeta">
      <h2>Plan</h2>
      <p className="sub">Lo que decidió el planificador antes de buscar nada.</p>
      <dl className="datos datos-apilados">
        <div>
          <dt>Tipo</dt>
          <dd>{nombreTipo(p.tipo)}</dd>
        </div>
        <div>
          <dt>Contratos</dt>
          <dd>{(p.contrato_ids ?? []).join(", ") || "—"}</dd>
        </div>
        <div>
          <dt>Decidido por</dt>
          <dd>{p.origen === "llm" ? "el modelo planificador" : (p.origen ?? "—")}</dd>
        </div>
      </dl>
      {p.consulta && (
        <blockquote className="cita cita-neutra">
          <span className="cita-etiqueta">Consulta reformulada para la búsqueda</span>
          {p.consulta}
        </blockquote>
      )}
      {(p.llamadas ?? []).length > 0 && (
        <>
          <h3 className="subtitulo">Herramientas planeadas</h3>
          <ul className="lista">
            {(p.llamadas ?? []).map((l, i) => (
              <li key={i}>
                <code>
                  {l.herramienta}({args(l.argumentos)})
                </code>{" "}
                <span className="tenue">· {l.origen}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {(p.notas ?? []).length > 0 && (
        <ul className="lista">
          {(p.notas ?? []).map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

const tonoHerramienta = (estado: string): Tono =>
  estado === "ok" ? "bien" : estado === "pendiente_autorizacion" ? "aviso" : "critico";

function Herramientas({ t }: { t: Traza }) {
  const hs = t.herramientas ?? [];
  return (
    <section className="tarjeta">
      <h2>Herramientas</h2>
      <p className="sub">Cada llamada con sus argumentos, su resultado y cuánto tardó.</p>
      {hs.length === 0 && <p className="tenue">No se llamó ninguna herramienta.</p>}
      {hs.map((h, i) => (
        <article key={i} className="ficha">
          <header className="ficha-titulo">
            <Estado tono={tonoHerramienta(h.estado)}>{h.estado.replace(/_/g, " ")}</Estado>
            <code>
              {h.herramienta}({args(h.argumentos)})
            </code>
            <span className="tenue">
              {h.origen} · {fmtDuracion(h.duracion_ms)}
            </span>
          </header>
          {h.error && <p className="ficha-texto">{h.error}</p>}
          {h.resultado && <pre className="json json-chico">{JSON.stringify(h.resultado, null, 2)}</pre>}
        </article>
      ))}
    </section>
  );
}

// ------------------------------------------------------------------ contexto
const PIEZAS_VISIBLES = 8;

function Contexto({ t }: { t: Traza }) {
  const [todas, setTodas] = useState(false);
  const c = t.contexto;
  if (!c) return null;
  const presupuesto = c.presupuesto_tokens ?? 0;
  const usados = c.tokens_estimados ?? 0;
  const incluidas = c.incluidas ?? [];
  const excluidas = c.excluidas ?? [];
  const porVigencia = c.excluidas_por_vigencia ?? [];
  const base = Math.max(presupuesto, usados, 1);
  const porTipo = TIPOS_PIEZA.map((x) => ({ ...x, tokens: incluidas.filter((p) => p.tipo === x.clave).reduce((s, p) => s + p.tokens, 0) }));
  const libre = Math.max(0, presupuesto - usados);

  return (
    <section className="tarjeta">
      <header className="tarjeta-cabecera">
        <div>
          <h2>Contexto enviado al modelo</h2>
          <p className="sub">
            {fmtEntero(usados)} de {fmtEntero(presupuesto)} tokens del presupuesto ({fmtPorcentaje(usados / base)}). Primero
            herramientas, luego cláusulas del contrato y al final los numerales de política con mejor puntaje.
          </p>
        </div>
      </header>
      <div
        className="medidor"
        role="img"
        aria-label={`${porTipo.map((x) => `${x.etiqueta}: ${x.tokens} tokens`).join("; ")}; libre: ${libre} tokens`}
      >
        {porTipo
          .filter((x) => x.tokens > 0)
          .map((x) => (
            <span key={x.clave} style={{ width: pct(x.tokens / base), background: x.color, color: TINTA_SOBRE[x.color] }}>
              {x.tokens / base >= 0.09 ? fmtEntero(x.tokens) : ""}
            </span>
          ))}
        {libre > 0 && <span className="medidor-libre" />}
      </div>
      <div className="leyenda leyenda-medidor">
        {porTipo.map((x) => (
          <span key={x.clave}>
            <i style={{ background: x.color }} />
            {x.etiqueta} <b>{fmtEntero(x.tokens)}</b>
          </span>
        ))}
        <span>
          <i className="leyenda-libre" />
          Libre <b>{fmtEntero(libre)}</b>
        </span>
      </div>

      <div className="dos-columnas dos-columnas-internas">
        <div>
          <h3 className="subtitulo">Incluido ({incluidas.length})</h3>
          <div className="tabla-envoltura">
            <table className="tabla tabla-compacta">
              <thead>
                <tr>
                  <th>Pieza</th>
                  <th>Tipo</th>
                  <th className="num">Tokens</th>
                  <th className="num">Puntaje</th>
                </tr>
              </thead>
              <tbody>
                {(todas ? incluidas : incluidas.slice(0, PIEZAS_VISIBLES)).map((p) => (
                  <tr key={p.id}>
                    <td>
                      <code>{p.id}</code>
                    </td>
                    <td>{NOMBRE_PIEZA[p.tipo] ?? p.tipo}</td>
                    <td className="num">{fmtEntero(p.tokens)}</td>
                    <td className="num">{p.score ? p.score.toFixed(4) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {incluidas.length > PIEZAS_VISIBLES && (
            <button className="boton-sec chico boton-mas" onClick={() => setTodas(!todas)}>
              {todas ? "Ver menos" : `Ver las ${incluidas.length} piezas`}
            </button>
          )}
        </div>
        <div>
          <h3 className="subtitulo">Quedó fuera por presupuesto</h3>
          {excluidas.length === 0 ? (
            <p>
              <Estado tono="bien">Nada</Estado> <span className="tenue">todo cupo.</span>
            </p>
          ) : (
            <div className="tabla-envoltura">
              <table className="tabla tabla-compacta">
                <thead>
                  <tr>
                    <th>Pieza</th>
                    <th className="num">Tokens</th>
                    <th>Motivo</th>
                  </tr>
                </thead>
                <tbody>
                  {excluidas.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <code>{p.id}</code>
                      </td>
                      <td className="num">{fmtEntero(p.tokens)}</td>
                      <td>{p.motivo}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <h3 className="subtitulo">Fuera por vigencia</h3>
          {porVigencia.length === 0 ? (
            <p className="tenue">Ninguna política derogada o futura.</p>
          ) : (
            <ul className="lista">
              {porVigencia.map((v) => (
                <li key={v.doc_id}>
                  <Estado tono="neutro">No vigente</Estado> <code>{v.doc_id}</code> · {v.motivo}
                </li>
              ))}
            </ul>
          )}
          <p className="nota">El filtro de vigencia corre en la consulta SQL: lo derogado nunca llega al modelo.</p>
        </div>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ recuperación
function Recuperacion({ consultas }: { consultas: ConsultaBusqueda[] }) {
  if (!consultas.length) return null;
  return (
    <section className="tarjeta">
      <header className="tarjeta-cabecera">
        <div>
          <h2>Recuperación híbrida</h2>
          <p className="sub">
            {consultas.length} búsquedas: vectorial (pgvector, coseno) y de texto completo en español, combinadas con RRF. Toca una
            para ver sus resultados.
          </p>
        </div>
      </header>
      {consultas.map((q, i) => (
        <ConsultaVista key={`${q.consulta}-${i}`} q={q} abierta={i === 0} />
      ))}
    </section>
  );
}

function ConsultaVista({ q, abierta }: { q: ConsultaBusqueda; abierta: boolean }) {
  const max = Math.max(1e-9, ...q.resultados.map((r) => r.score_rrf ?? 0));
  const primero = q.resultados[0];
  return (
    <details className="consulta" open={abierta}>
      <summary>
        <b>{nombreConsulta(q.consulta)}</b>
        <span className="tenue">
          {q.resultados.length} resultados{primero ? ` · mejor: ${primero.chunk_id}` : ""}
        </span>
      </summary>
      {q.texto && <p className="consulta-texto">{q.texto}</p>}
      <div className="tabla-envoltura">
        <table className="tabla tabla-compacta">
          <thead>
            <tr>
              <th className="num">#</th>
              <th>Fragmento</th>
              <th>RRF</th>
              <th className="num">Similitud</th>
              <th className="num">Rango vector</th>
              <th className="num">Puntaje texto</th>
              <th className="num">Rango texto</th>
            </tr>
          </thead>
          <tbody>
            {q.resultados.map((r, j) => (
              <tr key={r.chunk_id}>
                <td className="num">{j + 1}</td>
                <td>
                  <code>{r.chunk_id}</code>
                </td>
                <td>
                  <span className="barra-celda">
                    <span className="barra-celda-pista" aria-hidden="true">
                      <i style={{ width: pct((r.score_rrf ?? 0) / max) }} />
                    </span>
                    <span>{decimales(r.score_rrf, 4)}</span>
                  </span>
                </td>
                <td className="num">{decimales(r.similitud, 3)}</td>
                <td className="num">{r.rank_vector ?? "—"}</td>
                <td className="num">{decimales(r.score_texto, 3)}</td>
                <td className="num">{r.rank_texto ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

// ------------------------------------------------------------------ validación
function Validacion({ t }: { t: Traza }) {
  const vs = t.validacion ?? [];
  if (!vs.length) return null;
  return (
    <section className="tarjeta">
      <h2>Validación sin modelo</h2>
      <p className="sub">
        Código determinista: cada cita debe aparecer textual en su fragmento, la política debe estar vigente y la severidad la fija la
        política, no el modelo. Si algo se rechaza, el modelo reintenta con la retroalimentación.
      </p>
      {vs.map((v, i) => {
        const rechazados = v.rechazados ?? [];
        const correcciones = v.correcciones ?? [];
        const propuesta = v.propuesta ?? {};
        return (
          <div key={i} className="validacion">
            {vs.length > 1 && <h3 className="subtitulo">Intento {i + 1}</h3>}
            <div className="mini-kpis">
              <div>
                <span>Propuestos</span>
                <b>{fmtEntero(v.propuestos ?? 0)}</b>
              </div>
              <div>
                <span>Válidos</span>
                <b>{fmtEntero(v.validos ?? 0)}</b>
              </div>
              <div>
                <span>Rechazados</span>
                <b>{fmtEntero(rechazados.length)}</b>
              </div>
              <div>
                <span>Citas verificables</span>
                <b>{fmtPorcentaje(v.tasa_verificable)}</b>
              </div>
            </div>
            <ListaCodigos titulo="Hallazgos propuestos" items={propuesta.hallazgos} />
            <ListaCodigos titulo="Aprobaciones propuestas" items={propuesta.aprobaciones} />
            <ListaCodigos titulo="Citas de política" items={propuesta.citas_politica} />
            {rechazados.length > 0 && (
              <ul className="lista">
                {rechazados.map((r, j) => (
                  <li key={j}>
                    <Estado tono="critico">Rechazado</Estado> <code>{r.item}</code> · {r.motivo}
                  </li>
                ))}
              </ul>
            )}
            {correcciones.length > 0 && (
              <ul className="lista">
                {correcciones.map((c, j) => (
                  <li key={j}>
                    <Estado tono="info">Corregido</Estado> {c}
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </section>
  );
}

function ListaCodigos({ titulo, items }: { titulo: string; items?: string[] }) {
  if (!Array.isArray(items) || !items.length) return null;
  return (
    <div className="lista-codigos">
      <span className="tenue">{titulo}</span>
      <div className="chips-fila">
        {items.map((x, i) => (
          <code key={i}>{x}</code>
        ))}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ alertas, errores y JSON
function AlertasErrores({ t }: { t: Traza }) {
  const alertas = t.alertas ?? [];
  const errores = t.errores ?? [];
  return (
    <section className="tarjeta">
      <h2>Alertas y errores</h2>
      {alertas.length === 0 && errores.length === 0 && (
        <p>
          <Estado tono="bien">Sin alertas ni errores</Estado>
        </p>
      )}
      {alertas.map((a, i) => (
        <article key={i} className="ficha">
          <header className="ficha-titulo">
            <Estado tono={a.tipo === "inyeccion_prompt" ? "aviso" : "critico"}>
              {a.tipo === "inyeccion_prompt" ? "Posible inyección de instrucciones" : "Acción bloqueada"}
            </Estado>
            <span>
              {a.contrato_id}
              {a.seccion ? `, cláusula ${a.seccion}` : ""}
            </span>
          </header>
          <p className="ficha-texto">{a.detalle}</p>
          {a.fragmento && <blockquote className="cita cita-contrato">{a.fragmento}</blockquote>}
        </article>
      ))}
      {errores.map((e, i) => (
        <p key={i}>
          <Estado tono="critico">Error</Estado> {e}
        </p>
      ))}
    </section>
  );
}

function JsonCrudo({ t }: { t: Traza }) {
  const [copiado, setCopiado] = useState(false);
  const texto = useMemo(() => JSON.stringify(t, null, 2), [t]);
  const copiar = () => {
    navigator.clipboard
      ?.writeText(texto)
      .then(() => {
        setCopiado(true);
        window.setTimeout(() => setCopiado(false), 1500);
      })
      .catch(() => undefined);
  };
  return (
    <details className="tarjeta json-crudo">
      <summary>
        Traza completa en JSON <span className="tenue">· {fmtEntero(texto.length)} caracteres</span>
      </summary>
      <div className="json-acciones">
        <button className="boton-sec chico" onClick={copiar}>
          {copiado ? "Copiado" : "Copiar"}
        </button>
      </div>
      <pre className="json">{texto}</pre>
    </details>
  );
}
