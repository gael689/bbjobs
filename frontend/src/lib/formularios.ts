/**
 * Formularios por búsqueda (docs/referencia/FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §2).
 * Tipos compartidos por el editor (empresa y admin), las respuestas y la página pública.
 */

export type TipoPregunta = "corta" | "desarrollo" | "unica" | "multiple";

export const TIPO_LABEL: Record<TipoPregunta, string> = {
  corta: "Respuesta corta",
  desarrollo: "Desarrollo",
  unica: "Opción única",
  multiple: "Varias opciones",
};

export interface Pregunta {
  id?: string;
  kind: TipoPregunta;
  text: string;
  required: boolean;
  guide?: string | null;
  options: string[];
  expected: number[];
}

export interface Formulario {
  id: string;
  job_id: string;
  title: string;
  instructions: string | null;
  status: "abierto" | "cerrado";
  token: string;
  questions: (Pregunta & { id: string; position: number })[];
  responses: number;
  created_at: string;
  warnings?: { index: number; motivo: string }[];
}

export interface FilaRespuesta {
  id: string;
  name: string;
  email: string;
  whatsapp: string | null;
  submitted_at: string;
  candidate_id: string | null;
  application_id: string | null;
  link_source: "sesion" | "email" | "manual" | null;
  suggestion: { candidate_id: string; name: string } | null;
  choice_score: number | null;
  ai_score: number | null;
  ai_status: string;
}

export interface DetalleRespuesta extends FilaRespuesta {
  answers: {
    question_id: string;
    text: string | null;
    selected: number[];
    ai_verdict: "cumple" | "parcial" | "no_cumple" | "no_responde" | null;
    ai_quote: string | null;
  }[];
}

export interface FormularioPublico {
  title: string;
  instructions: string | null;
  job_title: string;
  company_name: string | null;
  open: boolean;
  consent_version: string;
  questions: { id: string; kind: TipoPregunta; text: string; required: boolean; options: string[] }[];
}

export const ASOCIADA_LABEL: Record<NonNullable<FilaRespuesta["link_source"]>, string> = {
  sesion: "Respondió con su cuenta",
  email: "Mismo mail que su cuenta",
  manual: "Asociada a mano",
};

export const ESTADO_IA_LABEL: Record<string, string> = {
  pendiente: "La IA todavía no la miró",
  evaluada: "Evaluada por la IA",
  sin_consentimiento: "Sin evaluar por IA (no lo autorizó)",
  oposicion: "Sin evaluar por IA (se opuso en su cuenta)",
  sin_preguntas: "Sin preguntas de texto",
  error: "La IA no pudo evaluarla",
  revisar_a_mano: "Para leer a mano (texto raro para la IA)",
  sin_texto: "No respondió las preguntas escritas",
};

export const VEREDICTO_LABEL: Record<string, string> = {
  cumple: "Cumple",
  parcial: "Cumple en parte",
  no_cumple: "No cumple",
  no_responde: "No responde lo pedido",
};

/** Aviso fijo del editor (Ley 23.592 y Ley 25.326 art. 7; plan §2.4). */
export const AVISO_PREGUNTAS =
  "No preguntes por salud, religión, ideas políticas, afiliación sindical, vida sexual, edad, " +
  "género, estado civil ni hijos. Tampoco armes preguntas de personalidad: eso es un test " +
  "psicológico y sólo lo puede tomar un psicólogo matriculado.";

/** Texto de consentimiento del formulario público. Si cambia, cambia `CONSENT_VERSION` en el
 *  backend (`services/forms.py`). */
export function textoConsentimiento(empresa: string | null): string {
  const quien = empresa ? `Talency (BBJobs) y ${empresa}` : "Talency (BBJobs) y la empresa de la búsqueda";
  return (
    `Tus respuestas las ven ${quien}, sólo para esta búsqueda. Si tenés cuenta en BBJobs con este ` +
    "mail, quedan asociadas a tu perfil. Si no, se borran a los 12 meses. Podés pedir que las " +
    "borremos antes escribiendo desde la sección Contacto."
  );
}

export const TEXTO_CONSENTIMIENTO_IA =
  "Acepto que una inteligencia artificial ayude a ordenar mis respuestas escritas. No decide nada: " +
  "las lee una persona.";

export function preguntaVacia(): Pregunta {
  return { kind: "desarrollo", text: "", required: true, guide: "", options: [], expected: [] };
}
