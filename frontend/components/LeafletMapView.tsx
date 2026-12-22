"use client";

import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import type { FeatureCollection, MultiPolygon, Polygon } from "geojson";
import { loadDistrictGeoJson, districtKey } from "../lib/districts";
import { countryMeta, departmentMeta, loadDepartmentGeoJson, loadWorldGeoJson } from "../lib/geo";
import type { Job } from "../types";
import type { MapViewProps } from "./MapView";

const INITIAL_CENTER: L.LatLngExpression = [-12.046, -77.043];
const INITIAL_ZOOM = 10.7;
const PERU_CENTER: L.LatLngExpression = [-9.2, -75.5];
const PERU_ZOOM = 5.5;
const WORLD_CENTER: L.LatLngExpression = [15.0, -20.0];
const WORLD_ZOOM = 2.3;
const DARK_RASTER_TILES = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}";
const DISTRICT_COLORS = ["#111111", "#202020", "#363636", "#555555", "#858585", "#c8c8c8"];

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[ch] || ch));
}

type CountLabel = { label: string; count: number; latitude: number; longitude: number };

function addCountLabels(map: L.Map, items: CountLabel[]) {
  const placed: L.Point[] = [];
  for (const item of [...items].sort((a, b) => b.count - a.count)) {
    const pt = map.latLngToLayerPoint([item.latitude, item.longitude]);
    if (placed.some((other) => Math.abs(other.x - pt.x) < 92 && Math.abs(other.y - pt.y) < 20)) continue;
    placed.push(pt);
    L.marker([item.latitude, item.longitude], {
      interactive: false,
      keyboard: false,
      icon: L.divIcon({
        className: "leaflet-count-label",
        html: `<span>${escapeHtml(item.label)} · ${item.count}</span>`,
        iconSize: [0, 0],
      }),
    }).addTo(map);
  }
}

function districtLabelItems(jobs: Job[]): CountLabel[] {
  const groups = new Map<string, CountLabel>();
  for (const job of jobs) {
    const key = districtKey(job.district);
    if (!key || job.latitude === null || job.longitude === null) continue;
    const current = groups.get(key);
    if (current) {
      current.count += 1;
      current.latitude = (current.latitude * (current.count - 1) + job.latitude) / current.count;
      current.longitude = (current.longitude * (current.count - 1) + job.longitude) / current.count;
    } else {
      groups.set(key, { label: job.district as string, count: 1, latitude: job.latitude, longitude: job.longitude });
    }
  }
  return [...groups.values()];
}

function colorForCount(count: number, max: number) {
  if (!count || !max) return DISTRICT_COLORS[0];
  return DISTRICT_COLORS[Math.min(DISTRICT_COLORS.length - 1, Math.ceil((count / max) * (DISTRICT_COLORS.length - 1)))];
}

function jobsByDistrict(jobs: Job[]) {
  const counts = new Map<string, number>();
  for (const job of jobs) {
    const key = districtKey(job.district);
    if (key) counts.set(key, (counts.get(key) || 0) + 1);
  }
  return counts;
}

function jobsByDepartment(jobs: Job[]) {
  const counts = new Map<string, number>();
  for (const job of jobs) {
    const key = job.department_key;
    if (key) counts.set(key, (counts.get(key) || 0) + 1);
  }
  return counts;
}

function jobsByCountry(jobs: Job[]) {
  const counts = new Map<string, number>();
  for (const job of jobs) {
    const code = job.country_code?.toUpperCase();
    if (code && code !== "WW") counts.set(code, (counts.get(code) || 0) + 1);
  }
  return counts;
}

