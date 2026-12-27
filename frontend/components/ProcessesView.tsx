"use client";

import { Fragment, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api } from "../lib/desktop-api";
import { API_URL } from "../lib/http";
import { applicationStatusForProcess, fetchProcesses, matchesTracking, moveProcess, saveProcess, STAGES, updateProcessArchive, type ProcessItem } from "../lib/processes-api";
import { isRecentArchive, trackingDay } from "../lib/tracking-dates";
import { fetchTrackingApplications, updateApplication, updateApplicationArchive, type TrackedApplication, type TrackingApplicationItem } from "../lib/applications-api";
import ArchiveHistory from "./ArchiveHistory";
import ProcessForm from "./ProcessForm";
import ApplicationsView from "./ApplicationsView";
import StageSelect, { type StageAction } from "./StageSelect";
import TrackingOfferDetail from "./TrackingOfferDetail";
import { IconRestore } from "./ArchiveIcon";
import "./processes.css";

function formatDate(value: string | null | undefined) {
  if (!value) return "";
  const [year, month, day] = value.split("-");
  return `${day}/${month}/${year}`;
}

function appointment(item: ProcessItem) {
  return [formatDate(item.due_date), item.due_time].filter(Boolean).join(" · ");
}

function trackingChanged() {
  window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
}

