"use client";

import { useState } from "react";
import { ArrowDownTrayIcon, EnvelopeIcon, MagnifyingGlassIcon, PaperAirplaneIcon, PhoneIcon, SparklesIcon } from "@heroicons/react/24/outline";
import InvitarAPostularseModal from "@/components/dashboard/InvitarAPostularseModal";
import { csvDeFilas, descargarBlob } from "@/lib/descargas";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";
import { ETIQUETA_EN_DESARROLLO } from "@/lib/modulos";

interface Evaluacion {
  status: string;
  score: number | null;
  req_evals: { req_id: string; verdict: string }[];
  evidence: Record<string, string>;
  reasons: string[];
}

interface Resultado {
  candidate_id: string;
  name: string;
  email?: string | null;
  phone?: string | null;
  similarity: number;
  evaluation: Evaluacion | null;
}

interface Respuesta {
  query_hash: string;
  phrase: string;
  requirements: { id: string; texto: string; tipo: string }[];
  discarded: { texto: string }[];
  extracted_with_ai: boolean;
  results: Resultado[];
  outside_ai: number;
}

const ESTADO: Record<string, string> = {
  done: "Evaluado",
  failed: "La IA no pudo evaluarlo",
  no_index: "Sin CV leído por la IA",
  skipped_injection: "CV raro: leelo a mano",
};

const VEREDICTO: Record<string, string> = { si: "Cumple", parcial: "En parte", no: "No cumple", sin_datos: "No se sabe" };

const MAX_EVALUAR = 20;

