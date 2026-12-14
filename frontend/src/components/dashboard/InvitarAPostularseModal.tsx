"use client";

import { useEffect, useState } from "react";
import { ClipboardDocumentIcon, EnvelopeIcon, XMarkIcon } from "@heroicons/react/24/outline";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";

interface Busqueda {
  id: string;
  title: string;
}

interface Invitacion {
  message: string;
  whatsapp_url: string | null;
  mailto_url: string | null;
  job_url: string;
}

/**
 * «Invitar a postularse» (admin): elige una búsqueda publicada y arma el mensaje para mandarlo a
 * mano por WhatsApp o mail. No envía nada ni guarda nada: la plataforma solo prepara el texto.
 */
export default function InvitarAPostularseModal({
  candidateId, nombre, onClose,
}: {
  candidateId: string;
  nombre: string;
  onClose: () => void;
}) {
  const [busquedas, setBusquedas] = useState<Busqueda[] | null>(null);
  const [jobId, setJobId] = useState("");
  const [invitacion, setInvitacion] = useState<Invitacion | null>(null);
  const [cargando, setCargando] = useState(false);
  const [copiado, setCopiado] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get("/admin/jobs", { params: { status: "active", moderation_status: "approved", page_size: 100 } })
      .then(r => setBusquedas(r.data.items))
      .catch(e => { setBusquedas([]); setError(mensajeDeError(e, "No se pudieron cargar las búsquedas.")); });
  }, []);

  async function elegir(id: string) {
    setJobId(id);
    setInvitacion(null);
    setCopiado(false);
    if (!id) return;
    setCargando(true);
    setError(null);
    try {
      setInvitacion((await api.post<Invitacion>(`/admin/candidates/${candidateId}/invite`, { job_id: id })).data);
    } catch (e) {
      setError(mensajeDeError(e, "No se pudo armar el mensaje."));
    } finally {
      setCargando(false);
    }
  }

  async function copiar() {
    if (!invitacion) return;
    await navigator.clipboard.writeText(invitacion.message);
    setCopiado(true);
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Invitar a postularse"
        className="bg-white rounded-2xl shadow-xl w-full max-w-lg p-6" onClick={e => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 mb-1">
          <h2 className="text-lg font-display font-bold text-[#1C2230]">Invitar a postularse</h2>
          <button onClick={onClose} aria-label="Cerrar" className="text-[#64748B] hover:text-[#1C2230]">
            <XMarkIcon className="w-5 h-5" />
          </button>
        </div>
        <p className="text-sm text-[#64748B] mb-4">
          Para <strong className="text-[#1C2230]">{nombre}</strong>. BBJobs arma el mensaje; lo mandás vos
          por WhatsApp o mail. No se envía nada solo.
        </p>

        <label className="block text-xs font-bold text-[#1C2230] mb-1" htmlFor="invitar-busqueda">Búsqueda publicada</label>
        <select id="invitar-busqueda" value={jobId} onChange={e => elegir(e.target.value)} disabled={busquedas === null}
          className="w-full border border-[#DDE3EC] rounded-lg px-3 py-2 text-sm bg-white focus:outline-none focus:border-[#1E8EA3] mb-4">
          <option value="">{busquedas === null ? "Cargando…" : busquedas.length ? "Elegí una búsqueda" : "No hay búsquedas publicadas"}</option>
          {busquedas?.map(b => <option key={b.id} value={b.id}>{b.title}</option>)}
        </select>

        {error && <p className="text-sm text-red-600 mb-3">{error}</p>}
        {cargando && <p className="text-sm text-[#64748B]">Armando el mensaje…</p>}

        {invitacion && (
          <>
            <p className="text-sm text-[#1C2230] bg-[#FAFBFD] border border-[#DDE3EC] rounded-xl p-3 mb-4 whitespace-pre-wrap">
              {invitacion.message}
            </p>
            <div className="flex flex-wrap gap-2">
              {invitacion.whatsapp_url ? (
                <a href={invitacion.whatsapp_url} target="_blank" rel="noopener noreferrer"
                  className="text-sm font-bold bg-[#1E8EA3] text-white rounded-lg px-3 py-2 hover:bg-[#187B8E]">
                  WhatsApp
                </a>
              ) : <span className="text-xs text-[#64748B] self-center">Sin teléfono para WhatsApp</span>}
              {invitacion.mailto_url ? (
                <a href={invitacion.mailto_url}
                  className="inline-flex items-center gap-1.5 text-sm font-bold text-[#187B8E] border border-[#9ED4DF] bg-[#E6F4F7] rounded-lg px-3 py-2 hover:bg-white">
                  <EnvelopeIcon className="w-4 h-4" /> Mail
                </a>
              ) : <span className="text-xs text-[#64748B] self-center">Sin mail</span>}
              <button type="button" onClick={copiar}
                className="inline-flex items-center gap-1.5 text-sm font-bold text-[#64748B] border border-[#DDE3EC] rounded-lg px-3 py-2 hover:bg-[#FAFBFD]">
                <ClipboardDocumentIcon className="w-4 h-4" /> {copiado ? "Copiado" : "Copiar"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
