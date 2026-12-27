"use client";

import CompanyVetoButton from "../CompanyVetoButton";
import JobFacts, { JobEvidence } from "./JobFacts";
import { memo, useState } from "react";
import { APPLIED_STATES, formatCompanyLine, formatDate, formatSalary, renderMarkdown, sourceLabel } from "../../lib/radar-format";
import type { Job } from "../../types";
import { startProcess } from "../../lib/processes-api";
import { CompanyMapsLink, IconEyeOff, IconUndo } from "./JobCards";

export const JobReadingView = memo(function JobReadingView({
  selectedJob,
  statusBusy,
  onMarkApplied,
  onQuickHide,
  onToggleFavorite,
  onRestore,
}: {
  selectedJob: Job | null;
  statusBusy: boolean;
  onMarkApplied: (job: Job) => void;
  onQuickHide: (job: Job) => void;
  onToggleFavorite: (job: Job) => void;
  onRestore: (job: Job) => void;
}) {
  return (
    <div className="job-reading-view">
      {selectedJob ? (
        <article className="reading-card">
          <header className="reading-header">
            <div className="reading-header-top">
              <span className="reading-badge area">{selectedJob.primary_area || "General"}</span>
              <span className="reading-badge date">{formatDate(selectedJob.published_at)}</span>
              <button
                type="button"
                className={`reading-fav-btn ${selectedJob.is_favorite ? "active" : ""}`}
                aria-label={selectedJob.is_favorite ? "Quitar de favoritos (f)" : "Añadir a favoritos (f)"}
                title={selectedJob.is_favorite ? "Quitar de favoritos (f)" : "Añadir a favoritos (f)"}
                onClick={() => onToggleFavorite(selectedJob)}
              >
                {selectedJob.is_favorite ? "★" : "☆"}
              </button>
            </div>
            <h2 className="reading-title">{selectedJob.title}</h2>
            <p className="reading-company">
              {formatCompanyLine(selectedJob)}
              <CompanyMapsLink job={selectedJob} />
            </p>
          </header>

          <div className="reading-meta-grid">
            <div className="meta-box"><span className="meta-label">Ubicación</span><strong className="meta-val">{selectedJob.district || selectedJob.location || "No indicada"}</strong></div>
            <div className="meta-box"><span className="meta-label">Modalidad</span><strong className="meta-val">{selectedJob.work_mode === "hybrid" ? "Híbrido" : selectedJob.work_mode === "remote" ? "Remoto" : selectedJob.work_mode === "onsite" ? "Presencial" : "No indicada"}</strong></div>
            <div className="meta-box"><span className="meta-label">Salario</span><strong className="meta-val">{formatSalary(selectedJob)}</strong></div>
            <div className="meta-box"><span className="meta-label">Jornada</span><strong className="meta-val">{selectedJob.hours_per_week ? `${selectedJob.hours_per_week}h/sem` : selectedJob.schedule_text || "Completa"}</strong></div>
          </div>

          <div className="reading-actions">
            {selectedJob.url && <a className="reading-apply-btn" href={selectedJob.url} target="_blank" rel="noreferrer">{sourceLabel(selectedJob.url)} ↗</a>}
            <button type="button" className="reading-apply-toggle applied-action" onClick={() => onMarkApplied(selectedJob)}>✓ Postulé</button>
            <button type="button" className="reading-apply-toggle" onClick={() => startProcess(selectedJob)}>Me contactaron</button>
            {selectedJob.user_status === "hidden" ? (
              <button className="restore-button icon-only" type="button" aria-label="Restaurar oferta (r)" title="Restaurar oferta (r)" disabled={statusBusy} onClick={() => onRestore(selectedJob)}><IconUndo /></button>
            ) : (
              <button className="reading-hide-trigger icon-only" type="button" aria-label="Archivar oferta (x)" title="Archivar oferta" onClick={() => onQuickHide(selectedJob)}><IconEyeOff /></button>
            )}
          </div>

          <div className="reading-body">
            <h3>Descripción y Requisitos</h3>
            <div className="reading-description">
              {selectedJob.description ? renderMarkdown(selectedJob.description) : <p>Sin descripción disponible para esta oferta.</p>}
            </div>
          </div>
        </article>
      ) : (
        <div className="reading-empty">
          <div className="empty-icon">📋</div>
          <h3>Selecciona una oferta</h3>
          <p>Haz clic en cualquier oferta de la lista para leer su descripción detallada, requisitos y enlace de postulación.</p>
        </div>
      )}
    </div>
  );
});

