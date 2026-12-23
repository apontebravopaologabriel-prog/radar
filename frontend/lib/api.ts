import type { AnalyticsQueryResult, Filters } from "../types";
import type { paths } from "./api-schema";
import { API_URL, requestJson } from "./http";

type JobPage = paths["/api/jobs"]["get"]["responses"][200]["content"]["application/json"];
type JobById = paths["/api/jobs/{job_id}"]["get"]["responses"][200]["content"]["application/json"];
type JobDescription = paths["/api/jobs/{job_id}/description"]["get"]["responses"][200]["content"]["application/json"];
type PersonalJobsPath = "/api/jobs/hidden" | "/api/jobs/favorites" | "/api/jobs/applied";
type PersonalJobs = paths[PersonalJobsPath]["get"]["responses"][200]["content"]["application/json"];

export async function fetchJobs(filters: Filters, signal?: AbortSignal, onPreview?: (jobs: JobPage["jobs"]) => void): Promise<JobPage["jobs"]> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  params.set("slim", "1"); // sin descripciones: pesan ~80 % del listado; se piden al abrir una oferta
  params.set("include_applied", "false");
  const url = `/api/jobs?${params.toString()}`;
  const page = await requestJson<JobPage>(onPreview ? `${url}&preview=1` : url, { signal });
  if (!page.provisional || !onPreview || signal?.aborted) return page.jobs;
  onPreview(page.jobs);
  return (await requestJson<JobPage>(url, { signal })).jobs;
}

export function fetchJobContent(id: string, signal?: AbortSignal, market?: string): Promise<JobDescription> {
  const query = market ? `?market_id=${encodeURIComponent(market)}` : "";
  return requestJson<JobDescription>(`/api/jobs/${encodeURIComponent(id)}/description${query}`, { signal });
}

export async function fetchJobDescription(id: string, signal?: AbortSignal): Promise<JobDescription["description"]> {
  return (await fetchJobContent(id, signal)).description;
}

export async function fetchHiddenJobs(signal?: AbortSignal, marketId?: string): Promise<PersonalJobs["jobs"]> {
  const query = marketId ? `?market_id=${encodeURIComponent(marketId)}` : "";
  return (await requestJson<PersonalJobs>(`/api/jobs/hidden${query}`, { signal })).jobs;
}
export async function fetchFavoriteJobs(preferred: boolean, marketId?: string) {
  const query = new URLSearchParams({ preferred: String(preferred) });
  if (marketId) query.set("market_id", marketId);
  return (await requestJson<PersonalJobs>(`/api/jobs/favorites?${query.toString()}`)).jobs;
}

export async function fetchJob(id: string, signal?: AbortSignal): Promise<JobById["job"] | null> {
  const response = await fetch(`${API_URL}/api/jobs/${encodeURIComponent(id)}`, { credentials: "include", signal });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`La API respondió ${response.status}`);
  return ((await response.json()) as JobById).job;
}

export async function markJobApplied(id: string): Promise<boolean> {
  const result = await requestJson<{ updated: number }>("/api/inbox/action", {
    method: "POST", body: JSON.stringify({ action: "applied", job_ids: [id] }),
  });
  return result.updated > 0;
}

export function reviewInboxProposal(id: string, signal?: AbortSignal) {
  return requestJson<{ label: string; offers: { title: string; company: string | null }[] }>(
    `/api/inbox/proposals/${encodeURIComponent(id)}`, { signal });
}

export function confirmInboxProposal(id: string, approve: boolean) {
  return requestJson<{ updated: number }>(`/api/inbox/proposals/${encodeURIComponent(id)}`, {
    method: "POST", body: JSON.stringify({ approve }),
  });
}

export async function updateJobFavorite(id: string, favorite: boolean): Promise<void> {
  await requestJson(`/api/jobs/${encodeURIComponent(id)}/favorite`, {
    method: favorite ? "PUT" : "DELETE",
  });
}

export async function updateJobStatus(id: string, status: "visible" | "hidden", reason: string = "not_interested"): Promise<void> {
  await requestJson(`/api/jobs/${encodeURIComponent(id)}/status`, {
    method: "PATCH",
    body: JSON.stringify({ status, reason }),
  });
}

export async function runAnalyticsQuery(sql: string, signal?: AbortSignal): Promise<AnalyticsQueryResult> {
  const response = await fetch(`${API_URL}/api/analytics/query`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sql }),
    signal,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(payload?.detail || `La API respondió ${response.status}`);
  }
  return (await response.json()) as AnalyticsQueryResult;
}
