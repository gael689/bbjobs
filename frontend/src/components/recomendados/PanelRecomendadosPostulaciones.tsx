"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRightIcon, ChevronDownIcon, SparklesIcon, UserCircleIcon } from "@heroicons/react/24/outline";
import { api } from "@/lib/api";
import { EVENTO_RECOMENDADOS_VISTOS } from "@/lib/eventos";
import {
  NivelChip, PuntajeAnillo, RequisitosBarra, SinEvaluarChip, type Umbrales, type Veredicto,
} from "@/components/recomendados/Visual";

/**
 * Los recomendados con IA de una búsqueda, arriba de la lista de Postulaciones (pedido de
 * Eugenia, 03/12/2026): los principales a la vista, con un botón para minimizarlo y otro para
 * filtrar la lista. El detalle completo (requisito por requisito, Base de Talento) sigue en la
 * pestaña Recomendados.
 *
 * Usa el mismo endpoint que esa pestaña: si los recomendados no están visibles para la empresa
 * (404 con la compuerta cerrada, `enabled: false` en modo sombra) no se muestra nada y avisa
 * `null` hacia arriba, así la página tampoco muestra los chips de IA.
 */

interface Rec {
  candidate_ref: string;
  candidate_id?: string | null;
  application_id?: string | null;
  name?: string | null;
  score: number;
  recommended: boolean;
  reasons: string[];
  evaluations: { req_id: string; verdict: Veredicto }[];
  evaluated: boolean;
}

interface Respuesta {
  enabled: boolean;
  status: "ok" | "calculando" | "apagado";
  requirements: { id: string; texto: string }[];
  applicants: Rec[];
  thresholds?: Umbrales;
}

export interface ResumenIa {
  recomendados: number;
  muyBien: number;
  umbrales: Umbrales;
}

const PRINCIPALES = 3;
const REINTENTO_MS = 5000;
const REINTENTOS = 12;
const CLAVE_MINIMIZADO = "bbjobs:postulaciones:recomendados-minimizado";

function leerMinimizado(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(CLAVE_MINIMIZADO) === "1";
  } catch {
    return false;
  }
}

