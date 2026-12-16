"use client";

import { useCallback, useEffect, useState } from "react";
import { HandThumbDownIcon, HandThumbUpIcon } from "@heroicons/react/24/outline";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";

/** «Está bien / No va»: Talency marca lo que ordenó la IA, y con eso se la ajusta. */
export interface Voto { candidate_id: string; vote: 1 | -1; reason: string | null }
export type ContextoVoto = { job_id: string } | { query_hash: string };

const MOTIVOS: [string, string][] = [
  ["oficio", "No es del oficio"], ["experiencia", "Poca experiencia"], ["titulo", "Falta título o carnet"],
  ["zona", "Queda lejos"], ["otro", "Otro"],
];

export function useVotos(contexto: ContextoVoto | null) {
  const clave = contexto ? JSON.stringify(contexto) : null;
  const [guardado, setGuardado] = useState<{ clave: string; votos: Voto[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!clave) return;
    let vigente = true;
    api.get<Voto[]>("/admin/ai/votes", { params: JSON.parse(clave) })
      .then(r => { if (vigente) setGuardado({ clave, votos: r.data }); })
      .catch(() => {});
    return () => { vigente = false; };
  }, [clave]);

  const votar = useCallback(async (candidateId: string, vote: 1 | -1 | 0, position: number, reason?: string) => {
    if (!clave) return;
    setError(null);
    try {
      const r = await api.put<Voto[]>("/admin/ai/votes",
        { ...JSON.parse(clave), candidate_id: candidateId, vote, position, reason });
      setGuardado({ clave, votos: r.data });
    } catch (e) {
      setError(mensajeDeError(e, "No se pudo guardar. Probá de nuevo."));
    }
  }, [clave]);

  const votos = guardado && guardado.clave === clave ? guardado.votos : [];
  return { votos, votar, error };
}

export function BotonesVoto({ voto, onVotar }: {
  voto: Voto | undefined; onVotar: (vote: 1 | -1 | 0, reason?: string) => void;
}) {
  const boton = "inline-flex items-center gap-1.5 text-xs font-bold rounded-lg px-3 py-1.5 border transition-colors";
  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="¿Está bien este resultado?">
      <button type="button" aria-pressed={voto?.vote === 1} onClick={() => onVotar(voto?.vote === 1 ? 0 : 1)}
        className={`${boton} ${voto?.vote === 1 ? "bg-green-700 border-green-700 text-white" : "border-green-300 text-green-800 hover:bg-green-50"}`}>
        <HandThumbUpIcon className="w-3.5 h-3.5" /> Está bien
      </button>
      <button type="button" aria-pressed={voto?.vote === -1} onClick={() => onVotar(voto?.vote === -1 ? 0 : -1)}
        className={`${boton} ${voto?.vote === -1 ? "bg-red-700 border-red-700 text-white" : "border-red-300 text-red-800 hover:bg-red-50"}`}>
        <HandThumbDownIcon className="w-3.5 h-3.5" /> No va
      </button>
      {voto?.vote === -1 && (
        <>
          <span className="text-xs text-[#64748B]">¿Por qué?</span>
          {MOTIVOS.map(([valor, texto]) => (
            <button key={valor} type="button" aria-pressed={voto.reason === valor} onClick={() => onVotar(-1, valor)}
              className={`text-xs rounded-full px-2.5 py-1 border ${voto.reason === valor ? "bg-[#1C2230] border-[#1C2230] text-white font-bold" : "border-[#DDE3EC] text-[#1C2230] hover:bg-[#FAFBFD]"}`}>
              {texto}
            </button>
          ))}
        </>
      )}
    </div>
  );
}

/** Cuánto va marcado de los primeros 10, que es lo que hace falta para medir. */
export function ProgresoVotos({ ids, votos, error }: { ids: string[]; votos: Voto[]; error: string | null }) {
  const primeros = ids.slice(0, 10);
  if (primeros.length === 0) return null;
  const hechos = primeros.filter(id => votos.some(v => v.candidate_id === id)).length;
  return (
    <div className="bg-[#E6F4F7] border border-[#9ED4DF] rounded-xl px-4 py-3 mb-3 text-sm text-[#1C2230]" aria-live="polite">
      <p>
        {hechos === primeros.length
          ? <><strong>¡Gracias!</strong> Ya marcaste los primeros {primeros.length}.</>
          : <><strong>Ayudanos a afinar la IA:</strong> marcá «Está bien» o «No va» en los primeros {primeros.length} ({hechos} de {primeros.length}).</>}
      </p>
      <div className="h-1.5 bg-white rounded-full mt-2 overflow-hidden">
        <div className="h-full bg-[#1E8EA3] transition-all" style={{ width: `${(100 * hechos) / primeros.length}%` }} />
      </div>
      {error && <p className="text-red-700 text-xs mt-1">{error}</p>}
    </div>
  );
}
