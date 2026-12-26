import { requestJson } from "./http";

export interface ApplyAttempt {
  id: string;
  job_id: string;
  title?: string | null;
  company?: string | null;
  portal?: string | null;
  apply_type: string;
  status: string;
  detail?: string | null;
  filled: Array<{ index?: number; question?: string; answer?: string }>;
  pending: Array<{ index?: number; question?: string; reason?: string; draft?: string }>;
  screenshot_path?: string | null;
  target_url?: string | null;
  created_at: string;
}

export interface ApplyRunStatus {
  running: boolean;
  started_at?: string | null;
  finished_at?: string | null;
  total: number;
  completed: number;
  current_job_id?: string | null;
  current_title?: string | null;
  submit: boolean;
  counts: Record<string, number>;
  results: Array<{
    job_id: string;
    title?: string | null;
    company?: string | null;
    portal?: string | null;
    status: string;
    detail?: string | null;
    url?: string | null;
    pending_count: number;
  }>;
  error?: string | null;
  runner_available: boolean;
  runner_path?: string | null;
}

export function fetchApplyStatus(signal?: AbortSignal): Promise<ApplyRunStatus> {
  return requestJson("/api/apply/status", { signal });
}

export function fetchApplyAttempts(limit = 15, signal?: AbortSignal): Promise<{ attempts: ApplyAttempt[] }> {
  return requestJson(`/api/apply/attempts?limit=${encodeURIComponent(String(limit))}`, { signal });
}

export function startApplyRun(payload: {
  job_ids?: string[];
  portal?: "computrabajo" | "bumeran" | "indeed" | "linkedin" | null;
  limit?: number;
  submit?: boolean;
}): Promise<ApplyRunStatus> {
  return requestJson("/api/apply/run", {
    method: "POST",
    body: JSON.stringify({
      job_ids: payload.job_ids,
      portal: payload.portal || undefined,
      limit: payload.limit ?? 5,
      submit: payload.submit ?? false,
      auto_answer: true,
    }),
  });
}
