"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ArrowDownTrayIcon, CheckBadgeIcon, LinkIcon, SparklesIcon, TrashIcon, XMarkIcon,
} from "@heroicons/react/24/outline";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";
import WhatsAppButton from "@/components/ui/WhatsAppButton";
import {
  ASOCIADA_LABEL, ESTADO_IA_LABEL, VEREDICTO_LABEL,
  type DetalleRespuesta, type FilaRespuesta, type Formulario,
} from "@/lib/formularios";

function Puntaje({ valor, etiqueta }: { valor: number | null; etiqueta: string }) {
  if (valor == null) return null;
  const color = valor >= 70 ? "bg-[#E6F4F7] text-[#187B8E] border-[#9ED4DF]"
    : valor >= 40 ? "bg-yellow-100 text-yellow-900 border-yellow-200"
      : "bg-[#FAFBFD] text-[#64748B] border-[#DDE3EC]";
  return (
    <span className={`text-[10px] font-bold border px-1.5 py-0.5 rounded-full ${color}`} title={etiqueta}>
      {etiqueta}: {valor}
    </span>
  );
}

/** Lista de respuestas de un formulario, de mayor a menor puntaje, con el detalle al tocar una. */
export default function RespuestasFormulario({ base, form }: { base: string; form: Formulario }) {
  const [filas, setFilas] = useState<FilaRespuesta[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [abierta, setAbierta] = useState<DetalleRespuesta | null>(null);

  const cargar = useCallback(() => {
    api.get<FilaRespuesta[]>(`${base}/responses`)
      .then(r => setFilas(r.data))
      .catch(e => setError(mensajeDeError(e, "No se pudieron cargar las respuestas.")));
  }, [base]);

  useEffect(() => { cargar(); }, [cargar]);

  async function abrir(id: string) {
    try {
      setAbierta((await api.get<DetalleRespuesta>(`${base}/responses/${id}`)).data);
    } catch (e) {
      setError(mensajeDeError(e, "No se pudo abrir la respuesta."));
    }
  }

  async function confirmar(f: FilaRespuesta) {
    try {
      await api.post(`${base}/responses/${f.id}/link`);
      cargar();
    } catch (e) {
      setError(mensajeDeError(e, "No se pudo asociar."));
    }
  }

  async function borrar(f: FilaRespuesta) {
    if (!window.confirm(`¿Borrar la respuesta de ${f.name}? No se puede deshacer.`)) return;
    try {
      await api.delete(`${base}/responses/${f.id}`);
      setAbierta(null);
      cargar();
    } catch (e) {
      setError(mensajeDeError(e, "No se pudo borrar."));
    }
  }

  async function descargar() {
    try {
      const r = await api.get(`${base}/responses.csv`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data as Blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `respuestas-${form.title.replace(/[^\w-]+/g, "-").slice(0, 40)}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(mensajeDeError(e, "No se pudo descargar."));
    }
  }

  if (error) return <p className="text-sm text-red-600">{error}</p>;
  if (filas == null) return <p className="text-sm text-[#64748B]">Cargando respuestas…</p>;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-sm text-[#64748B]">
          {filas.length === 0 ? "Todavía nadie respondió." : `${filas.length} respuesta${filas.length === 1 ? "" : "s"}, de mayor a menor puntaje.`}
        </p>
        {filas.length > 0 && (
          <button type="button" onClick={descargar}
            className="text-xs font-bold text-[#1E8EA3] flex items-center gap-1 hover:underline">
            <ArrowDownTrayIcon className="w-4 h-4" /> Descargar (Excel)
          </button>
        )}
      </div>

      <div className="bg-white border border-[#DDE3EC] rounded-2xl divide-y divide-[#DDE3EC]/60">
        {filas.map(f => (
          <div key={f.id} className="px-4 py-3 flex flex-wrap items-center gap-3 hover:bg-[#FAFBFD]">
            <button type="button" onClick={() => abrir(f.id)} className="text-left min-w-0 flex-1">
              <p className="font-bold text-[#1C2230] truncate">{f.name}</p>
              <p className="text-xs text-[#64748B] truncate">
                {f.email} · {new Date(f.submitted_at).toLocaleString("es-AR", { dateStyle: "short", timeStyle: "short" })}
              </p>
              <div className="flex flex-wrap gap-1 mt-1">
                <Puntaje valor={f.choice_score} etiqueta="Opciones" />
                <Puntaje valor={f.ai_score} etiqueta="IA" />
                {f.ai_status !== "evaluada" && f.ai_status !== "sin_preguntas" && (
                  <span className="text-[10px] text-[#64748B] border border-[#DDE3EC] px-1.5 py-0.5 rounded-full">
                    {ESTADO_IA_LABEL[f.ai_status] ?? f.ai_status}
                  </span>
                )}
                {f.link_source && (
                  <span className="text-[10px] font-semibold text-[#187B8E] bg-[#E6F4F7] px-1.5 py-0.5 rounded-full flex items-center gap-0.5">
                    <CheckBadgeIcon className="w-3 h-3" /> {ASOCIADA_LABEL[f.link_source]}
                    {f.application_id ? " · se postuló" : ""}
                  </span>
                )}
              </div>
            </button>
            {f.suggestion && !f.candidate_id && (
              <button type="button" onClick={() => confirmar(f)}
                title="Hay un usuario con el mismo nombre. Confirmá sólo si sabés que es la misma persona."
                className="text-[11px] font-bold text-[#1C2230] border border-[#D4B7A2] bg-[#F7EFE9] rounded-lg px-2 py-1 flex items-center gap-1">
                <LinkIcon className="w-3.5 h-3.5" /> ¿Es {f.suggestion.name}? Asociar
              </button>
            )}
            {f.whatsapp && <WhatsAppButton size="xs" phone={f.whatsapp} message={`Hola ${f.name.split(" ")[0]}, te escribo por la búsqueda.`} />}
          </div>
        ))}
      </div>

      {abierta && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={() => setAbierta(null)}>
          <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[85vh] overflow-y-auto p-6" onClick={e => e.stopPropagation()}>
            <div className="flex items-start justify-between mb-4">
              <div>
                <h3 className="font-display font-bold text-lg text-[#1C2230]">{abierta.name}</h3>
                <p className="text-xs text-[#64748B]">{abierta.email}{abierta.whatsapp ? ` · ${abierta.whatsapp}` : ""}</p>
              </div>
              <button type="button" onClick={() => setAbierta(null)} aria-label="Cerrar"><XMarkIcon className="w-5 h-5 text-[#64748B]" /></button>
            </div>
            <div className="space-y-4">
              {form.questions.map(q => {
                const a = abierta.answers.find(x => x.question_id === q.id);
                return (
                  <div key={q.id}>
                    <p className="text-xs font-bold text-[#1C2230] mb-1">{q.text}</p>
                    {!a ? <p className="text-sm text-[#64748B] italic">Sin responder</p>
                      : q.kind === "unica" || q.kind === "multiple" ? (
                        <p className="text-sm text-[#1C2230]">
                          {a.selected.map(i => q.options[i]).join(", ") || "—"}
                          {q.expected.length > 0 && (
                            <span className="text-[11px] text-[#64748B]"> (esperada: {q.expected.map(i => q.options[i]).join(", ")})</span>
                          )}
                        </p>
                      ) : (
                        <>
                          <p className="text-sm text-[#1C2230] whitespace-pre-wrap">{a.text || "—"}</p>
                          {a.ai_verdict && (
                            <p className="mt-1 text-[11px] text-[#187B8E] flex gap-1">
                              <SparklesIcon className="w-3.5 h-3.5 shrink-0" />
                              <span><b>{VEREDICTO_LABEL[a.ai_verdict]}</b>{a.ai_quote ? ` — «${a.ai_quote}»` : ""}</span>
                            </p>
                          )}
                        </>
                      )}
                  </div>
                );
              })}
            </div>
            <p className="mt-5 text-[11px] text-[#64748B]">
              La IA sólo ordena y cita la respuesta: la decisión es tuya.
            </p>
            <button type="button" onClick={() => borrar(abierta)}
              className="mt-4 text-xs font-bold text-red-600 flex items-center gap-1 hover:underline">
              <TrashIcon className="w-4 h-4" /> Borrar esta respuesta
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
