import { ReactNode } from "react";
import type { Filters, Job } from "../types";

export const INITIAL_FILTERS: Filters = {
  geo_scope: "lima_callao",
  market_id: "industrial_engineering",
  profile_mode: "market",
  search: "",
  area: "",
  include_secondary: "",
  seniority: "",
  work_mode: "",
  min_salary: "",
  max_salary: "",
  include_unlisted_salary: "",
  max_age_days: "7",
  source: "",
  work_days: "",
  labor_regime: "",
  contract_type: "",
  education_path: "",
  relevance_tier: "market",
};

export const RADAR_RADII = [2, 5, 10] as const;
export type RadarView = "map" | "analysis" | "applications";

export function matchesOfferSearch(job: { title: string; company: string | null; client_company?: string | null }, search: string) {
  const normalize = (value: string) => value.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
  const query = normalize(search.trim());
  return !query || normalize(job.title).includes(query) || normalize(job.company || "").includes(query) || normalize(job.client_company || "").includes(query);
}

export function formatCompanyLine(job: Pick<Job, "company" | "client_company" | "client_source" | "is_intermediary">) {
  if (job.client_company) {
    if (job.client_source === "client_mention" && job.company) return `${job.client_company} · vía ${job.company}`;
    return `${job.client_company}${job.is_intermediary ? " · consultora" : " · en el aviso"}`;
  }
  if (job.company) return job.is_intermediary ? `${job.company} · consultora` : job.company;
  return job.is_intermediary ? "Consultora (no indicada)" : "Empresa no indicada";
}
export const APPLIED_STATES = ["applied", "responded", "interview", "offer", "rejected", "ignored"];

export const REASON_LABELS: Record<string, string> = {
  closed: "cerrada",
  not_interested: "sin interés",
  applied: "postulada",
  duplicate: "duplicada",
  other: "otro",
};

export function formatDate(value: string | null) {
  if (!value) return "Fecha no indicada";
  return new Intl.DateTimeFormat("es-PE", { day: "2-digit", month: "short" }).format(new Date(value));
}

const PAY_UNITS: Record<string, string> = { month: "mes", monthly: "mes", year: "año", annual: "año", week: "semana", day: "día", hour: "hora", fortnight: "quincena" };
export function formatSalary(job: Pick<Job, "salary_min" | "salary_max" | "salary_currency" | "salary_period">) {
  const { salary_min: low, salary_max: high } = job;
  if (low == null && high == null) return "No indicado";
  const currency = job.salary_currency === "PEN" ? "S/" : job.salary_currency || "";
  const period = job.salary_period?.trim().toLowerCase();
  const unit = period && period !== "unknown" ? PAY_UNITS[period] || period : "periodo no indicado";
  const range = low != null && high != null && high !== low ? `${low.toLocaleString("es-PE")} – ${high.toLocaleString("es-PE")}` : (low ?? high)?.toLocaleString("es-PE");
  return `${low == null ? "Hasta " : ""}${currency} ${range} · ${unit}`.trim();
}

const INLINE_MARKDOWN = /(\*\*(.+?)\*\*|__(.+?)__|\*(.+?)\*|_(.+?)_|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\))/g;

export function renderInlineMarkdown(value: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let cursor = 0;
  let key = 0;
  for (const match of value.matchAll(INLINE_MARKDOWN)) {
    const token = match[0];
    const index = match.index ?? cursor;
    if (index > cursor) nodes.push(value.slice(cursor, index));
    if (match[2] || match[3]) nodes.push(<strong key={`strong-${key++}`}>{match[2] || match[3]}</strong>);
    else if (match[4] || match[5]) nodes.push(<em key={`em-${key++}`}>{match[4] || match[5]}</em>);
    else if (match[6]) nodes.push(<code key={`code-${key++}`}>{match[6]}</code>);
    else if (match[7] && match[8]) nodes.push(<a key={`link-${key++}`} href={match[8]} target="_blank" rel="noreferrer">{match[7]}</a>);
    else nodes.push(token);
    cursor = index + token.length;
  }
  if (cursor < value.length) nodes.push(value.slice(cursor));
  return nodes;
}

