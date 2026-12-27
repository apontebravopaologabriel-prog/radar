"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { ChartInfo, Evolution, Indicators, Matrix, PeriodControls, RankChange } from './AnalysisHistory';
import { limaToday, periodRange, previousRange, rangedScope, validRange, type Panel } from '../lib/analysis-history';
import { fetchAnalysisOffers, fetchOverview, scopeParams, type AnalysisOffers, type AnalysisScope, type AnalysisSelection, type Breakdown, type Dimension, type Overview } from "../lib/analysis-api";
import { fetchJob, fetchJobContent } from "../lib/api";
import { APPLIED_STATES, formatCompanyLine } from "../lib/radar-format";
import type { Job } from "../types";
import { IconEyeOff } from "./radar/JobCards";
import { MapJobPopover } from "./radar/JobDetailViews";
import CareerPaths from "./CareerPaths";
import type { AgentContext } from "../lib/desktop-api";
import "./analysis.css";

const SqlView = dynamic(() => import("./AnalysisSqlView"), { loading: () => <p role="status">Cargando editor…</p> });
const number = (n: number) => n.toLocaleString("es-PE", { maximumFractionDigits: 0 });
const percent = (count: number, total: number) => {
  const value = count / total * 100;
  return value > 0 && value < 0.1 ? "<0,1 %" : `${value.toLocaleString("es-PE", { maximumFractionDigits: 1 })} %`;
};
const LABELS: Record<string, string> = { intern: "Practicante", trainee: "Practicante", junior: "Junior", mid: "Intermedio", senior: "Senior", senior_or_lead: "Senior / líder", lead: "Líder", manager: "Gerencia", unknown: "No indicado", onsite: "Presencial", hybrid: "Híbrido", remote: "Remoto", English: "Inglés", "Inventory Management": "Gestión de inventarios", Optimization: "Optimización", linkedin: "Linkedin", indeed: "Indeed", LinkedIn: "Linkedin", "JobSpy/LinkedIn": "Linkedin", "JobSpy/Indeed": "Indeed",
  "Estudiante / en curso": "Univ. — Estudiante / en curso",
  "Egresado o bachiller": "Univ. — Egresado o bachiller",
  "Titulado o superior": "Univ. — Titulado o superior",
};
const PERIODS: Record<string, string> = { month: "mes", monthly: "mes", year: "año", yearly: "año", annual: "año", hour: "hora", hourly: "hora", week: "semana", weekly: "semana", day: "día", daily: "día", fortnight: "quincena", unknown: "periodo no indicado" };
type Question = { key: AnalysisSelection["dimension"]; title: string; definition: string; rows: Breakdown[] };
const SKILL_GROUPS = { technical: "Herramientas y tecnologías", knowledge: "Conocimientos y métodos", language: "Idiomas", soft: "Habilidades blandas", other: "Otras" } as const;
const UNKNOWN_DISTRICT = "Sin distrito";
const RANKING_PREVIEW_ROWS = 6;
type ChartGroup = { key: string; label: string; rows: Breakdown[] };
const YEARS_ORDER = new Map(["0–1 años", "2 años", "3–4 años", "5+ años", "No indicada"].map((key, index) => [key, index]));
const UNIVERSITY_LEVELS = ["Estudiante / en curso", "Egresado o bachiller", "Titulado o superior"];
const EDUCATION_ORDER = new Map(["Técnico", ...UNIVERSITY_LEVELS, "No indicada"].map((key, index) => [key, index]));

const CONDITION_ORDER: Partial<Record<NonNullable<Dimension>, string[]>> = {
  work_mode: ["onsite", "hybrid", "remote"],
  work_days: ["Lunes a viernes", "Lunes a sábado", "Otros"],
  labor_regime: ["Régimen General explícito", "MYPE/REMYPE explícito", "Honorarios explícitos", "Sin planilla explícito"],
};
const UNKNOWN_LABELS = new Set(["unknown", "No indicada", "No indicado", UNKNOWN_DISTRICT]);
type SavedView = { name: string; scope: AnalysisScope; panel?: Panel };

function formatSkillMeta(row?: Breakdown | null) {
  if (!row) return "";
  const parts: string[] = [];
  if (row.is_intermediary) parts.push("Consultora");
  if (row.levels?.advanced) parts.push(`Avanzado ${row.levels.advanced}`);
  if (row.levels?.intermediate) parts.push(`Intermedio ${row.levels.intermediate}`);
  if (row.levels?.basic) parts.push(`Básico ${row.levels.basic}`);
  if (row.preferred_count) parts.push(`Deseable ${row.preferred_count}`);
  return parts.join(" · ");
}

function RankedBars({ rows, onSelect, selectedValue, data, base, kind }: { rows: Breakdown[]; onSelect: (row: Breakdown) => void; selectedValue?: string; data: Overview; base: Overview | null; kind?: 'skills' | 'areas' | 'companies' }) {
  const limit = RANKING_PREVIEW_ROWS;
  const offerTotal = data.total;
  const [expanded, setExpanded] = useState(false);
  const visible = expanded ? rows : rows.slice(0, limit);
  const max = offerTotal || Math.max(...rows.map((row) => row.count), 1);
  return <div className="analysis-ranked">{visible.map((row) => {
    const meta = formatSkillMeta(row);
    return <button key={row.value} className="analysis-rank" aria-pressed={row.value === selectedValue} onClick={() => onSelect(row)} title={`${LABELS[row.value] || row.value}: ${row.count} ofertas${meta ? ` (${meta})` : ""}. Filtrar el panel.`}>
      <span className="analysis-rank-label">{LABELS[row.value] || (kind === 'companies' ? row.value.split(' · RUC ')[0] : row.value)}{row.is_intermediary && <small> · Consultora</small>}</span>
      <strong className="analysis-rank-count">{number(row.count)}</strong><span className="analysis-rank-share">{percent(row.count, offerTotal)}</span>
      {kind && <RankChange data={data} base={base} row={row} kind={kind} />}
      <span className="analysis-rank-track" aria-hidden="true"><i style={{ width: `${row.count / max * 100}%` }} /></span>
    </button>;
  })}{rows.length > limit && <button type="button" className="analysis-coverage" aria-expanded={expanded} onClick={() => setExpanded(v => !v)}>{expanded ? 'Mostrar principales' : `Ver todo (${rows.length})`}</button>}{rows.length === 0 && <p className="analysis-muted">Sin datos en esta selección.</p>}</div>;
}

