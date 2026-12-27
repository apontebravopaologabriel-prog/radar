import { requestJson } from "./http";

export type Market = { id: string; name: string; skills?: string[]; focus_areas?: string[]; areas: { core: string[]; adjacent: string[] } };
export type Priorities = {
  min_salary?: number; max_km?: number; regime?: "any" | "general" | "avoid_mype";
  weekday_end?: string; saturday_end?: string;
  schedule?: "any" | "weekdays" | "daytime"; avoid_temporary?: boolean; avoid_license?: boolean;
  mype_percent?: number; fees_percent?: number;
};
export type SearchPreferences = Partial<Record<"areas" | "roles" | "locations" | "work_modes" | "seniority" | "excluded_titles", string[]>> & { priority?: Priorities };
export type SearchProfile = { market_id: string; preferences: SearchPreferences; version: number };

export const fetchMarkets = (signal?: AbortSignal) => requestJson<{ markets: Market[]; active: string; has_offers: boolean }>("/api/markets", { signal });
export const fetchSearchProfile = (market: string, signal?: AbortSignal) => requestJson<SearchProfile>(`/api/markets/${encodeURIComponent(market)}/profile`, { signal });
export const saveSearchProfile = (market: string, preferences: SearchPreferences) => requestJson<SearchProfile>(`/api/markets/${encodeURIComponent(market)}/profile`, {
  method: "PUT", body: JSON.stringify(preferences),
});
