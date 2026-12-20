"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Career } from "../../lib/desktop-api";
import { fetchRefreshStatus, startRefresh, type RefreshState } from "../../lib/refresh-api";

const SOURCE_LABELS: Record<string, string> = { jobspy: "JobSpy", indeed: "Indeed", linkedin: "LinkedIn", computrabajo: "Computrabajo", bumeran: "Bumeran", empleos: "Empleos Perú", remotive: "Remotive", getonboard: "GetOnBoard", himalayas: "Himalayas" };

/** Botón "Actualizar mercado ahora" con progreso; la captura corre en el equipo del usuario. */
export default function RefreshPanel({ places, onError, autoStart = false, chooseMarkets = false }: { places: string[]; onError: (e: unknown) => void; autoStart?: boolean; chooseMarkets?: boolean }) {
  const [markets, setMarkets] = useState<Career["tracks"]>([]);
  const [target, setTarget] = useState("industrial_engineering");
  const [mode, setMode] = useState<"regular" | "incremental" | "districts" | "regions" | "global" | "deep">("regular");
  useEffect(() => {
    if (!chooseMarkets) return;
    api.career().then((career) => { setMarkets(career.tracks); setTarget((old) => career.tracks.some((m) => m.id === old) ? old : career.active); }).catch(onError);
    try { const saved = localStorage.getItem("radar.market"); if (saved) setTarget(saved); } catch { /* Storage is optional. */ }
  }, [chooseMarkets, onError]);
  const [state, setState] = useState<RefreshState | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const started = useRef(false);

  const poll = useCallback(() => {
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(async () => {
      try {
        const next = await fetchRefreshStatus();
        setState(next);
        if (!next.running && timer.current) { clearInterval(timer.current); timer.current = null; }
      } catch (error) { onError(error); if (timer.current) clearInterval(timer.current); }
    }, 2000);
  }, [onError]);
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);
  useEffect(() => { fetchRefreshStatus().then((s) => { setState(s); if (s.running) poll(); }).catch(() => undefined); }, [poll]);

  const start = useCallback(async () => {
    try {
      const marketIds = chooseMarkets
        ? (target === "both" ? markets.map((m) => m.id) : [target])
        : undefined;
      setState(await startRefresh({ places, market_ids: marketIds, mode }));
      poll();
    } catch (error) { onError(error); }
  }, [places, poll, onError, chooseMarkets, target, markets, mode]);
  useEffect(() => { if (autoStart && !started.current) { started.current = true; void start(); } }, [autoStart, start]);

  const pct = state && state.total ? Math.round((state.done / state.total) * 100) : 0;
  return (
    <div className="m-refresh">
      {chooseMarkets && <label>Mercado a actualizar<select value={target} disabled={state?.running} onChange={(event) => setTarget(event.target.value)}>{markets.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}<option value="both">Todos los mercados</option></select></label>}
      {chooseMarkets && <><label>Tipo de captura<select value={mode} disabled={state?.running} onChange={event => setMode(event.target.value as typeof mode)}>
        <option value="regular">Normal · Lima diario y rotación ligera</option><option value="incremental">Novedades · ventana de 2 días</option>
        <option value="districts">Lima · Distritos (exhaustiva Lima y Callao)</option><option value="regions">Perú · Departamentos (exhaustiva provincias)</option><option value="global">Mundo · Remoto (internacional)</option><option value="deep">Profunda · todo Perú</option>
      </select></label><p className="m-sub">{mode === "deep" ? "Puede tardar varias horas. Incluye todos los distritos y departamentos del Perú." : mode === "districts" ? "Barrido completo de Lima y Callao: 50 distritos en Computrabajo más las búsquedas de Lima en todos los portales." : mode === "regions" ? "Barrido de los 23 departamentos fuera de Lima Metro y Lima Provincias (más profundo en los 10 polos principales) más portales nacionales." : mode === "global" ? "100 % remoto internacional: Remotive, GetOnBoard, Himalayas e Indeed remoto en 8 países (EE. UU., Canadá, Reino Unido, México, Colombia, Chile, Argentina y España)." : "Incluye Lima, ocho distritos y cuatro departamentos en rotación ligera."} Si se interrumpe, repite la misma captura en 24 h para continuar. No cambia el horario automático.</p></>}
      <button className="m-primary" disabled={state?.running} onClick={start}>{state?.running ? `Actualizando… ${pct}%` : "Actualizar mercado ahora"}</button>
      {state?.running && <p className="m-sub">{state.done} de {state.total} búsquedas{state.current ? ` · ${state.current}` : ""}. Puedes seguir usando Radar.</p>}
      {state && !state.running && state.finished_at && <>
        <p className="m-sub">{state.status === "failed" ? "Captura fallida" : state.status === "partial" ? "Captura parcial" : "Captura completada"}: {state.created} ofertas nuevas.</p>
        {state.status === "failed" && state.errors.length > 0 && <p className="m-sub">{state.errors.at(-1)}</p>}
        {Object.keys(state.source_counts ?? {}).length > 0 && <details className="m-sub">
          <summary>Búsquedas por portal</summary>
          <ul>{Object.entries(state.source_counts ?? {}).map(([source, counts]) => <li key={source}>
            {SOURCE_LABELS[source] ?? source}: {counts.succeeded} completadas · {counts.failed} fallidas · {counts.skipped} omitidas
          </li>)}</ul>
        </details>}
      </>}
    </div>
  );
}
