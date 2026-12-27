import type { AnalysisScope, Dimension, Overview } from './analysis-api';

export type Range = { from: string; to: string };
export type Panel = {
  period?: string;
  metric?: Metric;
  unit?: Unit;
  target?: string;
  range?: Range;
  compare?: 'previous' | 'year' | 'custom' | '';
  reference?: Range;
  segments?: Partial<Record<NonNullable<Dimension>, string>>;
};
export type Tick = Overview['timeline'][string][number];
export type Unit = 'day' | 'week' | 'month';
export type Metric = 'offers' | 'employers' | 'median_pen' | 'skills' | 'areas';

const day = 86400000;
const iso = (time: number) => new Date(time).toISOString().slice(0, 10);
export const limaToday = () => iso(Date.now() - 5 * 3600000);
const shift = (value: string, days: number) => iso(Date.parse(value) + days * day);
const lastYear = (value: string) => {
  const result = new Date(value);
  result.setUTCFullYear(result.getUTCFullYear() - 1);
  if (value.endsWith('-02-29')) result.setUTCDate(0);
  return iso(result.getTime());
};
export function periodRange(period: string, today: string): Range {
  if (period === 'month') {
    const to = shift(today.slice(0, 8) + '01', -1);
    return { from: to.slice(0, 8) + '01', to };
  }
  const days = Number(period);
  return { from: shift(today, 1 - (days >= 1 && days <= 365 ? days : 30)), to: today };
}
export function previousRange(range: Range, choice: Panel['compare'], period: string): Range {
  if (choice === 'year') return { from: lastYear(range.from), to: lastYear(range.to) };
  if (period === 'month') return periodRange('month', range.from);
  return { from: shift(range.from, (Date.parse(range.from) - Date.parse(range.to)) / day - 1), to: shift(range.from, -1) };
}
export function validRange(range: Range, today: string) {
  return range.from >= '1900-01-01' && range.to <= today && range.from <= range.to && Date.parse(range.to) - Date.parse(range.from) < 366 * day;
}
export function rangedScope(scope: AnalysisScope, range: Range, segments: Panel['segments']): AnalysisScope {
  return { ...scope, max_age_days: Math.min(365, 1 + (Date.parse(range.to) - Date.parse(range.from)) / day), published_from: range.from, published_to: range.to,
    segments: segments && Object.keys(segments).length ? JSON.stringify(segments) : undefined };
}
export function tickValue(tick: Tick, metric: Metric, target: string) {
  if (metric === 'skills' || metric === 'areas') return tick.offers ? 100 * (tick[metric][target] ?? 0) / tick.offers : null;
  return tick[metric] ?? null;
}
export function delta(value: number | null, base: number | null, points = false) {
  if (value == null || base == null || (!points && !base)) return '—';
  const diff = points ? value - base : (value / base - 1) * 100;
  return `${diff.toLocaleString('es-PE', { signDisplay: 'exceptZero', maximumFractionDigits: 1 })} ${points ? 'pp' : '%'}`;
}
export const defaultUnit = (length: number): Unit => length > 120 ? 'month' : length > 31 ? 'week' : 'day';

export function hasHistory(d: Overview) {
  const first = d.coverage.first_day;
  const last = d.coverage.last_day;
  if (!first || !last || !d.total) return false;
  // Allow for weekly refreshes at either edge of the publication window.
  return Date.parse(first) - Date.parse(d.start_date) <= 7 * day && Date.parse(d.end_date) - Date.parse(last) <= 7 * day;
}
export function coverageWarning(a: Overview, b?: Overview | null) {
  if (!b) return a.total && !hasHistory(a) ? 'Faltan búsquedas al inicio o al final del periodo.' : '';
  if (!a.scope.include_inactive) return 'Solo vigentes: faltan las publicaciones cerradas.';
  if (!a.total || !b.total || !a.coverage.successful_days || !b.coverage.successful_days) return 'Sin muestra o sin registro de capturas en uno de los periodos.';
  if (!hasHistory(a) || !hasHistory(b)) return 'Faltan búsquedas al inicio o al final de un periodo. Se omiten las variaciones.';
  const sources = (d: Overview) => d.sources.map(s => s.value).sort().join('|');
  if (sources(a) !== sources(b)) return 'Cambian los portales representados en la muestra.';
  const rates = [a, b].map(d => d.coverage.searches / d.publications.length);
  if (Math.max(...rates) > 1.5 * Math.min(...rates)) return 'La frecuencia de búsquedas por día difiere más del 50 %.';
  const density = (d: Overview) => d.coverage.successful_days / d.publications.length;
  if (Math.abs(density(a) - density(b)) > 0.2) return 'La proporción de días con capturas difiere más de 20 pp.';
  return '';
}
