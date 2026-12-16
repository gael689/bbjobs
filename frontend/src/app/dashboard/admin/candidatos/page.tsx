"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { abrirCv } from "@/lib/cv";
import {
  ArrowDownTrayIcon, DocumentTextIcon, FunnelIcon, PaperAirplaneIcon, UserCircleIcon,
} from "@heroicons/react/24/outline";
import InvitarAPostularseModal from "@/components/dashboard/InvitarAPostularseModal";
import { mensajeDeError } from "@/lib/apiError";
import { descargarBlob } from "@/lib/descargas";
import ProfileCompletionRing from "@/components/ui/ProfileCompletionRing";
import Paginacion from "@/components/ui/Paginacion";
import CandidateProfileModal from "@/components/dashboard/CandidateProfileModal";
import { ObservacionesParaTalency } from "@/components/dashboard/NotasPostulacion";
import WhatsAppButton from "@/components/ui/WhatsAppButton";
import DeleteAccountModal, { DeleteAccountZone } from "@/components/dashboard/DeleteAccountModal";
import { useListaPaginada, type ValorFiltro } from "@/hooks/useListaPaginada";
import {
  CANDIDATE_GENDER_LABEL, CANDIDATE_AVAILABILITY_LABEL, EDUCATION_LEVEL_LABEL,
  EMPTY_CANDIDATE_FILTERS,
  type Candidate, type CandidateFilters, type CandidateFullProfile, type CandidateActivityItem,
} from "../types";

interface Zone {
  id: string;
  name: string;
}

function buildParams(f: CandidateFilters): Record<string, ValorFiltro> {
  return {
    q: f.q || undefined,
    age_min: f.age_min || undefined,
    age_max: f.age_max || undefined,
    gender: f.gender || undefined,
    has_own_transport: f.has_own_transport ? f.has_own_transport === "true" : undefined,
    availability: f.availability || undefined,
    immediate_availability: f.immediate_availability || undefined,
    zone_id: f.zone_id || undefined,
    has_cv: f.has_cv ? f.has_cv === "true" : undefined,
    education_level: f.education_level || undefined,
    industry_id: f.industry_id || undefined,
    similar_to_job_id: f.similar_to_job_id || undefined,
    cv_updated_within_months: f.cv_updated_within_months || undefined,
  };
}

