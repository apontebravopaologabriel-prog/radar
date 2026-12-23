"use client";

import dynamic from "next/dynamic";
import { FormEvent, PointerEvent as ReactPointerEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { confirmInboxProposal, fetchFavoriteJobs, fetchHiddenJobs, fetchJob, fetchJobs, markJobApplied, reviewInboxProposal, updateJobFavorite, updateJobStatus } from "../lib/api";
import type { AnalysisScope } from "../lib/analysis-api";
import { analysisScope, filtersFromScope } from "../lib/analysis-scope";
import { districtKey } from "../lib/districts";
import { countryDisplayLabel, countryMeta, departmentMeta } from "../lib/geo";
import { districtDistances } from "../lib/radar-distance";
import { useSelectedOffer } from "./radar/useSelectedOffer";
import { fetchMarkets, type Market } from "../lib/markets-api";
import type { AgentContext } from "../lib/desktop-api";
import {
  APPLIED_STATES,
  distanceKm,
  INITIAL_FILTERS,
  RADAR_RADII,
  matchesOfferSearch, type RadarView,
} from "../lib/radar-format";
import type { CountrySummary, DepartmentSummary, DistrictSummary, Filters, Job, MapMode } from "../types";
import { OPEN_JOB_EVENT } from "./agent/Markdown";
import RadarMark from "./agent/RadarMark";
import ApplicationsView from "./ProcessesView";
import MarketControls from "./MarketControls";
import FirstRun from "./settings/FirstRun";
import RadarDialog from "./settings/RadarDialog";
import RefreshPanel from "./settings/RefreshPanel";
import ReleaseNotice from "./ReleaseNotice";
import { useMarketRefresh } from "./settings/useMarketRefresh";
import { refreshMessage } from "../lib/refresh-api";
import { IconEyeOff, JobCard, LoadingDots, OfferSignalCard, ViewIcon } from "./radar/JobCards";
import { JobReadingView, MapJobPopover } from "./radar/JobDetailViews";
import { useProgressiveList } from "./useProgressiveList";
import "./radar-map.css";

const MapView = dynamic(() => import("./MapView"), { ssr: false, loading: () => <div className="map-loading">Cargando mapa de Lima<LoadingDots /></div> });
const AnalysisView = dynamic(() => import("./AnalysisView"), { loading: () => <div className="map-loading">Cargando análisis…</div> });
const SCOPE_LABELS: Record<string, string> = {
  intern: "Practicante", junior: "Junior", mid: "Intermedio", senior: "Senior",
  onsite: "Presencial", hybrid: "Híbrido", remote: "Remoto",
  linkedin: "Linkedin", indeed: "Indeed", computrabajo: "Computrabajo", bumeran: "Bumeran", empleos: "Empleos Perú", remotive: "Remotive", getonboard: "GetOnBoard", himalayas: "Himalayas", google: "Google Jobs", laborum: "Laborum",
  English: "Inglés",
  "@all": "Todo el mercado", "@focus": "Mis áreas principales", "@other": "Otras áreas del mercado",
  target: "Puestos priorizados", core: "Núcleo del mercado", adjacent: "Áreas relacionadas", out_of_focus: "Fuera de foco",
};

async function fetchInterestJobs(marketId?: string) {
  return (await fetchFavoriteJobs(false, marketId)).filter((job) => !APPLIED_STATES.includes(job.user_application || ""));
}

function sortByScoreDesc(items: Job[]) {
  return [...items].sort((a, b) => Number(a.score == null) - Number(b.score == null) || (b.score ?? 0) - (a.score ?? 0));
}

function sameFilters(a: Filters, b: Filters) {
  return (Object.keys(a) as (keyof Filters)[]).every((key) => a[key] === b[key]);
}

const MARKET_FOCUS_CACHE_KEY = "radar.market.focus.v1";

export default function RadarClient({ onAgentContextChange }: { onAgentContextChange?: (context: AgentContext) => void }) {
  const [filters, setFilters] = useState<Filters>(INITIAL_FILTERS);
  const currentFiltersRef = useRef(filters);
  currentFiltersRef.current = filters;
  const [markets, setMarkets] = useState<Market[]>([]);
  const [cachedFocus, setCachedFocus] = useState<Record<string, boolean>>({});
  const [marketReady, setMarketReady] = useState(false);
  const [hasOffers, setHasOffers] = useState<boolean | null>(null);
  const [refreshOpen, setRefreshOpen] = useState(false);
  const marketId = filters.market_id || "industrial_engineering";
  const currentMarket = markets.find((market) => market.id === marketId);
  const focusAreas = currentMarket?.focus_areas || [];
  const hasFocus = currentMarket ? focusAreas.length > 0 : Boolean(cachedFocus[marketId]);
  const catalog = [...new Set([...(currentMarket?.areas.core || []), ...(currentMarket?.areas.adjacent || [])])];
  const areaChoices = hasFocus ? focusAreas : catalog;
  const [marketRevision, setMarketRevision] = useState(0);
  const [viewResetRevision, setViewResetRevision] = useState(0);
  const [analysisDetailOpen, setAnalysisDetailOpen] = useState(false);
  const [analysisOptions, setAnalysisOptions] = useState<Pick<AnalysisScope, "department" | "sector" | "role" | "include_inactive"> & { nationwide?: boolean }>({});
  const [analysisFacets, setAnalysisFacets] = useState<{ departments: string[]; sectors: string[]; roles: string[] }>({ departments: [], sectors: [], roles: [] });
  const refreshMarketResults = useCallback(() => setMarketRevision((current) => current + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    let previous: { filters?: Filters; skill?: string } | null = null;
    let savedMarket: string | null = null;
    try {
      previous = JSON.parse(sessionStorage.getItem("radar.explore.filters.v1") || "null") as { filters?: Filters; skill?: string } | null;
      savedMarket = previous?.filters?.market_id || localStorage.getItem("radar.market");
      const storedFocus = JSON.parse(localStorage.getItem(MARKET_FOCUS_CACHE_KEY) || "null") as Record<string, boolean> | null;
      if (savedMarket && storedFocus && typeof storedFocus[savedMarket] === "boolean") {
        const optimistic = { ...INITIAL_FILTERS, ...previous?.filters, market_id: savedMarket, relevance_tier: "market" };
        setCachedFocus(storedFocus);
        setFilters((current) => (sameFilters(current, optimistic) ? current : optimistic));
        setDraftSearch(optimistic.search);
        setSelectedSkill(previous?.skill || null);
        setMarketReady(true);
      }
    } catch { /* Storage is optional. */ }
    fetchMarkets(controller.signal).then(({ markets: choices, active, has_offers }) => {
      setMarkets(choices);
      setHasOffers(has_offers);
      const focusMap = Object.fromEntries(choices.map((market) => [market.id, (market.focus_areas?.length ?? 0) > 0]));
      setCachedFocus(focusMap);
      try { localStorage.setItem(MARKET_FOCUS_CACHE_KEY, JSON.stringify(focusMap)); } catch { /* Storage is optional. */ }
      let target: Filters = { ...INITIAL_FILTERS, market_id: active };
      let targetSkill: string | null = null;
      if (savedMarket && choices.some((market) => market.id === savedMarket)) {
        target = { ...INITIAL_FILTERS, ...previous?.filters, market_id: savedMarket, relevance_tier: "market" };
        targetSkill = previous?.skill || null;
      }
      setFilters((current) => (sameFilters(current, target) ? current : target));
      setDraftSearch(target.search);
      setSelectedSkill((current) => (current === targetSkill ? current : targetSkill));
      setMarketReady(true);
    }).catch((reason) => { if (reason.name !== "AbortError") { setStatusError("No se pudo cargar la lista de mercados."); setMarketReady(true); } });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!marketReady) return;
    try {
      localStorage.setItem("radar.market", marketId);
    } catch { /* Storage is optional. */ }
  }, [marketId, marketReady]);
  useEffect(() => {
    // Only refresh on focus after the window was actually blurred, so initial launch never aborts the first fetch.
    let wasBlurred = false;
    const onBlur = () => { wasBlurred = true; };
    const onFocus = () => {
      if (!wasBlurred) return;
      wasBlurred = false;
      refreshMarketResults();
    };
    window.addEventListener("blur", onBlur);
    window.addEventListener("focus", onFocus);
    return () => {
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("focus", onFocus);
    };
  }, [refreshMarketResults]);
  const changeMarket = (id: string) => {
    const next = { ...INITIAL_FILTERS, market_id: id };
    try { localStorage.setItem("radar.market", id); } catch { /* Storage is optional. */ }
    setFilters(next); setDraftSearch(next.search); setSelectedSkill(null); setSelectedId(null);
    setJobs([]); setChatJobs([]); setHiddenJobs([]); setFavoriteJobs([]); setSelectedDistrictKey(null); setSelectedDepartmentKey(null); setSelectedCountryCode(null);
    setTrayView("active");
  };
  const [draftSearch, setDraftSearch] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [hiddenJobs, setHiddenJobs] = useState<Job[]>([]);
  const [favoriteJobs, setFavoriteJobs] = useState<Job[]>([]);
  const [traySearch, setTraySearch] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedSkill, setSelectedSkill] = useState<string | null>(null);
  const [mode, setMode] = useState<MapMode>("heatmap");
  const [selectedDistrictKey, setSelectedDistrictKey] = useState<string | null>(null);
  const [selectedDepartmentKey, setSelectedDepartmentKey] = useState<string | null>(null);
  const [selectedCountryCode, setSelectedCountryCode] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [radarCenter, setRadarCenter] = useState({ longitude: -77.043, latitude: -12.046 });
  const [radarRadiusKm, setRadarRadiusKm] = useState<number>(5);
  const [radarDistrictKey, setRadarDistrictKey] = useState<string | null>(null);
  const [radarCenterOpen, setRadarCenterOpen] = useState(false);
  const [trayView, setTrayView] = useState<"active" | "favorites" | "hidden">("active");
  const showHidden = trayView === "hidden";
  const showFavorites = trayView === "favorites";
  const [chatJobs, setChatJobs] = useState<Job[]>([]); // ofertas abiertas desde el chat que no estaban en ningún listado
  const [filtersOpen, setFiltersOpen] = useState(false);
  const activeView: RadarView = mode === "jobs" || mode === "heatmap" || mode === "departments" || mode === "world" || mode === "radar" ? "map" : mode;
  const [applicationsContext, setApplicationsContext] = useState<{ count: number; status: string } | null>(null);
  const onApplicationsContext = useCallback((count: number, status: string) => setApplicationsContext((current) => (current && current.count === count && current.status === status ? current : { count, status })), []);
  const [analysisContext, setAnalysisContext] = useState<AgentContext["analysis"]>({ ready: false, updatedAt: new Date(0).toISOString(), windows: [], recentQueries: [] });
  const lastMapMode = useRef<"heatmap" | "departments" | "world" | "radar">("heatmap");
  const [statusBusy, setStatusBusy] = useState(false);
  const [removedIds, setRemovedIds] = useState<ReadonlySet<string>>(() => new Set());
  const [favoriteBusy, setFavoriteBusy] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [offerPanelHeight, setOfferPanelHeight] = useState<number | null>(null);
  const offerPanelRef = useRef<HTMLDivElement | null>(null);
  const offerResizeRef = useRef<{ startY: number; startHeight: number; lastY: number; frame: number | null } | null>(null);
  const [radarLabel, setRadarLabel] = useState<string | null>(null);
  const [toast, setToast] = useState<{ id: number; message: string; undo?: () => void } | null>(null);
  const refresh = useMarketRefresh(result => {
    if (result.created) setHasOffers(true);
    setToast({ id: Date.now(), message: refreshMessage(result) });
    window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
  });
  const firstResults = Boolean(refresh.state?.running && refresh.state.created > 0);
  useEffect(() => {
    if (firstResults) { setHasOffers(true); refreshMarketResults(); }
  }, [firstResults, refreshMarketResults]);
  useEffect(() => {
    const url = new URL(window.location.href);
    const id = url.searchParams.get("inbox_proposal");
    if (!id) return;
    const controller = new AbortController();
    const clearLink = () => {
      url.searchParams.delete("inbox_proposal");
      window.history.replaceState(null, "", url);
    };
    void reviewInboxProposal(id, controller.signal).then(async ({ label, offers }) => {
      if (controller.signal.aborted) return;
      const list = offers.map(({ title, company }) => `• ${title}${company ? ` — ${company}` : ""}`);
      const approve = window.confirm(`${label}\n\n${list.join("\n")}\n\nRadar no envía postulaciones.`);
      clearLink();
      const result = await confirmInboxProposal(id, approve);
      if (approve) window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
      setToast({ id: Date.now(), message: approve ? `Ofertas actualizadas: ${result.updated}.` : "Propuesta cancelada." });
    }).catch((reason) => {
      if (controller.signal.aborted) return;
      clearLink();
      setToast({ id: Date.now(), message: reason instanceof Error ? reason.message : "No se pudo revisar la propuesta." });
    });
    return () => controller.abort();
  }, []);

  const baseJob = useMemo(() => [...jobs, ...hiddenJobs, ...favoriteJobs, ...chatJobs].find((job) => job.id === selectedId) || null, [chatJobs, favoriteJobs, hiddenJobs, jobs, selectedId]);
  const selectedJob = useSelectedOffer(baseJob, marketId, marketRevision);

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

  const activeBaseJobs = useMemo(
    () => jobs.filter((job) => !APPLIED_STATES.includes(job.user_application || "") && job.user_status !== "hidden" && !removedIds.has(job.id)),
    [jobs, removedIds],
  );
  const portalJobs = activeBaseJobs;
  const districtStats = useMemo<DistrictSummary[]>(() => {
    const groups = new Map<string, DistrictSummary>();
    for (const job of portalJobs) {
      const key = districtKey(job.district);
      if (!key || job.latitude === null || job.longitude === null) continue;
      const current = groups.get(key);
      if (current) {
        current.count += 1;
        current.latitude = (current.latitude * (current.count - 1) + job.latitude) / current.count;
        current.longitude = (current.longitude * (current.count - 1) + job.longitude) / current.count;
      } else {
        groups.set(key, { key, district: job.district as string, count: 1, latitude: job.latitude, longitude: job.longitude });
      }
    }
    return [...groups.values()].sort((a, b) => b.count - a.count || a.district.localeCompare(b.district));
  }, [portalJobs]);
  const departmentStats = useMemo<DepartmentSummary[]>(() => {
    const groups = new Map<string, DepartmentSummary>();
    for (const job of portalJobs) {
      const key = job.department_key;
      if (!key) continue;
      const current = groups.get(key);
      if (current) {
        current.count += 1;
      } else {
        const meta = departmentMeta(key);
        groups.set(key, {
          key,
          department: job.department || meta?.name || key,
          count: 1,
          latitude: meta?.latitude ?? job.latitude ?? -9.4,
          longitude: meta?.longitude ?? job.longitude ?? -75.0,
        });
      }
    }
    return [...groups.values()].sort((a, b) => b.count - a.count || a.department.localeCompare(b.department));
  }, [portalJobs]);
  const countryStats = useMemo<CountrySummary[]>(() => {
    const groups = new Map<string, CountrySummary>();
    for (const job of portalJobs) {
      const code = (job.country_code || "PE").toUpperCase();
      const current = groups.get(code);
      if (current) {
        current.count += 1;
      } else {
        const meta = countryMeta(code);
        groups.set(code, {
          code,
          country: countryDisplayLabel(code, job.country_name),
          count: 1,
          latitude: meta?.latitude ?? job.latitude ?? null,
          longitude: meta?.longitude ?? job.longitude ?? null,
        });
      }
    }
    return [...groups.values()].sort((a, b) => b.count - a.count || a.country.localeCompare(b.country));
  }, [portalJobs]);
  const nearbyJobs = useMemo(() => radarDistrictKey ? districtDistances(portalJobs, radarCenter) : [], [portalJobs, radarCenter, radarDistrictKey]);
  const visibleJobs = useMemo(
    () => {
      if (mode === "radar") {
        return nearbyJobs
          .filter((job) => job.distance_km <= radarRadiusKm)
          .sort((a, b) => (filters.labor_regime === "general_sin_mype"
            ? Number(!!b.company_registry?.large) - Number(!!a.company_registry?.large) : 0) || a.distance_km - b.distance_km);
      }
      if (mode === "departments") {
        return selectedDepartmentKey ? portalJobs.filter((job) => job.department_key === selectedDepartmentKey) : portalJobs;
      }
      if (mode === "world") {
        return selectedCountryCode ? portalJobs.filter((job) => (job.country_code || "PE").toUpperCase() === selectedCountryCode) : portalJobs;
      }
      return selectedDistrictKey ? portalJobs.filter((job) => districtKey(job.district) === selectedDistrictKey) : portalJobs;
    },
    [mode, portalJobs, nearbyJobs, radarRadiusKm, selectedDistrictKey, selectedDepartmentKey, selectedCountryCode, filters.labor_regime],
  );
  const selectedDistrict = districtStats.find((district) => district.key === selectedDistrictKey) || null;
  const selectedDepartment = departmentStats.find((dep) => dep.key === selectedDepartmentKey) || null;
  const selectedCountry = countryStats.find((country) => country.code === selectedCountryCode) || null;
  const radarDistrict = districtStats.find((district) => district.key === radarDistrictKey) || null;
  // En modo "jobs" no hay distrito elegido en el mapa (se limpia al entrar a esa vista): el distrito de contexto
  // pasa a ser el de la oferta abierta, para no dejar al agente sin saberlo mientras la lee.
  const jobDistrict = mode === "jobs" && selectedJob?.district ? districtStats.find((district) => district.key === districtKey(selectedJob.district)) || null : null;
  const browsedDistrict = selectedDistrict || jobDistrict;
  const agentContext = useMemo<AgentContext>(() => ({
    screen: activeView,
    mode: activeView === "map" ? (mode === "heatmap" ? "districts" : mode === "departments" ? "departments" : mode === "world" ? "world" : mode === "radar" ? "radar" : "jobs") : undefined,
    district: (mode === "radar" ? radarDistrict?.district : mode === "departments" ? selectedDepartment?.department : mode === "world" ? selectedCountry?.country : browsedDistrict?.district) || undefined,
    radar: mode === "radar" && radarDistrict ? { center: radarDistrict.district, radiusKm: radarRadiusKm } : undefined,
    filters: activeView === "applications" ? (applicationsContext ? { status: applicationsContext.status } : undefined) : Object.fromEntries([...Object.entries({ ...filters, area: filters.area || (activeView === "map" && hasFocus ? "@focus" : "") }).filter(([key, value]) => key === "relevance_tier" || Boolean(value)), ...(selectedSkill ? [["skill", selectedSkill]] : [])]),
    selectedJob: selectedJob ? { id: selectedJob.id, title: selectedJob.title, company: selectedJob.company || undefined, district: selectedJob.district || undefined } : undefined,
    visibleCount: activeView === "applications" ? applicationsContext?.count : visibleJobs.length,
    districtJobs: mode === "radar" ? undefined : mode === "departments" ? selectedDepartment?.count : mode === "world" ? selectedCountry?.count : browsedDistrict?.count,
    analysis: activeView === "analysis" ? analysisContext : undefined,
  }), [activeView, analysisContext, applicationsContext, browsedDistrict, filters, hasFocus, mode, radarDistrict, radarRadiusKm, selectedCountry, selectedDepartment, selectedJob, selectedSkill, visibleJobs.length]);
  useEffect(() => { onAgentContextChange?.(agentContext); }, [agentContext, onAgentContextChange]);
  const radarRadiusCounts = useMemo(
    () => RADAR_RADII.map((radius) => ({ radius, count: nearbyJobs.filter(job => job.distance_km <= radius).length })),
    [nearbyJobs],
  );
  const radarCountsMap = useMemo(() => Object.fromEntries(radarRadiusCounts.map((item) => [item.radius, item.count])), [radarRadiusCounts]);
  const archivedJobs = hiddenJobs;
  const trayJobs = showHidden ? archivedJobs : showFavorites ? favoriteJobs : visibleJobs;
  const listedJobs = useMemo(() => {
    const filtered = trayJobs.filter((job) => matchesOfferSearch(job, traySearch));
    return showHidden || showFavorites ? sortByScoreDesc(filtered) : filtered;
  }, [trayJobs, traySearch, showHidden, showFavorites]);
  const signalJobs = listedJobs;
  const {
    items: pagedJobs, items2: pagedJobsMap, containerRef, containerRef2,
    spacerHeight, spacerHeight2, bottomSpacerHeight, bottomSpacerHeight2, trimmed, trimmed2,
  } = useProgressiveList(listedJobs, selectedId);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast((current) => current?.id === toast.id ? null : current), 6000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      if (event.key === "Escape" && filtersOpen && !(event.target as HTMLElement | null)?.closest('[role="dialog"]')) {
        setFiltersOpen(false);
        return;
      }
      if (activeView !== "map") return;
      const target = event.target as HTMLElement | null;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (target?.closest('[role="dialog"]')) return;
      if (target && (target.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName))) return;
      const index = listedJobs.findIndex((job) => job.id === selectedId);
      const current = index >= 0 ? listedJobs[index] : null;
      if (event.key === "j" || event.key === "k") {
        const next = listedJobs[Math.min(Math.max(index + (event.key === "j" ? 1 : -1), 0), listedJobs.length - 1)];
        if (next) { event.preventDefault(); selectJob(next); }
      } else if (event.key === "u" && toast?.undo) {
        event.preventDefault();
        toast.undo();
      } else if (current && event.key === "f") {
        event.preventDefault();
        void toggleFavorite(current);
      } else if (current && event.key === "x" && !showHidden) {
        event.preventDefault();
        const next = listedJobs[index + 1] || listedJobs[index - 1];
        void hideJob(current).then(() => { if (next) setSelectedId(next.id); });
      } else if (current && event.key === "r" && showHidden) {
        event.preventDefault();
        void restoreJob(current);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });


  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilters((current) => ({ ...current, search: draftSearch.trim() }));
  }

  function updateFilter(key: keyof Filters, value: string) {
    setFilters((current) => ({ ...current, [key]: value, ...(key === "area" && (!value || value === "@all" || value === "@other") ? { include_secondary: "" } : {}) }));
  }

  const selectJob = useCallback((job: Job) => {
    setSelectedId(job.id);
    if (mode === "heatmap") setSelectedDistrictKey(districtKey(job.district));
    else if (mode === "departments" && job.department_key) setSelectedDepartmentKey(job.department_key);
    else if (mode === "world" && job.country_code) setSelectedCountryCode(job.country_code.toUpperCase());
  }, [mode]);

  function selectDistrict(key: string) {
    setSelectedDistrictKey((current) => current === key ? null : key);
    setSelectedId(null);
  }

  function selectDepartment(key: string) {
    setSelectedDepartmentKey((current) => current === key ? null : key);
    setSelectedId(null);
  }

  function selectCountry(code: string) {
    const upper = code.toUpperCase();
    setSelectedCountryCode((current) => current === upper ? null : upper);
    setSelectedId(null);
  }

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

  function notify(message: string, undo?: () => void) {
    setToast({ id: Date.now(), message, undo });
  }

  const toggleFavorite = useCallback(async (job: Job) => {
    const nextValue = !job.is_favorite;
    setFavoriteBusy(true);
    setStatusError(null);
    try {
      await updateJobFavorite(job.id, nextValue);
      const update = (item: Job) => item.id === job.id ? { ...item, is_favorite: nextValue } : item;
      setJobs((current) => current.map(update));
      setHiddenJobs((current) => current.map(update));
      setChatJobs((current) => current.map(update));
      setFavoriteJobs((current) => {
        const without = current.filter((item) => item.id !== job.id);
        // Una oferta oculta no entra a ★: el archivo es su único lugar.
        return nextValue && job.user_status !== "hidden" ? [{ ...job, is_favorite: true }, ...without] : without;
      });
      if (!nextValue && showFavorites) setSelectedId(null);
      return update(job);
    } catch {
      const message = nextValue ? "No se pudo guardar el favorito." : "No se pudo quitar el favorito.";
      setStatusError(message);
      setToast({ id: Date.now(), message });
      return null;
    } finally {
      setFavoriteBusy(false);
    }
  }, [showFavorites]);

  // Hide and "applied" update the UI first (the API can be slow while an ingestion holds the database) and roll back on failure.
  const forgetJob = useCallback((id: string) => {
    setRemovedIds((current) => new Set(current).add(id));
    setJobs((current) => current.filter((job) => job.id !== id));
    setFavoriteJobs((current) => current.filter((job) => job.id !== id));
    setSelectedId((current) => current === id ? null : current);
  }, []);
  const unforgetJob = useCallback((job: Job) => {
    setRemovedIds((current) => { const next = new Set(current); next.delete(job.id); return next; });
    setJobs((current) => current.some((item) => item.id === job.id) ? current : [...current, job]);
  }, []);

  async function hideJob(target: Job, onRestored?: () => void): Promise<Job | null> {
    setStatusError(null);
    forgetJob(target.id);
    setHiddenJobs((current) => [{ ...target, user_status: "hidden", user_reason: "not_interested" }, ...current.filter((job) => job.id !== target.id)]);
    try {
      await updateJobStatus(target.id, "hidden", "not_interested");
      refreshMarketResults();
      notify("Oferta archivada", () => { void restoreJob(target).then((restored) => { if (restored) onRestored?.(); }); });
      return { ...target, user_status: "hidden", user_reason: "not_interested" };
    } catch {
      unforgetJob(target);
      setHiddenJobs((current) => current.filter((job) => job.id !== target.id));
      notify("No se pudo ocultar la oferta.");
      setStatusError("No se pudo ocultar la oferta.");
      return null;
    }
  }

  async function markApplied(target: Job) {
    if (APPLIED_STATES.includes(target.user_application || "")) return null;
    setStatusBusy(true);
    setStatusError(null);
    forgetJob(target.id);
    try {
      const changed = await markJobApplied(target.id);
      notify(changed ? "Postulación guardada en Mi búsqueda." : "La oferta ya tenía seguimiento; no se cambió su estado.");
      window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
      return changed ? { ...target, user_application: "applied", is_favorite: false } : null;
    } catch {
      unforgetJob(target);
      const message = "No se pudo guardar la postulación.";
      setStatusError(message);
      notify(message);
      return null;
    } finally {
      setStatusBusy(false);
    }
  }

  async function restoreJob(job: Job) {
    setStatusBusy(true);
    setStatusError(null);
    try {
      await updateJobStatus(job.id, "visible");
      setRemovedIds((current) => { const next = new Set(current); next.delete(job.id); return next; });
      setHiddenJobs((current) => current.filter((item) => item.id !== job.id));
      if (showHidden) setSelectedId(null);
      refreshMarketResults();
      setToast(null);
      return true;
    } catch {
      setStatusError("No se pudo restaurar la oferta.");
      return false;
    } finally {
      setStatusBusy(false);
    }
  }

  function selectRadarDistrict(key: string) {
    const district = districtStats.find((item) => item.key === key);
    if (!district) return;
    setRadarDistrictKey(key);
    setRadarCenter({ longitude: district.longitude, latitude: district.latitude });
    setRadarLabel(null);
    setRadarCenterOpen(false);
    setSelectedId(null);
  }

  const pickRadarCenter = useCallback((center: { longitude: number; latitude: number }, label: string) => {
    if (districtStats.length === 0) return;
    const nearest = districtStats.reduce((best, item) => distanceKm(center, item) < distanceKm(center, best) ? item : best);
    setRadarDistrictKey(nearest.key);
    setRadarCenter(center);
    setRadarLabel(label);
    setRadarCenterOpen(false);
    setSelectedId(null);
  }, [districtStats]);

  const [locating, setLocating] = useState(false);
  function locateMe() {
    if (!navigator.geolocation) { notify("[err] tu navegador no soporta geolocalización"); return; }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (position) => { setLocating(false); pickRadarCenter({ longitude: position.coords.longitude, latitude: position.coords.latitude }, "Mi ubicación"); },
      (error) => { setLocating(false); notify(error.code === 1 ? "Permiso de ubicación denegado. Elige un distrito o pulsa el mapa." : "No se pudo obtener tu ubicación. Elige un distrito o pulsa el mapa."); },
      { timeout: 8000 },
    );
  }

  function changeMode(nextMode: MapMode) {
    setFiltersOpen(false);
    setMode(nextMode);
    setRadarCenterOpen(false);
    setSelectedId(null);
    if (nextMode !== "heatmap") setSelectedDistrictKey(null);
    if (nextMode !== "departments") setSelectedDepartmentKey(null);
    if (nextMode !== "world") setSelectedCountryCode(null);
    if (nextMode === "heatmap" || nextMode === "departments" || nextMode === "world" || nextMode === "radar") lastMapMode.current = nextMode;
    if (nextMode === "radar") {
      setRadarDistrictKey(null);
      setRadarLabel(null);
      setRadarCenter({ longitude: -77.043, latitude: -12.046 });
    }
  }


  useEffect(() => {
    function onJobsChanged() {
      refreshMarketResults();
      if (showFavorites) void fetchInterestJobs(marketId).then(setFavoriteJobs).catch(() => undefined);
      if (showHidden) void fetchHiddenJobs(undefined, marketId).then(setHiddenJobs).catch(() => undefined);
    }
    window.addEventListener("radar:jobs-changed", onJobsChanged);
    return () => window.removeEventListener("radar:jobs-changed", onJobsChanged);
  }, [filters, marketId, showFavorites, showHidden, refreshMarketResults]);

  const traySearchInput = <input className="offer-quick-search" type="search" aria-label="Buscar en la bandeja" placeholder="Buscar cargo o empresa" value={traySearch} onChange={(event) => setTraySearch(event.target.value)} />;

  function selectView(view: RadarView) {
    setRadarCenterOpen(false);
    setSelectedId(null);
    if (view === "map") {
      setMode(lastMapMode.current);
      return;
    }
    setFiltersOpen(false);
    setMode(view);
  }

  // Un enlace del chat (`radar:job:<id>`) abre la oferta en el detalle del mapa, aunque no esté en la vista actual.
  const openJobFromChat = useCallback(async (id: string, referenceMarket?: string) => {
    const switchMarket = referenceMarket && referenceMarket !== currentFiltersRef.current.market_id;
    let job = switchMarket ? null : [...jobs, ...hiddenJobs, ...favoriteJobs, ...chatJobs].find((item) => item.id === id) ?? null;
    if (!job) {
      try { job = await fetchJob(id); } catch { job = null; }
      if (!job) { setStatusError("No se encontró esa oferta (pudo haber sido eliminada)."); return; }
      if (switchMarket && referenceMarket) {
        setFilters({ ...INITIAL_FILTERS, market_id: referenceMarket });
        setJobs([]); setSelectedSkill(null); setDraftSearch("");
      }
      const found = job;
      setChatJobs((current) => [found, ...current.filter((item) => item.id !== found.id)]);
    }
    if (referenceMarket) { lastMapMode.current = "heatmap"; setTrayView("active"); }
    selectViewRef.current("map");
    setSelectedId(job.id);
    if (lastMapMode.current !== "radar" && job.district) setSelectedDistrictKey(districtKey(job.district));
  }, [chatJobs, favoriteJobs, hiddenJobs, jobs]);
  const selectViewRef = useRef(selectView);
  useEffect(() => { selectViewRef.current = selectView; });
  useEffect(() => {
    const onOpen = (event: Event) => { const id = (event as CustomEvent<{ id?: string }>).detail?.id; if (id) void openJobFromChat(id); };
    window.addEventListener(OPEN_JOB_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_JOB_EVENT, onOpen);
  }, [openJobFromChat]);

  // Filtros es una capa global: abrirla o cerrarla no cambia de vista ni pierde estado.
  const filtersAvailable = activeView === "map" || activeView === "analysis";

  function resetExploreView() {
    setAnalysisOptions({});
    setFilters({ ...INITIAL_FILTERS, market_id: marketId });
    setDraftSearch("");
    setSelectedSkill(null);
    setSelectedDistrictKey(null);
    setSelectedDepartmentKey(null);
    setSelectedCountryCode(null);
    setRadarDistrictKey(null);
    setRadarLabel(null);
    setRadarCenterOpen(false);
    setRadarRadiusKm(5);
    setRadarCenter({ longitude: -77.043, latitude: -12.046 });
    setTrayView("active");
    setSelectedId(null);
    setFiltersOpen(false);
    setStatusError(null);
    // Keep the active geographic tab (Distritos, Perú, Mundo); only reset Radar back to Distritos overview.
    if (mode === "radar" || lastMapMode.current === "radar") {
      lastMapMode.current = "heatmap";
      if (activeView === "map") setMode("heatmap");
    }
    setViewResetRevision((value) => value + 1);
    document.querySelector<HTMLButtonElement>('.edge-menu-toggle[aria-controls="radar-controls-panel"]')?.focus({ preventScroll: true });
  }

  function restoreAnalysisScope(scope: AnalysisScope) {
    if (!markets.some((market) => market.id === scope.market_id)) { setStatusError("El mercado de esta vista ya no está disponible."); return; }
    const next = { ...filtersFromScope(scope), geo_scope: INITIAL_FILTERS.geo_scope };
    setAnalysisOptions({ nationwide: !scope.geo_scope || scope.geo_scope === "peru", department: scope.department, sector: scope.sector, role: scope.role, include_inactive: scope.include_inactive });
    setFilters(next); setDraftSearch(next.search); setSelectedSkill(scope.skill || null);
    setSelectedDistrictKey(scope.district ? districtKey(scope.district) : null);
    setSelectedDepartmentKey(null);
    setSelectedCountryCode(scope.country ? scope.country.toUpperCase() : null);
    if (scope.radius_km != null && scope.latitude != null && scope.longitude != null) {
      lastMapMode.current = "radar";
      setRadarCenter({ latitude: scope.latitude, longitude: scope.longitude });
      setRadarRadiusKm(scope.radius_km); setRadarDistrictKey("saved-center"); setRadarLabel("Centro guardado");
    } else if (scope.geo_scope === "world" || scope.country) {
      lastMapMode.current = "world";
      setRadarDistrictKey(null); setRadarLabel(null);
    } else if (scope.geo_scope === "peru") {
      lastMapMode.current = "departments";
      setRadarDistrictKey(null); setRadarLabel(null);
    } else {
      lastMapMode.current = scope.empty ? "radar" : "heatmap";
      setRadarDistrictKey(null); setRadarLabel(null);
    }
    setSelectedId(null);
  }

  useEffect(() => {
    function applyResize() {
      const resize = offerResizeRef.current;
      const panel = offerPanelRef.current;
      if (resize) resize.frame = null;
      if (!resize || !panel) return;
      const maxHeight = Math.max(180, window.innerHeight - (window.innerHeight <= 460 ? 120 : 270));
      const next = Math.max(180, Math.min(maxHeight, resize.startHeight + resize.startY - resize.lastY));
      panel.style.height = `${next}px`;
    }
    function resizeOffers(event: PointerEvent) {
      const resize = offerResizeRef.current;
      if (!resize) return;
      resize.lastY = event.clientY;
      if (resize.frame !== null) return;
      resize.frame = requestAnimationFrame(applyResize);
    }
    function stopResizingOffers() {
      const resize = offerResizeRef.current;
      const panel = offerPanelRef.current;
      if (resize && resize.frame !== null) cancelAnimationFrame(resize.frame);
      if (panel) {
        panel.classList.remove("is-resizing");
        setOfferPanelHeight(panel.getBoundingClientRect().height);
      }
      document.body.classList.remove("is-resizing");
      offerResizeRef.current = null;
    }
    window.addEventListener("pointermove", resizeOffers, { passive: true });
    window.addEventListener("pointerup", stopResizingOffers, { passive: true });
    return () => {
      window.removeEventListener("pointermove", resizeOffers);
      window.removeEventListener("pointerup", stopResizingOffers);
    };
  }, []);

  function startOfferResize(event: ReactPointerEvent<HTMLDivElement>) {
    const panel = event.currentTarget.parentElement as HTMLDivElement | null;
    if (!panel) return;
    event.preventDefault();
    offerPanelRef.current = panel;
    panel.classList.add("is-resizing");
    document.body.classList.add("is-resizing");
    offerResizeRef.current = { startY: event.clientY, startHeight: panel.getBoundingClientRect().height, lastY: event.clientY, frame: null };
  }

  const defaultArea = activeView === "map" && hasFocus ? "@focus" : "@all";
  const activeFilterCount = Object.entries(filters).filter(([key, value]) => {
    if (["market_id", "profile_mode", "geo_scope"].includes(key)) return false;
    if (key === "area") return (value || defaultArea) !== defaultArea;
    return (value || "") !== (INITIAL_FILTERS[key as keyof Filters] || "");
  }).length + (selectedSkill ? 1 : 0) + (activeView === "analysis" ? Object.values(analysisOptions).filter(Boolean).length : 0);
  const marketLabel = marketId === "industrial_engineering" ? "Industrial"
    : marketId === "sistemas_software" ? "Sistemas y Software" : currentMarket?.name || "Mercado";

  const analysisMapMode = mode === "heatmap" || mode === "departments" || mode === "world" || mode === "radar" ? mode : lastMapMode.current;
  const canResetExplore = activeFilterCount > 0 || draftSearch !== filters.search || Boolean(selectedDistrictKey) || Boolean(selectedDepartmentKey) || Boolean(selectedCountryCode) ||
    analysisMapMode === "radar" || filters.profile_mode !== INITIAL_FILTERS.profile_mode ||
    filters.geo_scope !== INITIAL_FILTERS.geo_scope ||
    (activeView === "map" && (showFavorites || showHidden || selectedId !== null)) ||
    (activeView === "analysis" && (analysisDetailOpen || Object.values(analysisOptions).some(Boolean)));
  const openRefresh = <button className="empty-action" onClick={() => setRefreshOpen(true)}>Buscar ofertas</button>;
  const trayEmpty = traySearch.trim() ? <>Sin coincidencias por cargo o empresa. <button className="empty-action" onClick={() => setTraySearch("")}>Limpiar búsqueda</button></>
    : showHidden ? "No hay ofertas ocultas en los últimos siete días."
    : showFavorites ? "Usa ★ para guardar las ofertas que te interesan."
    : mode === "radar" && !radarDistrictKey ? "Elige un distrito o un punto en el mapa para buscar alrededor."
    : refresh.state?.running ? <>Buscando oportunidades… <button className="empty-action" onClick={() => setRefreshOpen(true)}>Ver progreso</button></>
    : refresh.state?.status === "failed" || refresh.state?.status === "partial" && !hasOffers ? <>Algunos portales no respondieron. <button className="empty-action" onClick={() => setRefreshOpen(true)}>Ver detalles</button></>
    : hasOffers === false ? <>Todavía no tienes ofertas. {openRefresh}</>
    : canResetExplore ? <>No encontramos ofertas con estos filtros. <button className="empty-action" onClick={resetExploreView}>Limpiar filtros</button></>
    : <>No hay ofertas recientes en esta selección. {openRefresh}</>;
  const analysisQueryScope = useMemo<AnalysisScope>(() => {
    const { nationwide, ...options } = analysisOptions;
    const base = analysisScope({ ...filters, relevance_tier: "market" }, selectedSkill);
    if (nationwide) return { ...base, ...options, geo_scope: "peru" };
    if (analysisMapMode === "world") {
      return {
        ...base, ...options,
        geo_scope: "world",
        work_mode: base.work_mode || "remote",
        ...(selectedCountryCode ? { country: selectedCountryCode } : {}),
      };
    }
    if (analysisMapMode === "departments") {
      const depName = selectedDepartment?.department || departmentMeta(selectedDepartmentKey)?.name;
      return {
        ...base, ...options,
        geo_scope: "peru",
        ...(depName ? { department: depName } : {}),
      };
    }
    return {
      ...base, ...options,
      ...(analysisMapMode === "radar"
        ? radarDistrictKey ? { latitude: radarCenter.latitude, longitude: radarCenter.longitude, radius_km: radarRadiusKm } : { empty: true }
        : selectedDistrictKey ? { district: selectedDistrictKey } : {}),
    };
  }, [analysisOptions, filters, selectedSkill, radarCenter, radarRadiusKm, radarDistrictKey, selectedDistrictKey, selectedDepartmentKey, selectedDepartment, selectedCountryCode, analysisMapMode]);
  useEffect(() => {
    if (!marketReady) return;
    try { sessionStorage.setItem("radar.explore.filters.v1", JSON.stringify({ filters, skill: selectedSkill })); } catch { /* Storage is optional. */ }
  }, [filters, selectedSkill, marketReady]);
  const analysisLabels = useMemo(() => {
    const scopeLabel = analysisQueryScope.geo_scope === "lima_callao" ? "Lima/Callao" : analysisQueryScope.geo_scope === "world" ? "Mundo" : "Perú";
    const labels = [marketLabel, `${filters.max_age_days} días`, scopeLabel];
    if (analysisQueryScope.radius_km) labels.push(`${radarLabel || radarDistrict?.district || "Centro del radar"} · ${radarRadiusKm} km`);
    else if (analysisQueryScope.empty) labels.push("Radar sin centro");
    else if (analysisQueryScope.district && selectedDistrictKey) labels.push(selectedDistrict?.district || selectedDistrictKey);
    if (analysisQueryScope.country) labels.push(countryDisplayLabel(analysisQueryScope.country));
    for (const key of ["department", "sector", "role"] as const) if (analysisQueryScope[key]) labels.push(analysisQueryScope[key]!);
    if (analysisQueryScope.include_inactive) labels.push("Incluye cerradas");
    for (const key of ["area", "source", "search", "seniority", "work_mode"] as const) if (filters[key] && !(key === "area" && filters[key] === "@all")) labels.push(SCOPE_LABELS[filters[key]!] || filters[key]!);
    if (selectedSkill) labels.push(SCOPE_LABELS[selectedSkill] || selectedSkill);
    if (filters.min_salary || filters.max_salary) labels.push(`Sueldo (S/ al mes) ${filters.min_salary || "sin mínimo"}–${filters.max_salary || "sin máximo"}`);
    if (filters.relevance_tier !== "market") labels.push(SCOPE_LABELS[filters.relevance_tier || ""] || "Incluye otros mercados");
    if (filters.profile_mode === "saved") labels.push("Perfil de búsqueda");
    return labels;
  }, [analysisQueryScope, marketLabel, filters, radarLabel, radarDistrict, radarRadiusKm, selectedDistrictKey, selectedDistrict, selectedSkill]);

  return (
    <main className="radar-shell radar-minimal">
      <section className="workspace">
        {filtersAvailable && <div className="explore-controls">
          {canResetExplore && <button className="edge-menu-toggle explore-reset" type="button" aria-label="Restablecer vista" title="Restablecer vista" onClick={resetExploreView}>
            <span aria-hidden="true">↺</span>
          </button>}
          <button className={`edge-menu-toggle ${filtersOpen ? "is-open" : ""}`} type="button" aria-expanded={filtersOpen} aria-controls="radar-controls-panel" onClick={() => setFiltersOpen((current) => !current)}>
            <span aria-hidden="true">{filtersOpen ? "×" : "☷"}</span>
            <small>{filtersOpen ? "Cerrar" : "Filtros"}{!filtersOpen && activeFilterCount > 0 ? ` · ${activeFilterCount}` : ""}</small>
          </button>
        </div>}
        <nav className="mode-rail" aria-label="Vistas">
          <button className={activeView === "map" ? "active" : ""} type="button" aria-label="Mapa" title="Mapa" onClick={() => selectView("map")}><span aria-hidden="true">◎</span></button>
          <button className={activeView === "analysis" ? "active" : ""} type="button" aria-label="Análisis" title="Análisis" onClick={() => selectView("analysis")}><span aria-hidden="true">▦</span></button>
          <button className={activeView === "applications" ? "active" : ""} type="button" aria-label="Mi búsqueda" title="Mi búsqueda" onClick={() => selectView("applications")}><span aria-hidden="true">✓</span></button>
          <button className={refresh.state?.running ? "is-refreshing" : ""} type="button" aria-label="Actualizar ofertas" title="Actualizar ofertas" aria-haspopup="dialog" onClick={() => setRefreshOpen(true)}>
            <span className="refresh-icon" aria-hidden="true"><RadarMark size={18} spinning={refresh.state?.running} />{refresh.state?.running && <i />}</span>
            {refresh.state?.running && <small className="refresh-progress" role="status">{refreshMessage(refresh.state)}</small>}
          </button>
        </nav>
        {marketReady && markets.length > 0 && <FirstRun markets={markets} current={marketId} onMarket={changeMarket} refresh={refresh} />}
        {refreshOpen && <RadarDialog title="Actualizar ofertas" onClose={() => setRefreshOpen(false)}>
          <RefreshPanel markets={markets} initialMarket={marketId} refresh={refresh} />
          <a className="m-link" href="/ajustes#actualizaciones">Configurar frecuencia automática →</a>
        </RadarDialog>}
        <aside id="radar-controls-panel" className={`sidebar tool-${filtersAvailable && filtersOpen ? "filters" : activeView !== "map" ? "analysis" : mode === "radar" ? "radar" : "districts"} ${(filtersAvailable && filtersOpen) || (activeView === "map" && mode === "radar") ? "is-open" : ""}`}>
          <MarketControls markets={markets} marketId={marketId} onMarket={changeMarket} />
          <form className="search-box" onSubmit={submitSearch}><span>⌕</span><input value={draftSearch} onChange={(event) => setDraftSearch(event.target.value)} placeholder="Cargo, empresa o palabra clave" aria-label="Buscar ofertas" /><button type="submit" aria-label="Buscar">↵</button></form>

          <div className="primary-filters"><label>Área profesional<select value={filters.area || (activeView === "map" && hasFocus ? "@focus" : "@all")} onChange={(event) => updateFilter("area", event.target.value)}><option value="@all">Todo el mercado</option>{hasFocus && <option value="@focus">Mis áreas principales</option>}{areaChoices.map((area) => <option key={area} value={area}>{area}</option>)}{hasFocus && <option value="@other">Otras áreas del mercado</option>}{filters.area && !filters.area.startsWith("@") && !areaChoices.includes(filters.area) && <option value={filters.area}>{filters.area}</option>}</select></label><label>Fecha de publicación<select value={filters.max_age_days} onChange={(event) => updateFilter("max_age_days", event.target.value)}><option value="3">3 días</option><option value="7">7 días</option><option value="14">14 días</option><option value="30">30 días</option><option value="90">90 días</option><option value="365">365 días</option></select></label></div>
          <label className="primary-mode">Modalidad<select value={filters.work_mode} onChange={(event) => updateFilter("work_mode", event.target.value)}><option value="">{mode === "world" ? "Remoto por defecto" : "Todas"}</option><option value="onsite">Presencial</option><option value="hybrid">Híbrido</option><option value="remote">Remoto</option></select></label>
          <div className="filter-summary"><span>{activeFilterCount ? `${activeFilterCount} ${activeFilterCount === 1 ? "filtro modificado" : "filtros modificados"}` : "Todos los criterios"}</span>{activeFilterCount > 0 && <button type="button" className="clear-all-filters" onClick={() => { setFilters({ ...INITIAL_FILTERS, market_id: marketId }); setDraftSearch(""); setSelectedSkill(null); setAnalysisOptions({}); }}>Limpiar</button>}</div>
          <details className="market-extra-filters"><summary>Más filtros</summary><div className="filter-section">

            <details open><summary>Perfil solicitado</summary>
            <label>Nivel de experiencia<select value={filters.seniority} onChange={(event) => updateFilter("seniority", event.target.value)}><option value="">Todos</option><option value="intern">Practicante</option><option value="junior">Junior</option><option value="mid">Intermedio</option><option value="senior">Senior</option></select></label>
            <label>Formación requerida o aceptada<select value={filters.education_path || ""} onChange={(event) => updateFilter("education_path", event.target.value)}><option value="">Cualquiera</option><option value="either">Técnico o estudios en curso</option><option value="technical">Técnico</option><option value="in_progress">Estudios en curso</option></select></label>
            <label>Competencia<select value={selectedSkill || ""} onChange={event => setSelectedSkill(event.target.value || null)}>
              <option value="">Todas</option>
              {selectedSkill && !currentMarket?.skills?.includes(selectedSkill) && <option>{selectedSkill}</option>}
              {currentMarket?.skills?.map(skill => <option key={skill}>{skill}</option>)}
            </select></label>
            </details>
            <details><summary>Condiciones laborales</summary>
            <fieldset className="salary-range"><legend className="salary-legend"><span>Sueldo (S/ mes)</span><label className="salary-unlisted-toggle" title="Incluir también ofertas sin sueldo publicado cuando filtras por rango"><input type="checkbox" checked={filters.include_unlisted_salary !== ""} onChange={(event) => updateFilter("include_unlisted_salary", event.target.checked ? "1" : "")} /><span>Incluir sin sueldo publicado</span></label></legend><div className="two-columns"><label>Desde<input aria-label="Sueldo desde" type="number" min="0" placeholder="Sin mínimo" value={filters.min_salary} onChange={(event) => updateFilter("min_salary", event.target.value)} /></label><label>Hasta<input aria-label="Sueldo hasta" type="number" min="0" placeholder="Sin máximo" value={filters.max_salary} onChange={(event) => updateFilter("max_salary", event.target.value)} /></label></div><small>{salaryRangeInvalid ? "El mínimo no puede superar el máximo." : "Con un límite, solo se incluyen sueldos en soles mensuales o sin periodo indicado."}</small></fieldset>
            <label>Días de trabajo<select value={filters.work_days || ""} onChange={(event) => updateFilter("work_days", event.target.value)}><option value="">Todos</option><option value="Lunes a viernes">Lunes a viernes</option><option value="Lunes a sábado">Lunes a sábado</option><option value="Otros">Otros</option><option value="No indicado">No indicado</option></select></label>
            <div className="two-columns"><label>Régimen laboral<select value={filters.labor_regime || ""} onChange={(event) => updateFilter("labor_regime", event.target.value)}><option value="">Todos</option><option value="sin_mype">Sin MYPE/REMYPE</option><option value="general">Régimen General explícito</option><option value="general_sin_mype">General sin MYPE · grandes primero</option><option value="mype">MYPE/REMYPE explícito</option><option value="honorarios">Honorarios (RxH)</option></select></label><label>Contrato<select value={filters.contract_type || ""} onChange={(event) => updateFilter("contract_type", event.target.value)}><option value="">Todos</option><option value="sin_temporal">Sin temporal / obra</option><option value="indeterminado">Indeterminado</option><option value="renovable">Renovable</option><option value="temporal">Solo temporal / obra</option></select></label></div>
            </details>
            <details><summary>Fuente y clasificación</summary>
              <label>Portal<select value={filters.source || ""} onChange={(event) => updateFilter("source", event.target.value)}><option value="">Todos</option><option value="indeed">Indeed</option><option value="computrabajo">Computrabajo</option><option value="linkedin">LinkedIn</option><option value="google">Google Jobs</option><option value="bumeran">Bumeran</option><option value="laborum">Laborum</option><option value="empleos">Empleos Perú</option><option value="remotive">Remotive</option><option value="getonboard">GetOnBoard</option><option value="himalayas">Himalayas</option></select></label>
              {(filters.area ? !["@other", "@all"].includes(filters.area) : activeView === "map" && hasFocus) && <label className="salary-unlisted-toggle"><input type="checkbox" checked={filters.include_secondary === "1"} onChange={(event) => updateFilter("include_secondary", event.target.checked ? "1" : "")} /><span>Incluir coincidencias en áreas secundarias</span></label>}
            </details>
            {activeView === "analysis" && <details open><summary>Solo en Análisis</summary>
              <div className="two-columns">
                <label>Ámbito<select value={analysisOptions.nationwide ? "peru" : "map"} onChange={(event) => setAnalysisOptions((current) => ({ ...current, nationwide: event.target.value === "peru", department: undefined }))}><option value="map">Selección del mapa</option><option value="peru">Todo el Perú</option></select></label>
                {analysisOptions.nationwide && <label>Departamento<select value={analysisOptions.department || ""} onChange={(event) => setAnalysisOptions((current) => ({ ...current, department: event.target.value || undefined }))}><option value="">Todos</option>{[...new Set([analysisOptions.department, ...analysisFacets.departments].filter(Boolean))].sort().map((value) => <option key={value} value={value!}>{value}</option>)}</select></label>}
              </div>
              <div className="two-columns">
                <label>Sector<select value={analysisOptions.sector || ""} onChange={(event) => setAnalysisOptions((current) => ({ ...current, sector: event.target.value || undefined }))}><option value="">Todos</option>{[...new Set([analysisOptions.sector, ...analysisFacets.sectors].filter(Boolean))].sort().map((value) => <option key={value} value={value!}>{value}</option>)}</select></label>
                <label>Cargo<select value={analysisOptions.role || ""} onChange={(event) => setAnalysisOptions((current) => ({ ...current, role: event.target.value || undefined }))}><option value="">Todos</option>{[...new Set([analysisOptions.role, ...analysisFacets.roles].filter(Boolean))].map((value) => <option key={value} value={value!}>{value}</option>)}</select></label>
              </div>
              <label className="salary-unlisted-toggle"><input type="checkbox" checked={Boolean(analysisOptions.include_inactive)} onChange={(event) => setAnalysisOptions((current) => ({ ...current, include_inactive: event.target.checked || undefined }))} /><span>Incluir ofertas cerradas y vencidas</span></label>
            </details>}
          </div></details>

          <div className="map-mode"><div className="section-label">Visualización</div><div className="segmented">{([["jobs", "Ofertas"], ["heatmap", "Distritos"], ["departments", "Perú"], ["world", "Mundo"], ["radar", "Radar"]] as const).map(([value, label]) => <button key={value} className={mode === value ? "active" : ""} onClick={() => changeMode(value)} type="button">{label}</button>)}</div>{mode === "radar" && <div className="radar-controls"><div className="radar-center-control"><span>Centro del radar</span><div className="radar-center-select"><button className={radarCenterOpen ? "open" : ""} type="button" aria-haspopup="listbox" aria-expanded={radarCenterOpen} onClick={() => setRadarCenterOpen((current) => !current)}>{radarDistrict ? `${radarDistrict.district} · ${radarDistrict.count} ofertas` : "Selecciona un distrito"}<b>⌄</b></button>{radarCenterOpen && <div className="radar-center-menu" role="listbox" aria-label="Centro del radar">{districtStats.map((district) => <button key={district.key} className={radarDistrictKey === district.key ? "active" : ""} type="button" role="option" aria-selected={radarDistrictKey === district.key} onClick={() => selectRadarDistrict(district.key)}>{district.district}<span>{district.count} ofertas</span></button>)}</div>}</div></div><div className="radar-locate-row"><button className="radar-locate" type="button" disabled={locating} onClick={locateMe}><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3" /><path d="M12 2v4M12 18v4M2 12h4M18 12h4" /></svg>{locating ? "Localizando…" : "Mi ubicación"}</button><small>o elige un punto en el mapa</small></div><span className="radar-readout">Ubicación aproximada · {visibleJobs.length} ofertas</span><label className="radar-radius-select">Radio<select aria-label="Radio del radar" value={radarRadiusKm} onChange={(event) => { setRadarRadiusKm(Number(event.target.value)); setSelectedId(null); }}>{radarRadiusCounts.map(({ radius, count }) => <option key={radius} value={radius}>{radius} km · {count} ofertas</option>)}</select></label></div>}</div>
          {mode === "jobs" && <>
          <div className="job-list-header"><span>{showHidden ? "Ocultas · 7 días" : showFavorites ? "Favoritos" : selectedSkill ? `Ofertas con ${selectedSkill}` : selectedDistrict ? `Ofertas en ${selectedDistrict.district}` : "Ofertas recientes"}</span><div className="job-list-tools"><span>{loading && jobs.length === 0 && !showHidden && !showFavorites ? "…" : `${showHidden ? archivedJobs.length : showFavorites ? favoriteJobs.length : visibleJobs.filter((job) => job.latitude !== null && job.longitude !== null).length} ${showHidden ? "archivadas" : showFavorites ? "guardadas" : "en mapa"}`}</span>{selectedSkill && !showHidden && !showFavorites && <button className="clear-skill-filter" type="button" onClick={() => setSelectedSkill(null)} aria-label="Quitar filtro de competencia" title="Quitar filtro de competencia">×</button>}</div></div>
          <div className="view-tabs" role="tablist" aria-label="Vista de ofertas">{([["active", "activas", !showHidden && !showFavorites], ["favorites", "★ fav", showFavorites], ["hidden", "ocultas", showHidden]] as const).map(([view, label, active]) => <button key={view} type="button" role="tab" aria-selected={active} className={`view-tab ${view} ${active ? "active" : ""}`} onClick={() => void switchView(view)}>{view === "hidden" && <IconEyeOff />}{label}</button>)}</div>

          {statusError && <div className="status-error">{statusError}</div>}
          {traySearchInput}
          <div className="job-list" ref={containerRef}>{loading && jobs.length === 0 && !showHidden && !showFavorites && <div className="empty-state">Buscando ofertas<LoadingDots /></div>}{!loading && error && !showHidden && !showFavorites && <div className="empty-state error-state">{error}</div>}{!loading && !error && listedJobs.length === 0 && <div className="empty-state">{trayEmpty}</div>}{trimmed && <div style={{ height: spacerHeight }} aria-hidden="true" />}{pagedJobs.map((job) => <JobCard key={job.id} job={job} selected={selectedId === job.id} showHidden={showHidden} onSelect={selectJob} onToggleFavorite={toggleFavorite} onMarkApplied={(target) => void markApplied(target)} onQuickHide={(target) => void hideJob(target)} onRestore={(target) => void restoreJob(target)} />)}{bottomSpacerHeight > 0 && <div style={{ height: bottomSpacerHeight }} aria-hidden="true" />}</div>
          </>}
        </aside>

        <section className={`map-panel ${mode === "jobs" ? "reading-panel" : activeView !== "map" ? "analysis-mode-panel" : ""}`}>
          {mode === "jobs" ? (
            <JobReadingView
              selectedJob={selectedJob}

              statusBusy={statusBusy}
              onToggleFavorite={(job) => void toggleFavorite(job)}
              onMarkApplied={(job) => void markApplied(job)}
              onQuickHide={(job) => void hideJob(job)}
              onRestore={(job) => void restoreJob(job)}
            />
          ) : mode === "analysis" ? (
            <AnalysisView scope={analysisQueryScope} captureRevision={refresh.state?.finished_at ?? undefined} scopeLabels={analysisLabels} onContextChange={setAnalysisContext}
              onFacets={setAnalysisFacets}
              resetRevision={viewResetRevision} onDetailOpenChange={setAnalysisDetailOpen}
              onRestoreScope={restoreAnalysisScope} onToggleFavorite={toggleFavorite} onMarkApplied={markApplied} onQuickHide={hideJob}
              onApplyChartFilter={(key, value) => {
                if (key === "skill") setSelectedSkill(value);
                else updateFilter(key, value);
              }} />
          ) : mode === "applications" ? (
            <ApplicationsView onContextChange={onApplicationsContext} />
          ) : (
            <>
              <div className="map-header">
                <div className="map-context">
                  {mode === "heatmap" ? <select aria-label="Distrito" value={selectedDistrictKey || ""} onChange={(event) => {
                    setSelectedDistrictKey(event.target.value || null); setSelectedId(null);
                  }}>
                    <option value="">Todos los distritos</option>
                    {selectedDistrictKey && !selectedDistrict && <option value={selectedDistrictKey}>{selectedDistrictKey} · 0</option>}
                    {districtStats.map((district) => <option key={district.key} value={district.key}>{district.district} · {district.count}</option>)}
                  </select> : mode === "departments" ? <select aria-label="Departamento" value={selectedDepartmentKey || ""} onChange={(event) => {
                    setSelectedDepartmentKey(event.target.value || null); setSelectedId(null);
                  }}>
                    <option value="">Todos los departamentos</option>
                    {selectedDepartmentKey && !selectedDepartment && <option value={selectedDepartmentKey}>{departmentMeta(selectedDepartmentKey)?.name || selectedDepartmentKey} · 0</option>}
                    {departmentStats.map((dep) => <option key={dep.key} value={dep.key}>{dep.department} · {dep.count}</option>)}
                  </select> : mode === "world" ? <select aria-label="País" value={selectedCountryCode || ""} onChange={(event) => {
                    setSelectedCountryCode(event.target.value || null); setSelectedId(null);
                  }}>
                    <option value="">Todos los países</option>
                    {selectedCountryCode && !selectedCountry && <option value={selectedCountryCode}>{countryDisplayLabel(selectedCountryCode)} · 0</option>}
                    {countryStats.map((country) => <option key={country.code} value={country.code}>{country.country} · {country.count}</option>)}
                  </select> : <span className="radar-location">{radarLabel || radarDistrict?.district || "Lima y Callao"}</span>}
                  <small>{marketLabel} · {filters.max_age_days} días · {mode === "world" ? (filters.work_mode ? `Mundo · ${SCOPE_LABELS[filters.work_mode] || filters.work_mode}` : "Mundo · Remoto") : mode === "departments" ? "Perú" : "Lima/Callao"}</small>
                </div>
                <div className="view-tabs map-view-toggle" role="tablist" aria-label="Tipo de mapa">{([["heatmap", "Distritos"], ["departments", "Perú"], ["world", "Mundo"], ["radar", "Radar"]] as const).map(([value, label]) => <button key={value} type="button" role="tab" aria-selected={mode === value} className={`view-tab ${mode === value ? "active" : ""}`} onClick={() => changeMode(value)}>{label}</button>)}</div>
              </div>
              <div className={`map-wrap ${mode === "radar" ? "radar-active" : ""}`}>
                <MapView resetRevision={viewResetRevision} radarCounts={radarCountsMap} onPickRadarCenter={(center) => pickRadarCenter(center, "PUNTO EN MAPA")} jobs={mode === "radar" ? visibleJobs : portalJobs} mode={mode} radarCenter={radarCenter} radarRadiusKm={radarRadiusKm} radarDistrictKey={radarDistrictKey} selectedDistrictKey={selectedDistrictKey} selectedDepartmentKey={selectedDepartmentKey} selectedCountryCode={selectedCountryCode} onSelectJob={(jobId) => { const job = visibleJobs.find((item) => item.id === jobId); if (job) selectJob(job); }} onSelectDistrict={selectDistrict} onSelectDepartment={selectDepartment} onSelectCountry={selectCountry} />
                <aside className="offer-scroll" aria-label="Bandeja de ofertas" style={offerPanelHeight ? { height: `${offerPanelHeight}px` } : undefined}>
                  <div className="offer-resize-handle" role="separator" aria-label="Ajustar altura de ofertas" onPointerDown={startOfferResize} />
                  <div className="offer-scroll-heading">
                    <span>{showHidden ? "Archivo" : showFavorites ? "Favoritos" : "Ofertas"}</span>
                    <div className="offer-scroll-tools">
                      <strong>{loading && jobs.length === 0 && trayView === "active" ? "…" : signalJobs.length}</strong>
                      <div className="view-tabs" role="group" aria-label="Vista de ofertas">
                        {([["active", "Ofertas"], ["favorites", "Favoritos"], ["hidden", "Ocultas"]] as const).map(([view, label]) => <button key={view} type="button" aria-label={label} title={label} aria-pressed={trayView === view} className={`view-tab ${view} ${trayView === view ? "active" : ""}`} onClick={() => void switchView(view)}><ViewIcon view={view} /></button>)}
                      </div>
                    </div>
                  </div>
                  {traySearchInput}
                  {loading && trayView === "active" && <span role="status" className="offer-scroll-empty">{jobs.length ? "Actualizando ofertas" : "Cargando ofertas"}<LoadingDots /></span>}
                  <div className="offer-scroll-list" ref={containerRef2}>
                    {trimmed2 && <div style={{ height: spacerHeight2 }} aria-hidden="true" />}
                    {pagedJobsMap.map((job) => <OfferSignalCard key={job.id} job={job} selected={selectedId === job.id} showHidden={showHidden} onSelect={selectJob} onToggleFavorite={toggleFavorite} onMarkApplied={(target) => void markApplied(target)} onQuickHide={(target) => void hideJob(target)} onRestore={(target) => void restoreJob(target)} />)}
                    {bottomSpacerHeight2 > 0 && <div style={{ height: bottomSpacerHeight2 }} aria-hidden="true" />}
                    {!loading && error && <span className="offer-scroll-empty" role="alert">{error}</span>}
                    {!loading && !error && signalJobs.length === 0 && <span className="offer-scroll-empty">{trayEmpty}</span>}
                  </div>
                </aside>
                {selectedJob && (
                  <MapJobPopover
                    selectedJob={selectedJob}
                    key={selectedJob.id}
                    statusBusy={statusBusy || favoriteBusy}
                    onToggleFavorite={(job) => void toggleFavorite(job)}
                    onClose={() => setSelectedId(null)}
                    onQuickHide={(job) => void hideJob(job)}
                    onMarkApplied={(job) => void markApplied(job)}
                    onRestore={(job) => void restoreJob(job)}
                  />
                )}
              </div>
            </>
          )}
        </section>

      </section>
      {toast && <div className="terminal-toast" role="status"><span>{toast.message}</span>{toast.undo && <button type="button" onClick={() => toast.undo?.()}>[u] deshacer</button>}</div>}
      <ReleaseNotice />
    </main>
  );
}
