import { describe, expect, it } from 'vitest';
import type { Overview } from '../lib/analysis-api';
import { coverageWarning, delta, hasHistory, periodRange, previousRange, rangedScope, tickValue, validRange, type Tick } from '../lib/analysis-history';

describe('analysis periods', () => {
  it('uses inclusive dates, complete calendar months and leap days', () => {
    const month = periodRange('month', '2024-03-15');
    expect(month).toEqual({ from: '2024-02-01', to: '2024-02-29' });
    expect(previousRange(month, 'previous', 'month')).toEqual({ from: '2024-01-01', to: '2024-01-31' });
    expect(previousRange(month, 'year', 'month')).toEqual({ from: '2023-02-01', to: '2023-02-28' });
    expect(previousRange(periodRange('7', '2025-01-02'), 'previous', '7')).toEqual({ from: '2024-12-20', to: '2024-12-26' });
    expect(validRange(month, '2024-02-27')).toBe(false);
    expect(validRange({ ...month, from: '2023-01-01' }, '2025-01-01')).toBe(false);
  });
  it('keeps segment filters in both samples without changing the map', () => {
    const map = { max_age_days: 7, district: 'Ate' };
    const range = periodRange('30', '2025-02-28');
    const segments = { skill: 'SQL', area: 'Data' };
    const scope = rangedScope(map, range, segments);
    expect(scope).toMatchObject({ district: 'Ate', max_age_days: 30, published_to: range.to });
    expect(scope.segments).toEqual(rangedScope(map, previousRange(range, 'previous', '30'), segments).segments);
    expect(map).toEqual({ max_age_days: 7, district: 'Ate' });
  });
  it('distinguishes share, missing values and relative change', () => {
    const sample = { offers: 8, skills: { SQL: 2 } } as unknown as Tick;
    expect(tickValue(sample, 'skills', 'SQL')).toBe(25);
    expect(tickValue(sample, 'skills', 'SAP')).toBe(0);
    expect(tickValue({ ...sample, offers: 0 }, 'skills', 'SQL')).toBeNull();
    expect(tickValue(sample, 'median_pen', '')).toBeNull();
    expect(delta(15, 10)).toBe('+50 %');
    expect(delta(15, 10, true)).toBe('+5 pp');
    expect(delta(15, 0)).toBe('—');
  });
  it('flags incomplete history and a change in portals', () => {
    const d = { start_date: '2025-09-01', end_date: '2025-09-30', total: 50, scope: { include_inactive: true }, sources: [],
      coverage: { first_day: '2025-09-03', last_day: '2025-09-27', successful_days: 5, searches: 31 }, publications: Array(30) } as unknown as Overview;
    expect(hasHistory(d)).toBe(true);
    expect(coverageWarning(d, d)).toBe('');
    expect(hasHistory({ ...d, start_date: '2025-07-01' })).toBe(false);
    expect(coverageWarning(d, { ...d, sources: [{ value: 'Portal', count: 5 }] })).toContain('portales');
  });
});
