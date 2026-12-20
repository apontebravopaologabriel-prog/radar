"use client";

import { Fragment, useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "../lib/desktop-api";
import { applicationStatusForProcess, fetchProcesses, saveProcess, STAGES, updateProcessArchive, type ProcessInput, type ProcessItem } from "../lib/processes-api";
import { isRecentArchive, trackingDay } from "../lib/tracking-dates";
import { fetchTrackingApplications, updateApplication, updateApplicationArchive, type TrackedApplication, type TrackingApplicationItem } from "../lib/applications-api";
import ArchiveHistory from "./ArchiveHistory";
import CompanyVetoButton from "./CompanyVetoButton";
import ProcessForm from "./ProcessForm";
import ApplicationsView from "./ApplicationsView";
import AutoApplyPanel from "./AutoApplyPanel";
import TrackingOfferDetail from "./TrackingOfferDetail";
import { IconArchive, IconRestore, IconReturn } from "./ArchiveIcon";
import "./processes.css";

function formatDate(value: string | null | undefined) {
  if (!value) return "";
  const [year, month, day] = value.split("-");
  return `${day}/${month}/${year}`;
}

function trackingChanged() {
  window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
}

export default function ProcessesView({ onContextChange }: { onContextChange?: (count: number, status: string) => void }) {
  const [items, setItems] = useState<ProcessItem[] | null>(null);
  const [applications, setApplications] = useState<TrackingApplicationItem[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<ProcessInput | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [error, setError] = useState("");
  const [returning, setReturning] = useState<string | null>(null);
  const [today, setToday] = useState(trackingDay);
  const [loadError, setLoadError] = useState("");
  const [importOpen, setImportOpen] = useState(false);
  const [applyOpen, setApplyOpen] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState("");
  const [importNotice, setImportNotice] = useState("");
  useEffect(() => {
    let request: AbortController | undefined;
    const refresh = async () => {
      request?.abort();
      if (document.hidden) return;
      setToday(trackingDay());
      const controller = new AbortController();
      request = controller;
      try {
        const snapshot = await Promise.all([fetchProcesses(controller.signal), fetchTrackingApplications(controller.signal)]);
        if (controller.signal.aborted) return;
        setItems(snapshot[0]);
        setApplications(snapshot[1].applications);
        setLoadError("");
      } catch (reason) {
        if (!controller.signal.aborted) {
          setLoadError(reason instanceof Error ? reason.message : "No se pudieron cargar los procesos.");
        }
      }
    };
    void refresh();
    window.addEventListener("radar:jobs-changed", refresh);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      request?.abort();
      window.removeEventListener("radar:jobs-changed", refresh);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, []);
  // A discarded application also archives its linked process.
  const discarded = useMemo(() => new Map(applications.filter((item) => item.archived_at || item.status === "rejected" || item.status === "ignored").map((item) => [item.job_id, item])), [applications]);
  const isArchived = (item: ProcessItem) => item.stage === "closed" || !!item.archived_at || (!!item.job_id && discarded.has(item.job_id));
  const submitted = useMemo(() => new Set(applications.filter((item) => item.status === "applied" || item.archived_from_applied).map((item) => item.job_id)), [applications]);
  const tracked = useMemo(() => (items ?? []).filter((item) => item.stage === "closed" || item.archived_at || !item.job_id || !submitted.has(item.job_id)), [items, submitted]);
  const active = tracked.filter((item) => !isArchived(item));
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

  async function moveStage(item: ProcessItem, stage: ProcessItem["stage"]) {
    try {
      const { id, company, title, job_id, url, next_step, due_date, notes } = item;
      await saveProcess({ company, title, job_id, url, stage, next_step, due_date, notes }, id);
      setEditing(null);
      trackingChanged();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo actualizar el proceso."); }
  }
  async function restoreApplication(item: TrackedApplication) {
    try {
      if (item.status === "rejected" || item.status === "ignored") await updateApplication(item.job_id, "applied");
      else await updateApplicationArchive(item.job_id, false);
      trackingChanged();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo restaurar la postulación."); }
  }
  async function toggleProcessArchive(item: ProcessItem) {
    setError("");
    if (showArchived && item.stage === "closed") {
      await moveStage(item, "contact");
      return;
    }
    try {
      const application = item.job_id ? discarded.get(item.job_id) : undefined;
      if (showArchived && item.job_id && application) {
        if (application.status === "rejected" || application.status === "ignored") {
          await updateApplication(item.job_id, applicationStatusForProcess(item.stage));
        } else {
          await updateApplicationArchive(item.job_id, false);
        }
      }
      if (!showArchived || item.archived_at) await updateProcessArchive(item.id, !showArchived);
      setSelected(null);
      trackingChanged();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo actualizar el archivo.");
    }
  }

  async function recordRejection(item: ProcessItem) {
    setError("");
    try {
      if (item.job_id) await updateApplicationArchive(item.job_id, true, true);
      else await updateProcessArchive(item.id, true, true);
      setSelected(null);
      trackingChanged();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo registrar el rechazo."); }
  }

  async function returnToApplications(item: ProcessItem) {
    if (!item.job_id || returning) return;
    setReturning(item.id);
    setError("");
    try {
      await updateApplication(item.job_id, "applied");
      setSelected((currentId) => currentId === item.id ? null : currentId);
      trackingChanged();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo devolver la oferta a Postulaciones recientes.");
    } finally {
      setReturning(null);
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

  const groups = showArchived ? [] : (["offer", "interview", "assessment", "contact"] as const).map((stage) => ({ stage, rows: active.filter((item) => (item.stage ?? "contact") === stage) })).filter((group) => group.rows.length);
  const processRow = (item: ProcessItem) => <li key={item.id}>
    <button type="button" aria-pressed={selected === item.id} onClick={() => { setSelected(selected === item.id ? null : item.id); setEditing(null); }}>
      <strong>{item.title}</strong><span>{item.company}</span>{(item.next_step || item.due_date) && <small>{item.next_step || "Fecha programada"}{item.due_date ? ` · ${formatDate(item.due_date)}` : ""}</small>}
    </button>
    {!showArchived && item.job_id && <button type="button" className="processes-icon" disabled={returning !== null} aria-label={`Devolver ${item.title} a Postulaciones recientes`} title="Volver a Postulaciones recientes" onClick={() => void returnToApplications(item)}><IconReturn /></button>}
    <button type="button" className="processes-icon" disabled={returning === item.id} aria-label={showArchived ? `Restaurar ${item.title}` : `Archivar ${item.title}`} title={showArchived ? "Restaurar" : "Archivar"} onClick={() => void toggleProcessArchive(item)}>{showArchived ? <IconRestore /> : <IconArchive />}</button>
  </li>;

  return <div className="processes-view" aria-label="Mi búsqueda">
    <header className="processes-heading"><div><p>MI BÚSQUEDA</p><h1>Procesos</h1></div><div className="processes-heading-actions"><button type="button" onClick={trackingChanged}>Actualizar</button><button type="button" aria-expanded={applyOpen} aria-controls="processes-autoapply" onClick={() => setApplyOpen(!applyOpen)}>Auto-postular</button><button type="button" aria-expanded={importOpen} aria-controls="processes-import" disabled={importBusy} onClick={() => { setImportOpen(!importOpen); setImportError(""); setImportNotice(""); }}>Pegar enlace</button><button type="button" onClick={() => { setSelected(null); setEditing({ company: "", title: "", stage: "contact" }); }}>Agregar proceso</button></div></header>
    <div id="processes-autoapply" hidden={!applyOpen}>
      {applyOpen && <AutoApplyPanel onCompleted={trackingChanged} />}
    </div>
    <div id="processes-import" hidden={!importOpen}>
      {importOpen && <form className="processes-editor process-form" onSubmit={importOffer}>
        <fieldset disabled={importBusy}>
          <legend>Importar oferta</legend>
          <label>Enlace público<input type="url" name="url" placeholder="https://…" required maxLength={2048} /></label>
          <label>Título (opcional, si el portal no lo muestra)<input name="title" maxLength={300} /></label>
          <div className="process-actions"><button type="submit" name="action" value="favorite">Guardar en favoritos</button><button type="submit" name="action" value="applied">Registrar que postulé</button></div>
        </fieldset>
        {importBusy && <p role="status" className="processes-message">Importando oferta…</p>}
        {importError && <p role="alert" className="processes-message">{importError}</p>}
      </form>}
    </div>
    {importNotice && <p role="status" className="processes-message">{importNotice}</p>}
    <div className="processes-summary">
      {nextCommitment && <button type="button" className="processes-next" onClick={() => {
        setShowArchived(false); setShowHistory(false); setEditing(null); setSelected(nextCommitment.id);
      }}>
        <span>{(nextCommitment.due_date ?? "") < today ? "Compromiso vencido" : "Próximo compromiso"} · {formatDate(nextCommitment.due_date)}</span>
        <strong>{nextCommitment.next_step || nextCommitment.title}</strong>
      </button>}
      <div><strong>{active.length}</strong><span>En curso</span></div>
      <div><strong>{active.filter((item) => item.due_date).length}</strong><span>Con fecha programada</span></div>
    </div>
    <section className="processes-section" aria-label="Seguimiento de respuestas">
      <div className="processes-section-head"><h2>Seguimiento</h2><div role="group" aria-label="Estado de procesos"><button type="button" aria-pressed={!showArchived} onClick={() => { setShowArchived(false); setShowHistory(false); setSelected(null); setEditing(null); }}>Activos · {active.length}</button><button type="button" aria-pressed={showArchived} onClick={() => { setShowArchived(true); setShowHistory(false); setSelected(null); setEditing(null); }}>Archivados (7 días) · {archivedCount}</button></div></div>
      {error && <p role="alert" className="processes-message">{error}</p>}
      {loadError && <p role="alert" className="processes-message">{loadError} <button type="button" onClick={trackingChanged}>Reintentar</button></p>}
      {!items && !loadError && <p role="status" className="processes-message">Cargando procesos…</p>}
      {items && !showArchived && active.length === 0 && <p className="processes-message">Usa el pin de una postulación para pasarla a Entrevista.</p>}
      {showArchived && <button type="button" className="archive-history-toggle" aria-pressed={showHistory} onClick={() => {
        setSelected(null); setEditing(null); setShowHistory((value) => !value);
      }}>{showHistory ? "Volver a últimos 7 días" : "Buscar en historial"}</button>}
      {items && showArchived && !showHistory && archivedCount === 0 && <p className="processes-message">No hay elementos archivados en los últimos 7 días.</p>}
      {showHistory ? <ArchiveHistory /> : <div className="processes-workspace">
        <ul className="processes-list">
          {groups.map((group) => <Fragment key={group.stage}>
            <li className="processes-group" role="presentation">{STAGES[group.stage]} · {group.rows.length}</li>
            {group.rows.map(processRow)}
          </Fragment>)}
          {showArchived && archivedProcesses.map(processRow)}
          {showArchived && archivedApplications.map((item) => <li key={item.id}>
            <button type="button" aria-pressed={selected === item.id} onClick={() => { setSelected(selected === item.id ? null : item.id); setEditing(null); }}><strong>{item.title}</strong><span>{item.company}</span></button>
            <button type="button" className="processes-icon" aria-label={`Restaurar ${item.title}`} title="Restaurar" onClick={() => void restoreApplication(item)}><IconRestore /></button>
          </li>)}
        </ul>
        {current && !editing && <aside className="processes-detail" aria-label={`Detalle de ${current.title}`}>
          <button type="button" className="processes-close" aria-label="Cerrar detalle" onClick={() => setSelected(null)}>×</button>
          <p className="processes-kicker">{showArchived ? (current.rejected_at || (current.job_id && discarded.get(current.job_id)?.rejected_at) ? "Rechazo recibido" : "Archivado") : STAGES[current.stage ?? "contact"]}</p>
          <TrackingOfferDetail key={current.id} item={current}>
            {current.next_step && <div className="processes-fact"><span>Próximo paso</span><strong>{current.next_step}</strong></div>}
            {current.due_date && <div className="processes-fact"><span>Fecha</span><strong>{formatDate(current.due_date)}</strong></div>}
            {current.notes && <p className="processes-note">{current.notes}</p>}
            {!showArchived && <button type="button" className="archive-history-toggle" onClick={() => void recordRejection(current)}>Registrar rechazo recibido</button>}
            <CompanyVetoButton key={`veto-${current.id}`} company={current.company} />
          </TrackingOfferDetail>
        </aside>}
        {archivedApplication && !editing && <aside className="processes-detail" aria-label={`Detalle de ${archivedApplication.title}`}>
          <button type="button" className="processes-close" aria-label="Cerrar detalle" onClick={() => setSelected(null)}>×</button>
          <p className="processes-kicker">{archivedApplication.rejected_at ? "Rechazo recibido" : "Archivado"}</p>
          <TrackingOfferDetail key={archivedApplication.id} item={archivedApplication}>
            {archivedApplication.notes && <p className="processes-note">{archivedApplication.notes}</p>}
            <CompanyVetoButton key={`veto-${archivedApplication.id}`} company={archivedApplication.company} />
          </TrackingOfferDetail>
        </aside>}
      </div>}
      {editing && <div className="processes-editor"><ProcessForm initial={editing} onCancel={() => setEditing(null)} onSaved={() => setEditing(null)} /></div>}
    </section>
    <ApplicationsView today={today} items={items ? applications : null} onChanged={trackingChanged} onContextChange={onContextChange} processJobIds={processJobIds} />
  </div>;
}
