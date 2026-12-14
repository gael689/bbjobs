/** Novedades por versión del panel (candidato, empresa y admin).
 *
 *  v2.1 (23/10/2026): buscador de postulantes, estrella y filtros. v2.2 (23/11/2026): WhatsApp,
 *  filtro de sueldo y "postularte es gratis". v3.0 (23/11/2026): Revisión de CV, mails e IA (lanzamiento; va con los términos 3.0). Para sacar una
 *  versión nueva alcanza con cambiar `VERSION_ACTUAL` y los textos de `NOVEDADES`: la clave del
 *  "ya lo vio" lleva la versión, así que el cartel vuelve a salir una vez para todos. */

export const VERSION_ACTUAL = "3.1";

/** Versión del cartel de cada rol: el postulante no tiene novedades en la 3.1, así que conserva la
 *  3.0 (ya la vio) y no se le repite el mismo texto. */
const VERSION_POR_ROL = { candidate: "3.0", company: "3.1", admin: "3.1" } as const;

export type RolNovedades = "candidate" | "company" | "admin";

export interface Novedad {
  icono: "buscar" | "estrella" | "filtros" | "guardado" | "compartir" | "sueldo" | "gratis" | "revision" | "ia" | "mail";
  titulo: string;
  texto: string;
}

// v3.0 (23/11/2026): se abren los módulos nuevos (Revisión de CV, mails, IA). Las versiones
// anteriores (2.1 buscador de postulantes; 2.2 WhatsApp, filtro de sueldo, "es gratis") están en
// el historial de git de este archivo.
export const NOVEDADES: Record<RolNovedades, { bajada: string; items: Novedad[]; boton: { texto: string; href: string } }> = {
  candidate: {
    bajada: "Más ayuda para conseguir trabajo en Bahía Blanca.",
    items: [
      {
        icono: "revision",
        titulo: "Nuevo: Revisión de CV",
        texto: "Una persona de Talency revisa tu CV pensando en el puesto que buscás y te da su devolución para mejorarlo, por WhatsApp o mail. Lo pedís desde «Revisión de CV» en tu panel.",
      },
      {
        icono: "ia",
        titulo: "Búsquedas para vos",
        texto: "En el inicio de tu panel te mostramos las búsquedas que mejor encajan con tu perfil. Cuanto más completo esté, mejores son.",
      },
      {
        icono: "mail",
        titulo: "Avisos por mail",
        texto: "Te avisamos cuando una empresa mira tu CV o cambia el estado de tu postulación. Elegís qué recibir desde Mi perfil.",
      },
    ],
    boton: { texto: "Pedir mi Revisión de CV", href: "/dashboard/candidate/revision-cv" },
  },
  company: {
    bajada: "Encontrá antes a la persona indicada.",
    items: [
      {
        icono: "ia",
        titulo: "Nuevo: formularios por búsqueda",
        texto: "Armá preguntas a medida para cada búsqueda, compartí el link y mirá las respuestas ordenadas, con ayuda opcional de la IA. Entrá a «Formularios»: ahí hay un tutorial de 2 minutos.",
      },
      {
        icono: "gratis",
        titulo: "1 desbloqueo gratis por mes",
        texto: "De los perfiles que la IA te recomienda y que todavía no se postularon, podés desbloquear uno por mes sin costo.",
      },
      {
        icono: "ia",
        titulo: "Candidatos recomendados",
        texto: "En «Recomendados» te mostramos los postulantes y perfiles que mejor encajan con cada búsqueda, con el porqué de cada uno. Siempre decidís vos.",
      },
    ],
    boton: { texto: "Probar los formularios", href: "/dashboard/company/formularios" },
  },
  admin: {
    bajada: "Más herramientas para buscar y elegir candidatos.",
    items: [
      {
        icono: "buscar",
        titulo: "Buscá con IA",
        texto: "Describí a quién buscás y la IA ordena toda la base, se haya postulado o no. En Candidatos ahora también se busca dentro del texto de los CV, por rubro y por profesión.",
      },
      {
        icono: "filtros",
        titulo: "Filtros, exportar e invitar",
        texto: "Filtrá por «se postuló a algo parecido» y por CV actualizado, exportá los resultados a CSV e invitá a postularse por WhatsApp o mail, siempre a mano.",
      },
      {
        icono: "ia",
        titulo: "Formularios por búsqueda",
        texto: "Reemplazan a los Google Forms: link abierto, respuestas ordenadas, puntaje y calificación con IA de las respuestas escritas. Las evaluaciones psicométricas se retiraron.",
      },
    ],
    boton: { texto: "Probar Buscá con IA", href: "/dashboard/admin/buscar-con-ia" },
  },
};

/** Pasado este día el cartel deja de abrirse solo (la marca de versión sigue abriéndolo a mano). */
export const NOVEDADES_VENCE = new Date("2027-01-31T03:00:00Z");

export function claveNovedades(rol: RolNovedades, userId: string): string {
  return `bbjobs:novedades:v${VERSION_POR_ROL[rol]}:${rol}:${userId}`;
}

/** Evento para abrir el cartel desde la marca de versión de la barra lateral. */
export const EVENTO_ABRIR_NOVEDADES = "bbjobs:abrir-novedades";
