"use client";

import { useState } from "react";
import { refreshMessage, type CaptureMode } from "../../lib/refresh-api";
import { useMarketRefresh } from "./useMarketRefresh";

const MODES = {
  regular: ["Normal · recomendada", "Lima, distritos y consultas regionales en rotación."],
  incremental: ["Solo novedades", "Busca publicaciones de los últimos dos días."],
  deep: ["Exhaustiva · todo Perú", "Incluye todos los distritos de Lima y Callao y las búsquedas nacionales. Puede tardar varias horas."],
  districts: ["Lima y Callao · distritos", "Explora los 50 distritos en Computrabajo y los portales de Lima."],
  regions: ["Perú · departamentos", "Amplía la búsqueda en provincias y portales nacionales."],
  global: ["Mundo · remoto", "Busca puestos remotos internacionales. Consúltalos en la vista Mundo."],
} satisfies Record<CaptureMode, string[]>;

const SOURCES: Record<string, string> = { jobspy: "JobSpy", indeed: "Indeed", linkedin: "LinkedIn", computrabajo: "Computrabajo", bumeran: "Bumeran", empleos: "Empleos Perú", remotive: "Remotive", getonboard: "GetOnBoard", himalayas: "Himalayas" };
type Choices = { markets: { id: string; name: string }[]; initialMarket: string };

export default function RefreshPanel({ markets, initialMarket, refresh }: Choices & { refresh: ReturnType<typeof useMarketRefresh> }) {
  const [target, setTarget] = useState(initialMarket);
  const [mode, setMode] = useState<CaptureMode>("regular");
  const { state, starting, error, start } = refresh;
  const busy = starting || state?.running;
  const option = (key: CaptureMode) => <option value={key} key={key}>{MODES[key][0]}</option>;
  const ids = target === "all" ? markets.map(m => m.id) : [target];
  return <div className="m-refresh">
    {state?.running ? <p className="m-sub">
      {state.mode && Object.hasOwn(MODES, state.mode) ? MODES[state.mode as CaptureMode][0] : "Búsqueda en curso"}
      {markets.filter(m => state.market_ids?.includes(m.id)).map(m => ` · ${m.name}`)}
    </p> : <>
    <label>Mercado a actualizar<select value={target} disabled={busy} onChange={event => setTarget(event.target.value)}>
      {markets.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
      {markets.length > 1 && markets.length <= 4 && <option value="all">Todos los mercados</option>}
    </select></label>
    <label>Tipo de actualización<select value={mode} disabled={busy} onChange={event => setMode(event.target.value as CaptureMode)}>
      {option("regular")}{option("incremental")}{option("deep")}
      <optgroup label="Opciones avanzadas">{option("districts")}{option("regions")}{option("global")}</optgroup>
    </select></label>
    </>}
    <p className="m-sub">{busy ? "Puedes seguir usando Radar. Mantén la aplicación abierta." : MODES[mode][1]}</p>
    <button type="button" className="m-primary" disabled={busy || !markets.length} onClick={() => void start(ids, mode)}>
      {starting ? "Iniciando…" : state?.running ? refreshMessage(state) : mode === "deep" ? "Iniciar búsqueda exhaustiva" : "Actualizar ahora"}
    </button>
    {error && <p role="alert">{error}</p>}
    {state?.running && <><progress aria-label="Progreso" max={state.total || 1} value={state.total ? state.done : undefined} />
      <p className="m-sub">{state.total > 0 && `${state.done} de ${state.total} búsquedas · `}{state.current || "Preparando…"}</p></>}
    {state && !state.running && state.finished_at && <>
      <p role="status" className="m-sub">{refreshMessage(state)}<br />{new Date(state.finished_at * 1000).toLocaleString("es-PE")}</p>
      {(state.errors.length > 0 || Object.keys(state.source_counts ?? {}).length > 0) && <details className="m-sub">
        <summary>Búsquedas por portal</summary>
        {Object.entries(state.source_counts ?? {}).map(([source, counts]) => <p key={source}>
          {SOURCES[source] ?? source}: {counts.succeeded} completadas · {counts.failed} fallidas · {counts.skipped} omitidas
        </p>)}
        {state.errors.length > 0 && <p>{state.errors.at(-1)}</p>}
      </details>}
    </>}
    <p className="m-sub">No cambia el horario automático. Si se interrumpe, repite la misma búsqueda en 24 h para continuar.</p>
  </div>;
}

export function SettingsRefresh(props: Choices) {
  const refresh = useMarketRefresh();
  return <RefreshPanel {...props} refresh={refresh} />;
}
