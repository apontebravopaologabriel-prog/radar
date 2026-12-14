import type { AnalyticsQueryResult, Filters, SkillOverview } from "../types";
import type { paths } from "./api-schema";
import { API_URL, requestJson } from "./http";

type JobPage = paths["/api/jobs"]["get"]["responses"][200]["content"]["application/json"];
type JobById = paths["/api/jobs/{job_id}"]["get"]["responses"][200]["content"]["application/json"];
type JobDescription = paths["/api/jobs/{job_id}/description"]["get"]["responses"][200]["content"]["application/json"];
type PersonalJobsPath = "/api/jobs/hidden" | "/api/jobs/favorites" | "/api/jobs/applied";
type PersonalJobs = paths[PersonalJobsPath]["get"]["responses"][200]["content"]["application/json"];

export async function fetchJobs(filters: Filters, signal?: AbortSignal): Promise<JobPage["jobs"]> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  params.set("slim", "1"); // sin descripciones: pesan ~80 % del listado; se piden al abrir una oferta
  params.set("include_applied", "false");
  return (await requestJson<JobPage>(`/api/jobs?${params.toString()}`, { signal })).jobs;
}

export function fetchJobContent(id: string, signal?: AbortSignal): Promise<JobDescription> {
  return requestJson<JobDescription>(`/api/jobs/${encodeURIComponent(id)}/description`, { signal });
}

export async function fetchJobDescription(id: string, signal?: AbortSignal): Promise<JobDescription["description"]> {
  return (await fetchJobContent(id, signal)).description;
}

async function fetchPersonalJobs(path: PersonalJobsPath, signal?: AbortSignal): Promise<PersonalJobs["jobs"]> {
  return (await requestJson<PersonalJobs>(path, { signal })).jobs;
}

export const fetchHiddenJobs = (signal?: AbortSignal) => fetchPersonalJobs("/api/jobs/hidden", signal);
export const fetchFavoriteJobs = (signal?: AbortSignal) => fetchPersonalJobs("/api/jobs/favorites", signal);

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

export async function fetchSkillOverview(filters: Pick<Filters, "area" | "seniority" | "work_mode" | "max_age_days" | "geo_scope" | "market_id" | "profile_mode" | "relevance_tier" | "min_salary" | "max_salary">, signal?: AbortSignal): Promise<SkillOverview> {
  const params = new URLSearchParams();
  params.set("include_applied", "false");
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  const response = await fetch(`${API_URL}/api/skills/overview?${params.toString()}`, { credentials: "include", signal });
  if (!response.ok) throw new Error(`La API respondió ${response.status}`);
  return (await response.json()) as SkillOverview;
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
