from radar import feed
from radar.markets import save_search_profile
from radar.requirements import education_assessment, education_paths

EDUCATION = [
    {"program": "Administración Industrial", "degree": "Profesional Técnico", "status": "Titulado"},
    {"program": "Ingeniería Industrial", "status": "Último ciclo"},
]


def test_technical_and_student_paths_are_separate_from_university_degree():
    for requirement, status in [
        ("Técnico, Bachiller o Licenciado de Administración, Sistemas o afines.", "met"),
        ("Técnico titulado en Administración de Empresas o afines.", "met"),
        ("Estudios superiores o en curso de Ingeniería Industrial.", "met"),
        ("Bachiller universitario en Ingeniería Industrial o afines.", "missing"),
        ("Técnico en mecánica.", "missing"),
    ]:
        assert education_assessment(requirement, {"education": EDUCATION})["status"] == status


def test_education_filter_uses_description_evidence():
    assert education_paths("Egresado(a) técnico o universitario de Logística.") == {"technical"}
    assert education_paths("Estudios técnicos concluidos, universitario en curso o egresado de carreas afines.") == {"technical", "in_progress"}
    assert education_paths("Estudiante de últimos semestres o egresado en Administración.") == {"in_progress"}
    assert education_paths("Estudios universitarios inconclusos o técnicos concluidos.") == {"technical", "in_progress"}
    assert not education_paths("Brindar soporte técnico en planta. Elaborar propuestas técnicas/económicas.")
    assert not education_paths("Bachiller universitario. Mantener el registro de proyectos en curso.")


def test_preferred_favorites_require_evidence_not_just_a_high_score(monkeypatch):
    save_search_profile('industrial_engineering', {'priority': {'min_salary': 2400, 'regime': 'general',
        'schedule': 'daytime', 'weekday_end': '18:45', 'saturday_end': '13:15',
        'avoid_license': True, 'avoid_temporary': True}})
    monkeypatch.setattr(feed, "get_profile", dict)
    monkeypatch.setattr("radar.cv.store.load_profile", lambda: {"education": EDUCATION})
    monkeypatch.setattr("radar.evaluation.company_records", lambda: {"registrada": {"remype": True}})
    job = {"description": "Requisitos: Técnico en Administración. Planilla régimen general. "
           "Horario: Lunes a viernes de 9am a 6pm.", "title": "Analista de datos",
           "salary_min": 2500, "salary_currency": "PEN", "salary_period": "mensual"}
    assert feed.preferred_favorites([job]) == [job]
    for changes in [
        {"description": job["description"].replace("régimen general", "MYPE")},
        {"description": job["description"].replace("Planilla régimen general. ", "")},
        {"description": job["description"].replace("6pm", "7pm")},
        {"description": job["description"].replace("6pm.", "6pm y sábados de 8am a 1:30pm.")},
        {"description": job["description"] + " Licencia de conducir indispensable."},
        {"employment_type": "Contrato por Obra Determinada o Servicio Específico"},
        {"company": "Registrada"},
        {"salary_min": None},
    ]:
        assert feed.preferred_favorites([job | changes]) == [], changes
    later = job | {'description': job['description'].replace('6pm.', '6:45pm y sábados de 8am a 1:15pm.')}
    assert feed.preferred_favorites([later]) == [later]
