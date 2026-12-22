import { useEffect, useRef, useState } from "react";
import { fetchRefreshStatus, startRefresh, type CaptureMode, type RefreshState } from "../../lib/refresh-api";

/** Keep watching a manual capture even when its dialog is closed. */
export function useMarketRefresh(onComplete?: (result: RefreshState) => void) {
  const [state, setState] = useState<RefreshState | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const [disconnected, setDisconnected] = useState(false);
  const generation = useRef(0);
  const last = useRef<RefreshState | null>(null);
  const complete = useRef(onComplete);
  useEffect(() => { complete.current = onComplete; }, [onComplete]);

  function receive(next: RefreshState, requested = false) {
    const previous = last.current;
    last.current = next;
    setState(next);
    setDisconnected(false);
    if (next.running) setError("");
    if (next.finished_at && !next.running && (requested || previous && previous.finished_at !== next.finished_at)) {
      complete.current?.(next);
    }
  }

  useEffect(() => {
    if (starting) return;
    let timer: number;
    let active = true;
    const check = async () => {
      window.clearTimeout(timer);
      const id = ++generation.current;
      try {
        const next = await fetchRefreshStatus();
        if (!active || generation.current !== id) return;
        receive(next);
        // Poll fast while running; check occasionally while idle so scheduled captures show up in the rail.
        timer = window.setTimeout(check, next.running ? 2000 : 30000);
      } catch {
        if (!active || generation.current !== id) return;
        setDisconnected(true);
        timer = window.setTimeout(check, 5000);
      }
    };
    void check();
    window.addEventListener("focus", check);
    return () => { active = false; window.clearTimeout(timer); window.removeEventListener("focus", check); };
  }, [starting]);

  async function start(ids: string[], mode: CaptureMode = "regular") {
    if (starting || last.current?.running) return false;
    generation.current++;
    setStarting(true);
    setError("");
    try {
      receive(await startRefresh({ market_ids: ids, mode }), true);
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo iniciar la actualización.");
      return false;
    } finally { setStarting(false); }
  }
  return { state, starting, error: error || (disconnected ? "Sin conexión con Radar. Reintentando…" : ""), start };
}
