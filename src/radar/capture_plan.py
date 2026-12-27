"""Shared, bounded search plan for CLI and desktop. Callers hold the capture lock while executing."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from radar.db.database import connection
from radar.geolocation import CALLAO_DISTRICTS, LIMA_PLACES, REGIONAL_SEARCHES
from radar.settings import get_json_setting, set_json_setting, set_setting

CaptureMode = Literal['regular', 'incremental', 'districts', 'regions', 'global', 'deep']
PRIORITY_DEPARTMENTS = frozenset({
    'Arequipa', 'La Libertad', 'Piura', 'Cusco', 'Junín', 'Áncash', 'Ica', 'Lambayeque', 'Cajamarca', 'Moquegua',
})
GLOBAL_INDEED_COUNTRIES: tuple[tuple[str, bool], ...] = (
    ('US', False), ('CA', False), ('GB', False),
    ('MX', True), ('CO', True), ('CL', True), ('AR', True), ('ES', True),
)


def district_location(name: str) -> str:
    """Computrabajo's public location slug. This is a search hint, never the job's worksite."""
    region = 'Callao' if name in CALLAO_DISTRICTS else 'Lima'
    district = {'Cercado de Lima': 'Lima', 'Santiago de Surco': 'Surco',
                'Lurigancho-Chosica': 'Lurigancho'}.get(name, name)
    return f'{region}-en-{district}'


def _history():
    visits = defaultdict(dict)
    capped = set()
    with connection() as conn:
        rows = conn.execute("""SELECT query,context,started_at,jobs_found FROM ingestion_runs
            WHERE status='success' AND json_valid(context) AND json_extract(context,'$.source') IS NOT NULL
            ORDER BY started_at""").fetchall()
    for query, raw, started, found in rows:
        context = json.loads(raw)
        district = context.get('district')
        key = (context['source'], context.get('location'), query)
        if context.get('stop') == 'budget' or (found and found >= (context.get('limit') or found + 1)):
            capped.add(key)
        else:
            capped.discard(key)
        place = district or (context.get('location') if context['source'] == 'computrabajo' else None)
        if place:
            for market in context.get('requested_market_ids', []):
                visits[market, place][query] = started
    return visits, capped


def regional_steps(packs, sources, visits, *, full, limit):
    """One bounded rotation per market, not a cross product of every town and portal."""
    rows = {}
    week = datetime.now(UTC).date().toordinal() // 7
    for pack in packs:
        queries = pack.regional_queries
        if not queries:
            continue

        def add(source, location, query, market=pack.id):
            row = rows.setdefault((source, location, query), {
                'source': source, 'location': location, 'query': query,
                'limit': min(limit, 20), 'offset': 0, 'requested_limit': limit, 'regional': True, 'market_ids': [],
            })
            row['market_ids'].append(market)

        # Only Computrabajo has a dedicated department path. JobSpy defaults to Lima on None.
        for i in range(min(len(queries), 6 if full else 1)):
            query = queries[i if full else week % len(queries)]
            for source in sources:
                if source in {'bumeran', 'indeed', 'linkedin', 'empleos'}:
                    add(source, None if source == 'bumeran' else 'Perú', query)
        if 'computrabajo' in sources:
            places = sorted(REGIONAL_SEARCHES, key=lambda p: max(visits[pack.id, p].values(), default=''))
            for place in places if full else places[:4]:
                history = visits[pack.id, place]
                depth = (4 if place in PRIORITY_DEPARTMENTS else 2) if full else 1
                for query in sorted(queries, key=lambda q: history.get(q, ''))[:depth]:
                    add('computrabajo', place, query)
    return list(rows.values())


def global_steps(packs, sources, *, limit):
    """Exhaustive international remote capture: Remotive + GetOnBoard + Himalayas + Indeed is_remote."""
    rows = {}
    has_indeed = 'indeed' in sources
    for pack in packs:
        queries = pack.global_queries
        if not queries:
            continue

        def add(source, location, query, market=pack.id):
            row = rows.setdefault((source, location, query), {
                'source': source, 'location': location, 'query': query,
                'limit': min(limit, 25), 'offset': 0, 'requested_limit': limit, 'global': True, 'market_ids': [],
            })
            if market not in row['market_ids']:
                row['market_ids'].append(market)

        for query in queries[:4]:
            add('remotive', 'Worldwide', query)
            add('himalayas', 'Worldwide', query)
        for query in queries:
            add('getonboard', 'LATAM', query)
        if has_indeed:
            for cc, spanish in GLOBAL_INDEED_COUNTRIES:
                picked = [q for q in queries if ('analista' in q or 'desarrollador' in q) == spanish] or list(queries)
                for query in picked[:3]:
                    add(f'indeed:{cc}:remote', '', query)
    return list(rows.values())


def prepare_steps(steps, packs, sources, mode: CaptureMode, *, manual=False, limit=50):
    """Prioritize unvisited districts and rotate families within each district and market."""
    if mode == 'global':
        rows = global_steps(packs, sources, limit=limit)
        if not rows:
            raise ValueError('El mercado elegido no tiene búsquedas internacionales remotas.')
        return rows
    visits, capped = _history()
    regional = []
    if mode == 'regions' or (mode in {'regular', 'deep'} and steps):
        regional = regional_steps(packs, sources, visits, full=mode != 'regular', limit=limit)
    if mode == 'regions':
        if not regional:
            raise ValueError('El mercado o los portales elegidos no tienen búsquedas regionales.')
        return regional
    local = []
    for original in steps:
        if mode == 'districts' and original.get('location') != 'Lima':
            continue
        step = dict(original, requested_limit=original['limit'])
        if mode == 'incremental':
            step.update(limit=min(20, step['limit']), offset=0)
        elif (step['source'], step['location'], step['query']) in capped and step['source'] in {'computrabajo', 'bumeran'}:
            ceiling = limit if manual else 400 if mode == 'deep' else 200
            step['limit'] = min(ceiling, step['limit'] * 2)
        local.append(step)
    districts = _district_steps(packs, visits, capped, mode, limit) if 'computrabajo' in sources else []
    if mode == 'districts' and not districts:
        raise ValueError('El barrido requiere Computrabajo y un mercado con búsquedas distritales.')
    return _combine_scopes(local, districts, regional, stride=max(1, len(packs)))


def _district_steps(packs, visits, capped, mode, limit):
    districts = {}
    order = {place['name']: i for i, place in enumerate(LIMA_PLACES)}
    count = 50 if mode in {'districts', 'deep'} else 8
    for pack in packs:
        choices = pack.district_queries
        if not choices:
            continue
        names = sorted(order, key=lambda name: max(visits[pack.id, name].values(), default=''))
        for name in names[:count]:
            history = visits[pack.id, name]
            pivot = order[name] % len(choices)
            query = min(choices[pivot:] + choices[:pivot], key=lambda q: history.get(q, ''))
            location = district_location(name)
            budget = 40 if ('computrabajo', location, query) in capped or mode == 'deep' else 20
            step = districts.setdefault((name, query), {'source': 'computrabajo', 'district': name,
                'location': location, 'query': query, 'offset': 0, 'limit': min(limit, budget),
                'requested_limit': limit, 'market_ids': []})
            step['market_ids'].append(pack.id)
    return list(districts.values())


def _combine_scopes(local, district_rows, regional, *, stride):
    """Start all three scopes early so an interruption does not starve the last scope."""
    planned = {(s['source'], s['location'], s['query']): s for s in local}
    extra = []
    for row in regional:
        existing = planned.get((row['source'], row['location'], row['query']))
        if existing is None:
            extra.append(row)
        else:
            existing['market_ids'] = list(dict.fromkeys([*existing['market_ids'], *row['market_ids']]))
    combined = []
    rounds = max((len(local) + stride - 1) // stride, len(district_rows), len(extra))
    for i in range(rounds):
        combined.extend(local[i * stride:(i + 1) * stride])
        if i < len(district_rows):
            combined.append(district_rows[i])
        if i < len(extra):
            combined.append(extra[i])
    return combined


class Checkpoint:
    """Resume interrupted plans at search boundaries, never replay completed steps from an old plan."""

    def __init__(self, steps, mode, *, manual, max_age_days, market_ids):
        self.key = 'capture_checkpoint_' + ('manual_' if manual else 'cli_') + mode
        # Rotation can change the candidate districts after a successful step. Freeze that part until completion.
        from radar.careers import load_pack

        signature = [market_ids, max_age_days, sorted({s['source'] for s in steps}),
                     [(load_pack(key).district_queries, load_pack(key).regional_queries, load_pack(key).global_queries) for key in market_ids],
                     sorted((s['source'], s['location'] or '', s['query'], s.get('requested_limit', s['limit']))
                            for s in steps if not s.get('district') and not s.get('regional') and not s.get('global')),
                     sorted({s['limit'] for s in steps if s.get('regional')}),
                     sorted({s['limit'] for s in steps if s.get('global')}),
                     sorted({s.get('requested_limit', s['limit']) for s in steps if s.get('district')})]
        digest = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
        stored = get_json_setting(self.key, {})
        now = datetime.now(UTC)
        if (stored.get('signature') == digest and stored.get('expires', '') > now.isoformat()
                and 0 < stored.get('done', 0) < len(stored.get('steps', []))):
            steps = stored['steps'][stored['done']:]
        self.steps = steps
        self.state = {'signature': digest, 'expires': (now + timedelta(hours=24)).isoformat(), 'steps': steps, 'done': 0}
        set_json_setting(self.key, self.state)

    def advance(self):
        self.state['done'] += 1
        # Only persist the cursor during the hot loop, not a rewritten multi-market plan.
        with connection() as conn:
            conn.execute("UPDATE app_settings SET value=json_set(value,'$.done',%s),updated_at=now() WHERE key=%s",
                         (self.state['done'], self.key))

    def finish(self):
        set_setting(self.key, None)
