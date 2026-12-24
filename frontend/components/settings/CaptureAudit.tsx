import { useEffect, useState } from "react";
import type { components } from "../../lib/api-schema";
import { requestJson } from "../../lib/http";
import { fetchMarkets, type Market } from "../../lib/markets-api";

export default function CaptureAudit({ onError }: { onError: (error: unknown) => void }) {
  const [markets, setMarkets] = useState<Market[]>([]);
  const [audit, setAudit] = useState<components["schemas"]["MarketAudit"] | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetchMarkets(controller.signal).then(({ markets: items }) => setMarkets(items)).catch(() => undefined);
    return () => controller.abort();
  }, []);
  async function load(market: string) {
    setBusy(true);
    try {
      setAudit(await requestJson(`/api/analytics/capture-audit?market_id=${encodeURIComponent(market)}`));
    } catch (error) { onError(error); } finally { setBusy(false); }
  }
  return <section className="set-section">
    <h2>Auditoría de distritos y clasificación</h2>
    <p className="m-sub">Lima y Callao · 30 días. Compara avisos únicos publicados (incluidos los cerrados) con búsquedas distritales ejecutadas. Cero avisos no significa cero demanda.</p>
    <div className="set-actions">{markets.map(market => <button key={market.id} type="button" disabled={busy} onClick={() => void load(market.id)}>{market.name}</button>)}</div>
    {busy && <p role="status">Consultando muestra…</p>}
    {audit && !busy && <>
      <p className="m-sub">{audit.market} · {audit.districts.filter(row => row.completed > 0).length}/{audit.districts.length} distritos con búsqueda completada · {audit.generic} avisos sin distrito identificado.</p>
      <div className="set-coverage-scroll"><table className="set-coverage"><thead><tr><th>Distrito</th><th>Avisos</th><th>Consultas</th><th>Completadas</th><th>Al límite</th><th>Coincidencias de lugar</th></tr></thead>
        <tbody>{audit.districts.map(row => <tr key={row.name}><th>{row.name}</th><td>{row.offers}</td><td>{row.searches}</td><td>{row.completed}</td><td>{row.saturated}</td><td>{row.matched}</td></tr>)}</tbody></table></div>
      <p className="m-sub">Las coincidencias de lugar son apariciones recientes con ese distrito en el campo ubicación, antes de clasificar y sin descontar repeticiones.</p>
      <details><summary>Revisar ubicaciones · {audit.ambiguous.length} ejemplos</summary>
        {audit.ambiguous.map(row => <p key={row.job_id} className="m-sub"><strong>{row.title}</strong> · {row.evidence}</p>)}
      </details>
      <details><summary>Revisar clasificación · {audit.review.length} ejemplos</summary><p className="m-sub">Son candidatos a revisión por título o evidencia, no errores confirmados. No se modifican las ofertas.</p>
        {audit.review.map(row => <p key={row.job_id} className="m-sub"><strong>{row.title}</strong> · {row.area} · {row.reason} · {row.evidence}</p>)}
      </details>
    </>}
  </section>;
}