export default function ProcessesView({ onContextChange }: { onContextChange?: (count: number, status: string) => void }) {
  const [items, setItems] = useState<ProcessItem[] | null>(null);
  const [applications, setApplications] = useState<TrackingApplicationItem[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [selectedApp, setSelectedApp] = useState<string | null>(null);
  const [editing, setEditing] = useState<ProcessItem | null>(null);
  const [query, setQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<ReadonlyMap<string, StageAction>>(new Map());
  const loadedRevision = useRef<number | null>(null);
  const [today, setToday] = useState(trackingDay);
  const [loadError, setLoadError] = useState("");
  const [retry, setRetry] = useState(0);
  const [importOpen, setImportOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState("");
  const [importNotice, setImportNotice] = useState("");
  useEffect(() => {
    let request: AbortController | undefined;
    const refresh = async (revision: number | null = null) => {
      loadedRevision.current = null;
      request?.abort();
      if (document.hidden) return;
      setToday(trackingDay());
      const controller = new AbortController();
      request = controller;
      try {
        const snapshot = await Promise.all([fetchProcesses(controller.signal), fetchTrackingApplications(controller.signal)]);
        if (controller.signal.aborted) return;
        loadedRevision.current = revision;
        setItems(snapshot[0]);
        setApplications(snapshot[1].applications);
        setLoadError("");
      } catch (reason) {
        if (!controller.signal.aborted) {
          setLoadError(reason instanceof Error ? reason.message : "No se pudieron cargar los procesos.");
        }
      }
    };
    // The stream sends the current revision on connection, then only committed changes.
    let stream: EventSource | undefined;
    let fallback: number | undefined;
    function disconnected() {
      if (fallback !== undefined) return;
      void refresh();
      fallback = window.setInterval(refresh, 5000);
    }
    function watch() {
      stream?.close();
      window.clearInterval(fallback);
      fallback = undefined;
      request?.abort();
      if (document.hidden) return;
      if (!window.EventSource) return disconnected();
      stream = new EventSource(`${API_URL}/api/processes/events`, { withCredentials: true });
      let day = "";
      stream.onmessage = (event) => {
        window.clearInterval(fallback);
        fallback = undefined;
        const revision = Number(event.data);
        const now = trackingDay();
        if (day === now && loadedRevision.current === revision) return;
        day = now;
        void refresh(revision);
      };
      stream.onerror = disconnected;
    }
    const localChange = () => { if (stream?.readyState !== 1) void refresh(); };
    watch();
    window.addEventListener("radar:jobs-changed", localChange);
    document.addEventListener("visibilitychange", watch);
    window.addEventListener("focus", localChange);
    return () => {
      stream?.close();
      window.clearInterval(fallback);
      request?.abort();
      window.removeEventListener("radar:jobs-changed", localChange);
      document.removeEventListener("visibilitychange", watch);
      window.removeEventListener("focus", localChange);
    };
  }, [retry]);
  // A discarded application also archives its linked process.
  const discarded = useMemo(() => new Map(applications.filter((item) => item.archived_at || item.status === "rejected" || item.status === "ignored").map((item) => [item.job_id, item])), [applications]);
  const isArchived = (item: ProcessItem) => item.stage === "closed" || !!item.archived_at || (!!item.job_id && discarded.has(item.job_id));
  const submitted = useMemo(() => new Set(applications.filter((item) => item.status === "applied" || item.archived_from_applied).map((item) => item.job_id)), [applications]);
  const tracked = useMemo(() => (items ?? []).filter((item) => item.stage === "closed" || item.archived_at || !item.job_id || !submitted.has(item.job_id)), [items, submitted]);
  // Overlay pending stages, leaving the server snapshot intact for rollback.
  const active = tracked.filter((item) => !isArchived(item)).map((item) => {
    const stage = pending.get(item.id);
    return stage && stage in STAGES ? { ...item, stage: stage as ProcessItem["stage"] } : item;
  });
  // The processes API orders dated commitments first and by due date.
  const nextCommitment = active.find((item) => item.due_date);
  const archivedProcesses = tracked.filter((item) => {
    if (!isArchived(item)) return false;
    const application = item.job_id ? discarded.get(item.job_id) : undefined;
    return isRecentArchive(item.archived_at ?? application?.archived_at ?? application?.updated_at ?? item.updated_at, today);
  });
  const processJobIds = useMemo(() => new Set(tracked.flatMap((item) => item.job_id ? [item.job_id] : [])), [tracked]);
  const archivedApplications = [...discarded.values()].filter((item) =>
    (item.status !== "ignored" || item.applied_at) && !processJobIds.has(item.job_id) &&
    isRecentArchive(item.archived_at ?? item.updated_at, today));
  const archivedCount = archivedProcesses.length + archivedApplications.length;
  const current = (showArchived ? archivedProcesses : active).find((item) => item.id === selected);
  const archivedApplication = showArchived ? archivedApplications.find((item) => item.id === selected) : undefined;

  async function changeStage(item: ProcessItem, action: StageAction) {
    setPending((rows) => new Map(rows).set(item.id, action));
    setError("");
    try {
      if (action === "applied" && item.job_id) await updateApplication(item.job_id, "applied");
      else if (action === "archive") await updateProcessArchive(item.id, true);
      else if (action === "rejected") {
        if (item.job_id) await updateApplicationArchive(item.job_id, true, true);
        else await updateProcessArchive(item.id, true, true);
      } else if (action !== "applied") {
        const saved = await moveProcess(item.id, action);
        if (loadedRevision.current === saved.previous_revision) loadedRevision.current = saved.revision;
        setItems((rows) => rows?.map((row) => row.id === item.id && row.updated_at === item.updated_at
          ? { ...row, stage: action, updated_at: saved.updated_at ?? row.updated_at } : row) ?? null);
        return;
      }
      setSelected(null);
      trackingChanged();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo actualizar el proceso."); }
    finally {
      setPending((rows) => { const next = new Map(rows); next.delete(item.id); return next; });
    }
  }
  async function restoreApplication(item: TrackedApplication) {
    try {
      if (item.status === "rejected" || item.status === "ignored") await updateApplication(item.job_id, "applied");
      else await updateApplicationArchive(item.job_id, false);
      trackingChanged();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo restaurar la postulación."); }
  }
  async function restoreProcess(item: ProcessItem) {
    setError("");
    try {
      const application = item.job_id ? discarded.get(item.job_id) : undefined;
      if (item.stage === "closed") {
        await saveProcess({ ...item, stage: "contact" }, item.id);
      } else if (item.job_id && application) {
        if (application.status === "rejected" || application.status === "ignored") {
          await updateApplication(item.job_id, applicationStatusForProcess(item.stage));
        } else {
          await updateApplicationArchive(item.job_id, false);
        }
      }
      if (item.stage !== "closed" && item.archived_at) await updateProcessArchive(item.id, false);
      setSelected(null);
      trackingChanged();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo actualizar el archivo.");
    }
  }

  async function importOffer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (importBusy) return;
    const data = new FormData(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
    const url = String(data.get("url") ?? "").trim();
    if (!/^https?:\/\//i.test(url)) { setImportError("Introduce un enlace público que empiece por https:// o http://."); return; }
    const title = String(data.get("title") ?? "").trim();
    const applied = data.get("action") === "applied";
    setImportBusy(true);
    setImportError("");
    try {
      const offer = await api.importJobUrl({ url, title: title || undefined, favorite: !applied, application_status: applied ? "applied" : undefined });
      const action = !applied ? "Guardada en favoritos" : offer.application_status === "applied" ? "Registrada en Mi búsqueda" : "Se conservó el seguimiento existente";
      setImportNotice(`${action}: ${offer.title}`);
      setImportOpen(false);
      trackingChanged();
    } catch (reason) {
      setImportError(reason instanceof Error ? reason.message : "No se pudo importar la oferta.");
    } finally {
      setImportBusy(false);
    }
  }

  const selectProcess = (id: string | null) => {
    setSelected(id);
    setEditing(null);
    if (id) setSelectedApp(null);
  };
  const selectApplication = (id: string | null) => {
    setSelectedApp(id);
    if (id) { setSelected(null); setEditing(null); }
  };
  const matches = (item: {title: string; company?: string | null}) => matchesTracking(query, item.title, item.company);
  const groups = (["offer", "interview", "assessment", "contact"] as const).map((stage) => ({ stage, rows: active.filter((item) => item.stage === stage && matches(item)) })).filter((group) => group.rows.length);
  const archiveRow = (item: ProcessItem | TrackedApplication) => <li key={item.id}>
    <button type="button" className="archive-row" aria-pressed={selected === item.id} onClick={() => selectProcess(selected === item.id ? null : item.id)}>
      <strong>{item.title}</strong><span>{item.company || "Empresa no indicada"}</span>
    </button>
    <button type="button" className="processes-icon" aria-label={`Restaurar ${item.title}`} title="Restaurar" onClick={() => void ("status" in item ? restoreApplication(item) : restoreProcess(item))}><IconRestore /></button>
  </li>;
  const processRow = (item: ProcessItem) => <li key={item.id}>
    <button type="button" className="process-row" aria-pressed={selected === item.id} onClick={() => selectProcess(selected === item.id ? null : item.id)}>
      <strong>{item.title}</strong><span>{item.company}</span><small title={item.next_step ?? undefined}>{item.next_step}</small><span>{appointment(item)}</span>
    </button>
    {item.stage !== "closed" && <StageSelect title={item.title} linked={!!item.job_id} stage={item.stage ?? "contact"} pending={pending.has(item.id) || editing?.id === item.id} onChange={(action) => void changeStage(item, action)} />}
  </li>;

  return <div className="processes-view" aria-label="Mi búsqueda">
    <header className="processes-heading"><h1>Procesos</h1>
      <input className="applications-search" type="search" aria-label="Buscar procesos y postulaciones" placeholder="Buscar puesto o empresa…" value={query} onChange={(event) => { setQuery(event.target.value); setSelected(null); setSelectedApp(null); setEditing(null); }} />
      <select aria-label="Agregar" className="tracking-stage" disabled={importBusy} value="" onChange={(event) => {
        setAdding(event.target.value === "manual"); setImportOpen(event.target.value === "link");
        setSelected(null); setSelectedApp(null); setEditing(null); setImportError(""); setImportNotice("");
        setShowArchived(false); setShowHistory(false); setQuery("");
      }}>
        <option value="" disabled>+ Agregar</option><option value="manual">Registrar proceso manualmente</option><option value="link">Importar desde enlace</option>
      </select>
    </header>
    {adding && <div className="processes-editor"><ProcessForm onCancel={() => setAdding(false)} onSaved={() => setAdding(false)} /></div>}
    <div id="processes-import" hidden={!importOpen}>
      {importOpen && <form className="processes-editor process-form" onSubmit={importOffer}>
        <fieldset disabled={importBusy}>
          <legend>Importar oferta</legend>
          <label>Enlace público<input type="url" name="url" placeholder="https://…" required maxLength={2048} /></label>
          <label>Título (opcional, si el portal no lo muestra)<input name="title" maxLength={300} /></label>
          <div className="process-actions"><button type="submit" name="action" value="favorite">Guardar en favoritos</button><button type="submit" name="action" value="applied">Registrar que postulé</button><button type="button" onClick={() => setImportOpen(false)}>Cancelar</button></div>
        </fieldset>
        {importBusy && <p role="status" className="processes-message">Importando oferta…</p>}
        {importError && <p role="alert" className="processes-message">{importError}</p>}
      </form>}
    </div>
    {importNotice && <p role="status" className="processes-message">{importNotice}</p>}
    {nextCommitment && <div className="processes-summary">
      <button type="button" className="processes-next" onClick={() => {
        setShowArchived(false); setShowHistory(false); setQuery(""); selectProcess(nextCommitment.id);
      }}>
        <span>{(nextCommitment.due_date ?? "") < today ? "Compromiso vencido" : "Próximo compromiso"} · {appointment(nextCommitment)}</span>
        <strong>{nextCommitment.next_step || nextCommitment.title}</strong>
      </button>
    </div>}
    <section className="processes-section" aria-label="Seguimiento de respuestas">
      <div className="processes-section-head"><h2>Seguimiento</h2><div role="group" aria-label="Estado de procesos"><button type="button" aria-pressed={!showArchived} onClick={() => { setShowArchived(false); setShowHistory(false); setSelected(null); setEditing(null); }}>Activos · {active.length}</button><button type="button" aria-pressed={showArchived} onClick={() => { setShowArchived(true); setShowHistory(false); setSelected(null); setEditing(null); }}>Archivados (7 días) · {archivedCount}</button></div></div>
      {error && <p role="alert" className="processes-message">{error}</p>}
      {loadError && <p role="alert" className="processes-message">{loadError} <button type="button" onClick={() => setRetry((value) => value + 1)}>Reintentar</button></p>}
      {!items && !loadError && <p role="status" className="processes-message">Cargando procesos…</p>}
      {items && !showArchived && !groups.length && <p className="processes-message">{query ? "Sin procesos coincidentes." : "Cambia la etapa de una postulación cuando recibas respuesta."}</p>}
      {showArchived && <button type="button" className="archive-history-toggle" aria-pressed={showHistory} onClick={() => {
        setSelected(null); setEditing(null); setShowHistory((value) => !value);
      }}>{showHistory ? "Volver a últimos 7 días" : "Buscar en historial"}</button>}
      {items && showArchived && !showHistory && archivedCount === 0 && <p className="processes-message">No hay elementos archivados en los últimos 7 días.</p>}
      {showHistory ? <ArchiveHistory /> : <div className="processes-workspace">
        <ul className="processes-list">
          {!showArchived && groups.map((group) => <Fragment key={group.stage}>
            <li className="processes-group" role="presentation">{STAGES[group.stage]} · {group.rows.length}</li>
            {group.rows.map(processRow)}
          </Fragment>)}
          {showArchived && [...archivedProcesses, ...archivedApplications].filter(matches).map(archiveRow)}
        </ul>
        {editing && current && <aside className="processes-detail processes-editor"><ProcessForm key={editing.id} id={editing.id} initial={editing} onSaved={() => setEditing(null)} onCancel={() => setEditing(null)} /></aside>}
        {current && !editing && <aside className="processes-detail" aria-label={`Detalle de ${current.title}`}>
          <button type="button" className="processes-close" aria-label="Cerrar detalle" onClick={() => setSelected(null)}>×</button>
          <p className="processes-kicker">{showArchived ? (current.rejected_at || (current.job_id && discarded.get(current.job_id)?.rejected_at) ? "Rechazo recibido" : "Archivado") : STAGES[current.stage ?? "contact"]}</p>
          {!showArchived && <button className="tracking-icon process-edit" disabled={pending.has(current.id)} type="button" aria-label="Editar proceso" title="Editar proceso" onClick={() => setEditing(current)}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" aria-hidden="true"><path d="m4 15 12-12 5 5-12 12-6 1zM13 6l5 5"/></svg>
          </button>}
          <TrackingOfferDetail key={current.id} item={current} allowVeto>
            {current.next_step && <div className="processes-fact"><span>Próximo paso</span><strong>{current.next_step}</strong></div>}
            {(current.due_date || current.due_time) && <div className="processes-fact"><span>Fecha y hora (Lima)</span><strong>{appointment(current)}</strong></div>}
            {current.meeting_mode && <div className="processes-fact"><span>Modalidad del proceso</span><strong>{current.meeting_mode}</strong></div>}
            {current.recruiter && <div className="processes-fact"><span>Contacto</span><strong>{current.recruiter}</strong></div>}
            {current.url && current.url !== current.offer_url && <div className="processes-fact"><a href={current.url} target="_blank" rel="noreferrer">Abrir enlace del proceso ↗</a></div>}
            {current.notes && <p className="processes-note">{current.notes}</p>}
          </TrackingOfferDetail>
        </aside>}
        {archivedApplication && !editing && <aside className="processes-detail" aria-label={`Detalle de ${archivedApplication.title}`}>
          <button type="button" className="processes-close" aria-label="Cerrar detalle" onClick={() => setSelected(null)}>×</button>
          <p className="processes-kicker">{archivedApplication.rejected_at ? "Rechazo recibido" : "Archivado"}</p>
          <TrackingOfferDetail key={archivedApplication.id} item={archivedApplication} allowVeto>
            {archivedApplication.notes && <p className="processes-note">{archivedApplication.notes}</p>}
          </TrackingOfferDetail>
        </aside>}
      </div>}
    </section>
    <ApplicationsView query={query} today={today} items={items ? applications : null} selected={selectedApp} onSelect={selectApplication} onChanged={trackingChanged} onContextChange={onContextChange} processJobIds={processJobIds} />
  </div>;
}
