import io
import json
from unittest.mock import patch

from fastapi.testclient import TestClient
from server.app import create_app
from server.config import Settings
from test_core import register, registration
from shared.time_sync import fetch_sfc_time, valid_endpoint
from client.time_sync import sync_time


def test_sfc_time_is_validated_and_applied_without_shell():
    response = io.BytesIO(json.dumps(json.dumps({'data': {'TIME': '2026-12-28 10:20:30'}})).encode())
    with patch('shared.time_sync.urlopen', return_value=response) as request:
        assert fetch_sfc_time('http://sfc.local/time', 'DUT') == '2026-12-28 10:20:30'
        assert json.loads(request.call_args.args[0].data)['data_type'] == 'GET_SFC_TIME'
    with patch('client.time_sync.fetch_sfc_time', return_value='2026-12-28 10:20:30'), \
         patch('client.time_sync.shutil.which', return_value=None), patch('client.time_sync.subprocess.run') as run:
        sync_time('http://sfc.local/time', 'DUT')
        assert run.call_args.args[0] == ['date', '--set', '2026-12-28 10:20:30']
        assert 'shell' not in run.call_args.kwargs
    assert not valid_endpoint('file:///etc/passwd')


def test_queue_time_sync_for_offline_and_online_devices(tmp_path, monkeypatch):
    import server.time_sync as sync
    monkeypatch.setattr(sync, '__file__', str(tmp_path / 'time_sync.py'))
    (tmp_path / 'time_sync.ini').write_text('[SFC]\nurl=http://sfc.local/time\ndut_id=DUT\n', encoding='utf-8')
    settings = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'db.sqlite'}",
                        data_dir=tmp_path / 'data', enrollment_token='enrollment-test')
    app = create_app(settings, create_tables=True)
    try:
        with TestClient(app) as api:
            first, second = registration('ST01'), registration('ST02')
            register(api, first).raise_for_status()
            register(api, second).raise_for_status()
            assert api.post('/api/v1/time-sync').json()['queued'] == 2
            assert api.post('/api/v1/time-sync').json()['queued'] == 0
            auth = {'Authorization': 'Bearer ' + first['credential']}
            job = api.post('/api/v1/agents/time-sync/claim', headers=auth).json()
            assert job['url'] == 'http://sfc.local/time'
            assert api.post('/api/v1/agents/time-sync/claim', headers=auth).json() is None
            api.post(f"/api/v1/agents/time-sync/{job['id']}/result", headers=auth,
                     json={'status': 'success', 'detail': 'OK'}).raise_for_status()
            jobs = api.get('/api/v1/time-sync').json()['jobs']
            assert sorted(j['status'] for j in jobs) == ['queued', 'success']
    finally:
        app.state.engine.dispose()
