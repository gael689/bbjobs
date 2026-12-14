"use client";

import { useState, useSyncExternalStore } from "react";
import { useUser } from "@clerk/nextjs";
import {
  ChatBubbleBottomCenterTextIcon, ClipboardDocumentListIcon, LinkIcon, PencilSquareIcon,
  ShieldExclamationIcon, SparklesIcon, TableCellsIcon, XMarkIcon,
} from "@heroicons/react/24/outline";
import { MODULOS_NUEVOS_VISIBLES } from "@/lib/modulos";

const EVENTO = "bbjobs:tutorial-formularios";

const PASOS = [
  {
    icono: ClipboardDocumentListIcon,
    titulo: "¿Qué es un formulario?",
    texto: "Son preguntas que armás para una búsqueda puntual. Reemplaza al formulario de Google que se comparte con los candidatos: acá queda todo junto a la búsqueda, con las respuestas ordenadas.",
  },
  {
    icono: PencilSquareIcon,
    titulo: "Armá las preguntas",
    texto: "Elegí la búsqueda y agregá preguntas: texto corto, desarrollo, opción única u opción múltiple. Podés marcar cuáles son obligatorias. En las de opciones, indicá cuál es la respuesta esperada y el sistema suma los aciertos solo.",
  },
  {
    icono: ChatBubbleBottomCenterTextIcon,
    titulo: "«Qué buscás en esta respuesta»",
    texto: "En cada pregunta podés escribir qué esperás ver (por ejemplo: «que mencione experiencia con autoelevador»). Es una guía para ordenar las respuestas; solo la ves vos, quien responde no la ve.",
  },
  {
    icono: LinkIcon,
    titulo: "Compartí el link",
    texto: "Copiás el link y lo mandás por WhatsApp o mail. No hace falta tener cuenta para responder. Si la persona ya está en BBJobs, su respuesta se asocia sola a su postulación. Cuando quieras, cerrás el formulario.",
  },
  {
    icono: TableCellsIcon,
    titulo: "Mirá las respuestas",
    texto: "Ves una tabla con una fila por persona y el detalle de cada respuesta. También podés descargar todo en CSV para abrirlo en Excel.",
  },
  {
    icono: SparklesIcon,
    titulo: "Calificación con IA (opcional)",
    texto: "Si quien responde lo acepta, una IA lee las respuestas escritas y te marca si cumplen lo que buscás, con la frase en que se apoya. Solo ordena y explica: no descarta a nadie ni cambia el estado de una postulación. Quien no acepta, se lee a mano.",
  },
  {
    icono: ShieldExclamationIcon,
    titulo: "Qué no preguntar",
    texto: "Nada de salud, religión, política, sindicato, edad, género, estado civil ni hijos. Tampoco preguntas de personalidad: es un cuestionario de selección, no un test psicológico. El editor te avisa si detecta algo así, pero la decisión es tuya.",
  },
];

function subscribe(cb: () => void) {
  window.addEventListener(EVENTO, cb);
  window.addEventListener("storage", cb);
  return () => {
    window.removeEventListener(EVENTO, cb);
    window.removeEventListener("storage", cb);
  };
}

const clave = (userId: string) => `bbjobs:tutorial-formularios:${userId}`;

function leer(k: string): boolean {
  try { return window.localStorage.getItem(k) === "1"; } catch { return false; }
}

/**
 * Tutorial de Formularios para empresas. Se ofrece solo la primera vez que cada usuario entra a
 * la pantalla (visto u omitido se recuerda en localStorage por usuario de Clerk, igual que las
 * novedades de versión) y siempre se puede reabrir con «Ver tutorial». Sin la compuerta de
 * módulos nuevos no muestra nada.
 *
 * `conBusquedas`: la empresa ya venía usando el sistema (tiene búsquedas) → se presenta como
 * novedad y se puede omitir con un clic; si no, como bienvenida.
 */
