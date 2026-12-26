import type { components } from "./lib/api-schema";

type FullJob = components["schemas"]["FullJob"];

export type FitBreakdown = components["schemas"]["FitBreakdown"];

// A map row can receive its description and distance after the list is loaded.
export type Job = Omit<FullJob, "description"> & Partial<Pick<FullJob, "description">> & { distance_km?: number; worksite_evidence?: string | null; labor_evidence?: string | null; company_evidence?: string | null; fit_breakdown?: FitBreakdown | null };

export type Filters = {
  geo_scope?: string;
  market_id?: string;
  profile_mode?: string;
  search: string;
  area: string;
  include_secondary?: string;
  seniority: string;
  work_mode: string;
  min_salary: string;
  max_salary: string;
  include_unlisted_salary?: string;
  max_age_days: string;
  source?: string;
  work_days?: "" | "Lunes a viernes" | "Lunes a sábado" | "Otros" | "No indicado";
  labor_regime?: "" | "sin_mype" | "general" | "general_sin_mype" | "mype" | "honorarios";
  education_path?: "" | "technical" | "in_progress" | "either";
  contract_type?: "" | "sin_temporal" | "temporal" | "renovable" | "indeterminado";
  skill?: string;
  relevance_tier?: string;
};

export type MapMode = "jobs" | "heatmap" | "departments" | "world" | "radar" | "analysis" | "applications";

export type DistrictSummary = {
  key: string;
  district: string;
  count: number;
  latitude: number;
  longitude: number;
};

export type DepartmentSummary = {
  key: string;
  department: string;
  count: number;
  latitude: number;
  longitude: number;
};

export type CountrySummary = {
  code: string;
  country: string;
  count: number;
  latitude: number | null;
  longitude: number | null;
};

export type AnalyticsQueryResult = {
  columns: string[];
  rows: (string | number | null)[][];
  row_count: number;
  truncated: boolean;
  elapsed_ms: number;
};
