"""Local company enrichment from public sources, refreshed offline in batches."""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, TypedDict
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from radar.company_identity import GENERIC_NAME
from radar.db.database import database_path
from radar.normalize import normalize_company_key, normalize_text

SMV_URL = 'https://mvnet.smv.gob.pe/ws_od_eeff/WebServiceInfoFinanciera.asmx'
SMV_YEAR = 2025
SMV_UIT_PEN = 5350
LEGAL_TYPES = {
    'sac': r's\.?\s*a\.?\s*c\.?|sociedad anonima cerrada',
    'saa': r's\.?\s*a\.?\s*a\.?|sociedad anonima abierta',
    'sa': r's\.?\s*a\.?|sociedad anonima',
    'srl': r's\.?\s*(?:c\.?\s*)?r\.?\s*l\.?|sociedad comercial de responsabilidad limitada',
    'sacs': r's\.?\s*a\.?\s*c\.?\s*s\.?|sociedad por acciones cerrada simplificada',
    'eirl': r'e\.?\s*i\.?\s*r\.?\s*l\.?|empresa individual de responsabilidad limitada',
    'ltda': r'ltda\.?|limitada',
}
LEGAL_SUFFIX = re.compile(r'\s+(?:' + '|'.join(fr'(?P<{key}>{pattern})' for key, pattern in LEGAL_TYPES.items()) + r')$')
COUNTRY_SUFFIX = re.compile(r' (?:del |de )?peru$')
TOKEN = re.compile('[a-z0-9]+')
GENERIC_TOKENS = {'empresa', 'grupo', 'servicios', 'inversiones', 'corporacion', 'compania', 'consultora',
                  'consultoria', 'soluciones', 'comercial', 'consorcio', 'general', 'generales', 'peru',
                  'resources', 'human', 'talent', 'schools', 'logistics', 'latam', 'partners'}


class CompanyCandidate(TypedDict):
    ruc: str
    legal_name: str


class CompanyRecord(TypedDict):
    ruc: str
    legal_name: str
    fiscal_address: str
    ubigeo: str
    large: bool
    remype: bool
    match: Literal['exact', 'legal_suffix', 'confirmed', 'review']
    candidates: list[CompanyCandidate]


def company_key(name: str | None) -> str:
    return ''.join(char for char in normalize_text(name) if char.isalnum())


def snapshot_path(db: Path) -> Path:
    return db.with_suffix(db.suffix + '.companies.json')


@lru_cache(maxsize=2)
def _load_snapshot(path: Path, mtime_ns: int) -> dict[str, CompanyRecord]:
    return json.loads(path.read_text(encoding='utf-8'))


def company_records() -> dict[str, CompanyRecord]:
    path = snapshot_path(database_path())
    try:
        return _load_snapshot(path, path.stat().st_mtime_ns)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def list_excluded_companies() -> list[dict[str, Any]]:
    from radar.settings import get_json_setting

    raw = get_json_setting("excluded_companies", [])
    return [item for item in raw if isinstance(item, dict) and item.get("key")] if isinstance(raw, list) else []