export const MapJobPopover = memo(function MapJobPopover({
  selectedJob,
  statusBusy = false,
  onClose,
  onToggleFavorite,
  onQuickHide,
  onMarkApplied,
  onRestore,
}: {
  selectedJob: Job;
  statusBusy?: boolean;
  onClose: () => void;
  onToggleFavorite?: (job: Job) => void;
  onQuickHide?: (job: Job) => void;
  onMarkApplied?: (job: Job) => void;
  onRestore?: (job: Job) => void;
}) {
  const [panel, setPanel] = useState("Encaje");
  const fit = selectedJob.fit_breakdown;
  const alerts = fit?.alerts ?? [];
  const conditions = fit?.items?.find((item) => item.label === "Condiciones");
  const evidence = fit?.items?.filter((item) => item !== conditions) ?? [];
  const hasEvidence = selectedJob.worksite_evidence || selectedJob.labor_evidence || selectedJob.company_evidence || selectedJob.client_company || selectedJob.is_intermediary || selectedJob.company_registry?.ruc || selectedJob.company_registry?.match === "review";
  const trackingStatus = selectedJob.user_application || "";
  const registered = APPLIED_STATES.includes(trackingStatus);
  const appliedLabel = trackingStatus === "applied" ? "Postulación registrada" : registered ? "Seguimiento registrado" : "Postulé";
  return (
    <>
      <article aria-label="Detalle de la oferta" className="job-popover">
        {onToggleFavorite && (
          <button className="popover-applied-button popover-favorite-button" type="button" aria-label="Favorito" aria-pressed={selectedJob.is_favorite}
            title={registered ? "Los favoritos son para ofertas pendientes" : selectedJob.is_favorite ? "Quitar de favoritos" : "Añadir a favoritos"}
            disabled={statusBusy || registered} onClick={() => onToggleFavorite(selectedJob)}>
            {selectedJob.is_favorite ? "★" : "☆"}
          </button>
        )}
        {onMarkApplied && (
          <button className={`popover-applied-button${registered ? " is-registered" : ""}`} type="button" aria-label={appliedLabel}
            title={registered ? appliedLabel : "Registrar que ya postulé"} disabled={statusBusy || registered} onClick={() => onMarkApplied(selectedJob)}>
            ✓
          </button>
        )}
        {onQuickHide && selectedJob.user_status !== "hidden" && (
          <button className="hide-button popover-hide-button" type="button" aria-label="Archivar oferta" title="Archivar oferta" onClick={() => onQuickHide(selectedJob)}>
            <IconEyeOff />
          </button>
        )}
        <button className="close-button" onClick={onClose} aria-label="Cerrar detalle" type="button">×</button>
        <span className="job-area">{selectedJob.primary_area || "Sin área"}</span>
        <h3>{selectedJob.url ? <a className="job-popover-title" href={selectedJob.url} target="_blank" rel="noreferrer">{selectedJob.title}</a> : selectedJob.title}</h3>
        <p className="popover-company">
          <span className="company-actions">
            {formatCompanyLine(selectedJob)}
            <CompanyMapsLink job={selectedJob} />
            <CompanyVetoButton key={selectedJob.id} company={selectedJob.company} />
          </span>
        </p>
        <div className="popover-divider" />
        <JobFacts job={selectedJob} includeEvidence={false} />
        <div className="popover-sections view-tabs" role="group" aria-label="Secciones del detalle">
          {["Encaje", "Descripción", "Avisos"].map((name) => <button key={name} type="button" aria-pressed={panel === name} className={`view-tab ${panel === name ? "active" : ""}`} onClick={() => setPanel(name)}>{name}</button>)}
        </div>
        <section key={panel} className="popover-panel" aria-label={panel} tabIndex={0}>
          {panel === "Encaje" && (fit ? <>
            {fit.lower_bound != null && fit.upper_bound != null ? <div className="popover-fit-range">
              <div><strong>{fit.lower_bound}{fit.lower_bound !== fit.upper_bound && `–${fit.upper_bound}`} pts</strong>{fit.coverage != null && <span>{fit.coverage}% de cobertura</span>}</div>
              <div className="popover-fit-bar" aria-hidden="true"><span style={{ width: `${fit.upper_bound}%` }} /><span style={{ width: `${fit.lower_bound}%` }} /></div>
              <small>Los puntos comparan los requisitos de la oferta con la evidencia de tu perfil. Claro: respaldado · rayado: por verificar. No es una probabilidad de contratación.</small>
            </div> : <p className="popover-company">{fit.summary}</p>}
            {evidence.length > 0 && <ul className="popover-criteria">
              {evidence.map((item) => {
                const match = item.label.match(/^(.+?)\s*\((\d+)\/(\d+)\)$/);
                const name = match ? match[1] : item.label;
                const earned = match ? Number(match[2]) : null;
                const total = match ? Number(match[3]) : null;
                const pct = earned != null && total ? Math.min(100, Math.round((earned / total) * 100)) : 0;
                const showNote = earned != null && total != null ? earned < total : item.tone !== "ok";
                return <li key={item.label} className={`popover-criterion fit-tone-${item.tone}`} title={item.value}>
                  <div className="popover-criterion-row">
                    <span>{name}</span>
                    {earned != null && total != null && <>
                      <div className="popover-criterion-bar" aria-hidden="true"><span style={{ width: `${pct}%` }} /></div>
                      <strong>{earned}/{total}</strong>
                    </>}
                  </div>
                  {showNote && <small className="popover-criterion-note">{item.value}</small>}
                </li>;
              })}
            </ul>}
          </> : <p className="popover-company">No hay una evaluación disponible para esta oferta. Revisa la descripción y los avisos.</p>)}
          {panel === "Descripción" && <div className="popover-description">{renderMarkdown(selectedJob.description || "Sin descripción disponible.")}</div>}
          {panel === "Avisos" && <div className="popover-kv">
            {alerts.length > 0 && <div className="popover-kv-row is-alert"><span>Alertas</span><div>{alerts.join(" · ")}</div></div>}
            {conditions && <div className="popover-kv-row"><span>Condiciones</span><div>{conditions.value}</div></div>}
            <JobEvidence job={selectedJob} />
            {!alerts.length && !conditions && !hasEvidence && <p className="popover-company">No hay avisos disponibles. Confirma las condiciones en el portal.</p>}
          </div>}
        </section>
        {selectedJob.user_status === "hidden" && onRestore && (
          <div className="popover-actions">
            <button className="restore-button icon-only" type="button" aria-label="Restaurar oferta (r)" title="Restaurar oferta (r)" disabled={statusBusy} onClick={() => onRestore(selectedJob)}>
              <IconUndo />
            </button>
          </div>
        )}
      </article>
    </>
  );
});
