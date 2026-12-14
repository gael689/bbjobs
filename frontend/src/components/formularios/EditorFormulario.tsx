"use client";

import { useState } from "react";
import {
  ArrowDownIcon, ArrowUpIcon, ExclamationTriangleIcon, PlusIcon, TrashIcon,
} from "@heroicons/react/24/outline";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";
import {
  AVISO_PREGUNTAS, TIPO_LABEL, preguntaVacia, type Formulario, type Pregunta, type TipoPregunta,
} from "@/lib/formularios";

const INPUT =
  "w-full border border-[#DDE3EC] rounded-lg px-3 py-2 text-sm text-[#1C2230] focus:outline-none focus:border-[#1E8EA3] bg-white";

interface Props {
  /** `/me/company/jobs/<id>/form` o `/admin/jobs/<id>/form`. */
  base: string;
  inicial: Formulario | null;
  tituloBusqueda: string;
  onGuardado: (f: Formulario) => void;
}

/** Armar o editar el formulario de una búsqueda. Con respuestas, el backend no deja quitar una
 *  pregunta respondida ni cambiarle el tipo u opciones: acá se avisa y se bloquea lo mismo. */
export default function EditorFormulario({ base, inicial, tituloBusqueda, onGuardado }: Props) {
  const [titulo, setTitulo] = useState(inicial?.title ?? `Preguntas para ${tituloBusqueda}`);
  const [instrucciones, setInstrucciones] = useState(inicial?.instructions ?? "");
  const [preguntas, setPreguntas] = useState<Pregunta[]>(
    inicial?.questions.map(q => ({ ...q, guide: q.guide ?? "" })) ?? [preguntaVacia()],
  );
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState(false);
  // Avisos del servidor (dato protegido o pregunta de personalidad), por id de pregunta guardada.
  const [avisos, setAvisos] = useState<Record<string, string>>(() => avisosPorId(inicial));
  const conRespuestas = (inicial?.responses ?? 0) > 0;
  const originales = new Set(inicial?.questions.map(q => q.id) ?? []);

  function cambiar(i: number, p: Partial<Pregunta>) {
    setPreguntas(ps => ps.map((q, j) => (j === i ? { ...q, ...p } : q)));
    setOk(false);
  }

  function mover(i: number, d: -1 | 1) {
    setPreguntas(ps => {
      const n = [...ps];
      const j = i + d;
      if (j < 0 || j >= n.length) return ps;
      [n[i], n[j]] = [n[j], n[i]];
      return n;
    });
  }

  function cambiarTipo(i: number, kind: TipoPregunta) {
    const q = preguntas[i];
    const opciones = kind === "unica" || kind === "multiple";
    cambiar(i, {
      kind,
      options: opciones ? (q.options.length >= 2 ? q.options : ["", ""]) : [],
      expected: opciones ? (kind === "unica" ? q.expected.slice(0, 1) : q.expected) : [],
    });
  }

  function marcarEsperada(i: number, k: number) {
    const q = preguntas[i];
    if (q.kind === "unica") cambiar(i, { expected: q.expected[0] === k ? [] : [k] });
    else cambiar(i, { expected: q.expected.includes(k) ? q.expected.filter(x => x !== k) : [...q.expected, k].sort() });
  }

  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setGuardando(true);
    try {
      const payload = {
        title: titulo.trim(),
        instructions: instrucciones.trim() || null,
        questions: preguntas.map(q => ({
          id: q.id, kind: q.kind, text: q.text.trim(), required: q.required,
          guide: q.kind === "corta" || q.kind === "desarrollo" ? (q.guide || "").trim() || null : null,
          options: q.options.map(o => o.trim()).filter(Boolean), expected: q.expected,
        })),
      };
      const r = await api.put<Formulario>(base, payload);
      setPreguntas(r.data.questions.map(q => ({ ...q, guide: q.guide ?? "" })));
      setAvisos(avisosPorId(r.data));
      setOk(true);
      onGuardado(r.data);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudo guardar el formulario."));
    } finally {
      setGuardando(false);
    }
  }

  return (
    <form onSubmit={guardar} className="space-y-4">
      <div className="bg-[#F7EFE9] border border-[#D4B7A2] rounded-xl p-3 flex gap-2 text-xs text-[#1C2230]">
        <ExclamationTriangleIcon className="w-4 h-4 shrink-0 text-[#B98F72] mt-0.5" />
        <p>{AVISO_PREGUNTAS}</p>
      </div>

      <div className="bg-white border border-[#DDE3EC] rounded-2xl p-4 space-y-3">
        <label className="block">
          <span className="text-xs font-bold text-[#1C2230]">Título</span>
          <input className={INPUT} value={titulo} maxLength={200} required onChange={e => setTitulo(e.target.value)} />
        </label>
        <label className="block">
          <span className="text-xs font-bold text-[#1C2230]">Instrucciones (opcional)</span>
          <textarea className={INPUT} rows={2} maxLength={3000} value={instrucciones}
            placeholder="Ej.: Respondé con tus palabras, no hay respuestas correctas o incorrectas."
            onChange={e => setInstrucciones(e.target.value)} />
        </label>
      </div>

      {preguntas.map((q, i) => {
        const bloqueada = conRespuestas && !!q.id && originales.has(q.id);
        const deOpcion = q.kind === "unica" || q.kind === "multiple";
        return (
          <div key={q.id ?? `nueva-${i}`} className="bg-white border border-[#DDE3EC] rounded-2xl p-4 space-y-3">
            {q.id && avisos[q.id] && (
              <p className="flex gap-1.5 text-xs text-[#8A5A3B] bg-[#F7EFE9] rounded-lg px-2 py-1.5">
                <ExclamationTriangleIcon className="w-4 h-4 shrink-0" /> {avisos[q.id]}
              </p>
            )}
            <div className="flex items-center gap-2">
              <span className="text-xs font-extrabold text-[#1E8EA3]">Pregunta {i + 1}</span>
              <select
                value={q.kind}
                disabled={bloqueada}
                onChange={e => cambiarTipo(i, e.target.value as TipoPregunta)}
                className="border border-[#DDE3EC] rounded-lg px-2 py-1 text-xs bg-white disabled:bg-[#FAFBFD]"
              >
                {Object.entries(TIPO_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
              <label className="flex items-center gap-1 text-xs text-[#64748B] ml-auto">
                <input type="checkbox" className="accent-[#1E8EA3]" checked={q.required}
                  onChange={e => cambiar(i, { required: e.target.checked })} />
                Obligatoria
              </label>
              <button type="button" onClick={() => mover(i, -1)} className="p-1 text-[#64748B] hover:text-[#1E8EA3]" aria-label="Subir">
                <ArrowUpIcon className="w-4 h-4" />
              </button>
              <button type="button" onClick={() => mover(i, 1)} className="p-1 text-[#64748B] hover:text-[#1E8EA3]" aria-label="Bajar">
                <ArrowDownIcon className="w-4 h-4" />
              </button>
              <button type="button" disabled={bloqueada || preguntas.length === 1}
                title={bloqueada ? "Ya tiene respuestas: no se puede quitar" : "Quitar"}
                onClick={() => setPreguntas(ps => ps.filter((_, j) => j !== i))}
                className="p-1 text-[#64748B] hover:text-red-600 disabled:opacity-30" aria-label="Quitar">
                <TrashIcon className="w-4 h-4" />
              </button>
            </div>
            <textarea className={INPUT} rows={2} required maxLength={1000} value={q.text}
              placeholder="Escribí la pregunta" onChange={e => cambiar(i, { text: e.target.value })} />

            {deOpcion ? (
              <div className="space-y-2">
                <p className="text-[11px] text-[#64748B]">
                  Marcá {q.kind === "unica" ? "la respuesta esperada" : "las respuestas esperadas"} (opcional): con eso
                  BBJobs calcula un puntaje sin IA.
                </p>
                {q.options.map((o, k) => (
                  <div key={k} className="flex items-center gap-2">
                    <input
                      type={q.kind === "unica" ? "radio" : "checkbox"}
                      className="accent-[#1E8EA3]"
                      checked={q.expected.includes(k)}
                      onChange={() => marcarEsperada(i, k)}
                      aria-label="Respuesta esperada"
                    />
                    <input className={INPUT} value={o} maxLength={300} disabled={bloqueada} placeholder={`Opción ${k + 1}`}
                      onChange={e => cambiar(i, { options: q.options.map((x, z) => (z === k ? e.target.value : x)) })} />
                    {!bloqueada && q.options.length > 2 && (
                      <button type="button" className="p-1 text-[#64748B] hover:text-red-600" aria-label="Quitar opción"
                        onClick={() => cambiar(i, {
                          options: q.options.filter((_, z) => z !== k),
                          expected: q.expected.filter(x => x !== k).map(x => (x > k ? x - 1 : x)),
                        })}>
                        <TrashIcon className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                ))}
                {!bloqueada && q.options.length < 12 && (
                  <button type="button" onClick={() => cambiar(i, { options: [...q.options, ""] })}
                    className="text-xs font-bold text-[#1E8EA3] hover:underline">
                    + Agregar opción
                  </button>
                )}
              </div>
            ) : (
              <label className="block">
                <span className="text-[11px] font-bold text-[#64748B]">
                  Qué buscás en esta respuesta (lo usa la IA para ordenar; el postulante no lo ve)
                </span>
                <textarea className={INPUT} rows={2} maxLength={1000} value={q.guide ?? ""}
                  placeholder="Ej.: que cuente cómo encontró la falla y qué herramientas usó."
                  onChange={e => cambiar(i, { guide: e.target.value })} />
              </label>
            )}
            {bloqueada && (
              <p className="text-[11px] text-[#64748B]">
                Ya tiene respuestas: podés cambiar el texto, pero no el tipo ni las opciones.
              </p>
            )}
          </div>
        );
      })}

      <div className="flex flex-wrap items-center gap-3">
        {preguntas.length < 30 && (
          <button type="button" onClick={() => setPreguntas(ps => [...ps, preguntaVacia()])}
            className="text-xs font-bold text-[#1E8EA3] border border-[#9ED4DF] rounded-lg px-3 py-2 hover:bg-[#E6F4F7] flex items-center gap-1">
            <PlusIcon className="w-4 h-4" /> Agregar pregunta
          </button>
        )}
        <button type="submit" disabled={guardando}
          className="text-xs font-bold bg-[#1E8EA3] text-white rounded-lg px-4 py-2 hover:bg-[#187B8E] disabled:opacity-60">
          {guardando ? "Guardando…" : inicial ? "Guardar cambios" : "Crear formulario"}
        </button>
        {ok && <span className="text-xs text-[#187B8E] font-semibold">Guardado.</span>}
        {error && <span className="text-xs text-red-600">{error}</span>}
      </div>
    </form>
  );
}

function avisosPorId(f: Formulario | null): Record<string, string> {
  const out: Record<string, string> = {};
  for (const w of f?.warnings ?? []) {
    const q = f?.questions[w.index];
    if (q) out[q.id] = w.motivo;
  }
  return out;
}