function GroupPicker({ rows, groups, value, onChange }: { rows: Breakdown[]; groups?: ChartGroup[]; value: string; onChange: (row?: Breakdown) => void }) {
  const disclosure = useRef<HTMLDetailsElement>(null);
  const summary = useRef<HTMLElement>(null);
  const [search, setSearch] = useState("");
  const selected = rows.find((row) => row.value === value);
  const query = search.trim().toLocaleLowerCase("es");
  const matches = (groups?.length ? groups : [{ key: "all", label: "", rows }]).flatMap((group) => {
    const found = group.rows.filter((row) => `${LABELS[row.value] || row.value} ${row.value}`.toLocaleLowerCase("es").includes(query));
    return found.length ? [{ ...group, rows: found }] : [];
  });
  function close() {
    if (disclosure.current) disclosure.current.open = false;
    setSearch("");
    summary.current?.focus({ preventScroll: true });
  }
  return <details className="analysis-group-picker" ref={disclosure} onKeyDown={(event) => {
    if (event.key === "Escape" && disclosure.current?.open) { event.stopPropagation(); close(); }
  }}>
    <summary ref={summary}>{selected ? `${LABELS[selected.value] || selected.value} · ${number(selected.count)}` : "Todas las ofertas"}</summary>
    <div className="analysis-group-menu" aria-label="Grupo del gráfico">
      {rows.length > 8 && <input aria-label="Buscar grupo" type="search" placeholder="Buscar grupo…" value={search} onChange={(event) => setSearch(event.target.value)} />}
      <div className="analysis-group-options">
        <button type="button" aria-pressed={!value} onClick={() => { onChange(); close(); }}>Todas las ofertas</button>
        {matches.map((group) => <div key={group.key}>
          {group.label && <p className="analysis-group-label">{group.label}</p>}
          {group.rows.map((row) => <button type="button" key={row.value} aria-pressed={row.value === value}
            onClick={() => { onChange(row); close(); }}><span>{LABELS[row.value] || row.value}</span><span>{number(row.count)}</span></button>)}
        </div>)}
        {matches.length === 0 && <p className="analysis-muted">Sin coincidencias.</p>}
      </div>
    </div>
  </details>;
}

function ChartHeading({ title, definition, open }: { title: string; definition: string; open: () => void }) {
  return <div className="analysis-section-head"><h2>{title}</h2><ChartInfo text={definition} />
    <button className="analysis-open-offers" title="Ver ofertas" aria-label={`Ver ofertas: ${title}`} onClick={open}>↗</button>
  </div>;
}

function SalaryColumns({ rows, onSelect }: { rows: Breakdown[]; onSelect: (row: Breakdown) => void }) {
  const max = Math.max(...rows.map((row) => row.count), 1);
  return <div className="analysis-salary-columns">{rows.map((row) =>
    <button type="button" key={row.value} disabled={!row.count} onClick={() => onSelect(row)} aria-label={`${row.value}: ${row.count} ofertas`}>
      <span className="analysis-salary-column" aria-hidden="true"><i style={{ height: `${row.count / max * 100}%` }} /><strong>{number(row.count)}</strong></span>
      <span>{row.value}</span>
    </button>
  )}</div>;
}

const OTHER_TOOLS = "Otras herramientas";
const MODE_SHADES = ["#dedede", "#b6b6b6", "#909090", "#686868", "#494949"];
const OVERVIEW_CACHE = new Map<string, Overview>();
const OVERVIEW_CACHE_LIMIT = 40;

function cacheOverview(key: string, value: Overview) {
  OVERVIEW_CACHE.delete(key);
  OVERVIEW_CACHE.set(key, value);
  if (OVERVIEW_CACHE.size > OVERVIEW_CACHE_LIMIT) {
    const oldest = OVERVIEW_CACHE.keys().next().value;
    if (oldest !== undefined) OVERVIEW_CACHE.delete(oldest);
  }
}

function CompositionDonut({ rows, selectedValue, onSelect, showShare = false }: { rows: Breakdown[]; selectedValue?: string; onSelect: (row: Breakdown) => void; showShare?: boolean }) {
  const total = rows.reduce((sum, row) => sum + row.count, 0);
  if (!total) return <p className="analysis-muted">Sin datos en esta selección.</p>;
  let offset = 0;
  const stops = rows.map((row, index) => {
    const start = offset;
    offset += row.count;
    return `${MODE_SHADES[index % MODE_SHADES.length]} ${start / total * 100}% ${offset / total * 100}%`;
  });
  return <div className="analysis-modality">
    <div className="analysis-donut" style={{ background: `conic-gradient(${stops.join(", ")})` }} aria-hidden="true"><span>{number(total)}</span></div>
    <div className="analysis-modality-legend">{rows.map((row, index) => <button type="button" key={row.value}
      aria-pressed={selectedValue === row.value} disabled={row.value === OTHER_TOOLS} onClick={() => onSelect(row)}>
      <i aria-hidden="true" style={{ background: MODE_SHADES[index % MODE_SHADES.length] }} />
      <span>{LABELS[row.value] || row.value}</span><strong>{showShare ? `${number(row.count / total * 100)} %` : number(row.count)}</strong>
    </button>)}</div>
  </div>;
}

