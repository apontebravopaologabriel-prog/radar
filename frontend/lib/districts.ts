import places from "../../src/radar/places_lima.json";
import type { DistrictSummary, Job } from "../types";

export function districtGroups(jobs: Pick<Job, "district" | "latitude" | "longitude">[]): DistrictSummary[] {
  const groups = new Map<string, DistrictSummary>();
  for (const { district, latitude, longitude } of jobs) {
    const key = districtKey(district);
    if (!district || !key || latitude === null || longitude === null) continue;
    const group = groups.get(key);
    if (!group) {
      groups.set(key, { key, district, count: 1, latitude, longitude });
      continue;
    }
    group.latitude = (group.latitude * group.count + latitude) / (group.count + 1);
    group.longitude = (group.longitude * group.count + longitude) / (group.count + 1);
    group.count++;
  }
  return [...groups.values()];
}
/** Bundled as a lazy chunk: FastAPI only serves /_next and /radar, so a public/ file would 404. */
export function loadDistrictGeoJson() {
  return import("./lima_distritos.json").then((module) => module.default as unknown as GeoJSON.FeatureCollection<GeoJSON.Polygon | GeoJSON.MultiPolygon, Record<string, unknown>>);
}

const DISTRICT_ALIAS_MAP = new Map<string, string>();
for (const place of places) {
  DISTRICT_ALIAS_MAP.set(place.key, place.key);
  for (const alias of place.aliases) {
    if (!DISTRICT_ALIAS_MAP.has(alias)) DISTRICT_ALIAS_MAP.set(alias, place.key);
  }
}

/** Stable key shared by job locations and district GeoJSON properties. */
export function districtKey(value: string | null | undefined): string | null {
  if (!value) return null;
  const normalized = value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[(),.]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!normalized) return null;
  return DISTRICT_ALIAS_MAP.get(normalized) ?? normalized;
}
