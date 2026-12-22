import { API_URL } from "./http";

export type Market = { id: string; name: string; skills?: string[]; focus_areas?: string[]; areas: { core: string[]; adjacent: string[] } };
export type Priorities = {
  min_salary?: number; max_km?: number; regime?: "any" | "general" | "avoid_mype";
  weekday_end?: string; saturday_end?: string;
  schedule?: "any" | "weekdays" | "daytime"; avoid_temporary?: boolean; avoid_license?: boolean;
  mype_percent?: number; fees_percent?: number;
};
export type SearchPreferences = Partial<Record<"areas" | "roles" | "locations" | "work_modes" | "seniority" | "excluded_titles", string[]>> & { priority?: Priorities };
export type SearchProfile = { market_id: string; preferences: SearchPreferences; version: number };

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_URL}/api${path}`, { credentials: "include", ...init });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `La API respondió ${response.status}`);
  }
  return response.json() as Promise<T>;
}
export const fetchMarkets = (signal?: AbortSignal) => request<{ markets: Market[]; active: string; has_offers: boolean }>("/markets", { signal });
export const fetchSearchProfile = (market: string, signal?: AbortSignal) => request<SearchProfile>(`/markets/${encodeURIComponent(market)}/profile`, { signal });
export const saveSearchProfile = (market: string, preferences: SearchPreferences) => request<SearchProfile>(`/markets/${encodeURIComponent(market)}/profile`, {
  method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(preferences),
});
