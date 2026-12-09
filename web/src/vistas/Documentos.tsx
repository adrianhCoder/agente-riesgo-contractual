import { useState } from "react";
import { api } from "../api";
import { Estado, Severidad } from "../componentes/Comunes";
import { contraparte, rfcs } from "../formato";
import type { DocumentoInfo, ResultadoIngesta } from "../types";

export function Documentos({ documentos, onCambio }: { documentos: DocumentoInfo[]; onCambio: () => void }) {
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);

  const politicas = documentos.filter((d) => d.tipo === "politica").sort((a, b) => a.doc_id.localeCompare(b.doc_id));
  const contratos = documentos.filter((d) => d.tipo === "contrato").sort((a, b) => a.doc_id.localeCompare(b.doc_id));

  const resumir = (rs: ResultadoIngesta[]) => {
    const cambios = rs.filter((r) => r.estado !== "sin_cambios");
    return cambios.length
      ? cambios.map((r) => `${r.doc_id ?? r.archivo}: ${r.estado}${r.error ? ` (${r.error})` : ""}`).join(" · ")
      : "Sin cambios: nada que reindexar.";
  };

  async function reindexar() {
    setOcupado(true);
    setMensaje(null);
    try {
      setMensaje(resumir(await api.reindexar()));
      onCambio();
    } catch (e) {
      setMensaje(`Error: ${(e as Error).message}`);
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="documentos">
      <section className="tarjeta">
        <header className="tarjeta-cabecera">
          <div>
            <h2>Políticas</h2>
            <p className="sub">
              Solo las vigentes a la fecha entran a la búsqueda; una política derogada sigue aquí, pero nunca llega al modelo.
            </p>
          </div>
          <button className="boton-sec" onClick={reindexar} disabled={ocupado} title="Reindexa solo los archivos que cambiaron">
            {ocupado ? "Reindexando…" : "Reindexar"}
          </button>
        </header>
        {mensaje && <p className="nota">{mensaje}</p>}
        <div className="tabla-envoltura">
          <table className="tabla responsiva">
            <thead>
              <tr>
                <th>Código</th>
                <th>Título</th>
                <th className="num">Versión</th>
                <th>Vigente desde</th>
                <th>Severidad</th>
                <th>Vigencia</th>
                <th className="num">Numerales</th>
              </tr>
            </thead>
            <tbody>
              {politicas.map((d) => {
                const vigente = d.vigencia === "vigente";
                return (
                  <tr key={d.doc_id} className={vigente ? "" : "fila-inactiva"}>
                    <td data-k="Código">
                      <code>{d.codigo}</code>
                    </td>
                    <td data-k="Título" className="ancho">
                      {d.titulo}
                    </td>
                    <td data-k="Versión" className="num">
                      {d.version ?? "—"}
                    </td>
                    <td data-k="Vigente desde" className="nowrap">
                      {d.vigente_desde ?? "—"}
                    </td>
                    <td data-k="Severidad">{d.severidad ? <Severidad nivel={d.severidad} /> : "—"}</td>
                    <td data-k="Vigencia">
                      {vigente ? (
                        <Estado tono="bien">Vigente</Estado>
                      ) : (
                        <>
                          <Estado tono="neutro">No vigente</Estado>
                          <div className="tenue celda-nota">{d.vigencia}</div>
                        </>
                      )}
                    </td>
                    <td data-k="Numerales" className="num">
                      {d.chunks}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="tarjeta">
        <h2>Contratos</h2>
        <p className="sub">Se cortan por cláusula; las partes y el RFC van en su propio fragmento.</p>
        <div className="tabla-envoltura">
          <table className="tabla responsiva">
            <thead>
              <tr>
                <th>Código</th>
                <th>Título</th>
                <th>Contraparte</th>
                <th>RFC</th>
                <th className="num">Fragmentos</th>
              </tr>
            </thead>
            <tbody>
              {contratos.map((d) => (
                <tr key={d.doc_id}>
                  <td data-k="Código">
                    <code>{d.codigo}</code>
                  </td>
                  <td data-k="Título" className="ancho">
                    {d.titulo}
                  </td>
                  <td data-k="Contraparte">{contraparte(d) ?? "—"}</td>
                  <td data-k="RFC">{rfcs(d).map((r) => <code key={r}>{r}</code>)}</td>
                  <td data-k="Fragmentos" className="num">
                    {d.chunks}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <Agregar onCambio={onCambio} />
    </div>
  );
}

function Agregar({ onCambio }: { onCambio: () => void }) {
  const [tipo, setTipo] = useState<"politica" | "contrato">("politica");
  const [nombre, setNombre] = useState("");
  const [contenido, setContenido] = useState("");
  const [mensaje, setMensaje] = useState<{ ok: boolean; texto: string } | null>(null);
  const [ocupado, setOcupado] = useState(false);

  async function agregar() {
    setOcupado(true);
    setMensaje(null);
    try {
      const r = await api.agregarDocumento(tipo, nombre.trim(), contenido);
      setMensaje({
        ok: !r.error,
        texto: `${r.doc_id ?? r.archivo}: ${r.estado} · ${r.chunks} fragmentos${r.advertencias.length ? ` · avisos: ${r.advertencias.join("; ")}` : ""}`,
      });
      setContenido("");
      setNombre("");
      onCambio();
    } catch (e) {
      setMensaje({ ok: false, texto: (e as Error).message });
    } finally {
      setOcupado(false);
    }
  }

  return (
    <section className="tarjeta">
      <h2>Agregar una política o un contrato</h2>
      <p className="sub">Se indexa al momento y el agente lo usa en la siguiente pregunta, sin cambiar código.</p>
      <div className="formulario">
        <div className="fila">
          <label className="campo">
            <span>Tipo</span>
            <select value={tipo} onChange={(e) => setTipo(e.target.value as "politica" | "contrato")}>
              <option value="politica">Política</option>
              <option value="contrato">Contrato</option>
            </select>
          </label>
          <label className="campo crece">
            <span>Nombre del archivo</span>
            <input placeholder={tipo === "politica" ? "POL-08.md" : "C-04.md"} value={nombre} onChange={(e) => setNombre(e.target.value)} />
          </label>
          <label className="campo">
            <span>O súbelo</span>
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
          </label>
        </div>
        <label className="campo">
          <span>Contenido</span>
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
        </label>
        <div className="fila fila-fin">
          {mensaje && <Estado tono={mensaje.ok ? "bien" : "critico"}>{mensaje.texto}</Estado>}
          <button className="boton" onClick={agregar} disabled={ocupado || !nombre.trim() || contenido.trim().length < 10}>
            {ocupado ? "Indexando…" : "Indexar"}
          </button>
        </div>
      </div>
    </section>
  );
}
