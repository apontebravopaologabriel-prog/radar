import { useId, useState } from 'react';
import type { Breakdown, Overview } from '../lib/analysis-api';
import { coverageWarning, defaultUnit, delta, hasHistory, tickValue, type Metric, type Panel, type Range, type Tick } from '../lib/analysis-history';

const num = (n: number) => n.toLocaleString('es-PE', { maximumFractionDigits: 1 });
const formatDate = (s: string) => s.split('-').reverse().join('/');
const label = (d: Overview) => `${formatDate(d.start_date)} – ${formatDate(d.end_date)}`;
const pen = (d: Overview) => d.salaries.find(s => s.currency === 'PEN' && s.period === 'month');

function Dates({ value, today, name, change }: { value: Range; today: string; name: string; change: (r: Range) => void }) {
  return <>{(['from', 'to'] as const).map(k => <label key={k}>{k === 'from' ? 'Desde' : 'Hasta'}
    <input type="date" aria-label={`${name} ${k === 'from' ? 'desde' : 'hasta'}`} min="1900-01-01" max={today} value={value[k]} onChange={e => change({ ...value, [k]: e.target.value })} />
  </label>)}</>;
}

export function PeriodControls({ panel, period, range, reference, today, change }: {
  panel: Panel; period: string; range: Range; reference: Range; today: string; change: (p: Panel) => void;
}) {
  return <>
    <select aria-label="Periodo" value={period} onChange={e => change({ ...panel, period: e.target.value, range: e.target.value === 'custom' ? range : undefined })}>
      {[3, 7, 14, 30, 90, 365].map(n => <option key={n} value={n}>{n} días</option>)}
      <option value="month">Mes anterior</option><option value="custom">Personalizado</option>
    </select>
    <select aria-label="Comparar con" value={panel.compare || ''} onChange={e => change({ ...panel, compare: e.target.value as Panel['compare'], reference: e.target.value === 'custom' ? reference : undefined })}>
      <option value="">Comparar</option><option value="previous">Periodo anterior</option><option value="year">Hace un año</option><option value="custom">Personalizado</option>
    </select>
    {(period === 'custom' || panel.compare === 'custom') && <div className="analysis-date-ranges">
      {period === 'custom' && <fieldset><legend>Periodo</legend><Dates name="Periodo" value={range} today={today} change={range => change({ ...panel, range })} /></fieldset>}
      {panel.compare === 'custom' && <fieldset><legend>Referencia</legend><Dates name="Referencia" value={reference} today={today} change={reference => change({ ...panel, reference })} /></fieldset>}
    </div>}
  </>;
}

export function Indicators({ data, base, offers }: { data: Overview; base: Overview | null; offers: (key: 'area' | 'company') => void }) {
  const pay = pen(data);
  const prior = base && pen(base);
  const warning = coverageWarning(data, base);
  const compare = (v: number | null, b: number | null, points = false, volume = false) => {
    if (!base) return null;
    const comparable = data.scope.include_inactive && hasHistory(data) && hasHistory(base) && (!volume || data.publications.length === base.publications.length);
    return <small>Ref. {b == null ? '—' : num(b)}{points ? ' %' : ''} {comparable ? `· ${delta(v, b, points)}` : ''}</small>;
  };
  return <>
    <div className="analysis-kpis">
      <button onClick={() => offers('area')} title="Ver ofertas"><span>Ofertas publicadas</span><strong>{num(data.total)}</strong>{compare(data.total, base?.total ?? null, false, true)}</button>
      <button onClick={() => offers('company')} title="Ver empresas y ofertas"><span>Empresas identificadas</span><strong>{num(data.employers)}</strong>{compare(data.employers, base?.employers ?? null, false, true)}</button>
      <div><span>Sueldo mediano mensual</span><strong>{pay ? `S/ ${num(pay.median)}` : '—'}</strong><small>{num(pay?.count || 0)} ofertas en soles</small>{compare(pay?.median ?? null, prior?.median ?? null)}</div>
      <div><span>Publican sueldo</span><strong>{data.total ? `${num(data.salary_share * 100)} %` : '—'}</strong><small>{num(data.salary_count)} de {num(data.total)} ofertas</small>{compare(100 * data.salary_share, base?.total ? base.salary_share * 100 : null, true)}</div>
    </div>
    <details className="analysis-quality"><summary>Muestra de Radar <span>· Cobertura {data.coverage.successful_days}/{data.publications.length}{base && ` vs. ${base.coverage.successful_days}/${base.publications.length}`} días</span></summary>
      {[data, ...(base ? [base] : [])].map((d, i) => <p key={i}>{label(d)} · {d.coverage.successful_days}/{d.publications.length} días con búsquedas exitosas en Radar · {num(d.coverage.searches)} búsquedas exitosas y {num(d.coverage.failures)} fallidas en toda la base · {d.sources.length} portales en la selección: {d.sources.map(s => s.value).join(', ') || '—'}</p>)}
      <p>Fecha de publicación en Lima. Una captura puede recuperar avisos anteriores. Los días sin resultados no prueban ausencia de demanda. Ocultar o postular no altera la muestra. Las variaciones describen la muestra, no todo el mercado. pp = puntos porcentuales.</p>
    </details>
    {warning && <p className="analysis-warning">Cobertura desigual · {warning} No interpretes las diferencias como crecimiento del mercado.</p>}
    {base && data.publications.length !== base.publications.length && <p className="analysis-warning">Periodos de distinta duración. Se omite la variación de los totales.</p>}
  </>;
}

