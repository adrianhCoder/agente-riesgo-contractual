import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { Estado, Kpi, Puntos } from "../componentes/Comunes";
import {
  fmtEntero,
  fmtFecha,
  fmtRelativa,
  fmtSegundos,
  fmtUsd,
  nombreTipo,
  percentil,
  tokensTotales,
} from "../formato";
import { enlace } from "../ruta";
import type { ResumenTraza } from "../types";

type Medida = "latencia" | "tokens" | "costo";
interface DefMedida {
  clave: Medida;
  etiqueta: string;
  titulo: string;
  valor: (t: ResumenTraza) => number;
  texto: (v: number) => string;
  eje: (v: number) => string;
}
const MEDIDAS: DefMedida[] = [
  {
    clave: "latencia",
    etiqueta: "Latencia",
    titulo: "Latencia por pregunta",
    valor: (t) => t.totales.latencia_ms ?? 0,
    texto: (v) => fmtSegundos(v),
    eje: (v) => fmtSegundos(v, 0),
  },
  {
    clave: "tokens",
    etiqueta: "Tokens",
    titulo: "Tokens por pregunta",
    valor: (t) => tokensTotales(t.totales),
    texto: (v) => `${fmtEntero(v)} tokens`,
    eje: (v) => fmtEntero(v),
  },
  {
    clave: "costo",
    etiqueta: "Costo",
    titulo: "Costo por pregunta",
    valor: (t) => t.totales.costo_usd ?? 0,
    texto: (v) => fmtUsd(v, 4),
    eje: (v) => fmtUsd(v, 3),
  },
];

const BARRAS_MAX = 40;

