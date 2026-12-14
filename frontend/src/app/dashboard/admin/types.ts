export type VerifStatus = "pending" | "verified" | "rejected" | "suspended";

export interface Company {
  id: string;
  user_id: string;
  legal_name: string;
  cuit: string;
  industry_name?: string;
  province?: string;
  city?: string;
  employee_count?: string;
  responsible_full_name: string;
  responsible_email: string;
  responsible_phone: string;
  responsible_position?: string;
  website?: string;
  description?: string;
  logo_url?: string;
  verification_status: VerifStatus;
  verified_at?: string;
  verification_notes?: string;
  created_at: string;
}

export type CandidateGender = "masculino" | "femenino" | "otro" | "no_declara";
export type CandidateAvailability = "full_time" | "part_time" | "ambos";

export interface Candidate {
  id: string;
  user_id: string;
  first_name: string;
  last_name: string;
  phone: string;
  photo_url?: string;
  cv_file_url?: string;
  age?: number;
  gender?: CandidateGender;
  has_own_transport?: boolean;
  availability?: CandidateAvailability;
  immediate_availability?: boolean;
  highest_education_level?: string;
  completion_percent: number;
  /** La búsqueda de texto lo encontró sólo dentro del PDF del CV. */
  found_in_cv?: boolean;
}

export interface CandidateFilters {
  q: string;
  age_min: string;
  age_max: string;
  gender: "" | CandidateGender;
  has_own_transport: "" | "true" | "false";
  availability: "" | CandidateAvailability;
  immediate_availability: boolean;
  zone_id: string;
  has_cv: "" | "true" | "false";
  education_level: string;
  industry_id: string;
  similar_to_job_id: string;
  cv_updated_within_months: string;
}

export const EMPTY_CANDIDATE_FILTERS: CandidateFilters = {
  q: "", age_min: "", age_max: "", gender: "", has_own_transport: "", availability: "",
  immediate_availability: false, zone_id: "", has_cv: "", education_level: "", industry_id: "",
  similar_to_job_id: "", cv_updated_within_months: "",
};

export const CANDIDATE_GENDER_LABEL: Record<CandidateGender, string> = {
  masculino: "Masculino",
  femenino: "Femenino",
  otro: "Otro",
  no_declara: "Prefiero no decirlo",
};

export const CANDIDATE_AVAILABILITY_LABEL: Record<CandidateAvailability, string> = {
  full_time: "Full-time",
  part_time: "Part-time",
  ambos: "Full-time o part-time",
};

export const EDUCATION_LEVEL_LABEL: Record<string, string> = {
  secundario: "Secundario",
  terciario: "Terciario",
  universitario: "Universitario",
  posgrado: "Posgrado",
};

export interface AdminApplication {
  id: string;
  candidate_id: string;
  job_posting_id: string;
  status: string;
  created_at: string;
  status_updated_at?: string;
  /** Cuándo alguien de Talency abrió la ficha o el CV desde esta postulación. */
  seen_at?: string | null;
  /** La estrella de Talency: la empresa no la ve y el postulante no recibe aviso. */
  starred_at?: string | null;
  /** Por qué apareció con el buscador ("Experiencia: Soldador en Profertil"). */
  match?: string | null;
  cover_letter?: string;
  candidate?: {
    id: string;
    first_name: string;
    last_name: string;
    photo_url?: string;
    cv_file_url?: string;
    completion_percent: number;
    age?: number;
    gender?: CandidateGender;
    has_own_transport?: boolean;
    availability?: CandidateAvailability;
    immediate_availability?: boolean;
  };
}

export interface CandidateActivityItem {
  id: string;
  event_type: string;
  summary: string;
  created_at: string;
}

export const APP_STATUS_LABEL: Record<string, { label: string; cls: string }> = {
  new: { label: "Nueva", cls: "bg-blue-100 text-blue-700" },
  seen: { label: "Perfil revisado", cls: "bg-amber-100 text-amber-700" },
  contacted: { label: "Contactado", cls: "bg-green-100 text-green-700" },
  in_process: { label: "En proceso", cls: "bg-purple-100 text-purple-700" },
  finalist: { label: "Finalista", cls: "bg-[#E6F4F7] text-[#187B8E]" },
  selected: { label: "Seleccionado", cls: "bg-[#D4B7A2]/30 text-[#8A6A54]" },
  discarded: { label: "No avanza – revisión de perfil", cls: "bg-red-100 text-red-700" },
  discarded_interview: { label: "No avanza – después de entrevistas", cls: "bg-red-100 text-red-700" },
};

export interface CandidateFullProfile {
  id: string;
  first_name: string;
  last_name: string;
  phone: string;
  photo_url?: string;
  summary?: string;
  cv_file_url?: string;
  age?: number;
  gender?: CandidateGender;
  has_own_transport?: boolean;
  availability?: CandidateAvailability;
  immediate_availability?: boolean;
  completion_percent: number;
  accepts_remote: boolean;
  accepts_hybrid: boolean;
  accepts_onsite: boolean;
  experience: { company_name: string; role_title: string; start_date: string; end_date?: string; description?: string }[];
  education: { institution: string; degree: string; level: string; start_date: string; end_date?: string; status: string }[];
  skills: { skill_name: string; category: "soft" | "technical" }[];
  other_skill?: string | null;
  languages: { language_name: string; level: string }[];
}