export default function TutorialFormularios({ conBusquedas }: { conBusquedas: boolean }) {
  const { isLoaded, user } = useUser();
  const k = clave(user?.id ?? "");
  const [abiertoAMano, setAbiertoAMano] = useState(false);
  const [cerradoAhora, setCerradoAhora] = useState(false);
  const [paso, setPaso] = useState(0);

  const visto = useSyncExternalStore(subscribe, () => leer(k), () => true);

  if (!MODULOS_NUEVOS_VISIBLES) return null;

  const oferta = isLoaded && !!user && !visto && !cerradoAhora;
  const abierto = abiertoAMano;

  function marcar() {
    try { window.localStorage.setItem(k, "1"); } catch { /* sin almacenamiento: solo esta visita */ }
    setCerradoAhora(true);
    window.dispatchEvent(new Event(EVENTO));
  }

  function cerrar() {
    marcar();
    setAbiertoAMano(false);
    setPaso(0);
  }

  const p = PASOS[paso];
  const Icono = p.icono;

  return (
    <>
      <button type="button" onClick={() => { setPaso(0); setAbiertoAMano(true); }}
        className="inline-flex items-center gap-1.5 text-sm font-bold text-[#187B8E] hover:underline mb-4">
        <SparklesIcon className="w-4 h-4" /> Ver tutorial
      </button>

      {oferta && !abierto && (
        <div role="status" className="bg-[#E6F4F7] border border-[#9ED4DF] rounded-2xl p-4 mb-5 flex flex-wrap items-center gap-3">
          <div className="flex-1 min-w-[14rem]">
            <p className="font-bold text-[#1C2230] text-sm">
              {conBusquedas ? "Novedad: formularios por búsqueda" : "Bienvenido a los formularios"}
            </p>
            <p className="text-sm text-[#1C2230]/80">
              {conBusquedas
                ? "Ahora podés armar preguntas para tus postulantes sin salir de BBJobs. Mirá cómo funciona en 2 minutos."
                : "Te mostramos en 2 minutos cómo armar uno y compartirlo."}
            </p>
          </div>
          <button type="button" onClick={() => { setPaso(0); setAbiertoAMano(true); }}
            className="font-bold text-sm bg-[#1E8EA3] text-white rounded-xl px-4 py-2 hover:bg-[#187B8E]">
            Ver tutorial
          </button>
          <button type="button" onClick={marcar} className="text-sm font-bold text-[#64748B] hover:text-[#1C2230]">
            {conBusquedas ? "Omitir" : "Ahora no"}
          </button>
        </div>
      )}

      {abierto && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" role="dialog" aria-modal="true"
          aria-label="Tutorial de formularios">
          <div className="bg-white rounded-2xl shadow-xl w-full max-w-lg p-6 relative">
            <button type="button" onClick={cerrar} aria-label="Cerrar" className="absolute top-3 right-3 text-[#64748B] hover:text-[#1C2230]">
              <XMarkIcon className="w-5 h-5" />
            </button>
            <div className="w-11 h-11 rounded-xl bg-[#E6F4F7] flex items-center justify-center mb-3">
              <Icono className="w-6 h-6 text-[#1E8EA3]" />
            </div>
            <p className="text-xs font-bold text-[#64748B] mb-1">Paso {paso + 1} de {PASOS.length}</p>
            <h2 className="text-lg font-display font-bold text-[#1C2230] mb-2">{p.titulo}</h2>
            <p className="text-sm text-[#1C2230]/80 leading-relaxed min-h-[7rem]">{p.texto}</p>
            <div className="flex items-center justify-between mt-5">
              <button type="button" onClick={() => setPaso(n => Math.max(0, n - 1))} disabled={paso === 0}
                className="text-sm font-bold text-[#64748B] disabled:opacity-40">Anterior</button>
              <div className="flex gap-1.5" aria-hidden>
                {PASOS.map((_, i) => (
                  <span key={i} className={`w-2 h-2 rounded-full ${i === paso ? "bg-[#1E8EA3]" : "bg-[#DDE3EC]"}`} />
                ))}
              </div>
              {paso < PASOS.length - 1 ? (
                <button type="button" onClick={() => setPaso(n => n + 1)}
                  className="text-sm font-bold bg-[#1E8EA3] text-white rounded-xl px-4 py-2 hover:bg-[#187B8E]">Siguiente</button>
              ) : (
                <button type="button" onClick={cerrar}
                  className="text-sm font-bold bg-[#1E8EA3] text-white rounded-xl px-4 py-2 hover:bg-[#187B8E]">Listo</button>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