export function Actividad({ hilo, conversacionConTurnos }: { hilo: string; conversacionConTurnos: boolean }) {
  const [alcance, setAlcance] = useState<"todas" | "conversacion">("todas");
  const [medida, setMedida] = useState<Medida>("latencia");
  const [trazas, setTrazas] = useState<ResumenTraza[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(() => {
    setError(null);
    api
      .trazas(200, alcance === "conversacion" ? hilo : undefined)
      .then(setTrazas)
      .catch((e: Error) => setError(e.message));
  }, [alcance, hilo]);
  useEffect(() => {
    cargar();
  }, [cargar]);

  const resumen = useMemo(() => {
    const t = trazas ?? [];
    const latencias = t.map((x) => x.totales.latencia_ms ?? 0);
    const costo = t.reduce((s, x) => s + (x.totales.costo_usd ?? 0), 0);
    return {
      n: t.length,
      costo,
      entrada: t.reduce((s, x) => s + (x.totales.tokens_entrada ?? 0), 0),
      salida: t.reduce((s, x) => s + (x.totales.tokens_salida ?? 0), 0),
      p50: percentil(latencias, 0.5),
      p95: percentil(latencias, 0.95),
    };
  }, [trazas]);

  return (
    <div className="actividad">
      <div className="barra-herramientas">
        <div className="segmentado" role="group" aria-label="Qué preguntas mostrar">
          <button aria-pressed={alcance === "todas"} onClick={() => setAlcance("todas")}>
            Todas
          </button>
          <button aria-pressed={alcance === "conversacion"} onClick={() => setAlcance("conversacion")} disabled={!conversacionConTurnos}>
            Esta conversación
          </button>
        </div>
        <button className="boton-sec chico" onClick={cargar}>
          Actualizar
        </button>
      </div>

      {error && (
        <div className="tarjeta">
          <Estado tono="critico">No se pudo cargar la actividad</Estado> {error}
        </div>
      )}
      {!trazas && !error && (
        <div className="tarjeta cargando">
          <Puntos /> Cargando…
        </div>
      )}

      {trazas && (
        <>
          <div className="kpis">
            <Kpi
              etiqueta="Preguntas"
              valor={fmtEntero(resumen.n)}
              nota={alcance === "todas" ? "las más recientes, hasta 200" : "en esta conversación"}
            />
            <Kpi
              etiqueta="Costo total"
              valor={fmtUsd(resumen.costo)}
              nota={resumen.n ? `${fmtUsd(resumen.costo / resumen.n)} por pregunta en promedio` : undefined}
            />
            <Kpi
              etiqueta="Tokens"
              valor={fmtEntero(resumen.entrada + resumen.salida)}
              nota={`${fmtEntero(resumen.entrada)} de entrada · ${fmtEntero(resumen.salida)} de salida`}
            />
            <Kpi
              etiqueta="Latencia típica (mediana)"
              valor={fmtSegundos(resumen.p50)}
              nota={resumen.p95 != null ? `el 95 % tarda ${fmtSegundos(resumen.p95)} o menos` : undefined}
            />
          </div>

          {trazas.length === 0 ? (
            <div className="tarjeta vacio">
              <p>Todavía no hay preguntas registradas{alcance === "conversacion" ? " en esta conversación" : ""}.</p>
              <a className="boton" href="#/">
                Hacer una pregunta
              </a>
            </div>
          ) : (
            <>
              <section className="tarjeta">
                <header className="tarjeta-cabecera">
                  <div>
                    <h2>{MEDIDAS.find((m) => m.clave === medida)?.titulo}</h2>
                    <p className="sub">
                      Las {Math.min(trazas.length, BARRAS_MAX)} más recientes, de la más antigua a la más nueva. Toca una barra
                      para ver esa pregunta desglosada.
                    </p>
                  </div>
                  <div className="segmentado" role="group" aria-label="Medida de la gráfica">
                    {MEDIDAS.map((m) => (
                      <button key={m.clave} aria-pressed={medida === m.clave} onClick={() => setMedida(m.clave)}>
                        {m.etiqueta}
                      </button>
                    ))}
                  </div>
                </header>
                <GraficaColumnas trazas={trazas} def={MEDIDAS.find((m) => m.clave === medida) ?? MEDIDAS[0]} />
              </section>

              <section className="tarjeta">
                <header className="tarjeta-cabecera">
                  <div>
                    <h2>Preguntas</h2>
                    <p className="sub">
                      Cada una queda registrada con su <code>request_id</code> en <code>logs/trazas.jsonl</code> (y en Langfuse si
                      hay llaves).
                    </p>
                  </div>
                </header>
                <TablaTrazas trazas={trazas} />
              </section>
            </>
          )}
        </>
      )}
    </div>
  );
}

/** Escala "bonita": tope redondo y 3 a 5 marcas. */
function escala(max: number) {
  if (max <= 0) return { tope: 1, marcas: [0, 1] };
  const bruto = max / 4;
  const potencia = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 2.5, 5, 10].map((f) => f * potencia).find((p) => p >= bruto) ?? bruto;
  const tope = Math.ceil(max / paso - 1e-9) * paso;
  const n = Math.round(tope / paso);
  return { tope, marcas: Array.from({ length: n + 1 }, (_, i) => Number((i * paso).toPrecision(12))) };
}

