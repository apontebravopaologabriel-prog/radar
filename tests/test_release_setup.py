import io
import json
import subprocess
import sys
import zipfile
from unittest.mock import Mock

import pytest
from fpdf import FPDF

from radar.cv import import_cv as cv_import
from radar.db.database import connection
from radar.db.queries import get_profile
from radar.geolocation import LIMA_PLACES, infer_location
from radar.sources.computrabajo import ComputrabajoSource

TEXT = 'Ana Perez\nana@example.test\n+51 987654321\nFormación académica\nEstudiante de Ingeniería Industrial\nExperiencia laboral\nAnalista | ACME\n2023-01 - 2024-12\nHabilidades\nExcel y SQL'


def word(text):
    from xml.sax.saxutils import escape

    output = io.BytesIO()
    xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + ''.join('<w:p><w:r><w:t>'+escape(line)+'</w:t></w:r></w:p>' for line in text.splitlines()) + '</w:body></w:document>'
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('word/document.xml', xml)
    return output.getvalue()


def draft():
    return cv_import.preview(word(TEXT), 'cv.docx', 'industrial_engineering')


def test_document_preview_is_local_and_does_not_modify_profile():
    result = draft()
    assert result['name'] == 'Ana Perez' and result['contact']['email'] == 'ana@example.test'
    assert result['education'][0]['status'] == 'estudiante'
    assert result['experience'][0]['from'] == '2023-01'
    assert 'Excel' in result['detected_skills'] and 'skills' not in result
    assert get_profile() is None


def test_pdf_extraction_and_empty_scan_error():
    pdf = FPDF(); pdf.add_page(); pdf.set_font('Helvetica', size=12)
    pdf.multi_cell(0, 7, TEXT.replace('Ingeniería', 'Ingenieria').replace('Formación', 'Formacion'))
    assert 'Ana Perez' in cv_import.extract_text(bytes(pdf.output()), 'CV.pdf')
    blank = FPDF(); blank.add_page()
    with pytest.raises(ValueError, match='texto legible'):
        cv_import.extract_text(bytes(blank.output()), 'scan.pdf')


def test_invalid_documents_are_rejected():
    for name, data in [('cv.doc', b'doc'), ('cv.docx', b'PKbad'), ('cv.pdf', b'%PDF-broken')]:
        with pytest.raises(ValueError):
            cv_import.extract_text(data, name)
    with pytest.raises(ValueError, match='8 MB'):
        cv_import.extract_text(b'x'*(cv_import.MAX_BYTES+1), 'cv.pdf')


def test_confirm_and_reimport_preserve_profile_facts(tmp_path):
    value = draft()
    cv_import.save_draft(value)
    assert cv_import.status()['draft']['name'] == 'Ana Perez'
    cv_import.apply(value)
    assert cv_import.status() == {'completed': True, 'draft': None}
    assert get_profile()['skills'] == {}
    cv_import.apply(value)
    profile = json.loads((tmp_path/'radar.db').with_name('cv_master.json').read_text())
    assert len(profile['experience']) == 1 and len(profile['education']) == 1
    assert profile['experience'][0]['company'] == 'ACME'


def test_import_file_failure_rolls_back_database(monkeypatch):
    monkeypatch.setattr(cv_import.cv_edit, '_backup_and_write', Mock(side_effect=OSError('disk full')))
    with pytest.raises(OSError):
        cv_import.apply(draft())
    assert get_profile() is None
    with connection() as conn:
        assert not conn.execute("SELECT 1 FROM app_settings WHERE key='setup_completed_v1'").fetchone()


