import { useEffect, useState } from "react";
import type { components } from "../lib/api-schema";
import { requestJson } from "../lib/http";

type Study = components["schemas"]["Study"];
type Path = components["schemas"]["PathRow"];
const label = (path: Path) => `${path.market} · ${path.area || "Todas las áreas"}`;
const frequency = (path: Path, name: string) => `${name} (${path.skills[name]}/${path.count})`;

export default function CareerPaths({ query }: { query: string }) {
  const [study, setStudy] = useState<Study | null>(null);
  const [error, setError] = useState("");
  const [left, setLeft] = useState(0);
  const [right, setRight] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    requestJson<Study>(`/api/analytics/paths?${query}`, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) {
        setError("");
        setLeft(0);
        setRight(Math.max(0, data.paths.findIndex((path, index) => index > 0 && !path.area)));
        setStudy(data);
      }
    }).catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "No se pudo comparar."); });
    return () => controller.abort();
  }, [query]);
  if (error) return <p role="alert">{error}</p>;
  if (!study) return <p role="status">Comparando áreas entre mercados…</p>;
  const a = study.paths[left] ?? study.paths[0], b = study.paths[right] ?? study.paths[0];
  const months = [...new Set([...Object.keys(a.months), ...Object.keys(b.months)])].sort();
  const shared = Object.keys(a.skills).filter(skill => skill in b.skills);
  const additional = Object.keys(b.skills).filter(skill => !(skill in a.skills));
  return <section className="analysis-chart analysis-wide">
    <h2>Comparar caminos profesionales</h2>
    <p className="analysis-muted">La comparación solo conserva zona, periodo e inclusión de cerradas. No aplica tu perfil ni filtros de una carrera. {study.unique} avisos únicos entre los mercados; {study.shared} aparecen en dos o más.</p>
    <div className="analysis-table-scroll"><table className="analysis-table"><thead><tr><th>Indicador</th>{[left, right].map((value, i) => <th key={i}><select className="analysis-path-select" aria-label={i === 0 ? "Camino de origen" : "Camino de destino"} value={value} onChange={e => (i === 0 ? setLeft : setRight)(Number(e.target.value))}>
      {study.paths.map((row, index) => <option key={index} value={index}>{label(row)}</option>)}
    </select></th>)}</tr></thead><tbody>
      <tr><th>Ofertas</th><td>{a.count}</td><td>{b.count}</td></tr>
      <tr><th>Empresas identificadas</th><td>{a.employers}</td><td>{b.employers}</td></tr>
      <tr><th>Exigen 0–12 meses / indican experiencia</th><td>{a.entry_count} / {a.experience_count}</td><td>{b.entry_count} / {b.experience_count}</td></tr>
      <tr><th>Mediana de experiencia mínima · meses</th><td>{a.experience_median_months ?? "—"}</td><td>{b.experience_median_months ?? "—"}</td></tr>
      <tr><th>Liderazgo en el título</th><td>{a.leadership}</td><td>{b.leadership}</td></tr>
      <tr><th>Mediana del mínimo mensual · soles</th>{[a,b].map((row, i) => <td key={i}>{row.monthly_median?.toLocaleString("es-PE") ?? "—"} ({row.monthly_salary_count}/{row.count})</td>)}</tr>
      <tr><th>Competencias más mencionadas</th>{[a,b].map((row, i) => <td key={i}>{Object.keys(row.skills).map(skill => frequency(row, skill)).join(" · ") || "—"}</td>)}</tr>
      {months.map(month => <tr key={month}><th>Publicaciones · {month}</th><td>{a.months[month] ?? 0}</td><td>{b.months[month] ?? 0}</td></tr>)}
    </tbody></table></div>
    <p className="analysis-definition">En ambas listas: {shared.join(", ") || "—"}. Solo entre las principales del destino: {additional.map(skill => frequency(b, skill)).join(", ") || "—"}.</p>
    <p className="analysis-muted">Compartidos (2+ mercados) reúne solo los avisos presentes en dos o más carreras y combina sus competencias sin repetirlas por aviso. Cada lista muestra hasta diez competencias. No son brechas personales ni ascensos garantizados. Los meses pueden ser parciales y la cobertura de portales varía.</p>
  </section>;
}