export default function AnalysisView({ visible = true, scope: filters, scopeLabels, captureRevision, resetRevision, onDetailOpenChange, onRestoreScope, onFacets, panel, setPanel, filtersOpen, onFilters, onContextChange, onToggleFavorite, onMarkApplied, onQuickHide }: {
  visible?: boolean;
  panel: Panel; setPanel: (panel: Panel) => void; filtersOpen: boolean; onFilters: () => void;
  onFacets?: (facets: { departments: string[]; sectors: string[]; roles: string[] }) => void;
  scope: AnalysisScope; scopeLabels: string[]; captureRevision?: number; resetRevision: number; onDetailOpenChange: (open: boolean) => void;
  onRestoreScope: (scope: AnalysisScope) => void; onContextChange?: (context: AgentContext["analysis"]) => void;
  onToggleFavorite: (job: Job) => Promise<Job | null>; onMarkApplied: (job: Job) => Promise<Job | null>;
  onQuickHide: (job: Job, onRestored?: () => void) => Promise<Job | null>;
}) {
  const [tab, setTab] = useState<"overview" | "sql">("overview");
  const [compare, setCompare] = useState(false);
  const [base, setBase] = useState<Overview | null>(null);
  const today = limaToday();
  const period = panel.period || String(filters.max_age_days || 30);
  const range = panel.range ?? periodRange(period, today);
  const reference = panel.reference ?? previousRange(validRange(range, today) ? range : periodRange('30', today), panel.compare, period);
  const valid = validRange(range, today) && (!panel.compare || validRange(reference, today));
  const { from, to } = range;
  const scope = useMemo(() => rangedScope(filters, { from, to }, panel.segments), [filters, from, to, panel.segments]);
  const comparisonKey = panel.compare ? scopeParams(rangedScope(filters, reference, panel.segments)).toString() : '';
  function segment(next: Panel['segments']) {
    const segments = { ...panel.segments };
    for (const [key, value] of Object.entries(next || {})) {
      const k = key as Question['key'];
      if (!value || (segments[k] === value && Object.keys(next || {}).length === 1)) delete segments[k];
      else segments[k] = value;
    }
    setPanel({ ...panel, segments });
  }
  const [hideIntermediaries, setHideIntermediaries] = useState(false);
  const [salaryGroup, setSalaryGroup] = useState('');
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [offerRevision, setOfferRevision] = useState(0);
  const [actionBusy, setActionBusy] = useState(false);
  const [selection, setSelection] = useState<AnalysisSelection | null>(null);
  const [question, setQuestion] = useState<Question["key"] | null>(null);
  const [offers, setOffers] = useState<AnalysisOffers | null>(null);
  const [openedJob, setOpenedJob] = useState<{ id: string; preview?: Job } | null>(null);
  const [jobDetail, setJobDetail] = useState<Job | null>(null);
  const [jobError, setJobError] = useState("");
  const jobLayer = useRef<HTMLDivElement>(null);
  const jobTrigger = useRef<HTMLElement | null>(null);
  const [offersError, setOffersError] = useState("");
  const resultsRef = useRef<HTMLDivElement>(null);
  const moreOffersRef = useRef<HTMLDivElement>(null);
  const retryOffers = useRef<(() => void) | null>(null);
  const trayHeight = useRef<number | null>(null);
  const resizeStart = useRef<{ y: number; height: number } | null>(null);
  const [savedViews, setSavedViews] = useState<SavedView[]>([]);
  const [viewName, setViewName] = useState("");
  const [storageError, setStorageError] = useState("");
  const detailRef = useRef<HTMLElement | null>(null);
  const detailTrigger = useRef<HTMLElement | null>(null);
  const [loadedScope, setLoadedScope] = useState("");
  const scopeKey = scopeParams(scope).toString();
  const requestKey = `${scopeKey}|${comparisonKey}`;
  const cacheEpoch = `${captureRevision ?? ""}|${offerRevision}`;
  const isLoading = valid && loadedScope !== requestKey;
  const currentData = valid ? data : null;
  const currentBase = comparisonKey ? base : null;
  useEffect(() => {
    if (tab !== "overview") return;
    setOpenedJob(null); setQuestion(null); setSelection(null); setOffers(null);
  }, [requestKey, retry, tab]);
  useEffect(() => {
    if (!visible || tab !== 'overview' || !valid) return;
    const mainKey = `${cacheEpoch}|${scopeKey}`;
    const compKey = comparisonKey ? `${cacheEpoch}|${comparisonKey}` : "";
    const cachedMain = retry === 0 ? OVERVIEW_CACHE.get(mainKey) : undefined;
    const cachedComp = !comparisonKey ? null : retry === 0 ? OVERVIEW_CACHE.get(compKey) : undefined;
    if (cachedMain && (!comparisonKey || cachedComp)) {
      setError('');
      setData(cachedMain);
      setBase(cachedComp ?? null);
      setLoadedScope(requestKey);
      return;
    }
    const request = new AbortController();
    setError('');
    Promise.all([
      cachedMain ? Promise.resolve(cachedMain) : fetchOverview(scopeKey, request.signal),
      !comparisonKey ? Promise.resolve(null) : cachedComp ? Promise.resolve(cachedComp) : fetchOverview(comparisonKey, request.signal),
    ])
      .then(([next, previous]) => {
        if (request.signal.aborted) return;
        cacheOverview(mainKey, next);
        if (previous && compKey) cacheOverview(compKey, previous);
        setData(next); setBase(previous); setLoadedScope(requestKey);
      })
      .catch((reason) => { if (!request.signal.aborted) setError(reason instanceof Error ? reason.message : "No se pudo cargar el análisis."); });
    return () => request.abort();
  }, [visible, scopeKey, comparisonKey, requestKey, cacheEpoch, valid, retry, tab]);
  useEffect(() => {
    setQuestion(null);
    setSelection(null);
    setOpenedJob(null);
  }, [resetRevision]);
  const detailOpen = visible && Boolean(question || openedJob);
  useEffect(() => { onDetailOpenChange(detailOpen); }, [detailOpen, onDetailOpenChange]);
  useEffect(() => () => onDetailOpenChange(false), [onDetailOpenChange]);
  useEffect(() => {
    try { const saved: SavedView[] = JSON.parse(localStorage.getItem("radar.analysis.scopes.v1") || "[]"); setSavedViews(saved.filter((v) => typeof v.name === "string" && typeof v.scope?.market_id === "string")); }
    catch { /* Storage is optional. */ }
  }, []);
  useEffect(() => {
    const root = resultsRef.current;
    if (!question || !root) return;
    const request = new AbortController();
    const seen = new Set<string>();
    let offset = 0;
    let pending = false;
    let done = false;

    setOffers(null);
    setOffersError("");
    root.scrollTop = 0;

    async function loadMore() {
      if (request.signal.aborted || pending || done) return;
      pending = true;
      setOffersError("");
      try {
        const params = new URLSearchParams(scopeKey);
        if (selection?.dimension === 'publication') {
          const [start, end] = selection.value.split('/');
          params.set('published_from', start); params.set('published_to', end || start);
        }
        const next = await fetchAnalysisOffers(params.toString(), selection?.dimension === 'publication' ? null : selection, offset, request.signal);
        if (request.signal.aborted) return;
        offset += next.jobs.length;
        done = !next.jobs.length || offset >= next.total;
        const jobs = next.jobs.filter((job) => {
          if (seen.has(job.id)) return false;
          seen.add(job.id);
          return true;
        });
        setOffers((current) => ({ ...next, jobs: [...(current?.jobs ?? []), ...jobs] }));
      } catch (reason) {
        if (!request.signal.aborted) setOffersError(reason instanceof Error ? reason.message : "No se pudieron cargar las ofertas.");
      } finally {
        pending = false;
      }
    }

    retryOffers.current = loadMore;
    void loadMore();
    return () => {
      request.abort();
      retryOffers.current = null;
    };
  }, [scopeKey, question, selection, offerRevision, captureRevision]);
  useEffect(() => {
    const root = resultsRef.current;
    const sentinel = moreOffersRef.current;
    if (!question || !root || !sentinel || !offers || offersError || offers.jobs.length >= offers.total) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) retryOffers.current?.();
    }, { root, rootMargin: "0px 0px 120px 0px" });
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [question, offers, offersError]);
  useEffect(() => {
    if (!openedJob) return;
    const request = new AbortController();
    Promise.all([fetchJob(openedJob.id, request.signal), fetchJobContent(openedJob.id, request.signal, scope.market_id ?? undefined)]).then(([job, content]) => {
      if (request.signal.aborted) return;
      if (!job) throw Error("No se encontró la oferta.");
      setJobDetail({ ...job, ...content });
    }).catch((reason) => {
      if (!request.signal.aborted) setJobError(reason instanceof Error ? reason.message : "No se pudo cargar la oferta.");
    });
    return () => request.abort();
  }, [openedJob, scope.market_id]);
  useEffect(() => {
    if (openedJob) jobLayer.current?.focus({ preventScroll: true });
  }, [openedJob]);

  function setTrayHeight(height: number) {
    if (!detailRef.current) return;
    detailRef.current.style.setProperty("--analysis-tray-height", `${height}px`);
    trayHeight.current = detailRef.current.getBoundingClientRect().height;
  }

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !detailRef.current) return;
    resizeStart.current = { y: event.clientY, height: detailRef.current.getBoundingClientRect().height };
    event.currentTarget.setPointerCapture(event.pointerId);
    event.preventDefault();
  }

  function openJob(id: string, preview?: Job) {
    if (document.activeElement instanceof HTMLElement) jobTrigger.current = document.activeElement;
    setJobError("");
    setJobDetail(null);
    setOpenedJob({ id, preview });
  }

  function closeJob(restoreFocus = true) {
    setOpenedJob(null);
    if (restoreFocus) (jobTrigger.current?.isConnected ? jobTrigger.current : detailRef.current)?.focus({ preventScroll: true });
  }

  async function actOnJob(job: Job, action: "favorite" | "applied" | "hide") {
    if (actionBusy) return;
    setActionBusy(true);
    try {
      const reload = () => setOfferRevision((revision) => revision + 1);
      const updated = await (action === "favorite" ? onToggleFavorite(job) : action === "applied" ? onMarkApplied(job) : onQuickHide(job, reload));
      if (!updated) return;
      setJobDetail((current) => current?.id === updated.id ? { ...current, is_favorite: updated.is_favorite, user_application: updated.user_application } : current);
      if (action === "hide") {
        setOpenedJob((current) => current?.id === job.id ? null : current);
        detailRef.current?.focus({ preventScroll: true });
      }
      if (action !== "favorite") reload();
      else setOffers((current) => current && { ...current, jobs: current.jobs.map((row) => row.id === updated.id ? { ...row, is_favorite: updated.is_favorite } : row) });
    } finally {
      setActionBusy(false);
    }
  }

  useEffect(() => {
    if (!currentData) return;
    onFacets?.({
      departments: [...new Set((currentData.departments ?? []).map(row => row.value))].sort(),
      sectors: [...new Set((currentData.sectors ?? []).map(row => row.value))].sort(),
      roles: [...new Set((currentData.roles ?? []).map(row => row.value))],
    });
  }, [currentData, onFacets]);
  useEffect(() => {
    const samples = currentData && tab === 'overview' ? [currentData, ...(currentBase ? [currentBase] : [])] : [];
    onContextChange?.({ scope: valid ? scope : undefined, tab, selectedJobId: openedJob?.id, ready: !!samples.length, updatedAt: new Date().toISOString(),
      windows: samples.map((d, i) => ({ title: `${i ? 'Referencia' : 'Muestra'} · ${scopeLabels.join(' · ')} · ${d.start_date} – ${d.end_date}`, sql: '',
        columns: ['ofertas', 'empresas', 'con_sueldo', 'días_con_búsquedas_globales'], rows: [[d.total, d.employers, d.salary_count, d.coverage.successful_days]], rowCount: 1 })), recentQueries: [] });
  }, [currentBase, currentData, onContextChange, openedJob?.id, scope, scopeLabels, tab, valid]);
  function choose(key: Question["key"], row?: Breakdown, value?: string) {
    if (document.activeElement instanceof HTMLElement) detailTrigger.current = document.activeElement;
    closeJob(false); setQuestion(key); setSelection(row ? { dimension: key, value: value ?? row.value, label: LABELS[row.value] || row.value } : null);
    requestAnimationFrame(() => { detailRef.current?.focus({ preventScroll: true }); });
  }
  function closeDetail() {
    closeJob(false);
    setQuestion(null);
    setSelection(null);
    detailTrigger.current?.focus({ preventScroll: true });
  }

  const selectedTool = selection?.dimension === 'skill' ? currentData?.skills.find(r => r.value === selection.value) : null;
  const skillGroups = Object.entries(SKILL_GROUPS).flatMap(([key, label]) => {
    const rows = currentData?.skill_groups?.[key] ?? [];
    return rows.length ? [{ key, label, rows }] : [];
  });
  const tools = skillGroups.find((group) => group.key === "technical");
  const toolSlices = tools?.rows.slice(0, 4) ?? [];
  const otherMentions = tools?.rows.slice(4).reduce((sum, row) => sum + row.count, 0) ?? 0;
  if (otherMentions) toolSlices.push({ value: OTHER_TOOLS, count: otherMentions });
  const salaries = currentData?.salaries ?? [];
  const salaryKey = (group: Overview['salaries'][number]) => `${group.currency}:${group.period}`;
  const salaryLabel = (group: Overview['salaries'][number]) => `${group.currency === 'PEN' ? 'Soles' : group.currency === 'unknown' ? 'Moneda no indicada' : group.currency} · ${PERIODS[group.period] || group.period}`;
  const pay = salaries.find(g => salaryKey(g) === salaryGroup) ?? salaries.find(g => salaryKey(g) === 'PEN:month') ?? salaries[0];
  const questions: Question[] = currentData ? [
    { key: "area", title: "Áreas con más ofertas", definition: "Una oferta se cuenta en su área principal del mercado seleccionado.", rows: currentData.areas },
    { key: "skill", title: "Competencias solicitadas", definition: "Ofertas que mencionan cada competencia del mercado seleccionado. Una oferta puede mencionar varias; no mide tu nivel personal.", rows: currentData.skills },
    { key: "company", title: "Empresas que publican", definition: "Empresas identificadas. Si una consultora nombra al cliente en el aviso, cuenta bajo el cliente; si no, queda marcada como consultora. Los avisos confidenciales sin nombre siguen en el total.", rows: currentData.companies },
    scope.geo_scope === 'lima_callao'
      ? { key: "district", title: "Dónde se concentran", definition: "Ofertas por distrito inferido. Ubicaciones aproximadas.", rows: currentData.districts }
      : { key: "department", title: "Departamentos en la muestra", definition: "Ubicaciones inferidas a partir del aviso; no son direcciones exactas.", rows: currentData.departments },
    { key: 'role', title: 'Jerarquía del cargo', definition: 'Según el título del aviso, independiente de los años de experiencia.', rows: currentData.roles },
    { key: "experience_years", title: "Años de experiencia exigidos", definition: "Mínimo explícito en el texto de la oferta; si no lo dice, queda como «No indicada». El seniority se deriva de estos años.", rows: [...(currentData.experience_years ?? [])].sort((a, b) => (YEARS_ORDER.get(a.value) ?? YEARS_ORDER.size) - (YEARS_ORDER.get(b.value) ?? YEARS_ORDER.size)) },
    { key: "education", title: "Formación exigida", definition: "Cada aviso cuenta una vez. Si admite formación técnica o universitaria, se cuenta en Técnico. Los estudios en curso sin tipo claro quedan en No indicada.", rows: [...(currentData.educations ?? [])].sort((a, b) => (EDUCATION_ORDER.get(a.value) ?? EDUCATION_ORDER.size) - (EDUCATION_ORDER.get(b.value) ?? EDUCATION_ORDER.size)) },
    { key: "work_mode", title: "Modalidad de trabajo", definition: "Modalidad publicada o detectada; no se infiere una modalidad cuando falta evidencia.", rows: currentData.work_modes },
    { key: "work_days", title: "Días de trabajo", definition: "Días anunciados, no días en oficina. «Lunes a sábado» agrupa sábado fijo, alterno, domingo, fin de semana y fin de semana opcional; la cita conserva el detalle.", rows: currentData.work_days ?? [] },
    { key: "labor_regime", title: "Régimen anunciado", definition: "Condición de esta oferta, no tamaño de la empresa. Planilla o beneficios parciales no confirman un régimen por sí solos.", rows: currentData.labor_regimes ?? [] },
    { key: "source", title: "Portales en esta muestra", definition: "Ofertas encontradas por portal. Una oferta puede tener varias fuentes. Estos conteos describen la captura local, no la cuota del mercado laboral.", rows: currentData.sources ?? [] },
  ] : [];
  const activeQuestion = questions.find((q) => q.key === question)
    ?? (question === "month" ? { key: "month" as const, title: "Publicaciones por mes", rows: currentData?.months ?? [] } : undefined);
  function saveViews(views: SavedView[]) {
    setSavedViews(views); setStorageError("");
    try { localStorage.setItem("radar.analysis.scopes.v1", JSON.stringify(views)); } catch { setStorageError("No se pudo guardar la vista en este navegador."); }
  }
  const displayedJob = jobDetail ?? (openedJob?.preview ? { ...openedJob.preview, description: null } : null);
  return <>
  <div className="analysis-view">
    <header className="analysis-header"><h1>Análisis</h1><nav aria-label="Modo de análisis"><button aria-pressed={tab === "overview"} onClick={() => { if (tab !== "overview") closeJob(false); setTab("overview"); }}>Panel</button><button aria-pressed={tab === "sql"} onClick={() => { closeJob(false); setQuestion(null); setSelection(null); setTab("sql"); }}>Consultas</button></nav></header>
    {tab === "sql" ? <SqlView /> : <>
      <div className="analysis-scope">
        <div className="analysis-toolbar">
          <p className="analysis-context">{scopeLabels.slice(0, 2).join(' · ')}</p>
          <PeriodControls panel={panel} period={period} range={range} reference={reference} today={today} change={setPanel} />
          <button className="analysis-filter-toggle" aria-expanded={filtersOpen} aria-controls="radar-controls-panel" onClick={onFilters}>{filtersOpen ? 'Cerrar filtros' : 'Filtros'}</button>
        </div>
        {(scopeLabels.length > 2 || !!Object.keys(panel.segments || {}).length) && <div className="analysis-chips">{scopeLabels.slice(2).map((label, i) => <span key={`${label}:${i}`}>{label}</span>)}
          {Object.entries(panel.segments || {}).map(([key, value]) => <button key={key} onClick={() => segment({ [key]: undefined })}>{key === 'salary' ? 'Tramo salarial' : LABELS[value!] || value} ×</button>)}
          {!!Object.keys(panel.segments || {}).length && <button onClick={() => setPanel({ ...panel, segments: {} })}>Limpiar segmentos</button>}
        </div>}
      </div>
      {!valid ? <p role="alert" className="analysis-message">Completa las fechas en orden, hasta hoy en Lima y con un máximo de 366 días por periodo.</p> : error ? <div role="alert" className="analysis-message"><p>{error}</p><button onClick={() => setRetry((v) => v + 1)}>Reintentar</button></div> : !currentData ? <p role="status" className="analysis-message">Cargando análisis de esta selección…</p> : <>
        <div className={`analysis-content${isLoading ? " is-loading" : ""}`} aria-busy={isLoading || undefined}>
        <Indicators data={currentData} base={currentBase} offers={choose} />
        {scope.empty ? <p className="analysis-message">Elige un centro en Radar para analizar las ofertas dentro del radio.</p> : currentData.total === 0 ? <p className="analysis-message">No hay ofertas con esta selección. Amplía el periodo o cambia los filtros.</p> : <>
          <div className="analysis-grid">
          <Evolution data={currentData} base={currentBase} panel={panel} change={setPanel} open={tick => choose('publication', { value: `${tick.start} – ${tick.end}`, count: tick.offers }, `${tick.start}/${tick.end}`)} />
          {questions.slice(0, 2).map((q) => <section className="analysis-chart" key={q.key}><ChartHeading title={q.key === 'skill' ? 'Herramientas y tecnologías' : q.title} definition={`${q.definition} Pulsa una barra para filtrar.`} open={() => choose(q.key)} />
            {q.key === "skill" ? (
              tools ? <RankedBars rows={tools.rows} data={currentData} base={currentBase} kind="skills" selectedValue={panel.segments?.skill} onSelect={row => segment({ skill: row.value })} />
                : <p className="analysis-muted">Sin herramientas detectadas en esta selección.</p>
            ) : <RankedBars rows={q.rows} data={currentData} base={currentBase} kind="areas" selectedValue={panel.segments?.area} onSelect={row => segment({ area: row.value })} />}
          </section>)}
          <Matrix data={currentData} select={(area, skill) => segment({ area, skill })} />
          <section className="analysis-chart analysis-wide"><div className="analysis-section-head"><h2>Distribución salarial</h2>
            <ChartInfo text="Cada rango se representa por su punto medio. No se mezclan monedas ni periodos. P25 y P75 delimitan la mitad central de los montos." />
            {pay && <select aria-label="Moneda y periodo del sueldo" value={salaryKey(pay)} onChange={e => setSalaryGroup(e.target.value)}>{salaries.map(group => <option key={salaryKey(group)} value={salaryKey(group)}>{salaryLabel(group)}</option>)}</select>}
          </div>
            {pay ? <div className="analysis-salary-chart"><div className="analysis-salary-stats">
              {([['P25', pay.p25], ['Mediana', pay.median], ['P75', pay.p75]] as const).map(([label, value]) => <div key={label}><span>{label}</span><strong>{pay.currency === 'PEN' ? 'S/ ' : ''}{number(value)}</strong></div>)}
            </div><SalaryColumns rows={pay.bins} onSelect={row => choose('salary', { ...row, value: `${salaryLabel(pay)} · ${row.value}` }, JSON.stringify([pay.currency, pay.period, row.value]))} />
            <p className="analysis-muted">{number(pay.count)} {pay.count === 1 ? 'oferta con monto' : 'ofertas con monto'}</p></div> : <p className="analysis-muted">No hay sueldos comparables en esta selección.</p>}
          </section>
          {[questions.slice(2, 6), questions.slice(6)].map((group, i) => {
            const charts = group.map(q => {
            const schedule = q.key === "work_days";
            const isCompanies = q.key === "company";
            const reportsCoverage = schedule || ["labor_regime", "education", "experience_years", "work_mode"].includes(q.key);
            const secondary = q.rows.filter((row) => q.key === "labor_regime" ? !row.value.includes("explícit") : UNKNOWN_LABELS.has(row.value));
            let primary = q.rows.filter((row) => !secondary.includes(row));
            const hasIntermediaries = isCompanies && primary.some((row) => row.is_intermediary);
            if (isCompanies && hideIntermediaries) primary = primary.filter((row) => !row.is_intermediary);
            const order = CONDITION_ORDER[q.key];
            if (order) {
              const rank = new Map(order.map((label, index) => [label, index]));
              primary.sort((a, b) => (rank.get(a.value) ?? order.length) - (rank.get(b.value) ?? order.length));
            }
            const known = primary.reduce((total, row) => total + row.count, 0);
            const companyNote = isCompanies && currentData.intermediary_count ? ` ${number(currentData.intermediary_count)} avisos vía consultora; ${number(currentData.client_detected_count ?? 0)} clientes identificados en el texto.` : '';
            return <section className="analysis-chart" key={q.key}><ChartHeading title={q.title} definition={q.definition + companyNote} open={() => choose(q.key)} />
              <RankedBars rows={primary} data={currentData} base={currentBase} kind={isCompanies ? 'companies' : undefined} selectedValue={panel.segments?.[q.key]} onSelect={row => segment({ [q.key]: row.value })} />
              {hasIntermediaries && <button type="button" className="analysis-coverage" aria-pressed={hideIntermediaries} onClick={() => setHideIntermediaries((v) => !v)}>{hideIntermediaries ? "Mostrar consultoras en el ranking" : "Ocultar consultoras del ranking"}</button>}
              {(reportsCoverage || secondary.length > 0) && <div className="analysis-condition-notes">
                {reportsCoverage && <small title={`${number(known)} de ${number(currentData.total)} ofertas`}>{percent(known, currentData.total)} con datos{q.key === 'labor_regime' ? ' explícitos' : ''}</small>}
                {secondary.map(row => <button key={row.value} className="analysis-coverage" title={`${number(row.count)} de ${number(currentData.total)} ofertas`} type="button" onClick={() => choose(q.key, row)}>{UNKNOWN_LABELS.has(row.value) ? 'Sin datos' : LABELS[row.value] || row.value} {percent(row.count, currentData.total)}</button>)}
              </div>}</section>;
            });
            return i === 0 ? charts : <details className="analysis-disclosure analysis-wide" key="conditions"><summary>Formación, condiciones y portales</summary><div className="analysis-grid">{charts}</div></details>;
          })}
          {currentData.publications.length >= 30 && <details className="analysis-disclosure analysis-wide"><summary>Resumen mensual</summary>
            <div className="analysis-table-scroll"><table className="analysis-table"><thead><tr><th>Mes</th><th>Publicaciones</th><th>Competencias más mencionadas</th></tr></thead><tbody>{currentData.months.map(row => <tr key={row.value}><th><button disabled={!row.count} onClick={() => choose('month', row)}>{row.value}</button></th><td>{number(row.count)}</td><td>{row.skills.map(skill => `${LABELS[skill.value] || skill.value} (${skill.count})`).join(', ') || '—'}</td></tr>)}</tbody></table></div>
            <p className="analysis-muted">Los meses pueden ser parciales.</p>
          </details>}
          </div>
        </>}
        </div>
        {question && <section className="analysis-detail" ref={detailRef} tabIndex={-1}
          style={trayHeight.current === null ? undefined : { "--analysis-tray-height": `${trayHeight.current}px` } as React.CSSProperties} aria-label="Detalle del análisis" onKeyDown={(event) => {
          if (event.key === "Escape") { event.stopPropagation(); closeDetail(); }
        }}>
          <div className="offer-resize-handle" role="separator" aria-orientation="horizontal" aria-label="Ajustar altura de ofertas" tabIndex={0}
            onPointerDown={startResize} onPointerMove={(event) => {
              if (resizeStart.current && event.currentTarget.hasPointerCapture(event.pointerId)) {
                setTrayHeight(resizeStart.current.height + resizeStart.current.y - event.clientY);
              }
            }} onLostPointerCapture={() => { resizeStart.current = null; }}
            onKeyDown={(event) => {
              if ((event.key === "ArrowUp" || event.key === "ArrowDown") && detailRef.current) {
                event.preventDefault();
                setTrayHeight(detailRef.current.getBoundingClientRect().height + (event.key === "ArrowUp" ? 32 : -32));
              }
            }} />
          <div className="analysis-detail-heading">
            <h2>{activeQuestion?.title || (question === "salary" ? "Sueldos publicados" : "Publicaciones del periodo")}</h2>
            <span>{offers ? number(offers.total) : ""}</span>
            <button type="button" aria-label="Cerrar detalle" title="Cerrar detalle" onClick={closeDetail}>×</button>
          </div>
          {activeQuestion ? <GroupPicker key={activeQuestion.key} rows={activeQuestion.rows} groups={activeQuestion.key === "skill" ? skillGroups : undefined} value={selection?.value ?? ""} onChange={(row) => {
            closeJob(false);
            setSelection(row ? { dimension: activeQuestion.key, value: row.value, label: LABELS[row.value] || row.value } : null);
          }} /> : selection && <p className="analysis-muted">{selection.label}</p>}
          {selectedTool && <p className="analysis-muted">{formatSkillMeta(selectedTool)}</p>}
          {selection && !['month', 'publication'].includes(selection.dimension) && panel.segments?.[selection.dimension] !== selection.value &&
            <button className="analysis-detail-apply" onClick={() => { closeDetail(); segment({ [selection.dimension]: selection.value }); }}>Filtrar el panel</button>}
          <div className="analysis-detail-results" ref={resultsRef}>
            {question === "skill" && toolSlices.length > 0 && <details className="analysis-tool-composition">
              <summary>Distribución de menciones de herramientas</summary>
              <CompositionDonut rows={toolSlices} showShare selectedValue={selection?.value} onSelect={(row) => {
                closeJob(false);
                setSelection({ dimension: "skill", value: row.value, label: LABELS[row.value] || row.value });
              }} />
            </details>}
            {!offers ? !offersError && <p role="status">Cargando ofertas…</p> : offers.total === 0 ? <p>No hay ofertas en este grupo.</p> :
              <ul className="analysis-offers">{offers.jobs.map((job) => <li key={job.id}>
                <button type="button" className="analysis-offer-open" aria-pressed={openedJob?.id === job.id} onClick={() => openJob(job.id, job)}>
                  <strong title={job.title}>{job.title}</strong><span>{formatCompanyLine(job)} · {job.district || job.location || "Ubicación no indicada"}{job.user_status === "hidden" ? " · Oculta en tu bandeja" : ""}{APPLIED_STATES.includes(job.user_application || "") ? " · Con seguimiento" : ""}</span>
                  {job.condition_evidence && <small className="analysis-condition-evidence">{job.condition_evidence}</small>}
                </button>
                <span className="offer-scroll-actions">
                  <button type="button" className="analysis-offer-action favorite-toggle" aria-label={`Favorito: ${job.title}`} aria-pressed={job.is_favorite} title={job.is_favorite ? "Quitar de favoritos" : "Añadir a favoritos"} disabled={actionBusy} onClick={() => void actOnJob(job, "favorite")}>{job.is_favorite ? "★" : "☆"}</button>
                  <button type="button" className="analysis-offer-action card-action applied" aria-label={`Marcar como postulé: ${job.title}`} title="Registrar que ya postulé" disabled={actionBusy || APPLIED_STATES.includes(job.user_application || "")} onClick={() => void actOnJob(job, "applied")}>✓</button>
                  <button type="button" className="analysis-offer-action card-action hide" aria-label={`Ocultar ${job.title}`} title="Ocultar de tu bandeja" disabled={actionBusy || job.user_status === "hidden"} onClick={() => void actOnJob(job, "hide")}><IconEyeOff /></button>
                </span>
              </li>)}</ul>}
            {offersError && <p role="alert">{offersError} <button type="button" onClick={() => retryOffers.current?.()}>Reintentar</button></p>}
            <div ref={moreOffersRef} className="analysis-more-offers" aria-hidden="true" />
          </div>
        </section>}
      </>}
      <details className="analysis-saved"><summary>Opciones avanzadas</summary>
        <p className="analysis-muted">Guarda los filtros y segmentos en este navegador. Los periodos relativos se recalculan; las fechas personalizadas se conservan.</p>
        <form className="analysis-actions" onSubmit={e => {
          e.preventDefault();
          if (viewName.trim()) { saveViews([...savedViews.filter(v => v.name !== viewName.trim()), { name: viewName.trim(), scope: filters, panel }]); setViewName(''); }
        }}><input aria-label="Nombre de la vista" placeholder="Nombre de la vista" value={viewName} maxLength={80} onChange={e => setViewName(e.target.value)} /><button disabled={!viewName.trim() || !currentData}>Guardar vista</button></form>
        <ul className="analysis-saved-list">{savedViews.map(v => <li key={v.name}><button onClick={() => { onRestoreScope(v.scope); setPanel(v.panel || {}); }}>{v.name}</button><button aria-label={`Eliminar vista ${v.name}`} onClick={() => saveViews(savedViews.filter(item => item.name !== v.name))}>×</button></li>)}</ul>
        {storageError && <p role="alert">{storageError}</p>}
        <button type="button" aria-expanded={compare} onClick={() => setCompare(!compare)}>{compare ? 'Cerrar comparación' : 'Comparar caminos profesionales'}</button>
        {compare && valid && <CareerPaths key={scopeKey} query={scopeKey} />}
      </details>
    </>}
  </div>
  {openedJob && <div className={`analysis-job-layer${question ? " has-offer-tray" : ""}`} ref={jobLayer} tabIndex={-1}
    onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); closeJob(); } }}>
    {displayedJob && <MapJobPopover key={displayedJob.id} selectedJob={displayedJob} statusBusy={!jobDetail || actionBusy}
      onToggleFavorite={(job) => void actOnJob(job, "favorite")}
      onMarkApplied={(job) => void actOnJob(job, "applied")}
      onQuickHide={(job) => void actOnJob(job, "hide")}
      onClose={() => closeJob()} />}
    {(!jobDetail || jobError) && <div className="analysis-job-feedback" role={jobError ? "alert" : "status"}>
      <span>{jobError || "Cargando descripción…"}</span>
      {!displayedJob && <button type="button" aria-label="Cerrar detalle" onClick={() => closeJob()}>×</button>}
    </div>}
  </div>}
  </>;
}