def test_stdio_transport_works_with_actual_pipe_and_correlates_ids():
    code = "import sys,json\nfor line in sys.stdin:\n d=json.loads(line); print(json.dumps({'id':999,'result':{}}),flush=True); print(json.dumps({'id':d['id'],'result':{'ok':True}}),flush=True)"
    proc = subprocess.Popen([sys.executable, '-u', '-c', code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert ComputrabajoSource()._rpc(proc, 1, 'initialize', {}, timeout=2) == {'ok': True}
        assert ComputrabajoSource()._rpc(proc, 2, 'tools/call', {}, timeout=2) == {'ok': True}
    finally:
        proc.terminate(); proc.wait(timeout=5)


def test_stdio_timeout_is_bounded():
    proc = subprocess.Popen([sys.executable, '-u', '-c', 'import time; time.sleep(10)'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        with pytest.raises(TimeoutError):
            ComputrabajoSource()._rpc(proc, 1, 'initialize', {}, timeout=.05)
    finally:
        proc.terminate(); proc.wait(timeout=5)


def test_native_source_does_not_require_node(monkeypatch):
    from radar.sources import computrabajo_native

    monkeypatch.delenv('RADAR_COMPUTRABAJO_COMMAND', raising=False)
    monkeypatch.delenv('RADAR_COMPUTRABAJO_TRANSPORT', raising=False)
    monkeypatch.setattr(computrabajo_native, 'search', lambda *args, **kw: [])
    assert ComputrabajoSource().native
    assert ComputrabajoSource().search('analista', 'Lima') == []


def test_desktop_remembers_first_run_in_its_own_state_directory(monkeypatch, tmp_path):
    from radar import app

    renderer = Mock()
    monkeypatch.setitem(sys.modules, 'webview', renderer)
    assert app.open_window('http://127.0.0.1:8100/radar')
    renderer.start.assert_called_once_with(private_mode=False, storage_path=str(tmp_path / 'state' / 'webview'))


def test_renderer_failure_opens_browser(monkeypatch):
    from radar import app

    monkeypatch.setitem(sys.modules, 'webview', Mock(create_window=Mock(side_effect=RuntimeError('no runtime'))))
    opened = Mock(); monkeypatch.setattr(app.webbrowser, 'open', opened)
    assert not app.open_window('http://127.0.0.1:8100/radar')
    opened.assert_called_once()


def test_place_catalog_covers_geometry_and_resolves_ambiguity():
    assert len(LIMA_PLACES) == 50 and len({p['id'] for p in LIMA_PLACES}) == 50
    assert infer_location('Bellavista, Callao').label == 'Bellavista'
    assert infer_location('Mi Perú, Callao').label == 'Mi Perú'
    assert infer_location('San Martín, Perú').precision == 'department'
    assert infer_location('Huachipa').place_id == infer_location('Lurigancho-Chosica').place_id


def test_cv_mention_at_work_is_not_invented_education():
    result = cv_import.parse_text('Ana Perez\nExperiencia laboral\nTrabajé con estudiantes de Ingeniería Industrial en ACME.\nExcel avanzado', 'industrial_engineering')
    assert result['education'] == []


def test_preview_and_confirmation_api_are_separate():
    from fastapi.testclient import TestClient

    from radar.api import app

    client = TestClient(app)
    response = client.post('/api/me/cv/preview', data={'career_id':'industrial_engineering'}, files={'file':('CV.docx', word(TEXT))})
    assert response.status_code == 200 and get_profile() is None
    value = response.json()
    assert client.put('/api/me/setup/draft', json=value).status_code == 200
    assert client.post('/api/me/setup/confirm', json=value).status_code == 200
    assert client.get('/api/me/setup').json()['completed']


def test_geographic_scope_filters_before_limit():
    from datetime import UTC, datetime

    from radar.db.queries import list_jobs
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob

    for location in ('Arequipa', 'Bellavista, Callao', 'Perú', 'Lima'):
        ingest_jobs([RawJob('test','Analista de procesos','ACME','https://example.test/'+location,
                            location=location, description='Excel y mejora continua',published_at=datetime.now(UTC))])
    assert len(list_jobs(geo_scope='lima_callao')) == 2
    assert len(list_jobs(geo_scope='lima_callao', limit=1)) == 1
    assert len(list_jobs()) == 4


def test_reference_score_uses_selected_market_projection():
    from datetime import UTC, datetime

    from radar.db.queries import recommendations
    from radar.db.repository import ingest_jobs, recompute_scores, save_profile
    from radar.domain.models import RawJob
    from radar.settings import set_setting

    ingest_jobs([RawJob('test','Desarrollador backend Python','ACME','https://example.test/dev',
                       location='Lima',description='Desarrollar aplicaciones y APIs backend con Python.',published_at=datetime.now(UTC))])
    set_setting('career', 'sistemas_software')
    profile_id=save_profile('Ana',None,['Desarrollo de software'],['Lima'],[],{})
    recompute_scores(profile_id)
    [job]=recommendations()['jobs']
    assert job['fit_assessment']['market_id'] == 'sistemas_software'
    assert job['fit_assessment']['dimensions']['area']['status'] == 'met'
    assert any(s['name']=='Python' for s in job['fit_assessment']['skills'])


def test_spanish_months_do_not_invent_missing_months():
    assert cv_import.dates_in('enero 2023 - diciembre 2024') == ['2023-01','2024-12']
    assert cv_import.dates_in('2023 - actualidad') == ['2023','actual']
    result=cv_import.parse_text('Ana Perez\nExperiencia laboral\nAnalista de procesos\nEmpresa: ACME SAC\nenero 2023 - diciembre 2024\n• Reportes de Excel\nHabilidades\nExcel', 'industrial_engineering')
    assert result['experience'][0]['company']=='ACME SAC'
    assert result['experience'][0]['to']=='2024-12'


def test_update_check_caches_validates_url_and_notifies_once(monkeypatch):
    from radar import updates

    assert updates.is_newer('1.2.0', '1.1.0') is True
    assert updates.is_newer('1.1.0', '1.1.0') is False
    assert updates.is_newer('1.0.9', '1.1.0') is False
    assert updates._safe_release_url('https://evil.example/payload.exe', 'o/r') == 'https://github.com/o/r/releases/latest'
    assert updates._safe_asset_url('https://evil.example/Radar-Setup-9.9.0.exe', 'o/r') is None
    assert updates._safe_asset_url('https://github.com/o/r/releases/download/v9.9.0/Radar-Setup-9.9.0.exe', 'o/r') is not None

    calls = []
    sent = []
    monkeypatch.setattr(updates, '_fetch_latest_release', lambda repo: calls.append(repo) or {
        'latest': '9.9.0',
        'url': f'https://github.com/{repo}/releases/tag/v9.9.0',
        'installer_name': 'Radar-Setup-9.9.0.exe',
        'installer_url': f'https://github.com/{repo}/releases/download/v9.9.0/Radar-Setup-9.9.0.exe',
        'checksums_url': f'https://github.com/{repo}/releases/download/v9.9.0/SHA256SUMS.txt',
    })
    monkeypatch.setattr(updates, 'notify', lambda title, msg: sent.append((title, msg)) or True)
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)

    first = updates.check_for_update()
    second = updates.check_for_update()
    assert first['update_available'] is True and first['latest'] == '9.9.0'
    assert second == first
    assert len(calls) == 1  # served from 15 min cache on second check
    assert len(sent) == 1   # OS notified at most once per release

    from fastapi.testclient import TestClient

    from radar.api import app

    forced = TestClient(app).get('/api/updates/check?force=true')
    assert forced.status_code == 200 and forced.json()['latest'] == '9.9.0'
    assert len(calls) == 2  # force=true bypasses the cache
    assert len(sent) == 1   # still notifies OS only once per version


def test_self_update_verifies_sha256_before_launching_installer(monkeypatch, tmp_path):
    import hashlib

    from fastapi.testclient import TestClient

    from radar import updates
    from radar.api import app

    monkeypatch.setattr(updates, '_install_state', {'status': 'idle', 'progress': 0, 'version': None, 'error': None})
    # Non-Windows/non-frozen rejects self-update cleanly.
    monkeypatch.setattr(updates, 'can_self_update', lambda: False)
    assert TestClient(app).post('/api/updates/install').status_code == 400

    payload = b'fake-installer-binary-bytes'
    good_hash = hashlib.sha256(payload).hexdigest()
    launched = []
    exited = []
    monkeypatch.setattr(updates.tempfile, 'gettempdir', lambda: str(tmp_path))
    monkeypatch.setattr(updates, '_launch_windows_updater', lambda p: launched.append(p))
    monkeypatch.setattr(updates, '_schedule_exit', lambda: exited.append(True))

    # Mismatched SHA-256 deletes file and refuses to launch installer.
    monkeypatch.setattr(updates, '_download_bytes', lambda url, limit: f"{'0' * 64}  Radar-Setup-9.9.0.exe\n".encode())
    def write_installer(url, dest, on_progress):
        dest.write_bytes(payload)
        on_progress(50)
        return good_hash
    monkeypatch.setattr(updates, '_download_installer', write_installer)
    updates._run_install('9.9.0', 'Radar-Setup-9.9.0.exe', 'https://github.com/o/r/releases/download/v9.9.0/Radar-Setup-9.9.0.exe', 'https://github.com/o/r/releases/download/v9.9.0/SHA256SUMS.txt')
    assert updates.install_status()['status'] == 'failed'
    assert 'SHA-256' in (updates.install_status()['error'] or '')
    assert launched == [] and not (tmp_path / 'radar-updates' / 'Radar-Setup-9.9.0.exe').exists()

    # Valid SHA-256 hands off to the detached updater and schedules exit.
    monkeypatch.setattr(updates, '_download_bytes', lambda url, limit: f"{good_hash.upper()}  Radar-Setup-9.9.0.exe\n".encode())
    updates._run_install('9.9.0', 'Radar-Setup-9.9.0.exe', 'https://github.com/o/r/releases/download/v9.9.0/Radar-Setup-9.9.0.exe', 'https://github.com/o/r/releases/download/v9.9.0/SHA256SUMS.txt')
    assert updates.install_status()['status'] == 'installing'
    assert len(launched) == 1 and exited == [True]
    assert launched[0].read_bytes() == payload


def test_windows_packaging_embeds_icon_and_enables_desktop_shortcut():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert (root / 'packaging' / 'radar.ico').is_file()
    iss = (root / 'packaging' / 'radar.iss').read_text(encoding='utf-8')
    assert 'SetupIconFile=radar.ico' in iss
    desktop_line = next(line for line in iss.splitlines() if 'Name: "desktopicon"' in line)
    assert 'unchecked' not in desktop_line
    spec = (root / 'packaging' / 'radar.spec').read_text(encoding='utf-8')
    assert 'radar.ico' in spec and 'icon=exe_icon' in spec
