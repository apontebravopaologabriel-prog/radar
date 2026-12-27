"use client";

import { useEffect, useState } from "react";
import { fetchMarkets, fetchSearchProfile, saveSearchProfile, type Market, type SearchPreferences } from "../lib/markets-api";
import PriorityFields from "./settings/PriorityFields";
import "./market-controls.css";

const splitLines = (value: string) => [...new Set(value.split("\n").map((line) => line.trim()).filter(Boolean))];
export default function MarketProfileEditor({ reference }: { reference: string }) {
  const [markets, setMarkets] = useState<Market[]>([]);
  const [market, setMarket] = useState(reference);
  const [preferences, setPreferences] = useState<SearchPreferences>({});
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    fetchMarkets(controller.signal).then(({ markets: choices }) => {
      setMarkets(choices);
    }).catch((error) => { if (!controller.signal.aborted) setMessage(error.message); });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setLoaded(false); setMessage(""); setPreferences({});
    fetchSearchProfile(market, controller.signal).then((profile) => {
      if (!controller.signal.aborted) { setPreferences(profile.preferences); setLoaded(true); }
    }).catch((error) => { if (!controller.signal.aborted) setMessage(error.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [market]);
  const setField = (key: Exclude<keyof SearchPreferences, "priority">, values: string[]) => setPreferences((previous) => ({ ...previous, [key]: values }));
  async function save() {
    setSaving(true); setMessage("");
    try { await saveSearchProfile(market, preferences); setMessage("Condiciones guardadas."); }
    catch (error) { setMessage(error instanceof Error ? error.message : "No se pudo guardar"); }
    finally { setSaving(false); }
  }
  return <section className="set-section" id="mercados">
    <h2>Condiciones y exclusiones por mercado</h2>
    <p className="m-sub">Define condiciones laborales prioritarias y títulos a excluir para evaluar ofertas y filtrar favoritos verificados. Los campos vacíos no restringen.</p>
    <label>Mercado<select value={market} disabled={saving || !markets.length} onChange={(e) => setMarket(e.target.value)}>
      {markets.map((choice) => <option key={choice.id} value={choice.id}>{choice.name}{choice.id === reference ? " · Referencia" : ""}</option>)}
    </select></label>
    {market !== reference && <p className="m-sub">Estás editando otro mercado. El puntaje de encaje se calcula solo para la carrera de referencia.</p>}
    {loading ? <p role="status">Cargando preferencias…</p> : loaded ? <form onSubmit={event => { event.preventDefault(); void save(); }}><fieldset className="market-profile-fields" disabled={saving}>
      <PriorityFields value={preferences.priority ?? {}} onChange={priority => setPreferences(prev => ({ ...prev, priority }))} />
      <details className="set-advanced">
        <summary>Puestos y títulos excluidos</summary>
        {([["roles", "Puestos de interés", "Analista de datos\nAnalista de operaciones"], ["excluded_titles", "Títulos que quieres excluir", "Practicante pre profesional\nJefe de ventas"]] as const).map(([key, label, placeholder]) =>
          <label key={key}>{label} · uno por línea<textarea value={(preferences[key] || []).join("\n")} placeholder={placeholder} onChange={(e) => setField(key, e.target.value.split("\n"))} onBlur={(e) => setField(key, splitLines(e.target.value))} /></label>)}
      </details>
      <button type="submit" className="m-primary">{saving ? "Guardando…" : "Guardar condiciones"}</button>
    </fieldset></form> : null}
    {message && <p role="status">{message}</p>}
  </section>;
}
