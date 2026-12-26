"use client";

import { useCallback, useEffect, useState } from "react";
import {
  fetchApplyAttempts,
  fetchApplyStatus,
  startApplyRun,
  type ApplyAttempt,
  type ApplyRunStatus,
} from "../lib/apply-api";

const STATUS_LABELS: Record<string, string> = {
  submitted: "Enviado",
  already_applied: "Ya postulado",
  needs_review: "Revisar",
  external_ats: "ATS externo",
  closed: "Cerrada",
  needs_login: "Login requerido",
  dry_run_ready: "Dry-run listo",
  manual_needed: "Manual",
  challenge: "Verificación",
  error: "Error",
};

type PortalChoice = "" | "computrabajo" | "bumeran" | "indeed" | "linkedin";

export default function AutoApplyPanel({ onCompleted }: { onCompleted: () => void }) {
  const [status, setStatus] = useState<ApplyRunStatus | null>(null);
  const [attempts, setAttempts] = useState<ApplyAttempt[]>([]);
  const [portal, setPortal] = useState<PortalChoice>("");
  const [limit, setLimit] = useState(5);
  const [preview, setPreview] = useState<ApplyRunStatus["results"]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [wasRunning, setWasRunning] = useState(false);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const [st, hist] = await Promise.all([fetchApplyStatus(signal), fetchApplyAttempts(12, signal)]);
      setStatus(st);
      setAttempts(hist.attempts);
      setError("");
    } catch (reason) {
      if ((reason as { name?: string })?.name === "AbortError") return;
      setError(reason instanceof Error ? reason.message : "No se pudo consultar el estado de auto-postulación.");
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    if (!status?.running) {
      if (wasRunning) {
        setWasRunning(false);
        onCompleted();
      }
      return;
    }
    setWasRunning(true);
    const timer = window.setInterval(() => { void refresh(); }, 3000);
    return () => window.clearInterval(timer);
  }, [status?.running, wasRunning, refresh, onCompleted]);

  async function launch(submit: boolean) {
    if (busy || status?.running || (submit && !preview.length)) return;
    setBusy(true);
    setError("");
    try {
      setPreview([]);
      const next = await startApplyRun({
        job_ids: submit ? preview.map(job => job.job_id) : undefined,
        portal: portal || null,
        limit,
        submit,
      });
      if (submit) setStatus(next);
      else setPreview(next.results);
      if (next.total === 0) {
        setError("No hay favoritos listos para ese filtro.");
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo iniciar la corrida.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="processes-editor autoapply-panel">
      <div className="autoapply-head">
        <strong>Auto-postulación (worker-assistant)</strong>
        <button type="button" onClick={() => void refresh()}>Actualizar</button>
      </div>
      {status && !status.runner_available && (
        <p role="alert" className="processes-message">
          No se detectó <code>worker-assistant</code>. Configura <code>RADAR_APPLY_RUNNER</code> o instala el runner.
        </p>
      )}
      <div className="autoapply-controls">
        <label>
          Portal
          <select value={portal} onChange={(e) => { setPreview([]); setPortal(e.target.value as PortalChoice); }} disabled={busy || status?.running}>
            <option value="">Todos los portales</option>
            <option value="computrabajo">Computrabajo</option>
            <option value="bumeran">Bumerán</option>
            <option value="indeed">Indeed</option>
            <option value="linkedin">LinkedIn</option>
          </select>
        </label>
        <label>
          Límite
          <input type="number" min={1} max={20} value={limit} onChange={(e) => { setPreview([]); setLimit(Math.max(1, Math.min(20, Number(e.target.value) || 5))); }} disabled={busy || status?.running} />
        </label>
        <div className="process-actions">
          <button type="button" disabled={busy || status?.running} onClick={() => void launch(false)}>
            Revisar lote
          </button>
        </div>
      </div>
      {preview.length > 0 && <div>
        <ol>{preview.map(job => <li key={job.job_id}>
          {job.title} · {job.company} · <code>{job.job_id}</code>
        </li>)}</ol>
        <button type="button" disabled={busy || status?.running || status?.runner_available === false} onClick={() => void launch(true)}>
          Confirmar y enviar {preview.length} {preview.length === 1 ? "postulación" : "postulaciones"}
        </button>
      </div>}
      {status?.running && status.current_title && (
        <p role="status" className="processes-message">
          En curso ({status.completed}/{status.total}): {status.current_title}
        </p>
      )}
      {error && <p role="alert" className="processes-message">{error}</p>}
      {attempts.length > 0 && (
        <ul className="autoapply-attempts" aria-label="Últimos intentos de auto-postulación">
          {attempts.map((a) => (
            <li key={a.id}>
              <div className="autoapply-attempt-row">
                <span className="autoapply-badge">{STATUS_LABELS[a.status] || a.status}</span>
                <strong>{a.title || a.job_id.slice(0, 8)}</strong>
                <span>{a.company || a.portal || ""}</span>
                {a.target_url && (
                  <a href={a.target_url} target="_blank" rel="noreferrer" aria-label={`Abrir ${a.title || "oferta"}`}>↗</a>
                )}
              </div>
              {a.detail && <small>{a.detail}</small>}
              {a.pending.length > 0 && (
                <small>Pendiente ({a.pending.length}): {a.pending.map((p) => p.question).filter(Boolean).join(" · ")}</small>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
