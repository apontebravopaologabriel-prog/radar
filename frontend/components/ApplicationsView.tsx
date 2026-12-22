"use client";

import { useEffect, useMemo, useState } from "react";
import { removeApplication, updateApplication, updateApplicationArchive, type TrackedApplication } from "../lib/applications-api";
import { daysFromTrackingDay, formatPublicationDate } from "../lib/tracking-dates";
import TrackingOfferDetail from "./TrackingOfferDetail";
import { IconArchive, IconPin } from "./ArchiveIcon";
import "./applications.css";

const STALE_DAYS = 14;
const RECENT_LIMIT = 20;

function day(value: string | null | undefined) {
  if (!value) return "Fecha no indicada";
  const parsed = new Date(value.replace(" ", "T"));
  return Number.isNaN(parsed.getTime()) ? "Fecha no indicada" : new Intl.DateTimeFormat("es-PE", { day: "numeric", month: "short", year: "numeric" }).format(parsed);
}

function ago(days: number | null) {
  if (days === null) return "—";
  if (days < 1) return "hoy";
  if (days < 30) return `${days} d`;
  if (days < 70) return `${Math.floor(days / 7)} sem`;
  return `${Math.floor(days / 30)} m`;
}

export default function ApplicationsView({ items, today, onContextChange, processJobIds, onChanged }: {
  items: TrackedApplication[] | null;
  today: string;
  onContextChange?: (count: number, status: string) => void;
  processJobIds: ReadonlySet<string>;
  onChanged: () => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set());
  const [onlyWaiting, setOnlyWaiting] = useState(false);

  // Archived applications and those already followed as a process leave this list.
  const recent = useMemo(() => (items ?? [])
    .filter((item) => item.status === "applied" && !item.archived_at && !processJobIds?.has(item.job_id))
    .sort((a, b) => (b.applied_at ?? b.updated_at).localeCompare(a.applied_at ?? a.updated_at)), [items, processJobIds]);
  const waiting = useMemo(() => recent.filter((item) => (daysFromTrackingDay(item.applied_at, today) ?? 0) > STALE_DAYS), [recent, today]);
  const filtered = useMemo(() => (onlyWaiting ? waiting : recent).filter((item) => `${item.title} ${item.company ?? ""} ${item.location ?? ""}`.toLocaleLowerCase("es").includes(query.trim().toLocaleLowerCase("es"))), [recent, waiting, onlyWaiting, query]);
  const visible = showAll || query.trim() || onlyWaiting ? filtered : filtered.slice(0, RECENT_LIMIT);
  const active = visible.find((item) => item.id === selected) ?? null;
  useEffect(() => { if (items) onContextChange?.(recent.length, "applied"); }, [items, recent.length, onContextChange]);

  async function move(item: TrackedApplication, action: "interview" | "archive" | "rejected" | "untrack") {
    setPending((current) => new Set(current).add(item.id));
    setError("");
    try {
      if (action === "interview") await updateApplication(item.job_id, action);
      else if (action === "untrack") await removeApplication(item.job_id);
      else await updateApplicationArchive(item.job_id, true, action === "rejected");
      setSelected((current) => current === item.id ? null : current);
      onChanged();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo mover la postulación.");
    } finally {
      setPending((current) => new Set([...current].filter((id) => id !== item.id)));
    }
  }

  return <section className="applications-view" aria-label="Postulaciones recientes">
    <div className="applications-section-head">
      <h2>Postulaciones recientes <span>{recent.length}</span></h2>
      {recent.length > 0 && (waiting.length > 0 || onlyWaiting) && <button type="button" aria-pressed={onlyWaiting} title={`Más de ${STALE_DAYS} días`} onClick={() => setOnlyWaiting((value) => !value)}>Sin respuesta · {waiting.length}</button>}
      {!onlyWaiting && !query.trim() && recent.length > RECENT_LIMIT && <button type="button" onClick={() => setShowAll((value) => !value)}>{showAll ? "Ver recientes" : `Ver todas (${recent.length})`}</button>}
    </div>
    {recent.length > 0 && <input className="applications-search" type="search" aria-label="Buscar postulaciones" placeholder="Buscar puesto o empresa…" value={query} onChange={(event) => setQuery(event.target.value)} />}
    {error && <p className="applications-message" role="alert">{error}</p>}
    {items && !filtered.length && <p className="applications-message">{query.trim() ? "Sin coincidencias." : onlyWaiting ? "No hay postulaciones sin respuesta de más de 14 días." : "Cuando envíes una solicitud, usa ✓ Postulé en la oferta para registrarla aquí."}</p>}
    <div className="applications-workspace">
      <ul className="applications-list">{visible.map((item) => <li key={item.id}>
        <button type="button" className="applications-row" aria-pressed={selected === item.id} onClick={() => setSelected(selected === item.id ? null : item.id)}>
          <span className="applications-date" title={`Publicado · ${formatPublicationDate(item.published_at)}`}>
            <span className="applications-date-label">Publicado: </span>{formatPublicationDate(item.published_at, true)}
          </span>
          <span className="applications-role">{item.title}</span>
          <span className="applications-company">{item.company || "Empresa no indicada"}</span>
          <span className="applications-age" title={`Postulé · ${day(item.applied_at)}`}>
            <span className="applications-date-label">Postulé: </span>{ago(daysFromTrackingDay(item.applied_at, today))}
          </span>
        </button>
        <button type="button" className="applications-action" disabled={pending.has(item.id)} aria-label={`Pasar ${item.title} a Entrevista`} title="Pasar a Entrevista" onClick={() => void move(item, "interview")}><IconPin /></button>
        <button type="button" className="applications-action" disabled={pending.has(item.id)} aria-label={`Archivar ${item.title}`} title="Archivar seguimiento" onClick={() => void move(item, "archive")}><IconArchive /></button>
      </li>)}</ul>
      {active && <aside className="applications-detail" aria-label={`Detalle de ${active.title}`}>
        <button type="button" className="applications-close" aria-label="Cerrar detalle" onClick={() => setSelected(null)}>×</button>
        <p className="applications-kicker">Postulé · {day(active.applied_at)}</p>
        <TrackingOfferDetail key={active.id} item={active}>
          {active.notes && <p className="applications-note">{active.notes}</p>}
          <div className="applications-detail-actions">
            <button type="button" className="archive-history-toggle" disabled={pending.has(active.id)}
              onClick={() => void move(active, "rejected")}>Registrar rechazo recibido</button>
            <button type="button" className="archive-history-toggle" disabled={pending.has(active.id)}
              onClick={() => void move(active, "untrack")}>Marqué por error</button>
          </div>
        </TrackingOfferDetail>
      </aside>}
    </div>
  </section>;
}