function GraficaColumnas({ trazas, def }: { trazas: ResumenTraza[]; def: DefMedida }) {
  const datos = useMemo(() => trazas.slice(0, BARRAS_MAX).reverse(), [trazas]);
  const valores = datos.map(def.valor);
  const { tope, marcas } = escala(Math.max(0, ...valores));
  const area = useRef<HTMLDivElement>(null);
  const [activo, setActivo] = useState<{ i: number; x: number } | null>(null);

  const mostrar = (i: number, el: HTMLElement) => {
    const ancho = area.current?.clientWidth ?? 0;
    const x = Math.min(Math.max(el.offsetLeft + el.offsetWidth / 2, 110), Math.max(110, ancho - 110));
    setActivo({ i, x });
  };
  const t = activo ? datos[activo.i] : null;

  return (
    <figure className="grafica">
      <div className="grafica-area" ref={area}>
        {marcas.map((v) => (
          <div key={v} className="grafica-linea" style={{ bottom: `${(v / tope) * 100}%` }}>
            <span>{def.eje(v)}</span>
          </div>
        ))}
        <div className="grafica-barras" onMouseLeave={() => setActivo(null)}>
          {datos.map((d, i) => (
            <a
              key={d.request_id}
              className={`grafica-col ${activo?.i === i ? "activa" : ""}`}
              href={enlace({ vista: "traza", id: d.request_id })}
              aria-label={`${fmtFecha(d.fecha)} · ${d.pregunta} · ${def.texto(valores[i])}`}
              onMouseEnter={(e) => mostrar(i, e.currentTarget)}
              onFocus={(e) => mostrar(i, e.currentTarget)}
              onBlur={() => setActivo(null)}
            >
              <i style={{ height: `${valores[i] > 0 ? Math.max((valores[i] / tope) * 100, 1) : 0}%` }} />
            </a>
          ))}
        </div>
        {t && activo && (
          <div className="tooltip" style={{ left: activo.x }} role="presentation">
            <div className="tooltip-titulo">{t.pregunta}</div>
            <div className="tooltip-fila">
              <span>{fmtRelativa(t.fecha)}</span>
              <span>{nombreTipo(t.tipo)}</span>
            </div>
            <div className="tooltip-fila">
              <span>{fmtSegundos(t.totales.latencia_ms)}</span>
              <span>{fmtEntero(tokensTotales(t.totales))} tokens</span>
              <span>{fmtUsd(t.totales.costo_usd, 4)}</span>
            </div>
          </div>
        )}
      </div>
      <figcaption className="grafica-pie">
        <span>{fmtFecha(datos[0]?.fecha)}</span>
        <span>{fmtFecha(datos[datos.length - 1]?.fecha)}</span>
      </figcaption>
    </figure>
  );
}

function TablaTrazas({ trazas }: { trazas: ResumenTraza[] }) {
  return (
    <div className="tabla-envoltura">
      <table className="tabla responsiva tabla-clicable tabla-trazas">
        <thead>
          <tr>
            <th>Cuándo</th>
            <th>Pregunta</th>
            <th>Tipo</th>
            <th className="num">Latencia</th>
            <th className="num">Tokens</th>
            <th className="num">Costo</th>
            <th>Avisos</th>
          </tr>
        </thead>
        <tbody>
          {trazas.map((t) => {
            const destino = enlace({ vista: "traza", id: t.request_id });
            return (
              <tr key={t.request_id} onClick={() => (window.location.hash = destino)}>
                <td data-k="Cuándo" title={fmtFecha(t.fecha)} className="nowrap">
                  {fmtRelativa(t.fecha)}
                </td>
                <td data-k="Pregunta" className="ancho">
                  <a href={destino} onClick={(e) => e.stopPropagation()}>
                    {t.pregunta}
                  </a>
                  {t.contratos.length > 0 && <span className="tenue"> · {t.contratos.join(", ")}</span>}
                </td>
                <td data-k="Tipo" className="nowrap">
                  {nombreTipo(t.tipo)}
                </td>
                <td data-k="Latencia" className="num">
                  {fmtSegundos(t.totales.latencia_ms)}
                </td>
                <td data-k="Tokens" className="num" title={`${fmtEntero(t.totales.tokens_entrada)} de entrada · ${fmtEntero(t.totales.tokens_salida)} de salida`}>
                  {fmtEntero(tokensTotales(t.totales))}
                </td>
                <td data-k="Costo" className="num">
                  {fmtUsd(t.totales.costo_usd, 4)}
                </td>
                <td data-k="Avisos">
                  <span className="avisos">
                    {t.alertas > 0 && <Estado tono="aviso">{t.alertas === 1 ? "Alerta" : `${t.alertas} alertas`}</Estado>}
                    {t.errores > 0 && <Estado tono="critico">Error</Estado>}
                    {t.totales.uso_respaldo && <Estado tono="aviso">Respaldo</Estado>}
                    {!t.alertas && !t.errores && !t.totales.uso_respaldo && <span className="tenue">—</span>}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
