import { useEffect, useMemo, useState } from "react";
import { fetchJobContent } from "../../lib/api";
import type { Job } from "../../types";

// Keep the current detail visible while revalidating the same offer and market.
export function useSelectedOffer(job: Job | null, market: string, revision: number): Job | null {
  const id = job?.id;
  const [loaded, setLoaded] = useState<{ id: string; market: string; content: Awaited<ReturnType<typeof fetchJobContent>> } | null>(null);
  const [failed, setFailed] = useState<{ id: string; market: string; revision: number } | null>(null);
  useEffect(() => {
    if (!id) return;
    const request = new AbortController();
    fetchJobContent(id, request.signal, market).then(content => {
      if (!request.signal.aborted) setLoaded({ id, market, content });
    }).catch(() => {
      if (!request.signal.aborted) setFailed({ id, market, revision });
    });
    return () => request.abort();
  }, [id, market, revision]);
  return useMemo(() => {
    if (!job) return null;
    if (loaded?.id === id && loaded?.market === market) return { ...job, ...loaded.content };
    const failedNow = failed?.id === id && failed?.market === market && failed.revision === revision;
    return { ...job, description: job.description ?? (failedNow ? "No se pudo cargar el detalle." : "_Cargando descripción…_") };
  }, [job, id, market, revision, loaded, failed]);
}