export default function PanelRecomendadosPostulaciones({ jobId, filtroActivo, onFiltrar, onVerPerfil, onResumen }: {
  jobId: string;
  /** Si la lista ya está filtrada por la IA (el botón pasa a "Ver todos"). */
  filtroActivo: boolean;
  onFiltrar: (activar: boolean) => void;
  onVerPerfil: (candidateId: string, applicationId: string | null) => void;
  /** Tiene que ser estable (un setState): si cambia, el panel vuelve a pedir. */
  onResumen: (r: ResumenIa | null) => void;
}) {
  const [datos, setDatos] = useState<Respuesta | null>(null);
  // El panel se monta recién cuando llegan las búsquedas (siempre en el cliente), así que leer
  // localStorage en el primer render no choca con el HTML del servidor.
  const [minimizado, setMinimizado] = useState(leerMinimizado);

  function alternar() {
    setMinimizado(m => {
      try { window.localStorage.setItem(CLAVE_MINIMIZADO, m ? "0" : "1"); } catch { /* sin localStorage: sólo esta visita */ }
      return !m;
    });
  }

  const pedir = useCallback(async (): Promise<Respuesta | null> => {
    try {
      return (await api.get<Respuesta>(`/me/company/jobs/${jobId}/recommendations`)).data;
    } catch {
      return null;   // 404 (compuerta cerrada) o error: el panel no aparece, la lista sigue igual.
    }
  }, [jobId]);

  useEffect(() => {
    let vigente = true;
    let intentos = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // Sin reset de `datos` acá: el padre monta un panel nuevo por búsqueda (`key`) y limpia el
    // resumen al cambiarla.

    const cargar = async () => {
      const r = await pedir();
      if (!vigente) return;
      if (!r || !r.enabled || !r.thresholds) {
        setDatos(r && r.status === "calculando" ? r : null);
        if (r?.status === "calculando" && intentos++ < REINTENTOS) timer = setTimeout(cargar, REINTENTO_MS);
        return;
      }
      setDatos(r);
      if (r.status === "calculando") {
        if (intentos++ < REINTENTOS) timer = setTimeout(cargar, REINTENTO_MS);
        return;
      }
      const u = r.thresholds;
      onResumen({
        recomendados: r.applicants.filter(a => a.score >= u.recommended).length,
        muyBien: r.applicants.filter(a => a.score >= u.strong).length,
        umbrales: u,
      });
      // El backend ya los marcó como vistos: el contador del menú baja en el acto.
      window.dispatchEvent(new Event(EVENTO_RECOMENDADOS_VISTOS));
    };
    cargar();
    return () => { vigente = false; if (timer) clearTimeout(timer); };
  }, [pedir, onResumen]);

  if (!datos) return null;

  const calculando = datos.status === "calculando" || !datos.thresholds;
  const umbrales = datos.thresholds;
  const principales = umbrales ? datos.applicants.filter(a => a.recommended).slice(0, PRINCIPALES) : [];
  const recomendados = umbrales ? datos.applicants.filter(a => a.score >= umbrales.recommended).length : 0;
  const texto = (id: string) => datos.requirements.find(q => q.id === id)?.texto ?? id;

  return (
    <section className="mb-5 rounded-2xl border border-[#9ED4DF] bg-gradient-to-br from-[#E6F4F7] to-white overflow-hidden">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 sm:px-5 py-3">
        <button type="button" onClick={alternar} aria-expanded={!minimizado}
                className="flex items-center gap-2 text-left min-w-0 flex-1">
          <span className="w-8 h-8 rounded-xl bg-[#1E8EA3] text-white flex items-center justify-center shrink-0">
            <SparklesIcon className="w-4 h-4" />
          </span>
          <span className="min-w-0">
            <span className="block font-display font-bold text-[#1C2230]">Recomendados con IA</span>
            <span className="block text-xs text-[#1C2230]">
              {calculando
                ? "Estamos leyendo los perfiles…"
                : recomendados === 0
                  ? "Por ahora ningún postulante llega a «Encaja»."
                  : `${recomendados} ${recomendados === 1 ? "postulante encaja" : "postulantes encajan"} con esta búsqueda`}
            </span>
          </span>
        </button>
        <div className="flex flex-wrap items-center gap-2">
          {!calculando && (recomendados > 0 || filtroActivo) && (
            <button type="button" onClick={() => onFiltrar(!filtroActivo)} aria-pressed={filtroActivo}
                    className={`text-xs font-bold rounded-lg px-3 py-2 border transition-colors ${
                      filtroActivo
                        ? "bg-[#1E8EA3] border-[#1E8EA3] text-white"
                        : "bg-white border-[#9ED4DF] text-[#187B8E] hover:bg-[#E6F4F7]"}`}>
              {filtroActivo ? "Ver todos los postulantes" : "Ver sólo recomendados"}
            </button>
          )}
          <Link href={`/dashboard/company/recomendados?busqueda=${jobId}`}
                className="inline-flex items-center gap-1 text-xs font-bold text-[#187B8E] hover:underline px-1">
            Ver el porqué <ArrowRightIcon className="w-3.5 h-3.5" />
          </Link>
          <button type="button" onClick={alternar} aria-expanded={!minimizado}
                  className="inline-flex items-center gap-1 text-xs font-bold text-[#1C2230] rounded-lg px-2.5 py-2 hover:bg-white">
            {minimizado ? "Mostrar" : "Minimizar"}
            <ChevronDownIcon className={`w-4 h-4 transition-transform ${minimizado ? "" : "rotate-180"}`} />
          </button>
        </div>
      </div>

      {!minimizado && umbrales && !calculando && principales.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 px-4 sm:px-5 pb-4">
          {principales.map((r, i) => (
            <div key={r.candidate_ref} className="bg-white border border-[#DDE3EC] rounded-xl p-4 flex flex-col">
              <div className="flex items-center gap-3 mb-2">
                <PuntajeAnillo score={r.score} umbrales={umbrales} size={52} />
                <div className="min-w-0">
                  <p className="font-bold text-[#1C2230] truncate">
                    <span className="text-[#187B8E] mr-1">{i + 1}.</span>{r.name ?? "Postulante"}
                  </p>
                  <div className="mt-1 flex flex-wrap gap-1">
                    <NivelChip score={r.score} umbrales={umbrales} />
                    {!r.evaluated && <SinEvaluarChip />}
                  </div>
                </div>
              </div>
              {r.reasons[0] && (
                <p className="text-sm text-[#1C2230] mb-2 flex gap-1.5">
                  <span className="text-[#1E8EA3] font-extrabold">✓</span>
                  <span className="line-clamp-2">{r.reasons[0]}</span>
                </p>
              )}
              <div className="mt-auto space-y-2.5">
                <RequisitosBarra evaluaciones={r.evaluations} texto={texto} />
                {r.candidate_id && (
                  <button type="button" onClick={() => onVerPerfil(r.candidate_id!, r.application_id ?? null)}
                          className="text-xs font-bold text-[#1E8EA3] hover:text-[#187B8E] inline-flex items-center gap-1">
                    <UserCircleIcon className="w-3.5 h-3.5" /> Ver perfil
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
