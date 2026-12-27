import { useCallback, useState } from "react";
import { districtKey } from "../../lib/districts";
import type { Job, MapMode } from "../../types";

export function useMapSelection(mode: MapMode) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDistrictKey, setSelectedDistrictKey] = useState<string | null>(null);
  const [selectedDepartmentKey, setSelectedDepartmentKey] = useState<string | null>(null);
  const [selectedCountryCode, setSelectedCountryCode] = useState<string | null>(null);

  function clearGeography(nextMode?: MapMode) {
    if (nextMode !== "heatmap") setSelectedDistrictKey(null);
    if (nextMode !== "departments") setSelectedDepartmentKey(null);
    if (nextMode !== "world") setSelectedCountryCode(null);
  }

  const selectJob = useCallback((job: Job) => {
    setSelectedId(job.id);
    if (mode === "heatmap") setSelectedDistrictKey(districtKey(job.district));
    else if (mode === "departments" && job.department_key) setSelectedDepartmentKey(job.department_key);
    else if (mode === "world" && job.country_code) setSelectedCountryCode(job.country_code.toUpperCase());
  }, [mode]);

  function selectDistrict(key: string) {
    setSelectedDistrictKey((current) => current === key ? null : key);
    setSelectedId(null);
  }

  function selectDepartment(key: string) {
    setSelectedDepartmentKey((current) => current === key ? null : key);
    setSelectedId(null);
  }

  function selectCountry(code: string) {
    const upper = code.toUpperCase();
    setSelectedCountryCode((current) => current === upper ? null : upper);
    setSelectedId(null);
  }

  return {
    selectedId, setSelectedId, selectedDistrictKey, setSelectedDistrictKey,
    selectedDepartmentKey, setSelectedDepartmentKey, selectedCountryCode, setSelectedCountryCode,
    selectJob, selectDistrict, selectDepartment, selectCountry, clearGeography,
  };
}
