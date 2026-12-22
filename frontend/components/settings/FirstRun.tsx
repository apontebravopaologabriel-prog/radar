"use client";

import { useEffect, useState } from "react";
import { setupApi } from "../../lib/setup-api";
import type { Market } from "../../lib/markets-api";
import type { useMarketRefresh } from "./useMarketRefresh";
import { refreshMessage } from "../../lib/refresh-api";
import Onboarding from "./Onboarding";
import RadarDialog from "./RadarDialog";
import QuickTips from "../QuickTips";

const DISMISSED = "radar.firstrun.dismissed.v1";

type Props = {
  markets: Market[];
  current: string;
  onMarket: (market: string) => void;
  refresh: ReturnType<typeof useMarketRefresh>;
};

export default function FirstRun({ markets, current, onMarket, refresh }: Props) {
  const [screen, setScreen] = useState<"welcome" | "invite" | "tour" | null>(null);
  const [initial, setInitial] = useState("");
  const [requested, setRequested] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const url = new URL(window.location.href);
    if (url.searchParams.has("guia")) { setScreen("tour"); return; }
    const forced = url.searchParams.has("inicio");
    try { if (!forced && localStorage.getItem(DISMISSED)) return; } catch { /* Optional storage. */ }
    let active = true;
    setupApi.state().then(state => {
      if (active && (forced || !state.completed)) {
        setInitial(state.draft?.career_id || "");
        setScreen("welcome");
      }
    }).catch(() => { if (active) setError("No se pudo comprobar tu perfil. Recarga Radar para volver a intentarlo."); });
    return () => { active = false; };
  }, []);

  function dismiss() {
    const url = new URL(window.location.href);
    if (!url.searchParams.has("guia")) {
      try { localStorage.setItem(DISMISSED, "1"); } catch { /* Optional storage. */ }
    }
    url.searchParams.delete("inicio");
    url.searchParams.delete("guia");
    window.history.replaceState(null, "", url);
    setScreen(null);
  }

  if (error) return <RadarDialog title="Inicio" onClose={() => setError("")}><p role="alert">{error}</p></RadarDialog>;
  if (screen === "tour") return <QuickTips onFinish={dismiss} />;
  if (screen === "invite") return <RadarDialog title="Primeros pasos" onClose={dismiss}>
    <div className="m-stack">
      <header className="m-head"><h1>¿Quieres conocer Radar?</h1><p>Recorre el mapa, los filtros y tus postulaciones en cinco pasos.</p></header>
      {refresh.starting && <p role="status">Iniciando la búsqueda…</p>}
      {requested && !refresh.starting && !refresh.error && refresh.state && refresh.state.status !== "idle" && <div className="m-card">{refreshMessage(refresh.state)}
        {refresh.state.running && <progress aria-label="Progreso" max={refresh.state.total || 1} value={refresh.state.total ? refresh.state.done : undefined} />}
      </div>}
      {requested && refresh.error && <p role="alert">{refresh.error} Puedes reintentar desde «Actualizar ofertas».</p>}
      {!requested && <p className="m-sub">Usa el icono de radar en la barra izquierda cuando quieras buscar ofertas.</p>}
      <button className="m-primary" onClick={() => setScreen("tour")}>Ver guía rápida · 30 s</button>
      <button className="m-link" onClick={dismiss}>Omitir tutorial</button>
    </div>
  </RadarDialog>;
  if (screen !== "welcome") return null;
  return <RadarDialog title="Bienvenida a Radar" onClose={() => { if (!refresh.starting) dismiss(); }}>
    <Onboarding markets={markets} initial={markets.some(m => m.id === initial) ? initial : current}
      onReady={(id, search) => {
        onMarket(id);
        dismiss();
        setRequested(search);
        setScreen("invite");
        if (search) void refresh.start([id]);
      }} />
  </RadarDialog>;
}
