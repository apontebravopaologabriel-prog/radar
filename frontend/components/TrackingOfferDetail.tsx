"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { fetchJob, fetchJobDescription } from "../lib/api";
import { renderMarkdown } from "../lib/radar-format";
import JobFacts from "./radar/JobFacts";
import CompanyVetoButton from "./CompanyVetoButton";
import type { TrackedApplication } from "../lib/applications-api";
import "./applications.css";

type TrackingOffer = {
  job_id?: string | null;
  title: string;
  company?: string | null;
  url?: string | null;
  offer_url?: string | null;
} & Partial<Pick<TrackedApplication, "location" | "work_mode" | "salary_min" | "salary_max" | "salary_currency" | "published_at">>;

export default function TrackingOfferDetail({ item, children, allowVeto }: { item: TrackingOffer; children?: React.ReactNode; allowVeto?: boolean }) {
  const [job, setJob] = useState<Awaited<ReturnType<typeof fetchJob>>>(null);
  const jobId = item.job_id;
  useEffect(() => {
    if (!jobId) return;
    const controller = new AbortController();
    fetchJob(jobId, controller.signal)
      .then((found) => { if (!controller.signal.aborted) setJob(found); })
      .catch(() => { /* The tracking record still has the last saved offer data. */ });
    return () => controller.abort();
  }, [jobId]);

  const offer = job?.id === jobId ? job : null;
  const url = "offer_url" in item ? item.offer_url || offer?.url : item.url || offer?.url;
  return <>
    <h3 className="tracking-offer-title">{url ? <a href={url} target="_blank" rel="noreferrer">{item.title} ↗</a> : item.title}</h3>
    <p><span className="company-actions">{item.company || offer?.company || "Empresa no indicada"}{allowVeto && <CompanyVetoButton company={item.company || offer?.company} />}</span></p>
    {children}
    {(jobId || url) && <JobFacts job={offer ?? {
      district: null,
      location: item.location ?? null,
      work_mode: item.work_mode ?? null,
      salary_min: item.salary_min ?? null,
      salary_max: item.salary_max ?? null,
      salary_currency: item.salary_currency ?? null,
      published_at: item.published_at ?? null,
      seniority: null,
      url: url ?? null,
    }} />}
    {jobId && <JobDescriptionBlock key={jobId} jobId={jobId} />}
  </>;
}

/** Offer text Radar saved locally; click it to expand or collapse, like the map card. */
function JobDescriptionBlock({ jobId }: { jobId: string }) {
  const [state, setState] = useState<{ jobId: string; text: string | null } | "error" | null>(null);
  const [open, setOpen] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    fetchJobDescription(jobId, controller.signal)
      .then((text) => setState({ jobId, text: text ?? null }))
      .catch(() => { if (!controller.signal.aborted) setState("error"); });
    return () => controller.abort();
  }, [jobId]);
  const current = state && state !== "error" && state.jobId === jobId ? state : null;
  useLayoutEffect(() => {
    const el = bodyRef.current;
    if (!el || open) return;
    const check = () => setOverflows(el.scrollHeight > el.clientHeight + 2);
    check();
    const observer = new ResizeObserver(check);
    observer.observe(el);
    return () => observer.disconnect();
  }, [current?.text, open]);
  if (state === "error") return <p className="job-description-note">No se pudo cargar la descripción.</p>;
  if (!current) return null;
  if (!current.text?.trim()) return <p className="job-description-note">Sin descripción guardada.</p>;
  const expandable = open || overflows;
  return <div
    ref={bodyRef}
    className={`job-description-body${open ? " is-open" : ""}${!open && overflows ? " is-faded" : ""}`}
    role={expandable ? "button" : undefined}
    tabIndex={expandable ? 0 : undefined}
    aria-expanded={expandable ? open : undefined}
    title={expandable ? (open ? "Clic para contraer" : "Clic para ver completa") : undefined}
    onClick={(event) => { if (expandable && !(event.target as Element).closest("a")) setOpen((value) => !value); }}
    onKeyDown={(event) => { if (expandable && event.target === event.currentTarget && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); setOpen((value) => !value); } }}
  >{renderMarkdown(current.text)}</div>;
}