export default function AdminCandidatosPage() {
  const [zones, setZones] = useState<Zone[]>([]);
  const [rubros, setRubros] = useState<Zone[]>([]);
  const [busquedas, setBusquedas] = useState<{ id: string; title: string }[]>([]);
  const [invitar, setInvitar] = useState<Candidate | null>(null);
  const [errorExport, setErrorExport] = useState<string | null>(null);
  // Dos estados y no uno: `filters` es lo que hay tipeado en el formulario y `aplicados` es
  // lo que se está pidiendo. Sin esa separación, cada tecla en el buscador dispararía un
  // pedido — la pantalla filtra al apretar "Filtrar", no al tipear.
  const [filters, setFilters] = useState<CandidateFilters>(EMPTY_CANDIDATE_FILTERS);
  const [aplicados, setAplicados] = useState<CandidateFilters>(EMPTY_CANDIDATE_FILTERS);
  const [profile, setProfile] = useState<CandidateFullProfile | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(false);
  const [activity, setActivity] = useState<CandidateActivityItem[]>([]);
  // user_id del candidato abierto: el perfil completo no lo trae, la fila del listado sí.
  const [profileUserId, setProfileUserId] = useState<string | null>(null);
  const [deleteUserId, setDeleteUserId] = useState<string | null>(null);

  const {
    items: candidates, total, pagina, pageSize, totalPaginas, cargando: loading, irAPagina, recargar,
  } = useListaPaginada<Candidate>("/admin/candidates", buildParams(aplicados));

  useEffect(() => {
    api.get("/catalogs/zones").then(r => setZones(r.data)).catch(() => {});
    api.get("/catalogs/industries").then(r => setRubros(r.data)).catch(() => {});
    api.get("/admin/jobs", { params: { page_size: 100 } }).then(r => setBusquedas(r.data.items)).catch(() => {});
  }, []);

  function applyFilters(e: React.FormEvent) {
    e.preventDefault();
    setAplicados(filters);
  }

  function clearFilters() {
    setFilters(EMPTY_CANDIDATE_FILTERS);
    setAplicados(EMPTY_CANDIDATE_FILTERS);
  }

  async function exportar() {
    setErrorExport(null);
    try {
      const r = await api.get("/admin/candidates/export", { params: buildParams(aplicados), responseType: "blob" });
      descargarBlob(r.data as Blob, "candidatos.csv");
    } catch (err) {
      setErrorExport(mensajeDeError(err, "No se pudo exportar."));
    }
  }

  const hasActiveFilters = Object.entries(filters).some(([k, v]) => v !== EMPTY_CANDIDATE_FILTERS[k as keyof CandidateFilters]);

  async function openProfile(id: string) {
    setLoadingProfile(true);
    setProfile(null);
    setActivity([]);
    try {
      const r = await api.get(`/admin/candidates/${id}`);
      setProfile(r.data);
    } catch {
      setProfile(null);
    } finally {
      setLoadingProfile(false);
    }
    api.get(`/admin/candidates/${id}/activity`).then(r => setActivity(r.data)).catch(() => {});
  }

  return (
    <div className="px-4 sm:px-6 py-8">
      <h1 className="text-2xl font-display font-bold text-[#1C2230] mb-1">Candidatos</h1>
      <p className="text-[#64748B] text-sm mb-6">
        Todos los candidatos registrados. El buscador mira nombre, puestos, empresas, estudios,
        habilidades y también el texto del CV. Para buscar por oficio y ordenar con IA, usá el{" "}
        <Link href="/dashboard/admin/buscar-con-ia" className="font-bold text-[#187B8E] hover:underline">Buscador general</Link>.
      </p>

      {candidates.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-5">
          {/* El primero cuenta el filtro completo (viene del `total` del backend); los otros
              dos sólo pueden mirar lo que está cargado, así que lo dicen. Antes los tres
              contaban lo mismo porque la respuesta traía a todos los candidatos de una. */}
          <div className="bg-white border border-[#DDE3EC] rounded-xl px-4 py-3">
            <p className="text-lg font-display font-extrabold text-[#1C2230]">{total}</p>
            <p className="text-[11px] text-[#64748B]">Candidatos que coinciden</p>
          </div>
          <div className="bg-[#E6F4F7] border border-[#9ED4DF]/50 rounded-xl px-4 py-3">
            <p className="text-lg font-display font-extrabold text-[#187B8E]">
              {candidates.filter(c => !!c.cv_file_url).length}
            </p>
            <p className="text-[11px] text-[#187B8E]/80">Con CV, en esta página</p>
          </div>
          <div className="bg-[#F7EFE9] border border-[#D4B7A2]/40 rounded-xl px-4 py-3">
            <p className="text-lg font-display font-extrabold text-[#B98F72]">
              {Math.round(candidates.reduce((s, c) => s + c.completion_percent, 0) / candidates.length)}%
            </p>
            <p className="text-[11px] text-[#B98F72]/90">Perfil completo prom. (página)</p>
          </div>
        </div>
      )}

      <form onSubmit={applyFilters} className="bg-white border border-[#DDE3EC] rounded-2xl p-4 mb-5">
        <div className="flex items-center gap-2 mb-3">
          <FunnelIcon className="w-4 h-4 text-[#1E8EA3]" />
          <span className="text-sm font-bold text-[#1C2230]">Filtrar candidatos</span>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-3">
          <input
            placeholder="Nombre, puesto o palabra del CV (ej.: técnico electrónico)"
            value={filters.q}
            onChange={e => setFilters(f => ({ ...f, q: e.target.value }))}
            className="col-span-2 border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] focus:outline-none focus:border-[#1E8EA3]"
          />
          <input
            type="number" min={0} placeholder="Edad mín."
            value={filters.age_min}
            onChange={e => setFilters(f => ({ ...f, age_min: e.target.value }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] focus:outline-none focus:border-[#1E8EA3]"
          />
          <input
            type="number" min={0} placeholder="Edad máx."
            value={filters.age_max}
            onChange={e => setFilters(f => ({ ...f, age_max: e.target.value }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] focus:outline-none focus:border-[#1E8EA3]"
          />
          <select
            value={filters.gender}
            onChange={e => setFilters(f => ({ ...f, gender: e.target.value as CandidateFilters["gender"] }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">Sexo (todos)</option>
            {Object.entries(CANDIDATE_GENDER_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <select
            value={filters.has_own_transport}
            onChange={e => setFilters(f => ({ ...f, has_own_transport: e.target.value as CandidateFilters["has_own_transport"] }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">Movilidad (todas)</option>
            <option value="true">Con movilidad</option>
            <option value="false">Sin movilidad</option>
          </select>
          <select
            value={filters.availability}
            onChange={e => setFilters(f => ({ ...f, availability: e.target.value as CandidateFilters["availability"] }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">Disponibilidad (todas)</option>
            {Object.entries(CANDIDATE_AVAILABILITY_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <select
            value={filters.zone_id}
            onChange={e => setFilters(f => ({ ...f, zone_id: e.target.value }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">Zona (todas)</option>
            {zones.map(z => <option key={z.id} value={z.id}>{z.name}</option>)}
          </select>
          <select
            value={filters.industry_id}
            onChange={e => setFilters(f => ({ ...f, industry_id: e.target.value }))}
            title="Rubro de las búsquedas a las que se postuló o de los puestos de su experiencia"
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">Rubro (todos)</option>
            {rubros.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
          </select>
          <select
            value={filters.education_level}
            onChange={e => setFilters(f => ({ ...f, education_level: e.target.value }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">Título (todos)</option>
            {Object.entries(EDUCATION_LEVEL_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <select
            value={filters.has_cv}
            onChange={e => setFilters(f => ({ ...f, has_cv: e.target.value as CandidateFilters["has_cv"] }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">CV (todos)</option>
            <option value="true">Con CV</option>
            <option value="false">Sin CV</option>
          </select>
          <select
            value={filters.similar_to_job_id}
            onChange={e => setFilters(f => ({ ...f, similar_to_job_id: e.target.value }))}
            title="Se postuló a esa búsqueda o a otra del mismo rubro"
            className="col-span-2 border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">Se postuló a algo parecido a… (todas)</option>
            {busquedas.map(b => <option key={b.id} value={b.id}>{b.title}</option>)}
          </select>
          <select
            value={filters.cv_updated_within_months}
            onChange={e => setFilters(f => ({ ...f, cv_updated_within_months: e.target.value }))}
            className="border border-[#DDE3EC] rounded-lg px-2.5 py-1.5 text-xs text-[#1C2230] bg-white focus:outline-none focus:border-[#1E8EA3]"
          >
            <option value="">CV actualizado (cualquier fecha)</option>
            <option value="3">Hace menos de 3 meses</option>
            <option value="6">Hace menos de 6 meses</option>
            <option value="12">Hace menos de 12 meses</option>
          </select>
          <label className="flex items-center gap-1.5 text-xs text-[#64748B] cursor-pointer">
            <input
              type="checkbox"
              checked={filters.immediate_availability}
              onChange={e => setFilters(f => ({ ...f, immediate_availability: e.target.checked }))}
              className="w-3.5 h-3.5 accent-[#1E8EA3]"
            />
            Disp. inmediata
          </label>
        </div>
        <div className="flex gap-2 mt-3">
          <button type="submit" className="text-xs font-bold bg-[#1E8EA3] text-white rounded-lg px-3 py-1.5 hover:bg-[#187B8E] transition-colors">
            Filtrar
          </button>
          {hasActiveFilters && (
            <button type="button" onClick={clearFilters} className="text-xs font-bold text-[#64748B] border border-[#DDE3EC] rounded-lg px-3 py-1.5 hover:bg-[#FAFBFD] transition-colors">
              Limpiar
            </button>
          )}
          <button type="button" onClick={exportar}
            title="Descarga un CSV con los candidatos de este filtro (hasta 5.000)"
            className="ml-auto inline-flex items-center gap-1.5 text-xs font-bold text-[#187B8E] border border-[#9ED4DF] bg-[#E6F4F7] rounded-lg px-3 py-1.5 hover:bg-white transition-colors">
            <ArrowDownTrayIcon className="w-3.5 h-3.5" /> Exportar CSV
          </button>
        </div>
        {errorExport && <p className="text-xs text-red-600 mt-2">{errorExport}</p>}
      </form>

      <div className="bg-white border border-[#DDE3EC] rounded-2xl overflow-hidden shadow-sm divide-y divide-[#DDE3EC]/60">
        {loading ? (
          <div className="py-12 flex items-center justify-center">
            <div className="w-6 h-6 border-2 border-[#1E8EA3] border-t-transparent rounded-full animate-spin" />
          </div>
        ) : candidates.length === 0 ? (
          <div className="p-12 text-center text-[#64748B]">Sin candidatos que coincidan con los filtros.</div>
        ) : (
          candidates.map(c => (
            <div key={c.id} className="px-6 py-4 flex items-center justify-between gap-3 hover:bg-[#FAFBFD] transition-colors">
              <div className="flex items-center gap-3 min-w-0">
                {/* Foto + anillo de %: el anillo se mantiene acá (a diferencia del panel de
                    empresa) porque Talency sabe qué mide — ver B4 del plan del 14/08. La
                    foto es lo nuevo, antes no llegaba a ninguna vista aunque ya se subía. */}
                {c.photo_url ? (
                  <img
                    src={c.photo_url}
                    alt={`${c.first_name} ${c.last_name}`}
                    className="w-9 h-9 rounded-full object-cover shrink-0 border border-[#DDE3EC]"
                  />
                ) : (
                  <div className="w-9 h-9 rounded-full bg-[#E6F4F7] flex items-center justify-center shrink-0 text-[#1E8EA3] font-display font-bold text-xs">
                    {c.first_name.slice(0, 1)}{c.last_name.slice(0, 1)}
                  </div>
                )}
                <ProfileCompletionRing percent={c.completion_percent} size={36} strokeWidth={4} />
                <div className="min-w-0">
                  <p className="font-bold text-[#1C2230] truncate">{c.first_name} {c.last_name}</p>
                  <p className="text-sm text-[#64748B]">{c.phone}</p>
                  <div className="flex flex-wrap gap-1 mt-1">
                    {c.age != null && <span className="text-[10px] font-medium bg-[#FAFBFD] text-[#64748B] border border-[#DDE3EC] px-1.5 py-0.5 rounded-full">{c.age} años</span>}
                    {c.gender && <span className="text-[10px] font-medium bg-[#FAFBFD] text-[#64748B] border border-[#DDE3EC] px-1.5 py-0.5 rounded-full">{CANDIDATE_GENDER_LABEL[c.gender]}</span>}
                    {c.highest_education_level && <span className="text-[10px] font-medium bg-[#FAFBFD] text-[#64748B] border border-[#DDE3EC] px-1.5 py-0.5 rounded-full">{EDUCATION_LEVEL_LABEL[c.highest_education_level] || c.highest_education_level}</span>}
                    {c.has_own_transport != null && <span className="text-[10px] font-medium bg-[#FAFBFD] text-[#64748B] border border-[#DDE3EC] px-1.5 py-0.5 rounded-full">{c.has_own_transport ? "Con movilidad" : "Sin movilidad"}</span>}
                    {c.found_in_cv && <span title="La palabra buscada aparece en el CV, no en el perfil" className="text-[10px] font-bold bg-[#E6F4F7] text-[#187B8E] border border-[#9ED4DF] px-1.5 py-0.5 rounded-full">Encontrado en el CV</span>}
                    {c.immediate_availability && <span className="text-[10px] font-bold bg-[#D4B7A2]/25 text-[#1C2230] border border-[#D4B7A2] px-1.5 py-0.5 rounded-full">Disp. inmediata</span>}
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-3 shrink-0">
                <WhatsAppButton
                  size="xs"
                  phone={c.phone}
                  message={`Hola ${c.first_name}, te escribo de BBJobs.`}
                />
                <button
                  type="button"
                  onClick={() => setInvitar(c)}
                  className="text-xs font-bold text-[#64748B] hover:text-[#187B8E] flex items-center gap-1 px-2 py-1 rounded-lg hover:bg-[#E6F4F7] transition-colors"
                >
                  <PaperAirplaneIcon className="w-3.5 h-3.5" />
                  Invitar
                </button>
                <button
                  onClick={() => { setProfileUserId(c.user_id); openProfile(c.id); }}
                  className="text-xs font-bold text-[#1E8EA3] hover:text-[#187B8E] flex items-center gap-1 px-2 py-1 rounded-lg hover:bg-[#E6F4F7] transition-colors"
                >
                  <UserCircleIcon className="w-3.5 h-3.5" />
                  Ver perfil
                </button>
                {c.cv_file_url && (
                  <button
                    type="button"
                    onClick={() => abrirCv(`/admin/candidates/${c.id}/cv/link`)}
                    className="text-xs font-bold text-[#1E8EA3] hover:underline flex items-center gap-1">
                    <DocumentTextIcon className="w-3.5 h-3.5" />
                    Ver CV
                  </button>
                )}
              </div>
            </div>
          ))
        )}
      </div>

      {!loading && (
        <Paginacion
          pagina={pagina}
          totalPaginas={totalPaginas}
          total={total}
          pageSize={pageSize}
          etiqueta="candidatos"
          onCambiar={irAPagina}
        />
      )}

      {invitar && (
        <InvitarAPostularseModal candidateId={invitar.id} nombre={`${invitar.first_name} ${invitar.last_name}`}
          onClose={() => setInvitar(null)} />
      )}

      <CandidateProfileModal
        profile={profile}
        loading={loadingProfile}
        onClose={() => setProfile(null)}
        activity={activity}
        cvLinkEndpoint={profile ? `/admin/candidates/${profile.id}/cv/link` : undefined}
        showCompletion
        footer={profile && (
          <>
            <ObservacionesParaTalency candidateId={profile.id} />
            {profileUserId && <DeleteAccountZone onClick={() => setDeleteUserId(profileUserId)} />}
          </>
        )}
      />

      {deleteUserId && (
        <DeleteAccountModal
          userId={deleteUserId}
          onClose={() => setDeleteUserId(null)}
          onDeleted={() => {
            setProfile(null);
            setProfileUserId(null);
            recargar();
          }}
        />
      )}
    </div>
  );
}

