"use client";

import { useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import type { components } from "../lib/api-schema";
import { requestJson } from "../lib/http";

type ExcludedCompany = components["schemas"]["ExcludedCompany"];

export default function CompanyVetoButton({ company }: { company?: string | null }) {
  const name = (company || "").trim();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<ExcludedCompany | null>(null);
  const [error, setError] = useState("");

  if (!name) return null;
  if (done) return <span role="status" title="Puedes quitar el veto en Ajustes → Búsqueda"> · Empresa vetada</span>;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const saved = await requestJson<ExcludedCompany>("/api/me/excluded-companies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, reason: reason.trim() || undefined }),
      });
      setDone(saved);
      setOpen(false);
      window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo vetar esta empresa.");
    } finally {
      setBusy(false);
    }
  }

  return <>
    <button type="button" className="tracking-icon company-veto" title={`Vetar empresa: ${name}`} aria-label={`Vetar empresa: ${name}`} aria-haspopup="dialog" onClick={() => setOpen(true)}>
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m6 6 12 12"/></svg>
    </button>
    {open && createPortal(<dialog className="processes-editor veto-dialog" aria-label="Vetar empresa" ref={(node) => { if (node && !node.open) node.showModal(); }}
      onKeyDown={(event) => event.stopPropagation()} onCancel={(event) => { if (busy) event.preventDefault(); }} onClose={() => { setOpen(false); setError(""); }}>
      <form className="process-form" onSubmit={(e) => void submit(e)}>
        <strong>¿Vetar a {name}?</strong>
        <p>Sus ofertas dejarán de aparecer en Mapa, Favoritos y Hoy. Tu historial se conserva. Puedes deshacerlo en Ajustes → Búsqueda.</p>
        <label>Motivo del veto (opcional)
          <input value={reason} maxLength={240} onChange={(e) => setReason(e.target.value)} />
        </label>
        <div className="process-actions">
          <button type="button" disabled={busy} onClick={(event) => event.currentTarget.closest("dialog")?.close()}>Cancelar</button>
          <button type="submit" disabled={busy}>{busy ? "Vetando…" : "Confirmar veto"}</button>
        </div>
        {error && <p role="alert" className="processes-message">{error}</p>}
      </form>
    </dialog>, document.body)}
  </>;
}
