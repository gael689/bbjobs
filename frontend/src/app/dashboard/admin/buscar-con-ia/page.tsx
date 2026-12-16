"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowDownTrayIcon, DocumentTextIcon, EnvelopeIcon, MagnifyingGlassIcon, PaperAirplaneIcon, PhoneIcon,
  SparklesIcon, UserCircleIcon,
} from "@heroicons/react/24/outline";
import CandidateProfileModal from "@/components/dashboard/CandidateProfileModal";
import { BotonesVoto, ProgresoVotos, useVotos } from "@/components/admin-ia/VotoIA";
import WhatsAppButton from "@/components/ui/WhatsAppButton";
import { abrirCv } from "@/lib/cv";
import { BUSQUEDAS_RAPIDAS } from "@/lib/busquedasRapidas";
import InvitarAPostularseModal from "@/components/dashboard/InvitarAPostularseModal";
import { csvDeFilas, descargarBlob } from "@/lib/descargas";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";
import type { CandidateFullProfile } from "../types";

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
  similarity: number | null;
  in_text: boolean;
  has_cv: boolean;
  ai_excluded: boolean;
  evaluation: Evaluacion | null;
}

interface Respuesta {
  query_hash: string;
  phrase: string;
  requirements: { id: string; texto: string; tipo: string }[];
  discarded: { texto: string }[];
  extracted_with_ai: boolean;
  results: Resultado[];
  text_matches: number;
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

/** Buscador general: toda la base, por lo que dicen el perfil y el CV y por parecido con IA. */
export default function BuscarConIaPage() {
  const [q, setQ] = useState("");
  const [datos, setDatos] = useState<Respuesta | null>(null);
  const [cargando, setCargando] = useState<"buscar" | "evaluar" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [invitar, setInvitar] = useState<Resultado | null>(null);
  const [zonas, setZonas] = useState<{ id: string; name: string }[]>([]);
  const [zona, setZona] = useState("");
  const [conCv, setConCv] = useState(false);
  const [perfil, setPerfil] = useState<CandidateFullProfile | null>(null);
  const [cargandoPerfil, setCargandoPerfil] = useState(false);

  const { votos, votar, error: errorVoto } = useVotos(datos ? { query_hash: datos.query_hash } : null);

  const filtros = { zone_id: zona || undefined, has_cv: conCv };

  async function pedir(frase: string, con = filtros) {
    setError(null);
    setCargando("buscar");
    try {
      setDatos((await api.post<Respuesta>("/admin/ai/talent-search", { q: frase, ...con })).data);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo buscar."));
    } finally {
      setCargando(null);
    }
  }

  function buscar(e: React.FormEvent) {
    e.preventDefault();
    pedir(q);
  }

  useEffect(() => {
    api.get("/catalogs/zones").then(r => setZonas(r.data)).catch(() => {});
    // La búsqueda rápida del Inicio llega con ?q=.
    const frase = new URLSearchParams(window.location.search).get("q")?.trim();
    if (!frase || frase.length < 3) return;
    api.post<Respuesta>("/admin/ai/talent-search", { q: frase })
      .then(r => { setQ(frase); setDatos(r.data); })
      .catch(err => setError(mensajeDeError(err, "No se pudo buscar.")));
  }, []);

  async function verPerfil(id: string) {
    setPerfil(null);
    setCargandoPerfil(true);
    try {
      setPerfil((await api.get<CandidateFullProfile>(`/admin/candidates/${id}`)).data);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo abrir el perfil."));
    } finally {
      setCargandoPerfil(false);
    }
  }

  async function verCv(id: string) {
    setError(null);
    try {
      await abrirCv(`/admin/candidates/${id}/cv/link`);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo abrir el CV."));
    }
  }

  const evaluables = datos?.results.filter(r => !r.ai_excluded && r.similarity != null).slice(0, MAX_EVALUAR) ?? [];

  async function evaluar() {
    if (!datos) return;
    setError(null);
    setCargando("evaluar");
    try {
      const ids = evaluables.map(r => r.candidate_id);
      setDatos((await api.post<Respuesta>(`/admin/ai/talent-search/${datos.query_hash}/evaluate`,
        { candidate_ids: ids, ...filtros })).data);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo evaluar."));
    } finally {
      setCargando(null);
    }
  }

  function exportar() {
    if (!datos) return;
    const filas: unknown[][] = [["Nombre", "Mail", "Teléfono", "Lo nombra", "Tiene CV", "Parecido (%)", "Puntaje IA", "Estado de la IA"]];
    for (const r of datos.results) {
      const ev = r.evaluation;
      filas.push([r.name, r.email ?? "", r.phone ?? "", r.in_text ? "Sí" : "No", r.has_cv ? "Sí" : "No",
        r.similarity == null ? "" : Math.round(r.similarity * 100),
        ev?.status === "done" && ev.score != null ? ev.score : "", ev ? (ESTADO[ev.status] ?? ev.status) : "Sin evaluar por IA"]);
    }
    descargarBlob(csvDeFilas(filas), "buscador-general.csv");
  }

  const texto = (id: string) => datos?.requirements.find(r => r.id === id)?.texto ?? id;

  return (
    <div className="px-4 sm:px-6 py-8 max-w-5xl">
      <h1 className="text-2xl font-display font-bold text-[#1C2230] mb-1">Buscador general</h1>
      <p className="text-[#64748B] text-sm mb-5">
        Busca en toda la base, se haya postulado o no: primero quienes lo dicen en su perfil o en su CV, y
        después los parecidos que encuentra la IA. Para buscar por nombre o filtrar por edad, usá{" "}
        <Link href="/dashboard/admin/candidatos" className="font-bold text-[#187B8E] hover:underline">Candidatos</Link>.
      </p>

      <form onSubmit={buscar} className="mb-6 space-y-2">
        <div className="flex flex-col sm:flex-row gap-2">
          <input value={q} onChange={e => setQ(e.target.value)} minLength={3} maxLength={1000} required
            aria-label="A quién buscás"
            placeholder="Ej.: técnico electromecánico"
            className="flex-1 border border-[#DDE3EC] rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-[#1E8EA3]" />
          <button type="submit" disabled={cargando !== null}
            className="inline-flex items-center justify-center gap-2 font-bold bg-[#1E8EA3] text-white rounded-xl px-5 py-3 hover:bg-[#187B8E] disabled:opacity-60">
            <MagnifyingGlassIcon className="w-5 h-5" /> {cargando === "buscar" ? "Buscando…" : "Buscar"}
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <select value={zona} onChange={e => {
              setZona(e.target.value);
              if (datos) pedir(q, { zone_id: e.target.value || undefined, has_cv: conCv });
            }} aria-label="Zona"
            className="border border-[#DDE3EC] rounded-lg px-3 py-2 bg-white">
            <option value="">Todas las zonas</option>
            {zonas.map(z => <option key={z.id} value={z.id}>{z.name}</option>)}
          </select>
          <label className="inline-flex items-center gap-2 text-[#1C2230]">
            <input type="checkbox" checked={conCv} onChange={e => {
              setConCv(e.target.checked);
              if (datos) pedir(q, { zone_id: zona || undefined, has_cv: e.target.checked });
            }} /> Solo con CV
          </label>
        </div>
        <div className="flex flex-wrap gap-2" aria-label="Búsquedas rápidas">
          {BUSQUEDAS_RAPIDAS.map(frase => (
            <button key={frase} type="button" disabled={cargando !== null}
              onClick={() => { setQ(frase); pedir(frase); }}
              className="text-xs font-bold text-[#187B8E] border border-[#9ED4DF] bg-white rounded-full px-3 py-1.5 hover:bg-[#E6F4F7] disabled:opacity-60">
              {frase}
            </button>
          ))}
        </div>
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
            {datos.outside_ai > 0 && (
              <p className="text-xs text-[#64748B] mt-2">
                {datos.outside_ai} perfiles se opusieron a la IA: aparecen solo si lo dicen en el perfil o el CV.
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <p className="text-sm text-[#1C2230]">
              <strong>{datos.text_matches}</strong> {datos.text_matches === 1 ? "perfil lo nombra" : "perfiles lo nombran"} ·
              se muestran {datos.results.length}
            </p>
            {datos.results.length > 0 && (
              <div className="flex flex-wrap gap-2">
              <button onClick={exportar}
                className="inline-flex items-center gap-2 text-sm font-bold text-[#64748B] border border-[#DDE3EC] rounded-xl px-4 py-2 hover:bg-[#FAFBFD]">
                <ArrowDownTrayIcon className="w-4 h-4" /> Exportar CSV
              </button>
              <button onClick={evaluar} disabled={cargando !== null || evaluables.length === 0}
                className="inline-flex items-center gap-2 text-sm font-bold text-[#187B8E] border border-[#9ED4DF] bg-[#E6F4F7] rounded-xl px-4 py-2 hover:bg-white disabled:opacity-60">
                <SparklesIcon className="w-4 h-4" />
                {cargando === "evaluar" ? "Evaluando…" : `Evaluar con IA los ${evaluables.length} primeros`}
              </button>
              </div>
            )}
          </div>

          <ProgresoVotos ids={datos.results.filter(r => !r.ai_excluded).map(r => r.candidate_id)} votos={votos} error={errorVoto} />

          <div className="bg-white border border-[#DDE3EC] rounded-2xl divide-y divide-[#DDE3EC]/60 overflow-hidden">
            {datos.results.length === 0 ? (
              <p className="p-8 text-center text-sm text-[#64748B]">Nadie coincide. Probá con menos palabras o sacá los filtros.</p>
            ) : datos.results.map((r, i) => (
              <div key={r.candidate_id} className="px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-bold text-[#1C2230] flex-1 min-w-[10rem]">{r.name || "Sin nombre"}</span>
                  {r.in_text && <span className="text-xs font-bold px-2 py-0.5 rounded-full border border-[#9ED4DF] text-[#187B8E]">Lo nombra</span>}
                  {r.similarity != null && <span className="text-xs text-[#64748B]">Parecido {Math.round(r.similarity * 100)}%</span>}
                  <span className={`text-xs px-2.5 py-1 rounded-full ${r.evaluation ? "font-bold bg-[#E6F4F7] text-[#187B8E]" : "bg-slate-100 text-[#1C2230]"}`}>
                    {r.evaluation
                      ? r.evaluation.status === "done" && r.evaluation.score != null
                        ? `IA: ${r.evaluation.score}/100` : ESTADO[r.evaluation.status] ?? r.evaluation.status
                      : r.ai_excluded ? "Se opuso a la IA" : "Sin evaluar por IA"}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-2 mt-2">
                  {r.has_cv ? (
                    <button type="button" onClick={() => verCv(r.candidate_id)}
                      className="inline-flex items-center gap-1.5 text-xs font-bold bg-[#1E8EA3] text-white rounded-lg px-3 py-1.5 hover:bg-[#187B8E]">
                      <DocumentTextIcon className="w-3.5 h-3.5" /> Ver CV
                    </button>
                  ) : <span className="text-xs text-[#64748B] px-1">Sin CV</span>}
                  <button type="button" onClick={() => verPerfil(r.candidate_id)}
                    className="inline-flex items-center gap-1.5 text-xs font-bold text-[#187B8E] border border-[#9ED4DF] rounded-lg px-3 py-1.5 hover:bg-[#E6F4F7]">
                    <UserCircleIcon className="w-3.5 h-3.5" /> Ver perfil
                  </button>
                  <button type="button" onClick={() => setInvitar(r)}
                    className="inline-flex items-center gap-1.5 text-xs font-bold text-[#187B8E] border border-[#DDE3EC] rounded-lg px-3 py-1.5 hover:bg-[#E6F4F7]">
                    <PaperAirplaneIcon className="w-3.5 h-3.5" /> Invitar
                  </button>
                  {r.phone && <WhatsAppButton size="xs" phone={r.phone} message={`Hola ${r.name.split(" ")[0]}, te escribo de BBJobs.`} />}
                  {r.email && (
                    <a href={`mailto:${r.email}`} className="inline-flex items-center gap-1 text-xs text-[#1C2230] hover:text-[#187B8E] break-all">
                      <EnvelopeIcon className="w-3.5 h-3.5 shrink-0" /> {r.email}
                    </a>
                  )}
                  {r.phone && (
                    <a href={`tel:${r.phone}`} className="inline-flex items-center gap-1 text-xs text-[#1C2230] hover:text-[#187B8E]">
                      <PhoneIcon className="w-3.5 h-3.5 shrink-0" /> {r.phone}
                    </a>
                  )}
                </div>
                {!r.ai_excluded && (
                  <div className="mt-2">
                    <BotonesVoto voto={votos.find(v => v.candidate_id === r.candidate_id)}
                      onVotar={(vote, reason) => votar(r.candidate_id, vote, i + 1, reason)} />
                  </div>
                )}
                {r.evaluation?.status === "done" && (
                  <details className="mt-2">
                  <summary className="cursor-pointer text-xs font-bold text-[#64748B]">Qué cumple, según la IA</summary>
                  <ul className="mt-2 space-y-1.5 text-sm">
                    {r.evaluation.req_evals.map(e => (
                      <li key={e.req_id}>
                        <strong>{VEREDICTO[e.verdict] ?? e.verdict}</strong> · {texto(e.req_id)}
                        {r.evaluation!.evidence[e.req_id] && (
                          <span className="block text-xs text-[#64748B] italic">«{r.evaluation!.evidence[e.req_id]}»</span>
                        )}
                      </li>
                    ))}
                  </ul>
                  </details>
                )}
              </div>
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
      <CandidateProfileModal
        profile={perfil}
        loading={cargandoPerfil}
        onClose={() => setPerfil(null)}
        cvLinkEndpoint={perfil ? `/admin/candidates/${perfil.id}/cv/link` : undefined}
        showCompletion
      />
    </div>
  );
}
