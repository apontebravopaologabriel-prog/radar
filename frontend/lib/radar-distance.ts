import type { Job } from "../types";
import { distanceKm } from "./radar-format";

export function districtDistances(jobs: Job[], center: { latitude: number; longitude: number }) {
  return jobs.flatMap(job => {
    if (job.location_precision !== "district" || job.latitude == null || job.longitude == null) return [];
    return [{ ...job, distance_km: distanceKm(center, { latitude: job.latitude, longitude: job.longitude }) }];
  });
}
