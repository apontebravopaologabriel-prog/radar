import type { AnalysisScope } from "./analysis-api";
import { INITIAL_FILTERS } from "./radar-format";
import type { Filters } from "../types";

export function analysisScope(filters: Filters, skill: string | null): AnalysisScope {
  const optional = <T extends string>(value?: T) => value || undefined;
  return {
    market_id: filters.market_id, geo_scope: filters.geo_scope === "lima_callao" ? "lima_callao" : undefined,
    profile_mode: filters.profile_mode === "saved" ? "saved" : "market", max_age_days: Number(filters.max_age_days),
    search: optional(filters.search), area: filters.area === "@all" ? undefined : optional(filters.area), skill: skill || undefined,
    include_secondary: filters.area && !["@all", "@other"].includes(filters.area) && filters.include_secondary === "1" ? true : undefined,
    seniority: optional(filters.seniority), work_mode: optional(filters.work_mode), work_days: (filters.work_days || undefined) as AnalysisScope["work_days"], source: optional(filters.source),
    relevance_tier: filters.relevance_tier ?? "market",
    labor_regime: filters.labor_regime || undefined, contract_type: filters.contract_type || undefined,
    education_path: filters.education_path || undefined,
    include_unlisted_salary: ["true", "1"].includes(filters.include_unlisted_salary || "") || undefined,
    min_salary: filters.min_salary === "" ? undefined : Number(filters.min_salary),
    max_salary: filters.max_salary === "" ? undefined : Number(filters.max_salary),
  };
}

export function filtersFromScope(scope: AnalysisScope): Filters {
  return { ...INITIAL_FILTERS, market_id: scope.market_id || INITIAL_FILTERS.market_id,
    profile_mode: scope.profile_mode || "market", max_age_days: String(scope.max_age_days || 7),
    search: scope.search || "", area: scope.area || "", seniority: scope.seniority || "",
    include_secondary: scope.area && scope.include_secondary ? "1" : "",
    work_mode: scope.work_mode || "", work_days: scope.work_days || "", source: scope.source || "", relevance_tier: scope.relevance_tier ?? "",
    labor_regime: scope.labor_regime || "", contract_type: scope.contract_type || "",
    education_path: scope.education_path || "", include_unlisted_salary: scope.include_unlisted_salary ? "1" : "",
    min_salary: scope.min_salary == null ? "" : String(scope.min_salary), max_salary: scope.max_salary == null ? "" : String(scope.max_salary) };
}