/** «Buscá con IA»: Talency describe a quién busca y la IA ordena toda la base. */
export default function BuscarConIaPage() {
  const [q, setQ] = useState("");
  const [datos, setDatos] = useState<Respuesta | null>(null);
  const [cargando, setCargando] = useState<"buscar" | "evaluar" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [invitar, setInvitar] = useState<Resultado | null>(null);

  async function buscar(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setCargando("buscar");
    try {
      setDatos((await api.post<Respuesta>("/admin/ai/talent-search", { q })).data);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo buscar."));
    } finally {
      setCargando(null);
    }
  }

  async function evaluar() {
    if (!datos) return;
    setError(null);
    setCargando("evaluar");
    try {
      const ids = datos.results.slice(0, MAX_EVALUAR).map(r => r.candidate_id);
      setDatos((await api.post<Respuesta>(`/admin/ai/talent-search/${datos.query_hash}/evaluate`, { candidate_ids: ids })).data);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo evaluar."));
    } finally {
      setCargando(null);
    }
  }

  function exportar() {
    if (!datos) return;
    const filas: unknown[][] = [["Nombre", "Mail", "Teléfono", "Parecido (%)", "Puntaje IA", "Estado de la IA"]];
    for (const r of datos.results) {
      const ev = r.evaluation;
      filas.push([r.name, r.email ?? "", r.phone ?? "", Math.round(r.similarity * 100),
        ev?.status === "done" && ev.score != null ? ev.score : "", ev ? (ESTADO[ev.status] ?? ev.status) : "Sin evaluar por IA"]);
    }
    descargarBlob(csvDeFilas(filas), "buscar-con-ia.csv");
  }

  const texto = (id: string) => datos?.requirements.find(r => r.id === id)?.texto ?? id;

  return (
    <div className="px-4 sm:px-6 py-8 max-w-5xl">
      <div className="flex items-center gap-2 mb-1">
        <h1 className="text-2xl font-display font-bold text-[#1C2230]">Buscá con IA</h1>
        <span className="text-[10px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-[#E6F4F7] text-[#187B8E]">
          {ETIQUETA_EN_DESARROLLO}
        </span>
      </div>
      <p className="text-[#64748B] text-sm mb-5">
        Describí a quién buscás y la IA ordena toda la base, se haya postulado o no. Solo entran los
        perfiles que aceptaron el uso de IA; al resto los encontrás en Candidatos, que también busca en los CV.
        Para buscar a alguien por nombre, usá Candidatos (acá no pongas nombres).
      </p>

      <form onSubmit={buscar} className="flex flex-col sm:flex-row gap-2 mb-6">
        <input value={q} onChange={e => setQ(e.target.value)} minLength={3} maxLength={1000} required
          placeholder="Ej.: técnico electrónico con experiencia en reparación de placas"
          className="flex-1 border border-[#DDE3EC] rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-[#1E8EA3]" />
        <button type="submit" disabled={cargando !== null}
          className="inline-flex items-center justify-center gap-2 font-bold bg-[#1E8EA3] text-white rounded-xl px-5 py-3 hover:bg-[#187B8E] disabled:opacity-60">
          <MagnifyingGlassIcon className="w-5 h-5" /> {cargando === "buscar" ? "Buscando…" : "Buscar"}
        </button>
      </form>

      {error && <p className="text-sm text-red-600 mb-4">{error}</p>}

      {datos && (
        <>
          <div className="bg-white border border-[#DDE3EC] rounded-2xl p-4 mb-4 text-sm">
            <p className="font-bold text-[#1C2230] mb-2">Lo que entendió{datos.extracted_with_ai ? "" : " (sin IA: se usa la frase entera)"}</p>
            <ul className="flex flex-wrap gap-2">
              {datos.requirements.map(r => (
                <li key={r.id} className={`text-xs font-bold px-2.5 py-1 rounded-full border ${r.tipo === "excluyente" ? "border-[#187B8E] text-[#187B8E]" : "border-[#DDE3EC] text-[#1C2230]"}`}>
                  {r.texto}
                </li>
              ))}
            </ul>
            {datos.discarded.length > 0 && (
              <p className="text-xs text-[#64748B] mt-2">
                <strong>No se usa</strong> (dato protegido): {datos.discarded.map(d => d.texto).join(" · ")}
              </p>
            )}
            <p className="text-xs text-[#64748B] mt-2">
              {datos.outside_ai} perfiles no pasan por la IA (no aceptaron o se opusieron): buscalos en Candidatos.
            </p>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <p className="text-sm text-[#1C2230]"><strong>{datos.results.length}</strong> perfiles por parecido</p>
            {datos.results.length > 0 && (
              <div className="flex flex-wrap gap-2">
              <button onClick={exportar}
                className="inline-flex items-center gap-2 text-sm font-bold text-[#64748B] border border-[#DDE3EC] rounded-xl px-4 py-2 hover:bg-[#FAFBFD]">
                <ArrowDownTrayIcon className="w-4 h-4" /> Exportar CSV
              </button>
              <button onClick={evaluar} disabled={cargando !== null}
                className="inline-flex items-center gap-2 text-sm font-bold text-[#187B8E] border border-[#9ED4DF] bg-[#E6F4F7] rounded-xl px-4 py-2 hover:bg-white disabled:opacity-60">
                <SparklesIcon className="w-4 h-4" />
                {cargando === "evaluar" ? "Evaluando…" : `Evaluar con IA los ${Math.min(MAX_EVALUAR, datos.results.length)} primeros`}
              </button>
              </div>
            )}
          </div>

          <div className="bg-white border border-[#DDE3EC] rounded-2xl divide-y divide-[#DDE3EC]/60 overflow-hidden">
            {datos.results.length === 0 ? (
              <p className="p-8 text-center text-sm text-[#64748B]">Nadie se parece todavía. Probá con otras palabras o en Candidatos.</p>
            ) : datos.results.map(r => (
              <details key={r.candidate_id} className="px-4 py-3 group">
                <summary className="flex flex-wrap items-center gap-3 cursor-pointer list-none">
                  <span className="font-bold text-[#1C2230] flex-1 min-w-[10rem]">{r.name || "Sin nombre"}</span>
                  <span className="text-xs text-[#64748B]">Parecido {Math.round(r.similarity * 100)}%</span>
                  {r.evaluation ? (
                    <span className="text-xs font-bold px-2.5 py-1 rounded-full bg-[#E6F4F7] text-[#187B8E]">
                      {r.evaluation.status === "done" && r.evaluation.score != null
                        ? `IA: ${r.evaluation.score}/100` : ESTADO[r.evaluation.status] ?? r.evaluation.status}
                    </span>
                  ) : (
                    <span className="text-xs px-2.5 py-1 rounded-full bg-slate-100 text-[#1C2230]">Sin evaluar por IA</span>
                  )}
                </summary>
                {(r.email || r.phone) && (
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-2 text-sm text-[#1C2230]">
                    {r.email && (
                      <a href={`mailto:${r.email}`} className="inline-flex items-center gap-1 hover:text-[#187B8E] break-all">
                        <EnvelopeIcon className="w-4 h-4 shrink-0" /> {r.email}
                      </a>
                    )}
                    {r.phone && (
                      <a href={`tel:${r.phone}`} className="inline-flex items-center gap-1 hover:text-[#187B8E]">
                        <PhoneIcon className="w-4 h-4 shrink-0" /> {r.phone}
                      </a>
                    )}
                  </div>
                )}
                <button type="button" onClick={() => setInvitar(r)}
                  className="mt-2 inline-flex items-center gap-1.5 text-xs font-bold text-[#187B8E] hover:underline">
                  <PaperAirplaneIcon className="w-3.5 h-3.5" /> Invitar a postularse
                </button>
                {r.evaluation?.status === "done" && (
                  <ul className="mt-3 space-y-1.5 text-sm">
                    {r.evaluation.req_evals.map(e => (
                      <li key={e.req_id}>
                        <strong>{VEREDICTO[e.verdict] ?? e.verdict}</strong> · {texto(e.req_id)}
                        {r.evaluation!.evidence[e.req_id] && (
                          <span className="block text-xs text-[#64748B] italic">«{r.evaluation!.evidence[e.req_id]}»</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </details>
            ))}
          </div>
          <p className="text-xs text-[#64748B] mt-3">
            Es una ayuda para ordenar: la IA no descarta a nadie ni le escribe a nadie. Edad, género y otros datos protegidos no se usan.
          </p>
        </>
      )}
      {invitar && (
        <InvitarAPostularseModal candidateId={invitar.candidate_id} nombre={invitar.name || "esta persona"}
          onClose={() => setInvitar(null)} />
      )}
    </div>
  );
}