const shortDate = new Intl.DateTimeFormat('es-PE', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const x = (i: number, slots: number) => (i + .5) / slots;
const y = (value: number, max: number) => 100 - value / max * 92;

function seriesPaths(values: (number | null)[], max: number, slots: number) {
  const runs: { points: string; first: number; last: number }[] = [];
  values.forEach((v, i) => {
    if (v == null) return;
    const px = x(i, slots) * 1000;
    const point = `${px},${y(v, max)}`;
    if (values[i - 1] == null) runs.push({ points: `M${point}`, first: px, last: px });
    else {
      const run = runs[runs.length - 1];
      run.points += ` L${point}`;
      run.last = px;
    }
  });
  return { line: runs.map(r => r.points).join(' '), fill: runs.map(r => `${r.points} L${r.last},100 H${r.first} Z`).join(' ') };
}

export function Evolution({ data, base, open, panel, change }: { data: Overview; base: Overview | null; open: (tick: Tick) => void; panel: Panel; change: (p: Panel) => void }) {
  const { unit, metric = 'offers', target = '' } = panel;
  const [hover, setHover] = useState<number | null>(null);
  const gradient = useId();
  const step = unit || defaultUnit(data.publications.length);
  const share = metric === 'areas' || metric === 'skills';
  const choices = share ? [...new Set([...data[metric], ...(base?.[metric] || [])].map(r => r.value))] : [];
  if (target && !choices.includes(target)) choices.unshift(target);
  const key = target || choices[0] || '';
  const rows = data.timeline[step], ref = base?.total ? base.timeline[step] : [];
  const values = (ticks: Tick[]) => ticks.map(t => share && !key ? null : tickValue(t, metric, key));
  const a = values(rows), b = values(ref);
  const peak = Math.max(1, ...[...a, ...b].map(n => n ?? 0));
  const max = share ? 100 : Math.ceil(peak / 3) * 3;
  const slots = Math.max(a.length, b.length);
  const format = (v: number) => metric === 'median_pen' ? `S/ ${num(v)}` : `${num(v)}${share ? ' %' : ''}`;
  const describe = (t: Tick, value: number | null) => !t ? '—' : `${formatDate(t.start)}${t.end !== t.start ? ` – ${formatDate(t.end)}` : ''}: ${value == null ? '—' : format(value)}${share ? ` (${t[metric][key] ?? 0}/${t.offers})` : metric === 'median_pen' ? ` (${t.salary_count} sueldos)` : ''}`;
  const index = hover == null ? null : Math.min(hover, slots - 1);
  const dates = Array.from({ length: Math.min(5, slots) }, (_, i) => Math.round(i * (slots - 1) / Math.max(1, Math.min(5, slots) - 1)));
  const main = seriesPaths(a, max, slots);
  return <section className="analysis-chart analysis-wide">
    <div className="analysis-trend-head"><h2>Evolución</h2>
      <select aria-label="Métrica de evolución" value={metric} onChange={e => change({ ...panel, metric: e.target.value as Metric, target: '' })}>
        <option value="offers">Ofertas publicadas</option><option value="employers">Empresas identificadas</option><option value="median_pen">Mediana mensual en soles</option>
        <option value="skills">% por competencia</option><option value="areas">% por área</option>
      </select>
      {share && <select aria-label="Serie" value={key} onChange={e => change({ ...panel, target: e.target.value })}>{choices.map(s => <option key={s}>{s}</option>)}</select>}
      <div>{(['day', 'week', 'month'] as const).map((u, i) => <button key={u} aria-pressed={step === u} onClick={() => change({ ...panel, unit: u })}>{['Día', 'Semana', 'Mes'][i]}</button>)}</div>
    </div>
    {share && !key && <p className="analysis-muted">No hay menciones para esta serie.</p>}
    <div className="analysis-plot">
      <div className="analysis-scale" aria-hidden="true">{[1, 2 / 3, 1 / 3, 0].map(t => <span key={t} style={{ top: `${y(t * max, max)}%` }}>{format(t * max)}</span>)}</div>
      <div className="analysis-timeline" onMouseLeave={() => setHover(null)}>
        <svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">
          <defs><linearGradient id={gradient} x2="0%" y2="100%"><stop stopColor="#eee" stopOpacity=".16" /><stop offset="1" stopColor="#eee" stopOpacity="0" /></linearGradient></defs>
          {[8, 38.67, 69.33, 100].map(y => <path key={y} className="analysis-gridline" d={`M0,${y} H1000`} />)}
          <path className="analysis-area-fill" d={main.fill} fill={`url(#${gradient})`} />
          <path d={seriesPaths(b, max, slots).line} strokeDasharray="5 5" stroke="#888" /><path d={main.line} stroke="#ddd" />
        </svg>
        {Array.from({ length: slots }, (_, i) => <button key={i} aria-label={`${describe(rows[i], a[i])}${base ? ` · Referencia: ${describe(ref[i], b[i])}` : ''}`} aria-disabled={!rows[i]?.offers} tabIndex={i === (index ?? 0) ? 0 : -1} onPointerEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} onKeyDown={e => {
          if (e.key === 'Escape') setHover(null);
          if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
          e.preventDefault();
          const next = e.key === 'ArrowRight' ? e.currentTarget.nextElementSibling : e.currentTarget.previousElementSibling;
          if (next instanceof HTMLButtonElement) next.focus();
        }} onClick={() => rows[i]?.offers && open(rows[i])}>
          {[b[i], a[i]].map((value, j) => value == null || (index !== i && slots !== 1) ? null : <span key={j} style={{ top: `${y(value, max)}%`, background: j ? '#ddd' : '#888' }} />)}
        </button>)}
        {index != null && <div className="analysis-plot-tooltip" aria-hidden="true" style={{ left: `${x(index, slots) * 100}%` }} data-side={x(index, slots) > .5 ? 'left' : 'right'}>
          <strong>{describe(rows[index], a[index])}</strong>{base && <span>Ref. {describe(ref[index], b[index])}</span>}
        </div>}
      </div>
      <div className="analysis-axis" aria-hidden="true">{dates.map((i, j) => <span key={i} className={j > 0 && j < dates.length - 1 && j !== Math.floor(dates.length / 2) ? 'analysis-axis-extra' : undefined} style={{ left: `${x(i, slots) * 100}%` }}>{shortDate.format(new Date((rows[i] || ref[i]).start))}{!rows[i] && ' · ref.'}</span>)}</div>
    </div>
    {base && <p className="analysis-legend"><span>━ Periodo</span><span>┄ Referencia</span></p>}
  </section>;
}

