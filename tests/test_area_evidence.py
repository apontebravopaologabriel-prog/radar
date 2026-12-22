"""Paraphrased occupation boundaries, not a market accuracy estimate."""
from datetime import UTC, datetime

import pytest

from radar.careers import load_pack
from radar.classify import classify
from radar.db.queries import list_jobs
from radar.db.repository import ingest_jobs
from radar.domain.models import RawJob
from radar.enrichment import infer_work_mode
from radar.salary import extract_salary
from radar.taxonomy import infer_relevance

IND = 'industrial_engineering'
SYS = 'sistemas_software'
INFO = 'Información, analítica y sistemas'
OPS = 'Operaciones y productividad'
SUPPLY = 'Supply Chain, logística y compras'


@pytest.mark.parametrize(('market', 'title', 'description', 'expected'), [
    (IND, 'Analista de Gestión Financiera', 'Controlar el presupuesto CAPEX y OPEX. Apoyar la mejora continua.', 'Ingeniería económica y control'),
    (IND, 'Analista Data Projects', 'Automatización de procesos. Gestionar integración de datos.', INFO),
    (IND, 'Analista de Desarrollo UDP', 'Requisitos: costos y presupuestos. Funciones: diseñar prendas de vestir.', 'Diseño de producto y desarrollo'),
    (IND, 'Analista de Propuestas', 'Coordinar con las áreas de logística y compras.', 'Ventas / Comercial'),
    (IND, 'Analista de PCP', 'Elaborar el plan maestro de producción en planta.', OPS),
    (IND, 'Ingeniero MBSE', 'Validar interfaces entre subsistemas.', 'Diseño e ingeniería de sistemas'),
    (IND, 'Analista de Datos de Operaciones', 'Dar seguimiento al abastecimiento. Administrar el Kardex. Controlar inventarios.', SUPPLY),
    (IND, 'Analista tributario', 'Elaborar reportes tributarios mediante Power BI.', 'Otras'),
    (SYS, 'Analista tributario', 'Elaborar reportes tributarios mediante Power BI.', 'Otras'),
    (SYS, 'Analista Funcional Odoo Supply Chain', 'Configurar los módulos de Odoo.', 'Análisis de sistemas y producto'),
    (SYS, 'BI Developer', 'Build dashboards. Requirements: Python, Java.', 'Data / BI'),
    (SYS, 'Analista', 'Requisitos: implementar software. Funciones: coordinar despachos.', 'Otras'),
    (SYS, 'Analista', 'Requisitos: Excel. Funciones: construir dashboards. Beneficios: cursos de software.', 'Data / BI'),
    (SYS, 'Analista', 'Experiencia en implementar software. Elaborar reportes en Power BI.', 'Otras'),
])
def test_occupational_boundaries(market, title, description, expected):
    raw = RawJob('test', title, 'Demo', 'https://example.com', description=description)
    pack = load_pack(market)
    result = classify(raw, pack)
    assert result.primary_area.value == expected
    if expected not in {'Otras', 'Ventas / Comercial'}:
        assert infer_relevance(raw, expected, pack).tier != 'out_of_focus'


def test_optional_secondary_filter_is_market_specific_and_does_not_duplicate():
    pack = load_pack(IND)
    assert len(pack.core_areas | pack.adjacent_areas) == 14
    job = RawJob('test', 'Analista de Compras', 'Demo', 'https://example.com/bridge',
                 description='Gestionar proveedores. Construir dashboards en Power BI.', published_at=datetime.now(UTC))
    ingest_jobs([job])
    assert not list_jobs(market_id=IND, area=INFO)
    matches = list_jobs(market_id=IND, area=INFO, include_secondary=True)
    assert [row['primary_area'] for row in matches] == [SUPPLY]
    assert not list_jobs(market_id=SYS, area=INFO, include_secondary=True)


def test_focus_and_other_area_groups_use_profile_without_overlap(monkeypatch):
    monkeypatch.setattr('radar.db.queries.get_profile', lambda: {'target_roles': [SUPPLY]})
    today = datetime.now(UTC)
    ingest_jobs([
        RawJob('test', 'Analista de Compras', 'Demo', 'https://example.com/focus', published_at=today),
        RawJob('test', 'Analista de Mejora Continua', 'Demo', 'https://example.com/other', published_at=today),
        RawJob('test', 'Chofer', 'Demo', 'https://example.com/out', published_at=today),
    ])
    assert [j['url'] for j in list_jobs(market_id=IND, area='@focus')] == ['https://example.com/focus']
    assert [j['url'] for j in list_jobs(market_id=IND, area='@other')] == ['https://example.com/other']
    assert len(list_jobs(market_id=IND, area='@all', relevance_tier='market')) == 2
    bridge = RawJob('test', 'Analista de Mejora Continua', 'Demo', 'https://example.com/bridge-focus',
                    description='Optimizar procesos en planta y gestionar compras e inventarios Kardex.', published_at=today)
    ingest_jobs([bridge])
    assert 'https://example.com/bridge-focus' in {j['url'] for j in list_jobs(market_id=IND, area='@focus', include_secondary=True)}
    assert 'https://example.com/bridge-focus' in {j['url'] for j in list_jobs(area='@focus', include_secondary=True)}


def test_base_pay_and_modality_are_job_conditions():
    assert extract_salary('Sueldo mensual: S/ 1800. Bono variable de S/ 1000 a S/ 2500.').minimum == 1800
    assert extract_salary('Ingresos hasta S/ 3200.') is None
    assert extract_salary('Sueldo básico de S/ 1800.', 'Ingresos S/ 2400').minimum == 1800
    raw = RawJob('test', 'Analista', 'Demo', 'https://example.com', description='Presencial. Canal mixto y soporte remoto.')
    assert infer_work_mode(raw) == 'onsite'
