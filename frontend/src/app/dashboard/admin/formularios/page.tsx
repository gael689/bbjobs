"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { cargarTodasLasPaginas } from "@/hooks/useListaPaginada";
import PanelFormulario from "@/components/formularios/PanelFormulario";

interface JobOpcion {
  id: string;
  title: string;
  company_legal_name_snapshot?: string | null;
  status?: string;
}

export default function AdminFormulariosPage() {
  return (
    <Suspense fallback={null}>
      <Formularios />
    </Suspense>
  );
}

function Formularios() {
  const searchParams = useSearchParams();
  const [jobs, setJobs] = useState<JobOpcion[] | null>(null);
  const [elegida, setElegida] = useState<string>(() => searchParams.get("busqueda") ?? "");
  const [filtro, setFiltro] = useState("");

  useEffect(() => {
    cargarTodasLasPaginas<JobOpcion>("/admin/jobs").then(setJobs).catch(() => setJobs([]));
  }, []);

  const visibles = (jobs ?? []).filter(j =>
    !filtro.trim() || `${j.title} ${j.company_legal_name_snapshot ?? ""}`.toLowerCase().includes(filtro.trim().toLowerCase()));
  const job = (jobs ?? []).find(j => j.id === elegida) ?? visibles[0];

  return (
    <div className="px-4 sm:px-6 py-8 max-w-4xl">
      <h1 className="text-2xl font-display font-bold text-[#1C2230] mb-1">Formularios por búsqueda</h1>
      <p className="text-[#64748B] text-sm mb-6">
        En lugar del formulario de Google: preguntas por búsqueda, un link para compartir y las
        respuestas ordenadas (las de opción, con puntaje; las escritas, con ayuda de la IA).
      </p>
      {jobs == null ? (
        <p className="text-sm text-[#64748B]">Cargando búsquedas…</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-2 mb-5">
            <input value={filtro} onChange={e => setFiltro(e.target.value)} placeholder="Filtrar búsquedas…"
              className="border border-[#DDE3EC] rounded-lg px-3 py-2 text-sm" />
            <select value={job?.id ?? ""} onChange={e => setElegida(e.target.value)}
              className="flex-1 min-w-[16rem] border border-[#DDE3EC] rounded-lg px-3 py-2 text-sm bg-white">
              {visibles.map(j => (
                <option key={j.id} value={j.id}>
                  {j.title}{j.company_legal_name_snapshot ? ` — ${j.company_legal_name_snapshot}` : ""}
                </option>
              ))}
            </select>
          </div>
          {job && <PanelFormulario key={job.id} base={`/admin/jobs/${job.id}/form`} tituloBusqueda={job.title} />}
        </>
      )}
    </div>
  );
}
