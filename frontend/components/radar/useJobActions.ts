import { useCallback, useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { markJobApplied, updateJobFavorite, updateJobStatus } from "../../lib/api";
import { APPLIED_STATES } from "../../lib/radar-format";
import type { Job } from "../../types";
import type { useJobListings } from "./useJobListings";

export function useJobActions(
  listings: ReturnType<typeof useJobListings>,
  setSelectedId: Dispatch<SetStateAction<string | null>>,
  refreshMarketResults: () => void,
) {
  const { setJobs, setHiddenJobs, setFavoriteJobs, setChatJobs, setRemovedIds, setStatusError, showFavorites, showHidden } = listings;
  const [statusBusy, setStatusBusy] = useState(false);
  const [favoriteBusy, setFavoriteBusy] = useState(false);
  const [toast, setToast] = useState<{ id: number; message: string; undo?: () => void } | null>(null);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast((current) => current?.id === toast.id ? null : current), 6000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  function notify(message: string, undo?: () => void) {
    setToast({ id: Date.now(), message, undo });
  }

  const toggleFavorite = useCallback(async (job: Job) => {
    const nextValue = !job.is_favorite;
    setFavoriteBusy(true);
    setStatusError(null);
    try {
      await updateJobFavorite(job.id, nextValue);
      const update = (item: Job) => item.id === job.id ? { ...item, is_favorite: nextValue } : item;
      setJobs((current) => current.map(update));
      setHiddenJobs((current) => current.map(update));
      setChatJobs((current) => current.map(update));
      setFavoriteJobs((current) => {
        const without = current.filter((item) => item.id !== job.id);
        // Una oferta oculta no entra a ★: el archivo es su único lugar.
        return nextValue && job.user_status !== "hidden" ? [{ ...job, is_favorite: true }, ...without] : without;
      });
      if (!nextValue && showFavorites) setSelectedId(null);
      return update(job);
    } catch {
      const message = nextValue ? "No se pudo guardar el favorito." : "No se pudo quitar el favorito.";
      setStatusError(message);
      setToast({ id: Date.now(), message });
      return null;
    } finally {
      setFavoriteBusy(false);
    }
  }, [showFavorites, setJobs, setHiddenJobs, setFavoriteJobs, setChatJobs, setStatusError, setSelectedId]);

  // Hide and "applied" update the UI first (the API can be slow while an ingestion holds the database) and roll back on failure.
  const forgetJob = useCallback((id: string) => {
    setRemovedIds((current) => new Set(current).add(id));
    setJobs((current) => current.filter((job) => job.id !== id));
    setFavoriteJobs((current) => current.filter((job) => job.id !== id));
    setSelectedId((current) => current === id ? null : current);
  }, [setRemovedIds, setJobs, setFavoriteJobs, setSelectedId]);
  const unforgetJob = useCallback((job: Job) => {
    setRemovedIds((current) => { const next = new Set(current); next.delete(job.id); return next; });
    setJobs((current) => current.some((item) => item.id === job.id) ? current : [...current, job]);
  }, [setRemovedIds, setJobs]);

  async function hideJob(target: Job, onRestored?: () => void): Promise<Job | null> {
    setStatusError(null);
    forgetJob(target.id);
    setHiddenJobs((current) => [{ ...target, user_status: "hidden", user_reason: "not_interested" }, ...current.filter((job) => job.id !== target.id)]);
    try {
      await updateJobStatus(target.id, "hidden", "not_interested");
      refreshMarketResults();
      notify("Oferta archivada", () => { void restoreJob(target).then((restored) => { if (restored) onRestored?.(); }); });
      return { ...target, user_status: "hidden", user_reason: "not_interested" };
    } catch {
      unforgetJob(target);
      setHiddenJobs((current) => current.filter((job) => job.id !== target.id));
      notify("No se pudo ocultar la oferta.");
      setStatusError("No se pudo ocultar la oferta.");
      return null;
    }
  }

  async function markApplied(target: Job) {
    if (APPLIED_STATES.includes(target.user_application || "")) return null;
    setStatusBusy(true);
    setStatusError(null);
    forgetJob(target.id);
    try {
      const changed = await markJobApplied(target.id);
      notify(changed ? "Postulación guardada en Mi búsqueda." : "La oferta ya tenía seguimiento; no se cambió su estado.");
      window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
      return changed ? { ...target, user_application: "applied", is_favorite: false } : null;
    } catch {
      unforgetJob(target);
      const message = "No se pudo guardar la postulación.";
      setStatusError(message);
      notify(message);
      return null;
    } finally {
      setStatusBusy(false);
    }
  }

  async function restoreJob(job: Job) {
    setStatusBusy(true);
    setStatusError(null);
    try {
      await updateJobStatus(job.id, "visible");
      setRemovedIds((current) => { const next = new Set(current); next.delete(job.id); return next; });
      setHiddenJobs((current) => current.filter((item) => item.id !== job.id));
      if (showHidden) setSelectedId(null);
      refreshMarketResults();
      setToast(null);
      return true;
    } catch {
      setStatusError("No se pudo restaurar la oferta.");
      return false;
    } finally {
      setStatusBusy(false);
    }
  }

  return { toast, setToast, notify, statusBusy, favoriteBusy, toggleFavorite, hideJob, restoreJob, markApplied };
}
