"use client";

import { useEffect, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import type { Map as MapLibreMap, MapMouseEvent } from "maplibre-gl";
import type { Feature, FeatureCollection, MultiPolygon, Point, Polygon } from "geojson";
import { loadDistrictGeoJson, districtKey } from "../lib/districts";
import { countryMeta, departmentMeta, loadDepartmentGeoJson, loadWorldGeoJson } from "../lib/geo";
import type { Job, MapMode } from "../types";
import LeafletMapView from "./LeafletMapView";

type RadarCenter = { longitude: number; latitude: number };
export type MapViewProps = {
  jobs: Job[];
  mode: MapMode;
  radarCenter: RadarCenter;
  radarRadiusKm: number;
  radarDistrictKey: string | null;
  selectedDistrictKey: string | null;
  selectedDepartmentKey?: string | null;
  selectedCountryCode?: string | null;
  onSelectJob: (jobId: string) => void;
  onSelectDistrict: (districtKey: string) => void;
  onSelectDepartment?: (departmentKey: string) => void;
  onSelectCountry?: (countryCode: string) => void;
  radarCounts?: Record<number, number>;
  onPickRadarCenter?: (center: RadarCenter) => void;
  resetRevision?: number;
};

const MAP_STYLE_URL = "https://tiles.openfreemap.org/styles/dark";
const MAP_STYLE_CACHE_KEY = "radar.map.style.dark.v1";
const MAP_STYLE_MAX_AGE_MS = 24 * 60 * 60 * 1000;
const MAP_STYLE_REFRESH_MS = 6 * 60 * 60 * 1000;
const SOFTWARE_WEBGL_RE = /swiftshader|microsoft basic render|llvmpipe|softpipe|software rasterizer|mesa offscreen|warp/i;

function isSoftwareWebGL(canvas: HTMLCanvasElement): boolean {
  try {
    const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
    if (!gl) return false;
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    const renderer = String(
      (ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : "") || gl.getParameter(gl.RENDERER) || "",
    );
    return SOFTWARE_WEBGL_RE.test(renderer);
  } catch {
    return false;
  }
}

function readCachedMapStyle(): { style: maplibregl.StyleSpecification; fresh: boolean } | null {
  try {
    const raw = localStorage.getItem(MAP_STYLE_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { savedAt?: number; style?: maplibregl.StyleSpecification } | null;
    if (!parsed?.savedAt || !parsed.style || parsed.style.version !== 8) return null;
    const age = Date.now() - parsed.savedAt;
    if (age < 0 || age > MAP_STYLE_MAX_AGE_MS) return null;
    return { style: parsed.style, fresh: age < MAP_STYLE_REFRESH_MS };
  } catch {
    return null;
  }
}

async function refreshCachedMapStyle(): Promise<void> {
  try {
    const response = await fetch(MAP_STYLE_URL);
    if (!response.ok) return;
    const style = (await response.json()) as maplibregl.StyleSpecification;
    if (style && style.version === 8) {
      localStorage.setItem(MAP_STYLE_CACHE_KEY, JSON.stringify({ savedAt: Date.now(), style }));
    }
  } catch { /* Best-effort cache; MapLibre falls back to the URL. */ }
}

const INITIAL_CENTER: [number, number] = [-77.043, -12.046];
const INITIAL_ZOOM = 10.7;
const PERU_CENTER: [number, number] = [-75.5, -9.2];
const PERU_ZOOM = 5.3;
const WORLD_CENTER: [number, number] = [-20.0, 15.0];
const WORLD_ZOOM = 2.05;

function pointFeatures(jobs: Job[]): FeatureCollection<Point, Pick<Job, "id">> {
  return {
    type: "FeatureCollection",
    features: jobs
      .filter((job) => job.latitude !== null && job.longitude !== null)
      .map((job) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [job.longitude as number, job.latitude as number] },
        properties: { id: job.id },
      })),
  };
}

function circlePolygon(center: RadarCenter, radiusKm: number): Feature<Polygon> {
  const points: [number, number][] = [];
  const earthRadiusKm = 6371;
  const angularDistance = radiusKm / earthRadiusKm;
  const latitude = (center.latitude * Math.PI) / 180;
  const longitude = (center.longitude * Math.PI) / 180;
  for (let bearing = 0; bearing <= 360; bearing += 5) {
    const bearingRadians = (bearing * Math.PI) / 180;
    const pointLatitude = Math.asin(
      Math.sin(latitude) * Math.cos(angularDistance) +
        Math.cos(latitude) * Math.sin(angularDistance) * Math.cos(bearingRadians),
    );
    const pointLongitude =
      longitude +
      Math.atan2(
        Math.sin(bearingRadians) * Math.sin(angularDistance) * Math.cos(latitude),
        Math.cos(angularDistance) - Math.sin(latitude) * Math.sin(pointLatitude),
      );
    points.push([(pointLongitude * 180) / Math.PI, (pointLatitude * 180) / Math.PI]);
  }
  return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [points] } };
}

