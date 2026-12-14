"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import PanelFormulario from "@/components/formularios/PanelFormulario";
import TutorialFormularios from "@/components/dashboard/TutorialFormularios";
import type { JobPosting } from "../types";

// `useSearchParams` necesita un <Suspense> alrededor (Next 16).
export default function CompanyFormulariosPage() {
  return (
    <Suspense fallback={null}>
      <Formularios />
    </Suspense>
  );
}

function Formularios() {
  const searchParams = useSearchParams();
  const [jobs, setJobs] = useState<JobPosting[] | null>(null);
  const [elegida, setElegida] = useState<string>(() => searchParams.get("busqueda") ?? "");

  useEffect(() => {
    api.get<JobPosting[]>("/me/company/jobs").then(r => setJobs(r.data)).catch(() => setJobs([]));
  }, []);

  const jobId = jobs?.some(j => j.id === elegida) ? elegida : (jobs?.[0]?.id ?? "");
  const job = jobs?.find(j => j.id === jobId);

  return (
    <div className="px-4 sm:px-6 py-8 max-w-4xl">
      <h1 className="text-2xl font-display font-bold text-[#1C2230] mb-1">Formularios</h1>
      <p className="text-[#64748B] text-sm mb-6">
        Armá preguntas para los postulantes de una búsqueda, compartí el link y mirá las respuestas
        ordenadas. Reemplaza al formulario de Google.
      </p>
      <TutorialFormularios conBusquedas={(jobs?.length ?? 0) > 0} />
      {jobs == null ? (
        <p className="text-sm text-[#64748B]">Cargando…</p>
      ) : jobs.length === 0 ? (
        <p className="text-sm text-[#64748B]">Todavía no publicaste ninguna búsqueda.</p>
      ) : (
        <>
          <label className="block mb-5">
            <span className="text-xs font-bold text-[#1C2230]">Búsqueda</span>
            <select value={jobId} onChange={e => setElegida(e.target.value)}
              className="mt-1 w-full sm:w-auto border border-[#DDE3EC] rounded-lg px-3 py-2 text-sm bg-white">
              {jobs.map(j => <option key={j.id} value={j.id}>{j.title}</option>)}
            </select>
          </label>
          {job && <PanelFormulario key={job.id} base={`/me/company/jobs/${job.id}/form`} tituloBusqueda={job.title} />}
        </>
      )}
    </div>
  );
}
