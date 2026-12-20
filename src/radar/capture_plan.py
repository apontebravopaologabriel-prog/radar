"""Shared, bounded search plan for CLI and desktop. Callers hold the capture lock while executing."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from radar.db.database import connection
from radar.geolocation import CALLAO_DISTRICTS, LIMA_PLACES
from radar.settings import get_json_setting, set_json_setting, set_setting

CaptureMode = Literal['regular', 'incremental', 'districts', 'deep']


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
        if district:
            for market in context.get('requested_market_ids', []):
                visits[market, district][query] = started
    return visits, capped


def prepare_steps(steps, packs, sources, mode: CaptureMode, *, manual=False, limit=50):
    """Prioritize unvisited districts and rotate families within each district and market."""
    visits, capped = _history()
    local = []
    if mode != 'districts':
        for original in steps:
            step = dict(original, requested_limit=original['limit'])
            if mode == 'incremental':
                step.update(limit=min(20, step['limit']), offset=0)
            elif (step['source'], step['location'], step['query']) in capped and step['source'] in {'computrabajo', 'bumeran'}:
                ceiling = limit if manual else 400 if mode == 'deep' else 200
                step['limit'] = min(ceiling, step['limit'] * 2)
            local.append(step)
    districts = {}
    if 'computrabajo' in sources:
        for pack in packs:
            if not pack.district_queries:
                continue
            names = [place['name'] for place in LIMA_PLACES]
            order = {name: index for index, name in enumerate(names)}
            names.sort(key=lambda name: max(visits[pack.id, name].values(), default=''))
            for name in names[:50 if mode in {'districts', 'deep'} else 8]:
                history = visits[pack.id, name]
                choices = pack.district_queries
                pivot = order[name] % len(choices)
                query = min(choices[pivot:] + choices[:pivot], key=lambda q: history.get(q, ''))
                location = district_location(name)
                budget = 40 if ('computrabajo', location, query) in capped or mode == 'deep' else 20
                step = districts.setdefault((name, query), {'source': 'computrabajo', 'district': name,
                    'location': location, 'query': query, 'offset': 0, 'limit': min(limit, budget),
                    'requested_limit': limit, 'market_ids': []})
                step['market_ids'].append(pack.id)
    if mode == 'districts' and not districts:
        raise ValueError('El barrido requiere Computrabajo y un mercado con búsquedas distritales.')
    # Start all three scopes early so an interruption does not starve the last scope.
    district_rows = list(districts.values())
    combined = []
    for i in range(max(len(local), len(district_rows))):
        if i < len(local):
            combined.append(local[i])
        if i < len(district_rows):
            combined.append(district_rows[i])
    return combined


class Checkpoint:
    """Resume interrupted plans at search boundaries, never replay completed steps from an old plan."""

    def __init__(self, steps, mode, *, manual, max_age_days, market_ids):
        self.key = 'capture_checkpoint_' + ('manual_' if manual else 'cli_') + mode
        # Rotation can change the candidate districts after a successful step. Freeze that part until completion.
        from radar.careers import load_pack

        signature = [market_ids, max_age_days, sorted({s['source'] for s in steps}),
                     [load_pack(key).district_queries for key in market_ids],
                     sorted((s['source'], s['location'] or '', s['query'], s.get('requested_limit', s['limit']))
                            for s in steps if not s.get('district')),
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
