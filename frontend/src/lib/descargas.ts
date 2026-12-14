/** Baja un archivo generado en el navegador (CSV de resultados, etc.). */
export function descargarBlob(blob: Blob, nombre: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nombre;
  a.click();
  URL.revokeObjectURL(url);
}

/** Una celda de CSV: sin que Excel la tome por fórmula (=, +, -, @) y con comillas escapadas. */
function celdaCsv(valor: unknown): string {
  let t = valor == null ? "" : String(valor);
  if (/^[=+\-@\t\r]/.test(t)) t = `'${t}`;
  return /[",\n\r]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
}

/** CSV con BOM para que Excel respete las tildes. */
export function csvDeFilas(filas: unknown[][]): Blob {
  const texto = filas.map(f => f.map(celdaCsv).join(",")).join("\r\n");
  return new Blob(["﻿" + texto], { type: "text/csv;charset=utf-8" });
}
