"use client";
import { useState, type FormEvent } from "react";
import { saveProcess, STAGES, type ProcessInput, type ProcessItem } from "../lib/processes-api";

export default function ProcessForm({ initial, id, onSaved, onCancel }: { initial?: ProcessInput | ProcessItem; id?: string; onSaved: (item: ProcessItem) => void; onCancel: () => void }) {
  const [draft] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    const text = (key: string) => String(data.get(key) ?? "").trim() || null;
    setBusy(true); setError("");
    try {
      const saved = await saveProcess({
        job_id: draft?.job_id, company: text("company") ?? "", title: text("title") ?? "",
        stage: data.get("stage") as ProcessInput["stage"], next_step: text("next_step"),
        due_date: text("due_date"), due_time: text("due_time"), meeting_mode: text("meeting_mode"),
        recruiter: text("recruiter"), url: text("url"), notes: text("notes"),
      }, id, draft && "updated_at" in draft ? draft.updated_at : undefined);
      window.dispatchEvent(new CustomEvent("radar:jobs-changed")); onSaved(saved);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo guardar el proceso"); }
    finally { setBusy(false); }
  }
  return <form className="process-form" onSubmit={submit}>
    <fieldset disabled={busy}><legend>{id ? "Editar proceso" : "Registrar proceso"}</legend>
      <label>Empresa<input name="company" required maxLength={300} defaultValue={draft?.company} /></label>
      <label>Puesto<input name="title" required maxLength={500} defaultValue={draft?.title} /></label>
      <label>Etapa<select name="stage" defaultValue={draft?.stage ?? "contact"}>{Object.entries(STAGES).filter(([key]) => key !== "closed" || draft?.stage === "closed").map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
      <details open={Boolean(id)}><summary>Detalles opcionales</summary>
        <label>Próximo paso<input name="next_step" maxLength={500} placeholder="Ej. Preparar la prueba técnica" defaultValue={draft?.next_step ?? ""} /></label>
        <div className="process-when">
          <label>Fecha<input type="date" name="due_date" defaultValue={draft?.due_date ?? ""} /></label>
          <label>Hora (Lima)<input type="time" name="due_time" defaultValue={draft?.due_time ?? ""} /></label>
        </div>
        <label>Modalidad del proceso<input name="meeting_mode" placeholder="Presencial, Meet, llamada…" maxLength={150} defaultValue={draft?.meeting_mode ?? ""} /></label>
        <label>Contacto del reclutador<input name="recruiter" maxLength={300} defaultValue={draft?.recruiter ?? ""} /></label>
        <label>Enlace de prueba o entrevista<input type="url" name="url" maxLength={2000} defaultValue={draft && "offer_url" in draft && draft.url === draft.offer_url ? "" : draft?.url ?? ""} /></label>
        <label>Notas<textarea name="notes" maxLength={5000} defaultValue={draft?.notes ?? ""} /></label>
      </details>
      {error && <p role="alert">{error}</p>}
      <div className="process-actions"><button type="submit">{busy ? "Guardando…" : "Guardar proceso"}</button><button type="button" onClick={onCancel}>Cancelar</button></div>
    </fieldset>
  </form>;
}
