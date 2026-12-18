import sqlite3
from contextlib import closing
from zipfile import ZipFile

from radar import company_registry
from radar.company_registry import company_key, match_sunat, smv_large_rucs


def test_sunat_matches_only_unambiguous_active_company_names(tmp_path):
    zip_path = tmp_path / 'sunat.zip'
    fields = 'ACTIVO|HABIDO|150131|AV.|LOS ÁLAMOS|-|-|555|-|-|-|-|-|'
    with ZipFile(zip_path, 'w') as archive:
        archive.writestr('padron_reducido_ruc.txt', (
            'RUC|NOMBRE O RAZÓN SOCIAL\n'
            f'20000000001|Buena Empresa S.A.C.|{fields}\n'
            f'20000000002|Nombre Común|{fields}\n'
            f'20000000003|Nombre Comun|{fields}\n'
            f'10000000001|Persona Natural|{fields}\n'
            f'20000000004|Baja|{fields.replace("ACTIVO", "BAJA")}\n'
        ).encode('latin-1'))
    key = company_key('Buena Empresa SAC')
    matches = match_sunat(zip_path, {'Buena Empresa SAC', 'Nombre Común', 'Persona Natural', 'Baja'})
    assert set(matches) == {key, company_key('Nombre Común')}
    assert matches[key]['ruc'] == '20000000001'
    assert matches[key]['match'] == 'exact'
    assert matches[key]['fiscal_address'] == 'AV. LOS ÁLAMOS 555'
    assert matches[key]['ubigeo'] == '150131'
    disputed = matches[company_key('Nombre Común')]
    assert disputed['match'] == 'review'
    assert not disputed['ruc'] and not disputed['fiscal_address']
    assert {c['ruc'] for c in disputed['candidates']} == {'20000000002', '20000000003'}


def test_suffix_is_safe_but_country_conflicts_and_typos_need_review(tmp_path):
    zip_path = tmp_path / 'sunat.zip'
    fields = 'ACTIVO|HABIDO|150131|AV.|LOS ÁLAMOS|-|-|555|-|-|-|-|-|'
    with ZipFile(zip_path, 'w') as archive:
        archive.writestr('padron_reducido_ruc.txt', ('RUC|NOMBRE O RAZÓN SOCIAL\n' + ''.join(
            f'2000000000{i}|{name}|{fields}\n' for i, name in enumerate([
                'COVISIAN PERÚ SOCIEDAD ANÓNIMA', 'MANPOWER PERU S.A.C.', 'MANPOWER PROFESSIONAL SERVICES S.A.C.',
                'QUALITAS LOGISTICA S.A.C.', 'IMPORTANTE EMPRESA DEL SECTOR',
            ], 1)
        )).encode('latin-1'))
    names = {'Covisian Perú', 'Covisian Perú SAC', 'Manpower', 'Qualitas Logisticaa', 'Importante empresa del sector'}
    matches = match_sunat(zip_path, names)
    assert matches[company_key('Covisian Perú')]['match'] == 'legal_suffix'
    assert matches[company_key('Covisian Perú SAC')]['match'] == 'review'
    assert matches[company_key('Qualitas Logisticaa')]['match'] == 'review'
    assert company_key('Importante empresa del sector') not in matches
    key = company_key('Manpower')
    assert matches[key]['match'] == 'review'
    assert [candidate['ruc'] for candidate in matches[key]['candidates']] == ['20000000002', '20000000003']
    matches = match_sunat(zip_path, names, {key: '20000000002'})
    assert matches[key]['match'] == 'confirmed'
    assert matches[key]['ruc'] == '20000000002'


