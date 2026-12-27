import { useEffect, useMemo, useState } from "react";
import { fetchFavoriteJobs, fetchHiddenJobs, fetchJobs } from "../../lib/api";
import { APPLIED_STATES, type RadarView } from "../../lib/radar-format";
import type { Filters, Job, MapMode } from "../../types";

async function fetchInterestJobs(marketId?: string) {
  return (await fetchFavoriteJobs(false, marketId)).filter((job) => !APPLIED_STATES.includes(job.user_application || ""));
}

type ListingOptions = {
  activeView: RadarView;
  filters: Filters;
  hasFocus: boolean;
  marketId: string;
  marketReady: boolean;
  marketRevision: number;
  mode: MapMode;
  selectedSkill: string | null;
  refreshMarketResults: () => void;
  setSelectedId: (id: string | null) => void;
};

export function useJobListings({
  activeView, filters, hasFocus, marketId, marketReady, marketRevision, mode, selectedSkill,
  refreshMarketResults, setSelectedId,
}: ListingOptions) {
  const [hasOffers, setHasOffers] = useState<boolean | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [hiddenJobs, setHiddenJobs] = useState<Job[]>([]);
  const [favoriteJobs, setFavoriteJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [trayView, setTrayView] = useState<"active" | "favorites" | "hidden">("active");
  const showHidden = trayView === "hidden";
  const showFavorites = trayView === "favorites";
  const [chatJobs, setChatJobs] = useState<Job[]>([]);
  const [removedIds, setRemovedIds] = useState<ReadonlySet<string>>(() => new Set());
  const [statusError, setStatusError] = useState<string | null>(null);

  const salaryRangeInvalid = filters.min_salary !== "" && filters.max_salary !== "" && Number(filters.min_salary) > Number(filters.max_salary);
  const mapGeoScope = mode === "world" ? "world" : mode === "departments" ? "peru" : filters.geo_scope || "lima_callao";
  useEffect(() => {
    if (!marketReady || activeView !== "map") return;
    if (salaryRangeInvalid) { setError("El sueldo mínimo no puede superar el máximo."); setLoading(false); return; }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    const queryFilters: Filters = {
      ...filters, area: filters.area || (hasFocus ? "@focus" : ""), relevance_tier: "market",
      geo_scope: mapGeoScope, work_mode: mode === "world" ? filters.work_mode || "remote" : filters.work_mode,
    };
    fetchJobs(selectedSkill ? { ...queryFilters, skill: selectedSkill } : queryFilters, controller.signal, setJobs)
      .then((result) => {
        if (controller.signal.aborted) return;
        setJobs(result);
        if (result.length) setHasOffers(true);
      })
      .catch((reason: Error) => {
        if (reason.name !== "AbortError") setError("No se pudieron cargar las ofertas. Recarga Radar; si hay una captura activa, espera a que termine.");
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [activeView, filters, hasFocus, mapGeoScope, mode, selectedSkill, marketReady, salaryRangeInvalid, marketRevision]);

  const portalJobs = useMemo(
    () => jobs.filter((job) => !APPLIED_STATES.includes(job.user_application || "") && job.user_status !== "hidden" && !removedIds.has(job.id)),
    [jobs, removedIds],
  );

  useEffect(() => {
    function onJobsChanged() {
      refreshMarketResults();
      if (showFavorites) void fetchInterestJobs(marketId).then(setFavoriteJobs).catch(() => undefined);
      if (showHidden) void fetchHiddenJobs(undefined, marketId).then(setHiddenJobs).catch(() => undefined);
    }
    window.addEventListener("radar:jobs-changed", onJobsChanged);
    return () => window.removeEventListener("radar:jobs-changed", onJobsChanged);
  }, [marketId, showFavorites, showHidden, refreshMarketResults]);

  async function switchView(view: typeof trayView) {
    setStatusError(null);
    try {
      if (view === "hidden") setHiddenJobs(await fetchHiddenJobs(undefined, marketId));
      // Siempre se relee: una oferta oculta o postulada no debe seguir apareciendo en ★.
      if (view === "favorites") setFavoriteJobs(await fetchInterestJobs(marketId));
    } catch {
      setStatusError(view === "hidden" ? "No se pudieron cargar las ofertas ocultas." : "No se pudieron cargar los favoritos.");
      return;
    }
    setTrayView(view);
    setSelectedId(null);
  }

  function clearListings() {
    setJobs([]);
    setChatJobs([]);
    setHiddenJobs([]);
    setFavoriteJobs([]);
    setTrayView("active");
  }

  return {
    jobs, setJobs, hiddenJobs, setHiddenJobs, favoriteJobs, setFavoriteJobs, chatJobs, setChatJobs,
    trayView, setTrayView, showHidden, showFavorites, switchView, clearListings, portalJobs,
    hasOffers, setHasOffers, salaryRangeInvalid, loading, error, statusError, setStatusError, setRemovedIds,
  };
}
