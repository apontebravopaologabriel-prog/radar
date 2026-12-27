import type { paths } from "./api-schema";
import { requestJson } from "./http";

type Route = paths["/api/processes"];
export type ProcessInput = Route["post"]["requestBody"]["content"]["application/json"];
export type ProcessItem = Route["post"]["responses"][201]["content"]["application/json"];
export const PROCESS_EVENT = "radar:start-process";

function normalized(text: string) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

export function matchesTracking(query: string, ...fields: (string | null | undefined)[]) {
  if (!query.trim()) return true;
  const text = normalized(fields.join(" "));
  return normalized(query.trim()).split(/\s+/).every((token) => text.includes(token));
}
export const STAGES = { contact: "Contacto", assessment: "Prueba", interview: "Entrevista", offer: "Oferta", closed: "Archivado" } as const;
export function applicationStatusForProcess(stage: ProcessItem["stage"]): "responded" | "interview" | "offer" | "rejected" {
  if (stage === "interview") return "interview";
  if (stage === "offer") return "offer";
  if (stage === "closed") return "rejected";
  return "responded";
}
export async function fetchProcesses(signal?: AbortSignal) {
  return (await requestJson<Route["get"]["responses"][200]["content"]["application/json"]>("/api/processes", { signal })).processes;
}
export function saveProcess(value: ProcessInput, id?: string, expected?: string) {
  const params = new URLSearchParams({ sync_application: "true" });
  if (expected) params.set("expected_updated_at", expected);
  return requestJson<ProcessItem>(`/api/processes${id ? `/${encodeURIComponent(id)}` : ""}?${params}`, { method: id ? "PUT" : "POST", body: JSON.stringify(value) });
}
export type ActiveStage = paths["/api/processes/{target}/stage"]["patch"]["requestBody"]["content"]["application/json"]["stage"];
export function moveProcess(target: string, stage: ActiveStage) {
  return requestJson<{ previous_revision: number; revision: number; updated_at: string }>(`/api/processes/${encodeURIComponent(target)}/stage`, { method: "PATCH", body: JSON.stringify({ stage }) });
}
export function updateProcessArchive(id: string, archived: boolean, rejected = false) {
  type Route = paths["/api/processes/{process_id}/archive"]["patch"];
  const body: Route["requestBody"]["content"]["application/json"] = { archived, rejected };
  return requestJson<Route["responses"][200]["content"]["application/json"]>(
    `/api/processes/${encodeURIComponent(id)}/archive`, { method: "PATCH", body: JSON.stringify(body) });
}

export function startProcess(job: { id: string; company?: string | null; title: string; url?: string | null }) {
  window.dispatchEvent(new CustomEvent(PROCESS_EVENT, { detail: { job_id: job.id, company: job.company ?? "", title: job.title, stage: "contact" } }));
}


type ArchivePage = paths["/api/processes/archive"]["get"]["responses"][200]["content"]["application/json"];

export function fetchArchiveHistory(query: string, page: number, signal?: AbortSignal) {
  const params = new URLSearchParams({ q: query, page: String(page) });
  return requestJson<ArchivePage>(`/api/processes/archive?${params}`, { signal });
}