def test_two_names_declared_on_the_same_sunat_row_share_the_ruc(tmp_path):
    zip_path = tmp_path / 'sunat.zip'
    fields = 'ACTIVO|HABIDO|150131|AV.|LOS ÁLAMOS|-|-|555|-|-|-|-|-|'
    with ZipFile(zip_path, 'w') as archive:
        archive.writestr('padron_reducido_ruc.txt', (
            'RUC|NOMBRE O RAZÓN SOCIAL\n'
            f'20000000001|SERVICIOS MINEROS RF S.A.C. - SERMIN RF S.A.C.|{fields}\n'
            f'20000000002|SOCIEDAD ANONIMA - SUCURSAL PERU|{fields}\n'
        ).encode('latin-1'))
    names = {'Servicios Mineros RF SAC', 'Sermin RF', 'Sucursal Peru'}
    records = match_sunat(zip_path, names)
    assert records[company_key('Servicios Mineros RF SAC')]['match'] == 'exact'
    assert records[company_key('Sermin RF')]['match'] == 'legal_suffix'
    assert records[company_key('Sermin RF')]['ruc'] == '20000000001'
    assert not records.get(company_key('Sucursal Peru'), {}).get('ruc')


def test_history_scope_adds_inactive_offers_but_not_merged_or_anonymous(tmp_path, monkeypatch):
    db = tmp_path / 'radar.db'
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript('''
            CREATE TABLE companies (id INT, name TEXT);
            CREATE TABLE jobs (company_id INT, published_at TEXT, is_active INT, application_status TEXT, duplicate_status TEXT);
            INSERT INTO companies VALUES (1, 'Actual'), (2, 'Histórica'), (3, 'Fusionada'), (4, 'Confidencial');
            INSERT INTO jobs VALUES (1, '2026-12-08', 1, NULL, 'canonical'),
                (2, '2026-09-21', 0, 'expired', 'canonical'), (3, '2026-12-08', 1, NULL, 'merged'),
                (4, '2026-12-08', 1, NULL, 'canonical');
        ''')
    monkeypatch.setattr('radar.freshness.visible_date_bounds', lambda _: ('2026-12-02', '2026-12-16'))
    assert company_registry._publication_names(db) == {'Actual'}
    assert company_registry._publication_names(db, all_history=True) == {'Actual', 'Histórica'}


def test_offline_lookup_checks_new_names_once_and_keeps_known_aliases(tmp_path, monkeypatch):
    db = tmp_path / 'radar.db'
    (tmp_path / 'radar.db.sunat.zip').touch()
    monkeypatch.setattr(company_registry, 'database_path', lambda: db)
    monkeypatch.setattr(company_registry, '_publication_names', lambda _: {'Alias', 'New alias', 'Missing'})
    record = {**company_registry._empty_record(), 'ruc': '20000000001', 'match': 'confirmed', 'large': True}
    company_registry._write_snapshot(db, {'alias': record})
    calls = []

    def lookup(_zip, names):
        calls.append(names)
        return {'newalias': {**record, 'match': 'legal_suffix', 'large': False}}

    monkeypatch.setattr(company_registry, 'match_sunat', lookup)
    company_registry.refresh_cached_companies()
    company_registry.refresh_cached_companies()
    assert calls == [{'New alias', 'Missing'}]
    records = company_registry.company_records()
    assert records['alias']['match'] == 'confirmed'
    assert records['newalias']['large']
    assert not records['missing']['ruc'] and not records['missing']['candidates']


def test_smv_uses_annual_individual_pen_amounts_in_thousands():
    row = {'Ejercicio': '2025', 'TipoInformacion': 'Anual Individual', 'Moneda': 'Soles', 'TotalIngreso': 13000}
    assert smv_large_rucs([
        {**row, 'RUC': 'large'}, {**row, 'RUC': 'at_limit', 'TotalIngreso': 12305},
        {**row, 'RUC': 'group', 'TipoInformacion': 'Anual Consolidado'},
        {**row, 'RUC': 'foreign', 'Moneda': 'Dólares'},
        {**row, 'RUC': 'old', 'Ejercicio': '2024'},
    ]) == {'large'}
