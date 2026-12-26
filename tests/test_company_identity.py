from __future__ import annotations

from radar.analysis import (
    _company_breakdown,
    _company_labels,
    compute_analysis_facts,
    job_company_identity,
)
from radar.company_identity import (
    analyze_company_identity,
    is_generic_company,
    is_intermediary_company,
)


def test_generic_company_detection():
    for label in (
        None,
        "",
        "Confidencial",
        "Empresa Confidencial",
        "Importante empresa del sector",
        "Importante empresa del sector industrial",
        "Importante empresa del sector Minero",
        "Empresa del rubro retail",
        "Reconocida empresa automotriz",
        "Somos una importante empresa en el rubro textil",
        "Anónimo S.A.C",
    ):
        assert is_generic_company(label), label

    for real in ("Alicorp", "Backus", "Manpower", "Grupo San Pablo", "PINTURAS ANYPSA"):
        assert not is_generic_company(real), real


def test_intermediary_and_named_client_extraction():
    cases = [
        (
            "Manpower",
            "En Manpower Perú buscamos un Analista de Planeamiento para nuestro cliente Backus en Lima.",
            "Backus",
        ),
        (
            "Grupo Expro",
            "Grupo Expro, por encargo de uno de nuestros principales clientes, Toyota del Perú, se encuentra en la búsqueda de un Asistente.",
            "Toyota del Perú",
        ),
        (
            "Overall Strategy",
            "En Corporativo Overall, buscamos un Analista para nuestro cliente Newell Brands de Perú, importante empresa multinacional.",
            "Newell Brands de Perú",
        ),
        (
            None,
            "Por encargo de nuestro cliente **El Pozito**, buscamos un Coordinador de Compras y Logística.",
            "El Pozito",
        ),
        (
            "Grupo Tawa",
            "Técnico de Aire acondicionado para nuestro cliente LG Requisitos del Perfil: Formación técnica.",
            "LG",
        ),
        (
            "SK",
            "Nuestro cliente, MOSEL, empresa del sector construcción e inmobiliario, se encuentra en la búsqueda de un Jefe.",
            "MOSEL",
        ),
        (
            "Confidencial",
            "Por encargo de nuestro cliente Mapfre nos encontramos en búsqueda de un Analista.",
            "Mapfre",
        ),
    ]
    for publisher, desc, expected in cases:
        res = analyze_company_identity(publisher, desc)
        assert res.is_intermediary is True
        assert res.client_company == expected, (publisher, res)
        assert res.client_source == "client_mention"
        assert res.evidence


def test_intermediary_anonymous_client_and_b2b_false_positive_guard():
    anon = analyze_company_identity(
        "Adecco Perú S.A.",
        "Por encargo de nuestro cliente, importante empresa líder del sector alimentos, buscamos un Analista.",
    )
    assert anon.is_intermediary is True
    assert anon.client_company is None
    assert anon.client_source is None

    # B2B / internal customer copy on a direct employer must NOT be flagged as an intermediary.
    direct = analyze_company_identity(
        "Alicorp",
        "Buscamos asegurar la mejor atención para nuestro cliente interno y la satisfacción de nuestro cliente final.",
    )
    assert direct.is_intermediary is False
    assert direct.client_company is None

    assert is_intermediary_company("ManpowerGroup Perú") is True
    assert is_intermediary_company("Alicorp") is False


def test_description_intro_recovery_for_anonymous_offers():
    res = analyze_company_identity(
        None,
        "En Prima AFP, nos encontramos en la búsqueda de un Analista de Procesos.",
    )
    assert res.client_company == "Prima AFP"
    assert res.client_source == "description_intro"
    assert res.is_intermediary is False

    # Generic openings must not be extracted as company names.
    generic = analyze_company_identity(
        "Importante empresa del sector",
        "En Lima, nos encontramos en búsqueda de un Ingeniero Industrial.",
    )
    assert generic.client_company is None

    # If the recovered company is itself an agency, flag is_intermediary.
    agency = analyze_company_identity(
        "Confidencial",
        "En Grupo Expro buscamos un Supervisor de Almacén.",
    )
    assert agency.client_company == "Grupo Expro"
    assert agency.is_intermediary is True


def test_analysis_facts_and_company_breakdown_attribution(monkeypatch):
    monkeypatch.setattr("radar.company_registry.company_records", dict)
    rows = [
        {
            "id": "1",
            "company": "Manpower",
            "title": "Analista",
            "description": "Buscamos un Analista para nuestro cliente Backus en Lima.",
            "analysis_facts": compute_analysis_facts(
                "Buscamos un Analista para nuestro cliente Backus en Lima.", None, "Manpower"
            ),
        },
        {
            "id": "2",
            "company": "Adecco Perú S.A.",
            "title": "Supervisor",
            "description": "Por encargo de nuestro cliente, importante empresa minera, buscamos un Supervisor.",
            "analysis_facts": compute_analysis_facts(
                "Por encargo de nuestro cliente, importante empresa minera, buscamos un Supervisor.",
                None,
                "Adecco Perú S.A.",
            ),
        },
        {
            "id": "3",
            "company": "Confidencial",
            "title": "Practicante",
            "description": "En Prima AFP, nos encontramos en búsqueda de un Practicante.",
            "analysis_facts": compute_analysis_facts(
                "En Prima AFP, nos encontramos en búsqueda de un Practicante.", None, "Confidencial"
            ),
        },
    ]

    # Slim row (empty description) must still read cached company identity from analysis_facts.
    slim = {**rows[0], "description": ""}
    assert job_company_identity(slim) == (True, "Backus", "client_mention")

    labels = _company_labels(rows)
    assert labels == {"1": "Backus", "2": "Adecco Perú S.A.", "3": "Prima AFP"}

    breakdown, inter_count, client_count = _company_breakdown(rows)
    by_name = {item.value: item for item in breakdown}
    assert inter_count == 2
    assert client_count == 2
    assert by_name["Backus"].is_intermediary is None
    assert by_name["Prima AFP"].is_intermediary is None
    assert by_name["Adecco Perú S.A."].is_intermediary is True
