"use client";

import { useState, type FormEvent } from "react";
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
  if (done) return <p role="status" className="processes-note">Empresa vetada ({done.name}). Puedes quitar el veto en Ajustes → Búsqueda.</p>;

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

  if (!open) {
    return <button type="button" className="archive-history-toggle" onClick={() => setOpen(true)}>Vetar empresa</button>;
  }
  return <form className="process-form" onSubmit={(e) => void submit(e)}>
    <label>Motivo del veto (opcional)
      <input value={reason} maxLength={240} placeholder="Ej. Malas reseñas de extrabajadores" onChange={(e) => setReason(e.target.value)} />
    </label>
    <div className="process-actions">
      <button type="submit" disabled={busy}>{busy ? "Vetando…" : "Confirmar veto"}</button>
      <button type="button" disabled={busy} onClick={() => { setOpen(false); setError(""); }}>Cancelar</button>
    </div>
    {error && <p role="alert" className="processes-message">{error}</p>}
  </form>;
}