function radarFeatures(center: RadarCenter, activeRadius: number): FeatureCollection<Polygon> {
  return { type: "FeatureCollection", features: [2, 5, 10].map((radius) => ({ ...circlePolygon(center, radius), properties: { radiusKm: radius, active: radius === activeRadius } })) };
}

function radarLabelFeatures(center: RadarCenter, counts: Record<number, number> | undefined, activeRadius: number): FeatureCollection<Point> {
  return {
    type: "FeatureCollection",
    features: [2, 5, 10].map((radius) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [center.longitude, center.latitude + radius / 111.32] },
      properties: { label: `${radius} km · ${counts?.[radius] ?? 0}`, active: radius === activeRadius },
    })),
  };
}

type DistrictCount = { district: string; districtKey: string; job_count: number };
type DepartmentCount = { department: string; departmentKey: string; job_count: number };
type CountryCount = { country: string; countryCode: string; job_count: number };

function districtCountFeatures(jobs: Job[]): FeatureCollection<Point, DistrictCount> {
  const groups = new Map<string, { district: string; count: number; latitude: number; longitude: number }>();
  for (const job of jobs) {
    const key = districtKey(job.district);
    if (!key || job.latitude === null || job.longitude === null) continue;
    const current = groups.get(key);
    if (current) {
      current.count += 1;
      current.latitude = (current.latitude * (current.count - 1) + job.latitude) / current.count;
      current.longitude = (current.longitude * (current.count - 1) + job.longitude) / current.count;
    } else {
      groups.set(key, { district: job.district as string, count: 1, latitude: job.latitude, longitude: job.longitude });
    }
  }
  return {
    type: "FeatureCollection",
    features: [...groups.entries()].map(([key, group]) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [group.longitude, group.latitude] },
      properties: { district: group.district, districtKey: key, job_count: group.count },
    })),
  };
}

function departmentCountFeatures(jobs: Job[]): FeatureCollection<Point, DepartmentCount> {
  const counts = new Map<string, { department: string; count: number }>();
  for (const job of jobs) {
    const key = job.department_key;
    if (!key) continue;
    const current = counts.get(key);
    if (current) current.count += 1;
    else counts.set(key, { department: job.department || departmentMeta(key)?.name || key, count: 1 });
  }
  const features: Feature<Point, DepartmentCount>[] = [];
  for (const [key, group] of counts) {
    const meta = departmentMeta(key);
    if (!meta) continue;
    features.push({
      type: "Feature",
      geometry: { type: "Point", coordinates: [meta.longitude, meta.latitude] },
      properties: { department: group.department, departmentKey: key, job_count: group.count },
    });
  }
  return { type: "FeatureCollection", features };
}

function countryCountFeatures(jobs: Job[]): FeatureCollection<Point, CountryCount> {
  const counts = new Map<string, { country: string; count: number }>();
  for (const job of jobs) {
    const code = job.country_code?.toUpperCase();
    if (!code || code === "WW") continue;
    const current = counts.get(code);
    if (current) current.count += 1;
    else counts.set(code, { country: job.country_name || countryMeta(code)?.name || code, count: 1 });
  }
  const features: Feature<Point, CountryCount>[] = [];
  for (const [code, group] of counts) {
    const meta = countryMeta(code);
    if (!meta) continue;
    features.push({
      type: "Feature",
      geometry: { type: "Point", coordinates: [meta.longitude, meta.latitude] },
      properties: { country: group.country, countryCode: code, job_count: group.count },
    });
  }
  return { type: "FeatureCollection", features };
}

type DistrictProperties = Record<string, unknown> & { district_key?: string | null; district_label?: string };

function normalizeDistrictGeoJson(payload: FeatureCollection<Polygon | MultiPolygon, Record<string, unknown>>) {
  return {
    ...payload,
    features: payload.features.map((feature) => {
      const raw = String(feature.properties?.distrito2 || feature.properties?.distrito || "");
      return {
        ...feature,
        properties: { ...(feature.properties || {}), district_key: districtKey(raw), district_label: raw } as DistrictProperties,
      };
    }),
  };
}

function focusBbox(map: MapLibreMap, bbox: [number, number, number, number], maxZoom: number) {
  const [minLon, minLat, maxLon, maxLat] = bbox;
  const width = map.getContainer().clientWidth || 800;
  const leftPad = width > 720 ? Math.min(380, Math.round(width * 0.36)) : 40;
  map.fitBounds([[minLon, minLat], [maxLon, maxLat]], { padding: { top: 80, bottom: 80, left: leftPad, right: 60 }, maxZoom, duration: 500 });
}

function focusDepartment(map: MapLibreMap, key: string | null) {
  const meta = departmentMeta(key);
  if (meta) focusBbox(map, meta.bbox, 8.5);
}

function focusCountry(map: MapLibreMap, code: string | null) {
  const meta = countryMeta(code);
  if (meta) focusBbox(map, meta.bbox, 5.5);
}

