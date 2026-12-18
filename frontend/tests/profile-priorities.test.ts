import { expect, it } from "vitest";
import { districtDistances } from "../lib/radar-distance";
import { formatSalary, INITIAL_FILTERS } from "../lib/radar-format";
import { analysisScope, filtersFromScope } from "../lib/analysis-scope";
import type { Filters, Job } from "../types";

it("does not promote a city centroid to a district in local radar counts", () => {
  const center = { latitude: -12.046, longitude: -77.043 };
  const jobs = ["district", "city", "department", "unknown"].map(location_precision => ({ ...center, location_precision } as Job));
  expect(districtDistances(jobs, center)).toEqual([{ ...jobs[0], distance_km: 0 }]);
});

it("keeps salary periods and distinguishes a ceiling from a guaranteed minimum", () => {
  const job = { salary_min: null, salary_max: 5000, salary_currency: "PEN" };
  expect(formatSalary({ ...job, salary_period: "year" })).toMatch(/^Hasta S\/ .*año$/);
  expect(formatSalary(job)).toContain("periodo no indicado");
});

it("keeps profile and work-condition filters in saved analysis views", () => {
  const filters: Filters = { ...INITIAL_FILTERS, profile_mode: "saved", education_path: "either", labor_regime: "general_sin_mype", contract_type: "sin_temporal", include_unlisted_salary: "" };
  expect(filtersFromScope(analysisScope(filters, null))).toEqual(filters);
});
