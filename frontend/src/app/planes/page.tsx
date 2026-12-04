import Link from "next/link";
import type { Metadata } from "next";
import { metaPagina } from "@/lib/seo/meta";
import { CheckIcon, StarIcon, UserGroupIcon, BriefcaseIcon, DocumentCheckIcon } from "@heroicons/react/24/outline";
import CtaPlan from "@/components/planes/CtaPlan";
import { CV_REVIEW_PRICE, pesos } from "@/lib/precios";

export const metadata: Metadata = metaPagina({
  title: "Planes y precios para empresas | BBJobs",
  description:
    "Publicar búsquedas en BBJobs es gratis para toda empresa verificada. Destacá un aviso o accedé a la Base de Talento de Bahía Blanca. Para postulantes: Revisión de CV por Talency.",
  path: "/planes",
});

// Espejo de backend/app/schemas/payment.py. Si cambia allá, cambia acá — el precio está en dos
// lugares y mostrar uno mientras se cobra el otro es la peor forma de enterarse.
const FEATURED_JOB_PRICE = 5000;
const TALENT_PACK_PRICE = 49900;
const TALENT_PACK_CREDITS = 15;

// Revisión de CV (para postulantes). Qué incluye: lo mismo que dice su pantalla de compra
// (dashboard/candidate/revision-cv), que es la información previa a la compra.
const REVISION_CV_INCLUYE = [
  "Una persona de Talency revisa tu CV (no interviene ninguna IA)",
  "Pensada para el puesto o rubro que nos indiques",
  "Devolución con sugerencias para mejorarlo, por WhatsApp o mail",
  "10 días corridos para arrepentirte, con devolución total",
];

type Plan = {
  nombre: string;
  precio: string;
  moneda?: boolean;
  unidad: string;
  icono: typeof BriefcaseIcon;
  resumen: string;
  incluye: string[];
  destacado?: boolean;
  cta: string;
  /** A dónde va si ya inició sesión. Sin esto, va siempre a /register. */
  ctaLogueado?: string;
};

const PLANES: Plan[] = [
  {
    nombre: "Publicar",
    precio: "Gratis",
    unidad: "Siempre",
    icono: BriefcaseIcon,
    resumen: "Todo lo necesario para buscar personal en Bahía Blanca.",
    incluye: [
      "Búsquedas ilimitadas",
      "Postulaciones sin límite",
      "Acceso al perfil y CV de quienes se postulan",
      "Filtros por experiencia, puesto y zona",
      "Estadísticas de tus búsquedas",
    ],
    cta: "Crear cuenta de empresa",
    ctaLogueado: "/dashboard/company/publicar",
  },
  {
    nombre: "Destacar",
    precio: pesos(FEATURED_JOB_PRICE),
    moneda: true,
    unidad: "Por búsqueda",
    icono: StarIcon,
    resumen: "Para una búsqueda urgente o difícil de cubrir.",
    incluye: [
      "Tu aviso aparece primero en los resultados",
      "Mayor visibilidad frente a otras búsquedas",
      "Se mantiene destacado mientras la búsqueda esté activa",
      "Pago único, sin renovaciones",
    ],
    cta: "Destacar búsqueda",
    ctaLogueado: "/dashboard/company/busquedas",
  },
  {
    nombre: "Base de Talento",
    precio: pesos(TALENT_PACK_PRICE),
    moneda: true,
    unidad: `${TALENT_PACK_CREDITS} contactos`,
    icono: UserGroupIcon,
    destacado: true,
    resumen: "No esperes a que se postulen: buscá vos.",
    incluye: [
      "Explorá toda la base de candidatos",
      "Filtrá por puesto, experiencia y zona",
      "Ver perfiles no consume contactos",
      "Usás 1 contacto solo cuando decidís desbloquearlo",
      "Los contactos desbloqueados quedan disponibles en tu cuenta",
      `Tus ${TALENT_PACK_CREDITS} contactos no vencen`,
    ],
    cta: "Acceder a la base",
    ctaLogueado: "/dashboard/company/talento",
  },
];