export type ModerationStatus = "pending_review" | "approved" | "rejected";

export interface Job {
  id: string;
  company_id?: string;
  title: string;
  description: string;
  modality: string;
  company_legal_name_snapshot: string;
  company_verification_status?: VerifStatus;
  status: string;
  published_at?: string;
  expires_at?: string;
  closed_at?: string;
  duration_days: number;
  moderation_status: ModerationStatus;
  moderation_notes?: string;
  is_featured?: boolean;
  salary_min?: number;
  salary_max?: number;
  salary_currency?: string;
  salary_visible?: boolean;
  benefits?: string;
  preferred_gender?: "masculino" | "femenino" | null;  // interno: no sale en el aviso público
  // Señales de la IA en la lista de pendientes (calculadas al publicar). Orientativas: la IA no
  // aprueba ni rechaza nada. Ausente con la IA apagada o sin vector todavía.
  ai_flags?: JobAiFlags | null;
}

export interface JobAiFlags {
  possible_duplicate: boolean;
  duplicate_count: number;
  duplicate_of?: string | null;
  duplicate_company?: string | null;
  duplicate_same_company: boolean;
  duplicate_similarity?: number | null;
  sector_current?: string | null;
  sector_suggested?: string | null;
}

export const MODALITY_LABEL: Record<string, string> = {
  presencial: "Presencial",
  remoto: "Remoto",
  "híbrido": "Híbrido",
};

export const MODERATION_LABEL: Record<ModerationStatus, string> = {
  pending_review: "Por revisar",
  approved: "Aprobada",
  rejected: "Rechazada",
};

export const MODERATION_CLS: Record<ModerationStatus, string> = {
  pending_review: "bg-amber-100 text-amber-700",
  approved: "bg-green-100 text-green-700",
  rejected: "bg-red-100 text-red-700",
};

// Estado del aviso — independiente de moderation_status (ver A1 en el plan de agosto).
// Una búsqueda puede estar "Aprobada" y a la vez "Dada de baja": la moderación dice si
// Talency la autorizó alguna vez, el estado dice si sigue viva. Sólo sale en el portal
// cuando LOS DOS coinciden en "sí" (active + approved).
export const JOB_STATUS_LABEL: Record<string, string> = {
  draft: "Borrador",
  active: "Activa",
  paused: "Pausada",
  closed: "Dada de baja",
  expired: "Vencida",
};

export const JOB_STATUS_CLS: Record<string, string> = {
  draft: "bg-slate-100 text-slate-600",
  active: "bg-green-100 text-green-700",
  paused: "bg-amber-100 text-amber-700",
  closed: "bg-red-100 text-red-700",
  expired: "bg-slate-200 text-slate-600",
};

export interface Metrics {
  total_companies: number;
  pending_companies: number;
  verified_companies: number;
  total_candidates: number;
  total_jobs: number;
  pending_jobs: number;
  total_applications: number;
  pending_contact_messages: number;
  total_revenue_featured: number;
}

export type FeatureStatus = "pending_payment" | "active" | "expired" | "canceled";

export const FEATURE_STATUS_LABEL: Record<FeatureStatus, string> = {
  pending_payment: "Pago pendiente",
  active: "Activo",
  expired: "Vencido",
  canceled: "Rechazado",
};

export const FEATURE_STATUS_CLS: Record<FeatureStatus, string> = {
  pending_payment: "bg-amber-100 text-amber-700",
  active: "bg-green-100 text-green-700",
  expired: "bg-gray-100 text-gray-500",
  canceled: "bg-red-100 text-red-700",
};

export interface FeatureHistoryItem {
  payment_id: string;
  job_posting_id: string;
  job_title: string;
  company_name?: string;
  amount: number;
  currency: string;
  payment_status?: string;
  feature_status: FeatureStatus;
  purchased_at: string;
  starts_at?: string;
  ends_at?: string;
}

export interface Skill {
  id: string;
  name: string;
  status: string;
  created_at: string;
}

export interface ContactMessage {
  id: string;
  name: string;
  email?: string | null;
  phone?: string;
  company_name?: string;
  topic: "general" | "empresa" | "seleccion" | "arrepentimiento" | "problema";
  message: string;
  tracking_code?: string | null;
  resolved: boolean;
  created_at: string;
}

export const VERIF_LABEL: Record<VerifStatus, string> = {
  pending: "Pendiente",
  verified: "Verificada",
  rejected: "Rechazada",
  suspended: "Suspendida",
};

export const VERIF_CLS: Record<VerifStatus, string> = {
  pending: "bg-amber-100 text-amber-700",
  verified: "bg-green-100 text-green-700",
  rejected: "bg-red-100 text-red-700",
  suspended: "bg-red-100 text-red-800",
};
