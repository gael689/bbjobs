"use client";

import { useEffect, useState } from "react";
import { CheckCircleIcon } from "@heroicons/react/24/outline";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";
import {
  TEXTO_CONSENTIMIENTO_IA, textoConsentimiento, type FormularioPublico,
} from "@/lib/formularios";

const INPUT =
  "w-full border border-[#DDE3EC] rounded-lg px-3 py-2 text-sm text-[#1C2230] focus:outline-none focus:border-[#1E8EA3] bg-white";

type Respuestas = Record<string, { text?: string; selected?: number[] }>;

/** El formulario que responde el postulante, con o sin cuenta en BBJobs. */
export default function FormularioPublicoClient({ token }: { token: string }) {
  const [form, setForm] = useState<FormularioPublico | null>(null);
  const [noExiste, setNoExiste] = useState(false);
  const [nombre, setNombre] = useState("");
  const [email, setEmail] = useState("");
  const [whatsapp, setWhatsapp] = useState("");
  const [respuestas, setRespuestas] = useState<Respuestas>({});
  const [acepto, setAcepto] = useState(false);
  const [aceptoIa, setAceptoIa] = useState(false);
  const [website, setWebsite] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [enviado, setEnviado] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<FormularioPublico>(`/forms/${encodeURIComponent(token)}`)
      .then(r => setForm(r.data))
      .catch(() => setNoExiste(true));
  }, [token]);

  function texto(id: string, v: string) {
    setRespuestas(r => ({ ...r, [id]: { text: v } }));
  }

  function marcar(id: string, k: number, unica: boolean) {
    setRespuestas(r => {
      const actual = r[id]?.selected ?? [];
      const selected = unica ? [k] : actual.includes(k) ? actual.filter(x => x !== k) : [...actual, k];
      return { ...r, [id]: { selected } };
    });
  }

  async function enviar(e: React.FormEvent) {
    e.preventDefault();
    if (!form) return;
    setError(null);
    setEnviando(true);
    try {
      await api.post(`/forms/${encodeURIComponent(token)}/responses`, {
        name: nombre, email, whatsapp: whatsapp || null, accept_terms: acepto, ai_consent: aceptoIa, website,
        answers: form.questions
          .filter(q => {
            const r = respuestas[q.id];
            return r && ((r.text ?? "").trim() || (r.selected ?? []).length);
          })
          .map(q => ({ question_id: q.id, text: respuestas[q.id]?.text, selected: respuestas[q.id]?.selected ?? [] })),
      });
      setEnviado(true);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo enviar. Probá de nuevo."));
    } finally {
      setEnviando(false);
    }
  }

  if (noExiste) {
    return (
      <main className="max-w-2xl mx-auto px-4 py-16 text-center">
        <h1 className="text-2xl font-display font-bold text-[#1C2230] mb-2">Formulario no encontrado</h1>
        <p className="text-[#64748B]">Revisá el link que te pasaron.</p>
      </main>
    );
  }
  if (!form) return <main className="max-w-2xl mx-auto px-4 py-16 text-center text-[#64748B]">Cargando…</main>;

  if (enviado) {
    return (
      <main className="max-w-2xl mx-auto px-4 py-16 text-center">
        <CheckCircleIcon className="w-12 h-12 text-[#1E8EA3] mx-auto mb-3" />
        <h1 className="text-2xl font-display font-bold text-[#1C2230] mb-2">¡Gracias! Recibimos tus respuestas.</h1>
        <p className="text-[#64748B]">Si querés cambiar algo, podés volver a completarlo con el mismo mail.</p>
      </main>
    );
  }

  return (
    <main className="max-w-2xl mx-auto px-4 py-10">
      <p className="text-xs font-bold uppercase tracking-wider text-[#1E8EA3] mb-1">
        {form.job_title}{form.company_name ? ` · ${form.company_name}` : ""}
      </p>
      <h1 className="text-2xl font-display font-bold text-[#1C2230] mb-2">{form.title}</h1>
      {form.instructions && <p className="text-[#64748B] whitespace-pre-wrap mb-6">{form.instructions}</p>}

      {!form.open ? (
        <p className="bg-[#FAFBFD] border border-[#DDE3EC] rounded-xl p-4 text-sm text-[#64748B]">
          Este formulario ya no recibe respuestas.
        </p>
      ) : (
        <form onSubmit={enviar} className="space-y-5">
          <div className="bg-white border border-[#DDE3EC] rounded-2xl p-4 space-y-3">
            <label className="block">
              <span className="text-sm font-bold text-[#1C2230]">Nombre y apellido *</span>
              <input className={INPUT} required minLength={2} maxLength={200} value={nombre} onChange={e => setNombre(e.target.value)} />
            </label>
            <label className="block">
              <span className="text-sm font-bold text-[#1C2230]">Mail *</span>
              <input className={INPUT} type="email" required maxLength={255} value={email} onChange={e => setEmail(e.target.value)} />
              <span className="text-[11px] text-[#64748B]">Si tenés cuenta en BBJobs, usá el mismo mail.</span>
            </label>
            <label className="block">
              <span className="text-sm font-bold text-[#1C2230]">WhatsApp</span>
              <input className={INPUT} type="tel" maxLength={40} value={whatsapp} onChange={e => setWhatsapp(e.target.value)} />
            </label>
            {/* Trampa para bots: invisible para las personas. */}
            <input type="text" tabIndex={-1} autoComplete="off" aria-hidden="true" value={website}
              onChange={e => setWebsite(e.target.value)} className="hidden" />
          </div>

          {form.questions.map((q, i) => (
            <div key={q.id} className="bg-white border border-[#DDE3EC] rounded-2xl p-4">
              <p className="text-sm font-bold text-[#1C2230] mb-2">
                {i + 1}. {q.text}{q.required ? " *" : ""}
              </p>
              {q.kind === "corta" && (
                <input className={INPUT} maxLength={5000} required={q.required}
                  value={respuestas[q.id]?.text ?? ""} onChange={e => texto(q.id, e.target.value)} />
              )}
              {q.kind === "desarrollo" && (
                <textarea className={INPUT} rows={4} maxLength={5000} required={q.required}
                  value={respuestas[q.id]?.text ?? ""} onChange={e => texto(q.id, e.target.value)} />
              )}
              {(q.kind === "unica" || q.kind === "multiple") && (
                <div className="space-y-1.5">
                  {q.options.map((o, k) => (
                    <label key={k} className="flex items-center gap-2 text-sm text-[#1C2230] cursor-pointer">
                      <input
                        type={q.kind === "unica" ? "radio" : "checkbox"}
                        name={q.id}
                        className="accent-[#1E8EA3]"
                        checked={(respuestas[q.id]?.selected ?? []).includes(k)}
                        onChange={() => marcar(q.id, k, q.kind === "unica")}
                      />
                      {o}
                    </label>
                  ))}
                </div>
              )}
            </div>
          ))}

          <div className="bg-[#FAFBFD] border border-[#DDE3EC] rounded-2xl p-4 space-y-3 text-sm text-[#1C2230]">
            <label className="flex gap-2 items-start">
              <input type="checkbox" className="mt-1 accent-[#1E8EA3]" required checked={acepto} onChange={e => setAcepto(e.target.checked)} />
              <span>{textoConsentimiento(form.company_name)}</span>
            </label>
            <label className="flex gap-2 items-start">
              <input type="checkbox" className="mt-1 accent-[#1E8EA3]" checked={aceptoIa} onChange={e => setAceptoIa(e.target.checked)} />
              <span>{TEXTO_CONSENTIMIENTO_IA} <span className="text-[#64748B]">(opcional)</span></span>
            </label>
          </div>

          {error && <p className="text-sm text-red-600">{error}</p>}
          <button type="submit" disabled={enviando}
            className="w-full sm:w-auto font-bold bg-[#1E8EA3] text-white rounded-xl px-6 py-3 hover:bg-[#187B8E] disabled:opacity-60">
            {enviando ? "Enviando…" : "Enviar respuestas"}
          </button>
        </form>
      )}
    </main>
  );
}