export default function MapView(props: MapViewProps) {
  const { jobs, mode, radarCenter, radarRadiusKm, radarDistrictKey, selectedDistrictKey, selectedDepartmentKey = null, selectedCountryCode = null, onSelectJob, onSelectDistrict, onSelectDepartment, onSelectCountry, radarCounts, onPickRadarCenter, resetRevision = 0 } = props;
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const modeRef = useRef(mode);
  const prevModeRef = useRef(mode);
  const jobsRef = useRef(jobs);
  const radarDistrictKeyRef = useRef(radarDistrictKey);
  const selectedDistrictRef = useRef(selectedDistrictKey);
  const prevDistrictRef = useRef(selectedDistrictKey);
  const selectedDepartmentRef = useRef(selectedDepartmentKey);
  const prevDepartmentRef = useRef(selectedDepartmentKey);
  const selectedCountryRef = useRef(selectedCountryCode);
  const prevCountryRef = useRef(selectedCountryCode);
  const prevResetRevisionRef = useRef(resetRevision);
  const selectJobRef = useRef(onSelectJob);
  const selectDistrictRef = useRef(onSelectDistrict);
  const selectDepartmentRef = useRef(onSelectDepartment);
  const selectCountryRef = useRef(onSelectCountry);
  const pickCenterRef = useRef(onPickRadarCenter);
  const districtsReadyRef = useRef(false);
  const districtStateKeysRef = useRef(new Set<string>());
  const departmentsReadyRef = useRef(false);
  const departmentsLoadingRef = useRef(false);
  const departmentStateKeysRef = useRef(new Set<string>());
  const countriesReadyRef = useRef(false);
  const countriesLoadingRef = useRef(false);
  const countryStateCodesRef = useRef(new Set<string>());
  // MapLibre throws when WebGL2 is unavailable. Avoid creating a second context to probe it.
  const [webglAvailable, setWebglAvailable] = useState(true);
  const [mapReady, setMapReady] = useState(false);

  useEffect(() => { modeRef.current = mode; }, [mode]);
  useEffect(() => { selectJobRef.current = onSelectJob; selectDistrictRef.current = onSelectDistrict; selectDepartmentRef.current = onSelectDepartment; selectCountryRef.current = onSelectCountry; pickCenterRef.current = onPickRadarCenter; });
  useEffect(() => { jobsRef.current = jobs; }, [jobs]);
  useEffect(() => { radarDistrictKeyRef.current = radarDistrictKey; }, [radarDistrictKey]);
  useEffect(() => { selectedDistrictRef.current = selectedDistrictKey; }, [selectedDistrictKey]);
  useEffect(() => { selectedDepartmentRef.current = selectedDepartmentKey; }, [selectedDepartmentKey]);
  useEffect(() => { selectedCountryRef.current = selectedCountryCode; }, [selectedCountryCode]);

  function focusDistrict(map: MapLibreMap, key: string | null) {
    if (!key) return;
    const summary = districtCountFeatures(jobsRef.current).features.find((feature) => feature.properties?.districtKey === key);
    if (summary) map.easeTo({ center: summary.geometry.coordinates as [number, number], zoom: Math.max(map.getZoom(), 12) });
  }

  function syncDistrictState(map: MapLibreMap, currentJobs: Job[], selectedKey: string | null) {
    if (!districtsReadyRef.current) return;
    for (const key of districtStateKeysRef.current) {
      map.setFeatureState({ source: "districts", id: key }, { job_count: 0, selected: false });
    }
    const counts = new Map<string, number>();
    for (const job of currentJobs) {
      const key = districtKey(job.district);
      if (key) counts.set(key, (counts.get(key) || 0) + 1);
    }
    for (const [key, count] of counts) {
      map.setFeatureState({ source: "districts", id: key }, { job_count: count, selected: key === selectedKey });
    }
    if (selectedKey) map.setFeatureState({ source: "districts", id: selectedKey }, { selected: true, job_count: counts.get(selectedKey) || 0 });
    districtStateKeysRef.current = new Set([...counts.keys(), ...(selectedKey ? [selectedKey] : [])]);
  }

  function syncDepartmentState(map: MapLibreMap, currentJobs: Job[], selectedKey: string | null) {
    if (!departmentsReadyRef.current) return;
    for (const key of departmentStateKeysRef.current) {
      map.setFeatureState({ source: "departments", id: key }, { job_count: 0, selected: false });
    }
    const counts = new Map<string, number>();
    for (const job of currentJobs) {
      const key = job.department_key;
      if (key) counts.set(key, (counts.get(key) || 0) + 1);
    }
    for (const [key, count] of counts) {
      map.setFeatureState({ source: "departments", id: key }, { job_count: count, selected: key === selectedKey });
    }
    if (selectedKey) map.setFeatureState({ source: "departments", id: selectedKey }, { selected: true, job_count: counts.get(selectedKey) || 0 });
    departmentStateKeysRef.current = new Set([...counts.keys(), ...(selectedKey ? [selectedKey] : [])]);
  }

  function syncCountryState(map: MapLibreMap, currentJobs: Job[], selectedCode: string | null) {
    if (!countriesReadyRef.current) return;
    for (const code of countryStateCodesRef.current) {
      map.setFeatureState({ source: "countries", id: code }, { job_count: 0, selected: false });
    }
    const counts = new Map<string, number>();
    for (const job of currentJobs) {
      const code = job.country_code?.toUpperCase();
      if (code && code !== "WW") counts.set(code, (counts.get(code) || 0) + 1);
    }
    for (const [code, count] of counts) {
      map.setFeatureState({ source: "countries", id: code }, { job_count: count, selected: code === selectedCode });
    }
    if (selectedCode && selectedCode !== "WW") {
      map.setFeatureState({ source: "countries", id: selectedCode }, { selected: true, job_count: counts.get(selectedCode) || 0 });
    }
    countryStateCodesRef.current = new Set([...counts.keys(), ...(selectedCode && selectedCode !== "WW" ? [selectedCode] : [])]);
  }

  const ensureDepartmentsLoadedRef = useRef<(map: MapLibreMap) => void>(() => undefined);
  ensureDepartmentsLoadedRef.current = (map: MapLibreMap) => {
    if (departmentsReadyRef.current || departmentsLoadingRef.current) return;
    departmentsLoadingRef.current = true;
    loadDepartmentGeoJson()
      .then((payload) => {
        if (mapRef.current !== map) return;
        const source = map.getSource("departments") as maplibregl.GeoJSONSource | undefined;
        if (!source) return;
        source.setData(payload);
        departmentsReadyRef.current = true;
        setModeVisibility(map, modeRef.current, Boolean(radarDistrictKeyRef.current));
        syncDepartmentState(map, jobsRef.current, selectedDepartmentRef.current);
        map.once("idle", () => syncDepartmentState(map, jobsRef.current, selectedDepartmentRef.current));
      })
      .catch(() => { departmentsLoadingRef.current = false; });
  };

  const ensureCountriesLoadedRef = useRef<(map: MapLibreMap) => void>(() => undefined);
  ensureCountriesLoadedRef.current = (map: MapLibreMap) => {
    if (countriesReadyRef.current || countriesLoadingRef.current) return;
    countriesLoadingRef.current = true;
    loadWorldGeoJson()
      .then((payload) => {
        if (mapRef.current !== map) return;
        const source = map.getSource("countries") as maplibregl.GeoJSONSource | undefined;
        if (!source) return;
        source.setData(payload);
        countriesReadyRef.current = true;
        setModeVisibility(map, modeRef.current, Boolean(radarDistrictKeyRef.current));
        syncCountryState(map, jobsRef.current, selectedCountryRef.current);
        map.once("idle", () => syncCountryState(map, jobsRef.current, selectedCountryRef.current));
      })
      .catch(() => { countriesLoadingRef.current = false; });
  };

  function setModeVisibility(map: MapLibreMap, nextMode: MapMode, radarActive = Boolean(radarDistrictKeyRef.current)) {
    const showDistricts = nextMode === "heatmap" || nextMode === "radar";
    const showDepartments = nextMode === "departments";
    const showWorld = nextMode === "world";
    const showJobLayers = nextMode === "jobs";
    for (const layer of ["district-fill", "district-labels"]) {
      if (map.getLayer(layer)) map.setLayoutProperty(layer, "visibility", showDistricts ? "visible" : "none");
    }
    if (map.getLayer("district-outline")) map.setLayoutProperty("district-outline", "visibility", showDistricts || (nextMode === "jobs" && Boolean(selectedDistrictRef.current)) ? "visible" : "none");
    for (const layer of ["department-fill", "department-outline", "department-labels"]) {
      if (map.getLayer(layer)) map.setLayoutProperty(layer, "visibility", showDepartments ? "visible" : "none");
    }
    for (const layer of ["country-fill", "country-outline", "country-labels"]) {
      if (map.getLayer(layer)) map.setLayoutProperty(layer, "visibility", showWorld ? "visible" : "none");
    }
    for (const layer of ["clusters", "cluster-count", "job-points"]) {
      if (map.getLayer(layer)) map.setLayoutProperty(layer, "visibility", showJobLayers ? "visible" : "none");
    }
    for (const layer of ["radar-fill", "radar-lines", "radar-labels"]) {
      if (map.getLayer(layer)) map.setLayoutProperty(layer, "visibility", nextMode === "radar" && radarActive ? "visible" : "none");
    }
  }

  useEffect(() => {
    if (!webglAvailable || !containerRef.current) return;
    const districts = loadDistrictGeoJson().then(normalizeDistrictGeoJson).catch(() => null);
    maplibregl.setWorkerUrl(`${window.location.origin}/maplibre/maplibre-gl-worker.mjs`); // ver scripts/copy-maplibre-worker.mjs
    let map: MapLibreMap;
    const cachedStyle = readCachedMapStyle();
    let usedCachedStyle = Boolean(cachedStyle);
    if (!cachedStyle || !cachedStyle.fresh) void refreshCachedMapStyle();
    try {
      const startCenter = modeRef.current === "world" ? WORLD_CENTER : modeRef.current === "departments" ? PERU_CENTER : INITIAL_CENTER;
      const startZoom = modeRef.current === "world" ? WORLD_ZOOM : modeRef.current === "departments" ? PERU_ZOOM : INITIAL_ZOOM;
      map = new maplibregl.Map({ container: containerRef.current, style: cachedStyle ? cachedStyle.style : MAP_STYLE_URL, center: startCenter, zoom: startZoom, minZoom: 1.2, maxZoom: 17, fadeDuration: 0, renderWorldCopies: false, maxTileCacheSize: 60, pixelRatio: Math.min(window.devicePixelRatio || 1, 2), attributionControl: false });
    } catch {
      setWebglAvailable(false);
      return;
    }
    mapRef.current = map;
    let loaded = false;
    const canvas = map.getCanvas();
    if (isSoftwareWebGL(canvas)) {
      map.remove();
      mapRef.current = null;
      setWebglAvailable(false);
      return;
    }
    const handleContextLost = (event: Event) => {
      event.preventDefault();
      setWebglAvailable(false);
    };
    canvas.addEventListener("webglcontextlost", handleContextLost);
    map.on("error", () => {
      if (!loaded && usedCachedStyle) {
        usedCachedStyle = false;
        try { localStorage.removeItem(MAP_STYLE_CACHE_KEY); } catch { /* Storage is optional. */ }
        map.setStyle(MAP_STYLE_URL);
        return;
      }
      if (!loaded) setWebglAvailable(false);
    });

    // Local overlays only need the style, not the last remote basemap tile.
    map.once("style.load", () => {
      loaded = true;
      map.addSource("districts", { type: "geojson", data: { type: "FeatureCollection", features: [] }, promoteId: "district_key", tolerance: 0.5, buffer: 32 });
      map.addLayer({
        id: "district-fill",
        type: "fill",
        source: "districts",
        paint: {
          "fill-color": ["interpolate", ["linear"], ["coalesce", ["feature-state", "job_count"], 0], 0, "#080808", 1, "#171717", 3, "#303030", 8, "#555555", 15, "#878787", 30, "#c8c8c8"],
          "fill-opacity": ["case", ["boolean", ["feature-state", "selected"], false], 0.86, 0.62],
        },
      });
      map.addLayer({
        id: "district-outline",
        type: "line",
        source: "districts",
        paint: {
          "line-color": ["case", ["boolean", ["feature-state", "selected"], false], "#f4f4f4", "#737373"],
          "line-width": ["case", ["boolean", ["feature-state", "selected"], false], 3.2, 0.8],
          "line-opacity": ["case", ["boolean", ["feature-state", "selected"], false], 1, 0.62],
        },
      });
      map.addSource("district-counts", { type: "geojson", data: districtCountFeatures(jobsRef.current) });
      map.addLayer({
        id: "district-labels",
        type: "symbol",
        source: "district-counts",
        // Collision-free labels keep the map legible; the district selector exposes every count.
        minzoom: 10.5,
        layout: { "text-field": ["concat", ["get", "district"], " · ", ["to-string", ["get", "job_count"]]], "text-size": 11, "text-font": ["Noto Sans Regular"], "text-anchor": "center", "text-allow-overlap": false, "text-ignore-placement": false },
        paint: { "text-color": "#bdbdbd", "text-halo-color": "#050505", "text-halo-width": 1.2 },
      });
      districts.then(async (payload) => {
        if (!payload || mapRef.current !== map) return;
        await (map.getSource("districts") as maplibregl.GeoJSONSource).setData(payload);
        if (mapRef.current !== map) return;
        districtsReadyRef.current = true;
        syncDistrictState(map, jobsRef.current, selectedDistrictRef.current);
      }).catch(() => { if (mapRef.current === map) setWebglAvailable(false); });
      map.addSource("departments", { type: "geojson", data: { type: "FeatureCollection", features: [] }, promoteId: "department_key", tolerance: 0.5, buffer: 32 });
      map.addLayer({
        id: "department-fill",
        type: "fill",
        source: "departments",
        layout: { visibility: "none" },
        paint: {
          "fill-color": ["interpolate", ["linear"], ["coalesce", ["feature-state", "job_count"], 0], 0, "#080808", 1, "#242424", 3, "#3c3c3c", 10, "#626262", 25, "#909090", 60, "#c8c8c8"],
          "fill-opacity": ["case", ["boolean", ["feature-state", "selected"], false], 0.86, 0.68],
        },
      });
      map.addLayer({
        id: "department-outline",
        type: "line",
        source: "departments",
        layout: { visibility: "none" },
        paint: {
          "line-color": ["case", ["boolean", ["feature-state", "selected"], false], "#f4f4f4", "#737373"],
          "line-width": ["case", ["boolean", ["feature-state", "selected"], false], 3.2, 0.9],
          "line-opacity": ["case", ["boolean", ["feature-state", "selected"], false], 1, 0.65],
        },
      });
      map.addSource("department-counts", { type: "geojson", data: departmentCountFeatures(jobsRef.current) });
      map.addLayer({
        id: "department-labels",
        type: "symbol",
        source: "department-counts",
        minzoom: 4.2,
        layout: { visibility: "none", "text-field": ["concat", ["get", "department"], " · ", ["to-string", ["get", "job_count"]]], "text-size": 11, "text-font": ["Noto Sans Regular"], "text-anchor": "center", "text-allow-overlap": false, "text-ignore-placement": false },
        paint: { "text-color": "#bdbdbd", "text-halo-color": "#050505", "text-halo-width": 1.2 },
      });
      map.addSource("countries", { type: "geojson", data: { type: "FeatureCollection", features: [] }, promoteId: "country_code", tolerance: 0.5, buffer: 32 });
      map.addLayer({
        id: "country-fill",
        type: "fill",
        source: "countries",
        layout: { visibility: "none" },
        paint: {
          "fill-color": ["interpolate", ["linear"], ["coalesce", ["feature-state", "job_count"], 0], 0, "#080808", 1, "#242424", 3, "#3c3c3c", 10, "#626262", 25, "#909090", 60, "#c8c8c8"],
          "fill-opacity": ["case", ["boolean", ["feature-state", "selected"], false], 0.86, 0.68],
        },
      });
      map.addLayer({
        id: "country-outline",
        type: "line",
        source: "countries",
        layout: { visibility: "none" },
        paint: {
          "line-color": ["case", ["boolean", ["feature-state", "selected"], false], "#f4f4f4", "#666666"],
          "line-width": ["case", ["boolean", ["feature-state", "selected"], false], 2.8, 0.7],
          "line-opacity": ["case", ["boolean", ["feature-state", "selected"], false], 1, 0.6],
        },
      });
      map.addSource("country-counts", { type: "geojson", data: countryCountFeatures(jobsRef.current) });
      map.addLayer({
        id: "country-labels",
        type: "symbol",
        source: "country-counts",
        minzoom: 1.4,
        layout: { visibility: "none", "text-field": ["concat", ["get", "country"], " · ", ["to-string", ["get", "job_count"]]], "text-size": 11, "text-font": ["Noto Sans Regular"], "text-anchor": "center", "text-allow-overlap": false, "text-ignore-placement": false },
        paint: { "text-color": "#bdbdbd", "text-halo-color": "#050505", "text-halo-width": 1.2 },
      });
      if (modeRef.current === "departments") ensureDepartmentsLoadedRef.current(map);
      if (modeRef.current === "world") ensureCountriesLoadedRef.current(map);
      map.addSource("jobs", { type: "geojson", data: pointFeatures(jobsRef.current), cluster: true, clusterMaxZoom: 13, clusterRadius: 48 });
      map.addLayer({ id: "clusters", type: "circle", source: "jobs", filter: ["has", "point_count"], paint: { "circle-color": ["step", ["get", "point_count"], "#5d5d5d", 10, "#8c8c8c", 30, "#d7d7d7"], "circle-radius": ["step", ["get", "point_count"], 20, 10, 25, 30, 31], "circle-stroke-color": "#eeeeee", "circle-stroke-width": 1.5, "circle-opacity": 0.9 } });
      map.addLayer({ id: "cluster-count", type: "symbol", source: "jobs", filter: ["has", "point_count"], layout: { "text-field": "{point_count_abbreviated}", "text-size": 12 }, paint: { "text-color": "#ffffff" } });
      map.addLayer({ id: "job-points", type: "circle", source: "jobs", filter: ["!", ["has", "point_count"]], paint: { "circle-color": "#f0f0f0", "circle-radius": 6, "circle-stroke-color": "#ffffff", "circle-stroke-width": 1.5, "circle-opacity": 0.95 } });
      map.addSource("radar-rings", { type: "geojson", data: radarFeatures(radarCenter, radarRadiusKm) });
      map.addLayer({ id: "radar-fill", type: "fill", source: "radar-rings", paint: { "fill-color": "#d5d5d5", "fill-opacity": ["case", ["boolean", ["get", "active"], false], 0.08, 0.008] } });
      map.addLayer({ id: "radar-lines", type: "line", source: "radar-rings", paint: { "line-color": ["case", ["boolean", ["get", "active"], false], "#ffffff", "#858585"], "line-width": ["case", ["boolean", ["get", "active"], false], 2.4, 1], "line-opacity": ["case", ["boolean", ["get", "active"], false], 0.98, 0.72], "line-dasharray": [2, 2] } });
      map.addSource("radar-labels", { type: "geojson", data: radarLabelFeatures(radarCenter, radarCounts, radarRadiusKm) });
      map.addLayer({ id: "radar-labels", type: "symbol", source: "radar-labels", layout: { "text-field": ["get", "label"], "text-size": 11, "text-font": ["Noto Sans Regular"], "text-anchor": "bottom", "text-offset": [0, -0.3], "text-allow-overlap": false, "text-ignore-placement": false }, paint: { "text-color": ["case", ["boolean", ["get", "active"], false], "#ffffff", "#9a9a9a"], "text-halo-color": "#050505", "text-halo-width": 1.4 } });
      setModeVisibility(map, modeRef.current, Boolean(radarDistrictKeyRef.current));
      setMapReady(true);
      map.once("idle", () => setModeVisibility(map, modeRef.current, Boolean(radarDistrictKeyRef.current)));
    });

    map.on("click", "clusters", async (event: MapMouseEvent) => {
      const feature = map.queryRenderedFeatures(event.point, { layers: ["clusters"] })[0];
      if (!feature) return;
      const source = map.getSource("jobs") as maplibregl.GeoJSONSource;
      const zoom = await source.getClusterExpansionZoom(feature.properties?.cluster_id);
      map.easeTo({ center: (feature.geometry as Point).coordinates as [number, number], zoom });
    });
    map.on("click", "job-points", (event) => {
      const feature = map.queryRenderedFeatures(event.point, { layers: ["job-points"] })[0];
      if (feature?.properties?.id) selectJobRef.current(String(feature.properties.id));
    });
    map.on("click", "district-fill", (event) => {
      if (modeRef.current === "radar" && pickCenterRef.current) return;
      const feature = map.queryRenderedFeatures(event.point, { layers: ["district-fill"] })[0];
      if (feature?.properties?.district_key) selectDistrictRef.current(String(feature.properties.district_key));
    });
    map.on("click", "district-labels", (event) => {
      if (modeRef.current === "radar" && pickCenterRef.current) return;
      const feature = map.queryRenderedFeatures(event.point, { layers: ["district-labels"] })[0];
      if (feature?.properties?.districtKey) selectDistrictRef.current(String(feature.properties.districtKey));
    });
    map.on("click", "department-fill", (event) => {
      const feature = map.queryRenderedFeatures(event.point, { layers: ["department-fill"] })[0];
      if (feature?.properties?.department_key) selectDepartmentRef.current?.(String(feature.properties.department_key));
    });
    map.on("click", "department-labels", (event) => {
      const feature = map.queryRenderedFeatures(event.point, { layers: ["department-labels"] })[0];
      if (feature?.properties?.departmentKey) selectDepartmentRef.current?.(String(feature.properties.departmentKey));
    });
    map.on("click", "country-fill", (event) => {
      const feature = map.queryRenderedFeatures(event.point, { layers: ["country-fill"] })[0];
      if (feature?.properties?.country_code) selectCountryRef.current?.(String(feature.properties.country_code));
    });
    map.on("click", "country-labels", (event) => {
      const feature = map.queryRenderedFeatures(event.point, { layers: ["country-labels"] })[0];
      if (feature?.properties?.countryCode) selectCountryRef.current?.(String(feature.properties.countryCode));
    });
    map.on("click", (event: MapMouseEvent) => {
      if (modeRef.current !== "radar" || !pickCenterRef.current) return;
      if (map.queryRenderedFeatures(event.point, { layers: ["clusters", "job-points"] }).length) return;
      pickCenterRef.current({ longitude: event.lngLat.lng, latitude: event.lngLat.lat });
    });
    for (const layer of ["clusters", "job-points", "district-fill", "district-labels", "department-fill", "department-labels", "country-fill", "country-labels"]) {
      map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
      map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
    }
    return () => {
      canvas.removeEventListener("webglcontextlost", handleContextLost);
      map.remove();
      mapRef.current = null;
    };
    // The map is created once; data and display state are synchronized below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [webglAvailable]);

  useEffect(() => {
    const map = mapRef.current;
    // Do not gate on map.isStyleLoaded(): it turns false while panning/zooming loads tiles,
    // which would drop job updates when switching into Perú or Mundo during easeTo.
    if (!map || !map.getSource("jobs")) return;
    (map.getSource("jobs") as maplibregl.GeoJSONSource | undefined)?.setData(pointFeatures(jobs));
    (map.getSource("district-counts") as maplibregl.GeoJSONSource | undefined)?.setData(districtCountFeatures(jobs));
    (map.getSource("department-counts") as maplibregl.GeoJSONSource | undefined)?.setData(departmentCountFeatures(jobs));
    (map.getSource("country-counts") as maplibregl.GeoJSONSource | undefined)?.setData(countryCountFeatures(jobs));
    syncDistrictState(map, jobs, selectedDistrictRef.current);
    syncDepartmentState(map, jobs, selectedDepartmentRef.current);
    syncCountryState(map, jobs, selectedCountryRef.current);
    setModeVisibility(map, modeRef.current, Boolean(radarDistrictKeyRef.current));
  }, [jobs, mapReady]);

  useEffect(() => {
    const prevMode = prevModeRef.current;
    prevModeRef.current = mode;
    const map = mapRef.current;
    if (!map) return;
    const applyMode = () => {
      if (!map.getSource("jobs")) return;
      if (mode === "departments") ensureDepartmentsLoadedRef.current(map);
      if (mode === "world") ensureCountriesLoadedRef.current(map);
      setModeVisibility(map, mode, Boolean(radarDistrictKey));
      if (mode === "departments") syncDepartmentState(map, jobsRef.current, selectedDepartmentRef.current);
      else if (mode === "world") syncCountryState(map, jobsRef.current, selectedCountryRef.current);
      if (mode === "departments" && prevMode !== "departments") {
        if (selectedDepartmentRef.current) focusDepartment(map, selectedDepartmentRef.current);
        else map.easeTo({ center: PERU_CENTER, zoom: PERU_ZOOM });
      } else if (mode === "world" && prevMode !== "world") {
        if (selectedCountryRef.current) focusCountry(map, selectedCountryRef.current);
        else map.easeTo({ center: WORLD_CENTER, zoom: WORLD_ZOOM });
      } else if ((prevMode === "departments" || prevMode === "world") && mode !== "departments" && mode !== "world") {
        map.easeTo({ center: INITIAL_CENTER, zoom: INITIAL_ZOOM });
      }
    };
    const reapplyWhenIdle = () => {
      setModeVisibility(map, modeRef.current, Boolean(radarDistrictKeyRef.current));
      if (modeRef.current === "departments") syncDepartmentState(map, jobsRef.current, selectedDepartmentRef.current);
      else if (modeRef.current === "world") syncCountryState(map, jobsRef.current, selectedCountryRef.current);
    };
    if (map.getSource("jobs")) {
      applyMode();
      map.once("idle", reapplyWhenIdle);
    }
    else map.once("style.load", applyMode);
    return () => { map.off("style.load", applyMode); map.off("idle", reapplyWhenIdle); };
  }, [mode, radarDistrictKey]);

  useEffect(() => {
    const prevDistrict = prevDistrictRef.current;
    prevDistrictRef.current = selectedDistrictKey;
    const map = mapRef.current;
    if (!map || !map.getSource("jobs")) return;
    syncDistrictState(map, jobsRef.current, selectedDistrictKey);
    setModeVisibility(map, modeRef.current, Boolean(radarDistrictKeyRef.current));
    if (modeRef.current === "departments" || modeRef.current === "world") return;
    if (selectedDistrictKey) focusDistrict(map, selectedDistrictKey);
    else if (prevDistrict && modeRef.current !== "radar") map.easeTo({ center: INITIAL_CENTER, zoom: INITIAL_ZOOM });
  }, [selectedDistrictKey]);

  useEffect(() => {
    const prevDep = prevDepartmentRef.current;
    prevDepartmentRef.current = selectedDepartmentKey;
    const map = mapRef.current;
    if (!map || !map.getSource("jobs")) return;
    syncDepartmentState(map, jobsRef.current, selectedDepartmentKey);
    if (modeRef.current !== "departments") return;
    if (selectedDepartmentKey) focusDepartment(map, selectedDepartmentKey);
    else if (prevDep) map.easeTo({ center: PERU_CENTER, zoom: PERU_ZOOM });
  }, [selectedDepartmentKey]);

  useEffect(() => {
    const prevCountry = prevCountryRef.current;
    prevCountryRef.current = selectedCountryCode;
    const map = mapRef.current;
    if (!map || !map.getSource("jobs")) return;
    syncCountryState(map, jobsRef.current, selectedCountryCode);
    if (modeRef.current !== "world") return;
    if (selectedCountryCode && selectedCountryCode !== "WW") focusCountry(map, selectedCountryCode);
    else if (prevCountry) map.easeTo({ center: WORLD_CENTER, zoom: WORLD_ZOOM });
  }, [selectedCountryCode]);

  useEffect(() => {
    if (resetRevision === prevResetRevisionRef.current) return;
    prevResetRevisionRef.current = resetRevision;
    const map = mapRef.current;
    if (!map || !map.getSource("jobs")) return;
    if (modeRef.current === "world") map.easeTo({ center: WORLD_CENTER, zoom: WORLD_ZOOM });
    else if (modeRef.current === "departments") map.easeTo({ center: PERU_CENTER, zoom: PERU_ZOOM });
    else map.easeTo({ center: INITIAL_CENTER, zoom: INITIAL_ZOOM });
  }, [resetRevision]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const syncRadarState = () => {
      const source = map.getSource("radar-rings") as maplibregl.GeoJSONSource | undefined;
      if (!source) return;
      source.setData(radarFeatures(radarCenter, radarRadiusKm));
      (map.getSource("radar-labels") as maplibregl.GeoJSONSource | undefined)?.setData(radarLabelFeatures(radarCenter, radarCounts, radarRadiusKm));
      setModeVisibility(map, mode, Boolean(radarDistrictKey));
      map.triggerRepaint();
    };
    if (map.getSource("radar-rings")) {
      syncRadarState();
      map.once("idle", syncRadarState);
    } else {
      map.once("style.load", syncRadarState);
    }
    return () => {
      map.off("style.load", syncRadarState);
      map.off("idle", syncRadarState);
    };
  }, [mode, radarCenter, radarRadiusKm, radarDistrictKey, radarCounts, mapReady]);

  if (webglAvailable === false) return <LeafletMapView {...props} />;
  return <div ref={containerRef} className="map-canvas" aria-label="Mapa de ofertas laborales de Lima" />;
}