export default function PlanesPage() {
  return (
    <div className="bg-[#FAFBFD] min-h-screen pt-[140px] pb-24">
      <div className="max-w-6xl mx-auto px-4 sm:px-6">

        <header className="text-center max-w-2xl mx-auto mb-14">
          <span className="inline-block text-xs font-bold text-[#1E8EA3] uppercase tracking-[0.18em] mb-5">
            Planes y precios
          </span>
          {/* El título no repite "es gratis" porque la bajada de Eugenia ya abre con eso.
              Acá enmarca, la bajada informa. */}
          <h1 className="font-display font-extrabold text-4xl md:text-[52px] text-[#1C2230] leading-[1.08] tracking-tight mb-5 text-balance">
            Buscá personal{" "}<br />a tu ritmo.
          </h1>
          <p className="text-lg text-[#64748B] leading-relaxed">
            Publicar búsquedas en BBJobs es gratis. Solo pagás si querés darles más visibilidad
            o acceder directamente a nuestra base de talento.
          </p>
        </header>

        {/* Tres columnas parejas. `items-stretch` + `flex-col` con la lista en `flex-1` deja los
            botones alineados abajo aunque las tarjetas tengan distinta cantidad de ítems. */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch mb-8">
          {PLANES.map(plan => {
            const Icono = plan.icono;
            return (
              <div
                key={plan.nombre}
                className={`relative bg-white rounded-3xl flex flex-col transition-shadow ${
                  plan.destacado
                    ? "border-2 border-[#1E8EA3] shadow-[0_12px_40px_-12px_rgba(30,142,163,0.35)]"
                    : "border border-[#DDE3EC] hover:shadow-[0_8px_28px_-14px_rgba(28,34,48,0.18)]"
                }`}
              >
                {plan.destacado && (
                  <span className="absolute -top-3 left-1/2 -translate-x-1/2 bg-[#1E8EA3] text-white text-[11px] font-bold uppercase tracking-[0.12em] px-3.5 py-1.5 rounded-full whitespace-nowrap">
                    Lo nuevo
                  </span>
                )}

                <div className="p-7 pb-0">
                  <div className={`w-11 h-11 rounded-xl flex items-center justify-center mb-5 ${
                    plan.destacado ? "bg-[#1E8EA3]" : "bg-[#E6F4F7]"
                  }`}>
                    <Icono className={`w-6 h-6 ${plan.destacado ? "text-white" : "text-[#1E8EA3]"}`} />
                  </div>

                  <h2 className="font-display font-extrabold text-lg text-[#1C2230] mb-3">
                    {plan.nombre}
                  </h2>

                  <div className="flex items-baseline gap-1 mb-1">
                    {plan.moneda && (
                      <span className="font-display font-bold text-xl text-[#64748B]">$</span>
                    )}
                    <span className="font-display font-extrabold text-[34px] leading-none text-[#1C2230] tracking-tight">
                      {plan.precio}
                    </span>
                  </div>
                  <p className="text-[13px] font-medium text-[#64748B] mb-4">{plan.unidad}</p>

                  <p className="text-sm text-[#64748B] leading-relaxed pb-6 border-b border-[#DDE3EC]">
                    {plan.resumen}
                  </p>
                </div>

                <ul className="flex-1 px-7 py-6 space-y-3">
                  {plan.incluye.map(item => (
                    <li key={item} className="flex items-start gap-2.5 text-sm text-[#1C2230] leading-snug">
                      <span className="w-[18px] h-[18px] rounded-full bg-[#E6F4F7] flex items-center justify-center shrink-0 mt-px">
                        <CheckIcon className="w-3 h-3 text-[#1E8EA3] stroke-[3]" />
                      </span>
                      {item}
                    </li>
                  ))}
                </ul>

                <div className="px-7 pb-7 space-y-1">
                  <CtaPlan
                    href="/register?type=company"
                    hrefLogueado={plan.ctaLogueado}
                    className={`block text-center text-sm font-bold px-5 py-3.5 rounded-xl transition-colors ${
                      plan.destacado
                        ? "text-white bg-[#1E8EA3] hover:bg-[#187B8E]"
                        : "text-[#1E8EA3] border border-[#9ED4DF] bg-[#E6F4F7] hover:bg-[#D5EBF1]"
                    }`}
                  >
                    {plan.cta}
                  </CtaPlan>
                  {/* El detalle del perfil en gris vive en su propia página, no en un modal:
                      no entraba en pantalla chica, y así además se puede linkear y compartir. */}
                  {plan.destacado && (
                    <Link
                      href="/planes/base-de-talento"
                      className="block text-center text-sm font-bold text-[#1E8EA3] hover:text-[#187B8E] underline underline-offset-4 decoration-[#9ED4DF] hover:decoration-[#1E8EA3] py-2 transition-colors"
                    >
                      Quiero saber más
                    </Link>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <p className="text-center text-sm text-[#64748B] mb-10">
          Todos los planes requieren una empresa verificada por Talency. La verificación es gratis
          y la hacemos a mano, una por una.
        </p>

        {/* Para postulantes: va aparte y después de la nota de empresas, para que no se lea como
            un plan más de empresa. */}
        <section aria-labelledby="planes-postulantes" className="mb-12">
          <div className="text-center mb-6">
            <span className="inline-block text-xs font-bold text-[#8A6A54] uppercase tracking-[0.18em] mb-3">
              Para quienes buscan trabajo
            </span>
            <h2 id="planes-postulantes" className="font-display font-extrabold text-2xl md:text-3xl text-[#1C2230] tracking-tight">
              Postularte es gratis. Tu CV, mejor.
            </h2>
          </div>
          <div className="bg-white rounded-3xl border border-[#D4B7A2] shadow-[0_12px_40px_-16px_rgba(122,90,68,0.35)] grid md:grid-cols-[1fr_1.2fr] overflow-hidden">
            <div className="p-7 md:p-8 bg-gradient-to-br from-[#F7EFE9] to-white flex flex-col">
              <div className="w-11 h-11 rounded-xl flex items-center justify-center mb-5 bg-[#B98F72]">
                <DocumentCheckIcon className="w-6 h-6 text-white" />
              </div>
              <h3 className="font-display font-extrabold text-lg text-[#1C2230] mb-3">Revisión de CV</h3>
              <div className="flex items-baseline gap-1 mb-1">
                <span className="font-display font-bold text-xl text-[#64748B]">$</span>
                <span className="font-display font-extrabold text-[34px] leading-none text-[#1C2230] tracking-tight">
                  {pesos(CV_REVIEW_PRICE)}
                </span>
              </div>
              <p className="text-[13px] font-medium text-[#64748B] mb-4">Pago único · precio final</p>
              <p className="text-sm text-[#64748B] leading-relaxed mb-6">
                Una persona del equipo de Talency revisa tu CV pensando en el puesto que buscás y te
                da su devolución para mejorarlo.
              </p>
              <CtaPlan
                href="/register?type=candidate"
                hrefLogueado="/dashboard/candidate/revision-cv"
                className="mt-auto block text-center text-sm font-bold px-5 py-3.5 rounded-xl transition-colors text-white bg-[#8A6A54] hover:bg-[#7A5A44]"
              >
                Pedir mi revisión
              </CtaPlan>
            </div>
            <div className="p-7 md:p-8 flex flex-col justify-center">
              <ul className="space-y-3 mb-5">
                {REVISION_CV_INCLUYE.map(item => (
                  <li key={item} className="flex items-start gap-2.5 text-sm text-[#1C2230] leading-snug">
                    <span className="w-[18px] h-[18px] rounded-full bg-[#F7EFE9] flex items-center justify-center shrink-0 mt-px">
                      <CheckIcon className="w-3 h-3 text-[#8A6A54] stroke-[3]" />
                    </span>
                    {item}
                  </li>
                ))}
              </ul>
              <p className="text-xs text-[#64748B] leading-relaxed">
                Te ayuda a presentar mejor tu experiencia, pero no garantiza entrevistas ni empleo. Se
                pide desde tu panel de postulante y se paga con Mercado Pago. Más detalles en los{" "}
                <Link href="/terminos" className="font-bold text-[#8A6A54] underline underline-offset-2">términos</Link>.
              </p>
            </div>
          </div>
        </section>

        <div className="text-center border-t border-[#DDE3EC] pt-10">
          <p className="text-sm text-[#64748B] mb-2">
            ¿Dudas sobre cuál te conviene? Escribinos y lo vemos juntos.
          </p>
          <Link
            href="/contacto"
            className="inline-flex items-center gap-2 text-sm font-bold text-[#1E8EA3] hover:text-[#187B8E] transition-colors"
          >
            Hablar con Talency
          </Link>
        </div>
      </div>
    </div>
  );
}
