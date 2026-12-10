import type { Metadata } from "next";
import FormularioPublicoClient from "./FormularioPublicoClient";

// Links privados que comparte Talency o la empresa: no se indexan.
export const metadata: Metadata = {
  title: "Formulario de la búsqueda — BBJobs",
  robots: { index: false, follow: false },
};

type Props = { params: Promise<{ token: string }> };

export default async function FormularioPage({ params }: Props) {
  const { token } = await params;
  return <FormularioPublicoClient token={token} />;
}
