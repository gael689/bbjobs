"use client";

import { useEffect, useState } from "react";
import { ClipboardDocumentIcon, LockClosedIcon, LockOpenIcon } from "@heroicons/react/24/outline";
import { api } from "@/lib/api";
import { mensajeDeError } from "@/lib/apiError";
import { SITE_URL } from "@/lib/seo/sitio";
import type { Formulario } from "@/lib/formularios";
import EditorFormulario from "./EditorFormulario";
import RespuestasFormulario from "./RespuestasFormulario";

type Estado = { tipo: "cargando" } | { tipo: "no_disponible" } | { tipo: "error"; msg: string }
  | { tipo: "listo"; form: Formulario | null };

/** Formulario de una búsqueda: link para compartir, abrir/cerrar, editor y respuestas.
 *  `base` es `/me/company/jobs/<id>/form` (empresa) o `/admin/jobs/<id>/form` (admin). */
export default function PanelFormulario({ base, tituloBusqueda }: { base: string; tituloBusqueda: string }) {
  const [estado, setEstado] = useState<Estado>({ tipo: "cargando" });
  const [pestana, setPestana] = useState<"respuestas" | "editar">("respuestas");
  const [copiado, setCopiado] = useState(false);

  useEffect(() => {
    let vivo = true;
    api.get<Formulario | null>(base)
      .then(r => {
        if (!vivo) return;
        setEstado({ tipo: "listo", form: r.data });
        setPestana(r.data ? "respuestas" : "editar");
      })
      .catch(e => {
        if (!vivo) return;
        // 404 con la búsqueda existente = compuerta cerrada (módulo sin lanzar).
        if ((e as { response?: { status?: number } })?.response?.status === 404) setEstado({ tipo: "no_disponible" });
        else setEstado({ tipo: "error", msg: mensajeDeError(e, "No se pudo cargar el formulario.") });
      });
    return () => { vivo = false; };
  }, [base]);

  if (estado.tipo === "cargando") return <p className="text-sm text-[#64748B]">Cargando…</p>;
  if (estado.tipo === "no_disponible") {
    return <p className="text-sm text-[#64748B]">Los formularios todavía no están disponibles.</p>;
  }
  if (estado.tipo === "error") return <p className="text-sm text-red-600">{estado.msg}</p>;

  const form = estado.form;
  const link = form ? `${SITE_URL}/formulario/${form.token}` : "";

  async function copiar() {
    await navigator.clipboard.writeText(link);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2500);
  }

  async function abrirOCerrar() {
    if (!form) return;
    try {
      const r = await api.patch<Formulario>(base, { status: form.status === "abierto" ? "cerrado" : "abierto" });
      setEstado({ tipo: "listo", form: r.data });
    } catch (e) {
      setEstado({ tipo: "error", msg: mensajeDeError(e, "No se pudo cambiar el estado.") });
    }
  }

  return (
    <div className="space-y-4">
      {form && (
        <div className="bg-white border border-[#DDE3EC] rounded-2xl p-4 flex flex-wrap items-center gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-xs font-bold text-[#1C2230] mb-1">Link para compartir (por WhatsApp o mail)</p>
            <p className="text-xs text-[#187B8E] font-mono truncate">{link}</p>
          </div>
          <button type="button" onClick={copiar}
            className="text-xs font-bold bg-[#1E8EA3] text-white rounded-lg px-3 py-2 hover:bg-[#187B8E] flex items-center gap-1">
            <ClipboardDocumentIcon className="w-4 h-4" /> {copiado ? "¡Copiado!" : "Copiar link"}
          </button>
          <button type="button" onClick={abrirOCerrar}
            className="text-xs font-bold text-[#64748B] border border-[#DDE3EC] rounded-lg px-3 py-2 hover:bg-[#FAFBFD] flex items-center gap-1">
            {form.status === "abierto"
              ? <><LockClosedIcon className="w-4 h-4" /> Cerrar (no recibe más)</>
              : <><LockOpenIcon className="w-4 h-4" /> Volver a abrir</>}
          </button>
          {form.status === "cerrado" && (
            <span className="text-[11px] font-bold text-[#64748B] bg-[#FAFBFD] border border-[#DDE3EC] px-2 py-0.5 rounded-full">Cerrado</span>
          )}
        </div>
      )}

      {form && (
        <div className="flex gap-1 border-b border-[#DDE3EC]">
          {(["respuestas", "editar"] as const).map(p => (
            <button key={p} type="button" onClick={() => setPestana(p)}
              className={`text-sm font-bold px-3 py-2 -mb-px border-b-2 ${pestana === p ? "border-[#1E8EA3] text-[#1E8EA3]" : "border-transparent text-[#64748B]"}`}>
              {p === "respuestas" ? `Respuestas (${form.responses})` : "Preguntas"}
            </button>
          ))}
        </div>
      )}

      {pestana === "editar" || !form ? (
        <EditorFormulario
          key={form?.id ?? "nuevo"}
          base={base}
          inicial={form}
          tituloBusqueda={tituloBusqueda}
          onGuardado={f => setEstado({ tipo: "listo", form: f })}
        />
      ) : (
        <RespuestasFormulario base={base} form={form} />
      )}
    </div>
  );
}
