/**
 * Precios que se muestran en páginas públicas (sin sesión, renderizadas en el servidor).
 *
 * Espejo de backend/app/schemas/payment.py (`_CV_REVIEW_PRICE_BASE`, que se puede pisar con la
 * variable CV_REVIEW_PRICE en Railway). Si cambia allá, cambia acá: mostrar un precio y cobrar
 * otro es la peor forma de enterarse. El panel del candidato no usa esto: lee el precio real de
 * la API.
 */
export const CV_REVIEW_PRICE = 15000;

export const pesos = (n: number) => n.toLocaleString("es-AR");
