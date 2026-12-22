"use client";

import { useState } from "react";
import { api } from "../../lib/desktop-api";
import type { Market } from "../../lib/markets-api";
import CvImportPanel from "../CvImportPanel";
import MarketControls from "../MarketControls";

export default function Onboarding({ markets, initial, onReady }: {
  markets: Market[]; initial: string; onReady: (id: string, search: boolean) => void;
}) {
  const [market, setMarket] = useState(initial);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function enter(search: boolean) {
    setBusy(true);
    try {
      if (!saved) await api.setCareer(market);
      onReady(market, search);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo guardar el mercado.");
      setBusy(false);
    }
  }
  return <div className="m-stack">
    <header className="m-head">
      <h1>{saved ? "Tu CV está guardado" : "¿Qué oportunidades buscas?"}</h1>
      <p>Explora ofertas, compara requisitos y organiza tus postulaciones. No necesitas una cuenta ni una clave de IA.</p>
    </header>
    {!saved && <MarketControls markets={markets} marketId={market} onMarket={setMarket} />}
    <p className="m-sub">Radar consulta portales públicos para tu mercado. La actualización automática puede ejecutarse mientras esté abierto. Tus datos se guardan en este equipo.</p>
    {error && <p role="alert">{error}</p>}
    <button type="button" className="m-primary" disabled={busy} onClick={() => void enter(true)}>Comenzar a buscar ofertas</button>
    {!saved && <details className="mycv-profile"><summary>Importar mi CV o completarlo a mano (opcional)</summary>
      <CvImportPanel key={market} careerId={market} allowManual onSaved={() => setSaved(true)} />
    </details>}
    <button className="m-link" disabled={busy} onClick={() => void enter(false)}>Explorar sin buscar ahora</button>
  </div>;
}