export function Matrix({ data, select }: { data: Overview; select: (area: string, skill: string) => void }) {
  const [expanded, setExpanded] = useState(false);
  const tools = (data.skill_groups.technical || []).slice(0, 8);
  if (!tools.length) return null;
  return <section className="analysis-chart analysis-wide"><div className="analysis-section-head"><h2>Herramientas por área</h2><ChartInfo text="Cada porcentaje usa las ofertas de su área. Las muestras de menos de 20 ofertas se atenúan. Un guion indica cero menciones. Pulsa una celda para filtrar por área y herramienta." /></div>
    <div className="analysis-table-scroll"><table className="analysis-table analysis-matrix"><thead><tr><th>Área · ofertas</th>{tools.map(t => <th key={t.value}>{t.value}</th>)}</tr></thead>
      <tbody>{(expanded ? data.areas : data.areas.slice(0, 8)).map(a => <tr key={a.value} className={a.count < 20 ? 'analysis-small-sample' : undefined}><th scope="row">{a.value} <small>{num(a.count)}</small></th>{tools.map(t => {
        const n = data.matrix[a.value]?.[t.value] || 0;
        return <td key={t.value}>{n ? <button title={`${a.value} · ${t.value}: ${n} de ${a.count}`} style={{ background: `rgb(255 255 255 / ${.04 + n / a.count * (a.count < 20 ? .13 : .4)})` }} onClick={() => select(a.value, t.value)}>{num(100 * n / a.count)} %</button> : <span title="Sin menciones" aria-label="Sin menciones">—</span>}</td>;
      })}</tr>)}</tbody></table></div>
    {data.areas.length > 8 && <button type="button" className="analysis-coverage" aria-expanded={expanded} onClick={() => setExpanded(v => !v)}>{expanded ? 'Mostrar principales' : `Ver todas las áreas (${data.areas.length})`}</button>}
  </section>;
}

export function ChartInfo({ text }: { text: string }) {
  return <details className="analysis-info"><summary aria-label="Cómo se calcula" title="Cómo se calcula">ⓘ</summary><p>{text}</p></details>;
}

export function RankChange({ row, data, base, kind }: { row: Breakdown; data: Overview; base: Overview | null; kind: 'areas' | 'skills' | 'companies' }) {
  if (!base || !data.scope.include_inactive || !hasHistory(data) || !hasHistory(base)) return null;
  const prior = base[kind].find(r => r.value === row.value)?.count ?? 0;
  return <small title={`Referencia: ${prior} de ${base.total}`}>{delta(100 * row.count / data.total, 100 * prior / base.total, true)}</small>;
}
