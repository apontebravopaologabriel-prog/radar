import departments from "../../src/radar/places_peru_departments.json";
import countries from "../../src/radar/places_countries.json";

export type PeruDepartmentMeta = {
  key: string;
  name: string;
  latitude: number;
  longitude: number;
  bbox: [number, number, number, number];
};

export type WorldCountryMeta = {
  code: string;
  name: string;
  english: string;
  latitude: number;
  longitude: number;
  bbox: [number, number, number, number];
};

const DEP_BY_KEY = new Map<string, PeruDepartmentMeta>(
  (departments as unknown as PeruDepartmentMeta[]).map((item) => [item.key, item]),
);
const COUNTRY_BY_CODE = new Map<string, WorldCountryMeta>(
  (countries as unknown as WorldCountryMeta[]).map((item) => [item.code, item]),
);

/** Lazy chunks: FastAPI only serves /_next and /radar, so public/ GeoJSON would 404. */
export function loadDepartmentGeoJson() {
  return import("./peru_departamentos.json").then(
    (module) =>
      module.default as unknown as GeoJSON.FeatureCollection<
        GeoJSON.Polygon | GeoJSON.MultiPolygon,
        { department_key: string; department_label: string }
      >,
  );
}

export function loadWorldGeoJson() {
  return import("./world_countries.json").then(
    (module) =>
      module.default as unknown as GeoJSON.FeatureCollection<
        GeoJSON.Polygon | GeoJSON.MultiPolygon,
        { country_code: string; country_label: string }
      >,
  );
}

export function departmentMeta(key: string | null | undefined): PeruDepartmentMeta | null {
  return key ? DEP_BY_KEY.get(key) ?? null : null;
}

export function countryMeta(code: string | null | undefined): WorldCountryMeta | null {
  return code ? COUNTRY_BY_CODE.get(code.toUpperCase()) ?? null : null;
}

export function countryDisplayLabel(code: string, fallback?: string | null): string {
  const upper = code.toUpperCase();
  if (upper === "WW") return "Global (sin país)";
  return COUNTRY_BY_CODE.get(upper)?.name || fallback || upper;
}