export function renderMarkdown(value: string): ReactNode[] {
  const blocks: ReactNode[] = [];
  const lines = value.replace(/\r\n?/g, "\n").split("\n");
  let paragraph: string[] = [];
  let listItems: string[] = [];
  let listOrdered: boolean | null = null;
  let key = 0;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    blocks.push(<p key={`paragraph-${key++}`}>{renderInlineMarkdown(paragraph.join(" "))}</p>);
    paragraph = [];
  };
  const flushList = () => {
    if (!listItems.length || listOrdered === null) return;
    const ListTag = listOrdered ? "ol" : "ul";
    blocks.push(<ListTag key={`list-${key++}`}>{listItems.map((item, index) => <li key={`item-${index}`}>{renderInlineMarkdown(item)}</li>)}</ListTag>);
    listItems = [];
    listOrdered = null;
  };

  for (const line of lines) {
    if (!line.trim()) {
      flushParagraph();
      flushList();
      continue;
    }
    const heading = line.match(/^#{1,3}\s+(.+)$/);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push(<h4 key={`heading-${key++}`}>{renderInlineMarkdown(heading[1])}</h4>);
      continue;
    }
    const unordered = line.match(/^\s*[-*+]\s+(.+)$/);
    const ordered = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (unordered || ordered) {
      flushParagraph();
      const isOrdered = Boolean(ordered);
      if (listOrdered !== null && listOrdered !== isOrdered) flushList();
      listOrdered = isOrdered;
      listItems.push((ordered || unordered)?.[1] || "");
      continue;
    }
    flushList();
    paragraph.push(line.trim());
  }
  flushParagraph();
  flushList();
  return blocks;
}

const PORTALS = [["linkedin", "LinkedIn"], ["indeed", "Indeed"], ["computrabajo", "Computrabajo"], ["bumeran", "Bumeran"], ["laborum", "Laborum"], ["empleosperu", "Empleos Perú"], ["gob.pe", "Empleos Perú"], ["remotive", "Remotive"], ["getonbrd", "GetOnBoard"], ["himalayas", "Himalayas"], ["glassdoor", "Glassdoor"], ["google", "Google"]] as const;
const portalName = (host: string) => PORTALS.find(([part]) => host.includes(part))?.[1];

export function sourceLabel(url: string | null) {
  if (!url) return "Abrir oferta original";
  try {
    const name = portalName(new URL(url).hostname.toLowerCase());
    return name ? `Ver en ${name === "Google" ? "Google Jobs" : name}` : "Ver oferta original";
  } catch {
    return "Abrir oferta original";
  }
}

export function sourceName(url: string | null) {
  if (!url) return "Fuente n/i";
  try {
    const host = new URL(url).hostname.toLowerCase().replace(/^www\./, "");
    return portalName(host) || host.split(".")[0] || "Fuente";
  } catch {
    return "Fuente n/i";
  }
}

export function companyMapsUrl(job: Pick<Job, "company" | "client_company" | "district" | "location">) {
  const target = (job.client_company || job.company || "").trim();
  if (!target) return null;
  const query = [target, job.district || job.location || "Lima", "Perú"]
    .filter(Boolean)
    .join(", ");
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
}

export function distanceKm(from: { latitude: number; longitude: number }, to: { latitude: number; longitude: number }) {
  const earthRadiusKm = 6371;
  const latDelta = ((to.latitude - from.latitude) * Math.PI) / 180;
  const lonDelta = ((to.longitude - from.longitude) * Math.PI) / 180;
  const latitudeA = (from.latitude * Math.PI) / 180;
  const latitudeB = (to.latitude * Math.PI) / 180;
  const a = Math.sin(latDelta / 2) ** 2 + Math.cos(latitudeA) * Math.cos(latitudeB) * Math.sin(lonDelta / 2) ** 2;
  return 2 * earthRadiusKm * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}