def exclude_company(name: str, reason: str | None = None) -> dict[str, Any]:
    from radar.settings import set_json_setting

    label = (name or "").strip()
    norm = normalize_text(label)
    key = company_key(label)
    if not key or GENERIC_NAME.match(norm):
        raise ValueError("No se puede vetar una empresa anónima o sin nombre.")
    record = company_records().get(key)
    ruc = record["ruc"] if record and record.get("match") != "review" and record.get("ruc") else None
    base_key = normalize_company_key(label)
    entry = {
        "key": key,
        "base_key": base_key,
        "name": label[:200],
        "ruc": ruc,
        "reason": (reason or "").strip()[:240] or None,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    existing = [
        item for item in list_excluded_companies()
        if item.get("key") != key and (not ruc or item.get("ruc") != ruc)
    ]
    existing.insert(0, entry)
    set_json_setting("excluded_companies", existing)
    return entry


def unexclude_company(key: str) -> bool:
    from radar.settings import set_json_setting

    items = list_excluded_companies()
    kept = [item for item in items if item.get("key") != key]
    if len(kept) == len(items):
        return False
    set_json_setting("excluded_companies", kept)
    return True


def is_company_excluded(
    company_name: str | None,
    *,
    excluded: list[dict[str, Any]] | None = None,
    records: dict[str, CompanyRecord] | None = None,
) -> bool:
    if not company_name:
        return False
    items = list_excluded_companies() if excluded is None else excluded
    if not items:
        return False
    key = company_key(company_name)
    if not key:
        return False
    keys = {item.get("key") for item in items}
    if key in keys:
        return True
    base = normalize_company_key(company_name)
    if base and base in {item.get("base_key") or normalize_company_key(item.get("name")) for item in items}:
        return True
    rucs = {item["ruc"] for item in items if item.get("ruc")}
    if rucs:
        rec = (company_records() if records is None else records).get(key)
        if rec and rec.get("match") != "review" and rec.get("ruc") in rucs:
            return True
    return False


def _name_parts(normalized: str) -> tuple[str, str | None]:
    suffix = LEGAL_SUFFIX.search(normalized)
    return ' '.join(TOKEN.findall(normalized[:suffix.start()] if suffix else normalized)), suffix.lastgroup if suffix else None


def _registered_names(normalized: str) -> list[str]:
    if '-' in normalized or '–' in normalized:
        parts = re.split(r'\s*[-–]\s*', normalized)
        if len(parts) == 2 and all(LEGAL_SUFFIX.search(part) for part in parts):
            return [normalized, *parts]
    return [normalized]


def _distinctive_prefix(root: str) -> str:
    word = next((word for word in root.split() if len(word) >= 5 and word not in GENERIC_TOKENS), '')
    return word[:5]


def _empty_record() -> CompanyRecord:
    return {'ruc': '', 'legal_name': '', 'ubigeo': '', 'fiscal_address': '',
            'large': False, 'remype': False, 'match': 'review', 'candidates': []}


def _corporate_rows(zip_path: Path):
    with ZipFile(zip_path) as archive:
        member = next((name for name in archive.namelist() if Path(name).name.lower() == 'padron_reducido_ruc.txt'), None)
        if member is None:
            raise ValueError('SUNAT ZIP does not contain padron_reducido_ruc.txt')
        with archive.open(member) as rows:
            if not next(rows, b'').startswith(b'RUC|NOMBRE'):
                raise ValueError('Unexpected SUNAT file header')
            for row in rows:
                if row.startswith(b'20'):
                    fields = row.split(b'|', 3)
                    if len(fields) == 4 and fields[2].strip() == b'ACTIVO' and re.fullmatch(rb'20\d{9}', fields[0]):
                        yield fields[0].decode(), fields[1].decode('latin-1').strip(), fields[3]


def _name_indexes(labels):
    roots = defaultdict(list)
    countries = defaultdict(list)
    anchors = defaultdict(list)
    prefixes = defaultdict(list)
    for key, (root, _) in labels.items():
        if len(root.replace(' ', '')) < 5:
            continue
        roots[root].append(key)
        countries[COUNTRY_SUFFIX.sub('', root)].append(key)
        words = [word for word in root.split() if len(word) >= 5 and word not in GENERIC_TOKENS]
        if words:
            anchors[max(words, key=len)].append(key)
        if len(root) >= 9 and (prefix := _distinctive_prefix(root)):
            prefixes[prefix].append(key)

    return roots, countries, anchors, prefixes


def _resolve_company(confirmed, direct, by_root, ranked, declared_suffix) -> CompanyRecord | None:
    """Only verified aliases and unambiguous legal matches may supply an address."""
    if confirmed:
        return {**confirmed, 'match': 'confirmed'}
    if len(direct) == 1:
        return {**next(iter(direct.values())), 'match': 'exact'}
    if not direct and len(by_root) == 1:
        record, registered_suffix = next(iter(by_root.values()))
        if not declared_suffix or declared_suffix == registered_suffix:
            return {**record, 'match': 'legal_suffix'}
    options = ranked.copy()
    options.update({ruc: (95, record['legal_name']) for ruc, (record, _) in by_root.items()})
    options.update({ruc: (100, record['legal_name']) for ruc, record in direct.items()})
    if not options:
        return None
    best = sorted(options.items(), key=lambda item: (-item[1][0], item[1][1], item[0]))[:3]
    return {**_empty_record(), 'candidates': [{'ruc': ruc, 'legal_name': name} for ruc, (_, name) in best]}


def match_sunat(zip_path: Path, names: set[str], aliases: dict[str, str] | None = None) -> dict[str, CompanyRecord]:
    aliases = aliases or {}
    labels = {company_key(name): _name_parts(norm) for name in sorted(names)
              if (norm := normalize_text(name)) and not GENERIC_NAME.search(norm)}
    roots, countries, anchors, prefixes = _name_indexes(labels)
    exact = defaultdict(dict)
    legal = defaultdict(dict)
    ranked = defaultdict(dict)
    by_alias_ruc = {}
    alias_rucs = set(aliases.values())
    for ruc, name, rest in _corporate_rows(zip_path):
        norm = normalize_text(name)
        registered = _registered_names(norm)
        keys = [key for part in registered if (key := ''.join(char for char in part if char.isalnum())) in labels]
        parts = [_name_parts(part) for part in registered]
        root, _ = parts[0]
        legal_hits = [(label, suffix) for stem, suffix in parts for label in roots.get(stem, ())]
        country_keys = countries.get(COUNTRY_SUFFIX.sub('', root), ())
        scored = dict.fromkeys(country_keys, 90)
        for word in set(root.split()) & anchors.keys():
            for label in anchors[word]:
                scored.setdefault(label, 70 if root.startswith(labels[label][0] + ' ') else 50)
        for label in prefixes.get(_distinctive_prefix(root), ()):
            other = labels[label][0]
            if label not in scored and abs(len(root) - len(other)) <= 3:
                ratio = SequenceMatcher(None, root, other).ratio()
                if ratio >= .86:
                    scored[label] = int(ratio * 100) - 10
        if not keys and not legal_hits and not scored and ruc not in alias_rucs:
            continue
        fields = rest.decode('latin-1').strip().split('|')
        if len(fields) < 12:
            continue
        parts = (part.strip() for part in fields[2:12])
        record = _empty_record()
        record.update(ruc=ruc, legal_name=name, ubigeo=fields[1].strip(),
                      fiscal_address=' '.join(part for part in parts if part not in {'', '-'}))
        if ruc in alias_rucs:
            by_alias_ruc[ruc] = record
        for key in keys:
            exact[key][ruc] = record
        for label, suffix in legal_hits:
            previous = legal[label].get(ruc)
            if not previous or suffix == labels[label][1]:
                legal[label][ruc] = (record, suffix)
        for label, score in scored.items():
            bucket = ranked[label]
            bucket[ruc] = (score, name)
            if len(bucket) > 3:
                del bucket[min(bucket, key=bucket.get)]

    result = {}
    for key, (_, declared_suffix) in labels.items():
        match = _resolve_company(by_alias_ruc.get(aliases.get(key)), exact.get(key, {}), legal.get(key, {}),
                                 ranked.get(key, {}), declared_suffix)
        if match:
            result[key] = match
    return result


def smv_large_rucs(rows: list[dict]) -> set[str]:
    return {str(row['RUC']).strip() for row in rows
            if str(row.get('Ejercicio')) == str(SMV_YEAR) and row.get('TipoInformacion') == 'Anual Individual'
            and row.get('Moneda') == 'Soles' and isinstance(row.get('TotalIngreso'), (int, float))
            and row['TotalIngreso'] * 1000 > 2300 * SMV_UIT_PEN}


def fetch_smv() -> set[str]:
    envelope = f'''<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
    <soap:Body><obtener_InfoFinanciera xmlns="http://tempuri.org/"><Ejercicio>{SMV_YEAR}</Ejercicio>
    <Periodo>A</Periodo><Tipo>I</Tipo></obtener_InfoFinanciera></soap:Body></soap:Envelope>'''
    request = Request(SMV_URL, data=envelope.encode(), headers={
        'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': '"http://tempuri.org/obtener_InfoFinanciera"',
    })
    with urlopen(request, timeout=30) as response:
        xml = ElementTree.fromstring(response.read(4_000_000))
    payload = xml.find('.//{http://tempuri.org/}obtener_InfoFinancieraResult')
    if payload is None or not payload.text:
        raise ValueError('SMV response did not include financial data')
    return smv_large_rucs(json.loads(payload.text))


def _publication_names(db: Path, *, all_history: bool = False) -> set[str]:
    from contextlib import closing

    from radar.db.queries import _VISIBLE_PUBLICATION_WINDOW
    from radar.freshness import visible_date_bounds

    query = '''SELECT DISTINCT c.name FROM jobs j JOIN companies c ON c.id=j.company_id
               WHERE j.duplicate_status='canonical' '''
    params = ()
    if not all_history:
        query += "AND j.is_active=1 AND COALESCE(j.application_status,'unknown') NOT IN ('closed','expired') AND "
        query += _VISIBLE_PUBLICATION_WINDOW.replace('%s', '?')
        params = visible_date_bounds(14)
    with closing(sqlite3.connect(f'{db.as_uri()}?mode=ro', uri=True)) as conn:
        return {row[0] for row in conn.execute(query, params)
                if row[0] and not GENERIC_NAME.search(normalize_text(row[0])) and company_key(row[0])}


def _write_snapshot(db: Path, records: dict[str, CompanyRecord]) -> None:
    path = snapshot_path(db)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
        json.dump(records, output, ensure_ascii=False)
    Path(output.name).replace(path)


def refresh_cached_companies() -> None:
    """Check new names once against a locally installed ZIP, without network requests."""
    from logging import getLogger

    db = database_path().resolve()
    archive = db.with_suffix(db.suffix + '.sunat.zip')
    if not archive.is_file():
        return
    try:
        known = company_records()
        pending = {name for name in _publication_names(db) if company_key(name) not in known}
        if not pending:
            return
        scanned = match_sunat(archive, pending)
        latest = dict(company_records())
        by_ruc = {record['ruc']: record for record in latest.values() if record['ruc']}
        for name in pending:
            key = company_key(name)
            record = scanned.get(key, _empty_record())
            if prior := by_ruc.get(record['ruc']):
                record.update(large=prior['large'], remype=prior['remype'])
            latest.setdefault(key, record)
        _write_snapshot(db, latest)
    except (OSError, ValueError, sqlite3.Error, BadZipFile):
        getLogger(__name__).warning('Local SUNAT lookup failed; keeping the current company snapshot', exc_info=True)


def main() -> None:
    from argparse import ArgumentParser

    parser = ArgumentParser(description='Build the local SUNAT/SMV company snapshot.')
    parser.add_argument('sunat_zip', type=Path)
    parser.add_argument('--all-history', action='store_true', help='Check company names from all canonical offers.')
    parser.add_argument('--remype', type=Path, help='Optional CSV of current MTPE accreditations, with a ruc column.')
    parser.add_argument('--aliases', type=Path, help='Reviewed name,ruc CSV (default: <database>.company-aliases.csv).')
    parser.add_argument('--skip-smv', action='store_true', help='Skip the official SMV query.')
    args = parser.parse_args()
    db = database_path().resolve()
    names = _publication_names(db, all_history=args.all_history)
    large = set() if args.skip_smv else fetch_smv()
    remype = set()
    if args.remype:
        with args.remype.open(encoding='utf-8-sig', newline='') as src:
            reader = csv.DictReader(src)
            if 'ruc' not in (reader.fieldnames or []):
                parser.error('REMYPE CSV must contain a ruc column')
            remype = {row['ruc'].strip() for row in reader if row['ruc']}
    aliases_path = args.aliases or db.with_suffix(db.suffix + '.company-aliases.csv')
    aliases = {}
    alias_names = set()
    if args.aliases or aliases_path.is_file():
        with aliases_path.open(encoding='utf-8-sig', newline='') as src:
            reader = csv.DictReader(src)
            if not {'name', 'ruc'} <= set(reader.fieldnames or []):
                parser.error('Alias CSV must contain name and ruc columns')
            for row in reader:
                key, ruc = company_key(row['name']), (row['ruc'] or '').strip()
                if not key or not re.fullmatch(r'20\d{9}', ruc) or aliases.get(key, ruc) != ruc:
                    parser.error(f'Invalid or conflicting alias at line {reader.line_num}')
                aliases[key] = ruc
                alias_names.add(row['name'])
    records = match_sunat(args.sunat_zip, names | alias_names, aliases)
    for name in names:
        records.setdefault(company_key(name), _empty_record())
    for record in records.values():
        if record['ruc']:
            record['large'] = record['ruc'] in large
            record['remype'] = record['ruc'] in remype
    if not args.all_history:
        # A regular refresh must not discard lookups from the historical backfill.
        records = {**company_records(), **records}
    _write_snapshot(db, records)
    scoped = [records[key] for key in {company_key(name) for name in names}]
    matched = sum(bool(r['ruc']) for r in scoped)
    print(f'{matched}/{len(scoped)} named companies matched; {sum(bool(r["candidates"]) for r in scoped)} '
          f'with candidates for review; {sum(r["large"] for r in scoped)} large by SMV; '
          f'{sum(r["remype"] for r in scoped)} REMYPE → {snapshot_path(db)}')


if __name__ == '__main__':
    main()