export default function LeafletMapView({ jobs, mode, radarCenter, radarRadiusKm, radarDistrictKey, selectedDistrictKey, selectedDepartmentKey = null, selectedCountryCode = null, onSelectJob, onSelectDistrict, onSelectDepartment, onSelectCountry, resetRevision = 0 }: MapViewProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const districtsRef = useRef<FeatureCollection<Polygon | MultiPolygon, Record<string, unknown>> | null>(null);
  const departmentsRef = useRef<FeatureCollection<Polygon | MultiPolygon, { department_key: string; department_label: string }> | null>(null);
  const countriesRef = useRef<FeatureCollection<Polygon | MultiPolygon, { country_code: string; country_label: string }> | null>(null);
  const prevModeRef = useRef(mode);
  const prevDistrictRef = useRef(selectedDistrictKey);
  const prevDepartmentRef = useRef(selectedDepartmentKey);
  const prevCountryRef = useRef(selectedCountryCode);
  const prevResetRevisionRef = useRef(resetRevision);
  const [geoVersion, setGeoVersion] = useState(0);

  useEffect(() => {
    if (!containerRef.current) return;
    const map = L.map(containerRef.current, { minZoom: 1, maxZoom: 17, zoomControl: false, attributionControl: false, preferCanvas: true }).setView(INITIAL_CENTER, INITIAL_ZOOM);
    L.tileLayer(DARK_RASTER_TILES, { maxZoom: 17, maxNativeZoom: 16 }).addTo(map);
    const onZoom = () => setGeoVersion((v) => v + 1);
    map.on("zoomend", onZoom);
    mapRef.current = map;
    loadDistrictGeoJson()
      .then((payload) => { districtsRef.current = payload; setGeoVersion((v) => v + 1); })
      .catch(() => undefined);
    return () => { map.off("zoomend", onZoom); map.remove(); mapRef.current = null; };
  }, []);

  useEffect(() => {
    if (mode === "departments" && !departmentsRef.current) {
      loadDepartmentGeoJson().then((payload) => { departmentsRef.current = payload; setGeoVersion((v) => v + 1); }).catch(() => undefined);
    } else if (mode === "world" && !countriesRef.current) {
      loadWorldGeoJson().then((payload) => { countriesRef.current = payload; setGeoVersion((v) => v + 1); }).catch(() => undefined);
    }
  }, [mode]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    // Keep Leaflet's shared canvas and dark raster basemap alive across offer updates.
    map.eachLayer((layer) => { if (!(layer instanceof L.Renderer) && !(layer instanceof L.TileLayer)) map.removeLayer(layer); });
    const prevMode = prevModeRef.current;
    prevModeRef.current = mode;

    if (mode === "departments") {
      const counts = jobsByDepartment(jobs);
      const maxCount = Math.max(0, ...Array.from(counts.values()));
      if (departmentsRef.current) {
        L.geoJSON(departmentsRef.current, {
          interactive: true,
          style: (feature) => {
            const key = feature?.properties?.department_key || null;
            const selected = key !== null && key === selectedDepartmentKey;
            return { color: selected ? "#f4f4f4" : "#737373", weight: selected ? 3.2 : 0.9, fillColor: colorForCount(key ? counts.get(key) || 0 : 0, maxCount), fillOpacity: selected ? 0.86 : 0.62 };
          },
          onEachFeature: (feature, layer) => {
            const key = feature.properties?.department_key;
            const label = feature.properties?.department_label || "";
            const count = key ? counts.get(key) || 0 : 0;
            if (count) layer.bindTooltip(`${label} · ${count}`, { sticky: true, className: "district-tooltip" });
            if (key) layer.on("click", () => onSelectDepartment?.(key));
          },
        }).addTo(map);
      }
      const prevDep = prevDepartmentRef.current;
      prevDepartmentRef.current = selectedDepartmentKey;
      addCountLabels(
        map,
        [...counts.entries()].flatMap(([key, count]) => {
          const meta = departmentMeta(key);
          return meta ? [{ label: meta.name, count, latitude: meta.latitude, longitude: meta.longitude }] : [];
        }),
      );
      if (selectedDepartmentKey) {
        const meta = departmentMeta(selectedDepartmentKey);
        if (meta) map.fitBounds([[meta.bbox[1], meta.bbox[0]], [meta.bbox[3], meta.bbox[2]]], { maxZoom: 8 });
      } else if (prevMode !== "departments" || prevDep) {
        map.setView(PERU_CENTER, PERU_ZOOM, { animate: true, duration: 0.5 });
      }
      return;
    }

    if (mode === "world") {
      const counts = jobsByCountry(jobs);
      const maxCount = Math.max(0, ...Array.from(counts.values()));
      if (countriesRef.current) {
        L.geoJSON(countriesRef.current, {
          interactive: true,
          style: (feature) => {
            const code = feature?.properties?.country_code || null;
            const selected = code !== null && code === selectedCountryCode;
            return { color: selected ? "#f4f4f4" : "#666666", weight: selected ? 2.8 : 0.7, fillColor: colorForCount(code ? counts.get(code) || 0 : 0, maxCount), fillOpacity: selected ? 0.86 : 0.62 };
          },
          onEachFeature: (feature, layer) => {
            const code = feature.properties?.country_code;
            const label = feature.properties?.country_label || "";
            const count = code ? counts.get(code) || 0 : 0;
            if (count) layer.bindTooltip(`${label} · ${count}`, { sticky: true, className: "district-tooltip" });
            if (code) layer.on("click", () => onSelectCountry?.(code));
          },
        }).addTo(map);
      }
      const prevCountry = prevCountryRef.current;
      prevCountryRef.current = selectedCountryCode;
      addCountLabels(
        map,
        [...counts.entries()].flatMap(([code, count]) => {
          const meta = countryMeta(code);
          return meta ? [{ label: meta.name, count, latitude: meta.latitude, longitude: meta.longitude }] : [];
        }),
      );
      if (selectedCountryCode && selectedCountryCode !== "WW") {
        const meta = countryMeta(selectedCountryCode);
        if (meta) map.fitBounds([[meta.bbox[1], meta.bbox[0]], [meta.bbox[3], meta.bbox[2]]], { maxZoom: 5 });
      } else if (prevMode !== "world" || prevCountry) {
        map.setView(WORLD_CENTER, WORLD_ZOOM, { animate: true, duration: 0.5 });
      }
      return;
    }

    const counts = jobsByDistrict(jobs);
    const maxCount = Math.max(0, ...Array.from(counts.values()));

    if (districtsRef.current) {
      const interactive = mode === "heatmap";
      L.geoJSON(districtsRef.current, {
        interactive,
        style: (feature) => {
          if (!interactive) return { color: "#555555", weight: 0.8, fill: false };
          const raw = String(feature?.properties?.distrito2 || feature?.properties?.distrito || "");
          const key = districtKey(raw);
          const selected = key !== null && key === selectedDistrictKey;
          return { color: selected ? "#f4f4f4" : "#737373", weight: selected ? 3.2 : 0.8, fillColor: colorForCount(key ? counts.get(key) || 0 : 0, maxCount), fillOpacity: selected ? 0.86 : 0.62 };
        },
        onEachFeature: (feature, layer) => {
          if (!interactive) return;
          const raw = String(feature.properties?.distrito2 || feature.properties?.distrito || "");
          const key = districtKey(raw);
          const count = key ? counts.get(key) || 0 : 0;
          if (count) layer.bindTooltip(`${raw} · ${count}`, { sticky: true, className: "district-tooltip" });
          if (key) layer.on("click", () => onSelectDistrict(key));
        },
      }).addTo(map);
      if (interactive) addCountLabels(map, districtLabelItems(jobs));
    }

    if (mode === "jobs") {
      for (const job of jobs) {
        if (job.latitude === null || job.longitude === null) continue;
        const marker = L.circleMarker([job.latitude, job.longitude], { radius: 7, color: "#ffffff", weight: 2, fillColor: "#eeeeee", fillOpacity: 0.95 });
        marker.bindTooltip(job.title || "Oferta laboral");
        marker.on("click", () => onSelectJob(job.id));
        marker.addTo(map);
      }
    }

    if (mode === "radar" && radarDistrictKey) {
      for (const radius of [2, 5, 10]) L.circle([radarCenter.latitude, radarCenter.longitude], { radius: radius * 1000, color: "#858585", weight: radius === radarRadiusKm ? 3 : 1.2, opacity: radius === radarRadiusKm ? 0.95 : 0.45, dashArray: "5 5", fillColor: "#d5d5d5", fillOpacity: radius === radarRadiusKm ? 0.08 : 0.02 }).addTo(map);
      L.circleMarker([radarCenter.latitude, radarCenter.longitude], { radius: 15, color: "#bdbdbd", weight: 1, fillColor: "#d5d5d5", fillOpacity: 0.18 }).addTo(map);
      L.circleMarker([radarCenter.latitude, radarCenter.longitude], { radius: 6, color: "#ffffff", weight: 2, fillColor: "#eeeeee", fillOpacity: 1 }).addTo(map);
      map.setView([radarCenter.latitude, radarCenter.longitude], 13, { animate: true, duration: 0.7 });
    }
    const prevDistrict = prevDistrictRef.current;
    prevDistrictRef.current = selectedDistrictKey;
    if (selectedDistrictKey) {
      const selected = jobs.find((job) => districtKey(job.district) === selectedDistrictKey && job.latitude !== null && job.longitude !== null);
      if (selected) map.setView([selected.latitude as number, selected.longitude as number], Math.max(map.getZoom(), 12));
    } else if ((prevDistrict || prevMode === "departments" || prevMode === "world") && mode !== "radar") {
      map.setView(INITIAL_CENTER, INITIAL_ZOOM, { animate: true, duration: 0.7 });
    }
  }, [jobs, mode, radarCenter, radarRadiusKm, radarDistrictKey, selectedDistrictKey, selectedDepartmentKey, selectedCountryCode, onSelectDistrict, onSelectDepartment, onSelectCountry, onSelectJob, geoVersion]);

  useEffect(() => {
    if (resetRevision === prevResetRevisionRef.current) return;
    prevResetRevisionRef.current = resetRevision;
    const map = mapRef.current;
    if (!map) return;
    if (mode === "world") map.setView(WORLD_CENTER, WORLD_ZOOM, { animate: true, duration: 0.6 });
    else if (mode === "departments") map.setView(PERU_CENTER, PERU_ZOOM, { animate: true, duration: 0.6 });
    else map.setView(INITIAL_CENTER, INITIAL_ZOOM, { animate: true, duration: 0.6 });
  }, [resetRevision, mode]);

  return <div ref={containerRef} className="map-canvas leaflet-map" aria-label={mode === "world" ? "Mapa mundial de ofertas remotas" : mode === "departments" ? "Mapa de ofertas laborales del Perú" : "Mapa de ofertas laborales de Lima"} />;
}
