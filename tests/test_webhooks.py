import json
import os
import subprocess
from unittest import mock

import pytest

import episeerr
import media_processor


@pytest.fixture
def client():
    return episeerr.app.test_client()


def _ok(*a, **k):
    return subprocess.CompletedProcess(a, 0, '', '')


def test_tautulli_text_plain_runs_webhook_mode(client):
    body = json.dumps({'plex_title': 'Show', 'plex_season_num': '1', 'plex_ep_num': '2'})
    with mock.patch('subprocess.run', side_effect=_ok) as run:
        r = client.post('/webhook', data=body, content_type='text/plain')
    assert r.status_code == 200
    cmd = run.call_args[0][0]
    assert cmd[2] == '--webhook'
    assert os.path.basename(cmd[3]).startswith('webhook-')
    assert run.call_args[1]['timeout'] == 300
    assert not os.path.exists(cmd[3])


def test_unique_payload_files(client):
    paths = []
    with mock.patch('subprocess.run', side_effect=lambda c, **k: paths.append(c[3]) or _ok()):
        for _ in range(2):
            client.post('/webhook', json={'plex_title': 'S', 'plex_season_num': '1', 'plex_ep_num': '1'})
    assert paths[0] != paths[1]


def test_empty_body_400(client):
    with mock.patch('subprocess.run') as run:
        r = client.post('/webhook', data='', content_type='text/plain')
        r2 = client.post('/webhook', data='{bad', content_type='text/plain')
    assert r.status_code == 400 and r2.status_code == 400
    run.assert_not_called()


def test_nonzero_exit_500(client):
    bad = subprocess.CompletedProcess([], 1, '', 'boom')
    with mock.patch('subprocess.run', return_value=bad):
        r = client.post('/webhook', json={'plex_title': 'S', 'plex_season_num': '1', 'plex_ep_num': '1'})
    assert r.status_code == 500


def test_timeout_500_and_file_removed(client):
    seen = []

    def boom(cmd, **k):
        seen.append(cmd[3])
        raise subprocess.TimeoutExpired(cmd, 300)
    with mock.patch('subprocess.run', side_effect=boom):
        r = client.post('/webhook', json={'plex_title': 'S', 'plex_season_num': '1', 'plex_ep_num': '1'})
    assert r.status_code == 500
    assert not os.path.exists(seen[0])


def test_sonarr_test_event_no_calls(client, mock_requests):
    r = client.post('/sonarr-webhook', json={'eventType': 'Test'})
    assert r.status_code == 200
    assert r.get_json() == {'status': 'ok', 'message': 'test ok'}
    for m in (mock_requests.get, mock_requests.post, mock_requests.put, mock_requests.delete):
        m.assert_not_called()


def test_sonarr_other_event_ignored(client, mock_requests):
    r = client.post('/sonarr-webhook', json={'eventType': 'Grab', 'series': {'id': 1}})
    assert r.status_code == 200
    assert r.get_json()['message'] == 'ignored'
    mock_requests.get.assert_not_called()


def test_main_no_args_is_cleanup_only():
    with mock.patch.object(media_processor, 'run_unified_cleanup') as cleanup, \
            mock.patch.object(media_processor, 'process_episodes_for_webhook') as proc:
        assert media_processor.main([]) == 0
    cleanup.assert_called_once()
    proc.assert_not_called()


@pytest.mark.parametrize('content', [None, 'not json', '{"server_title": ""}'])
def test_main_bad_payload_never_cleans_up(tmp_path, content):
    path = tmp_path / 'p.json'
    if content is not None:
        path.write_text(content)
    with mock.patch.object(media_processor, 'run_unified_cleanup') as cleanup:
        assert media_processor.main(['--webhook', str(path)]) == 1
    cleanup.assert_not_called()
    assert not path.exists()


def test_main_webhook_mode_processes_and_deletes(tmp_path):
    path = tmp_path / 'p.json'
    path.write_text(json.dumps({'server_title': 'Show', 'server_season_num': '1', 'server_ep_num': '2'}))
    rule = {'series': {'7': {}}}
    with mock.patch.object(media_processor, 'run_unified_cleanup') as cleanup, \
            mock.patch.object(media_processor, 'get_series_id', return_value=7), \
            mock.patch.object(media_processor, 'load_config', return_value={'rules': {'r': rule}}), \
            mock.patch.object(media_processor, 'process_episodes_for_webhook') as proc:
        assert media_processor.main(['--webhook', str(path)]) == 0
    proc.assert_called_once_with(7, 1, 2, rule)
    cleanup.assert_not_called()
    assert not path.exists()


def test_jellyfin_playback_stop_stops_polling_for_session(client):
    body = {'NotificationType': 'PlaybackStop', 'Id': 'sess-1', 'SeriesName': 'Show',
            'SeasonNumber': 1, 'EpisodeNumber': 2, 'NotificationUsername': 'u'}
    with mock.patch('media_processor.stop_jellyfin_polling', return_value=True) as stop:
        r = client.post('/jellyfin-webhook', json=body)
    assert r.status_code == 200
    stop.assert_called_once_with('sess-1')


def _sonarr_get(tags):
    def get(url, **k):
        resp = mock.Mock(ok=True, status_code=200)
        if url.endswith('/api/v3/tag'):
            resp.json.return_value = tags
        elif '/api/v3/series/' in url:
            resp.json.return_value = {'seasons': []}
        else:
            resp.json.return_value = []
        return resp
    return get


def _series_add(client, series_tags):
    cfg = {'default_rule': 'default', 'rules': {'default': {'series': {}}}}
    with mock.patch('episeerr.mutate_config', side_effect=lambda fn: fn(cfg)) as mut, \
            mock.patch('episeerr_utils.unmonitor_series', return_value=True), \
            mock.patch('episeerr_utils.check_and_cancel_unmonitored_downloads'):
        r = client.post('/sonarr-webhook', json={
            'eventType': 'SeriesAdd',
            'series': {'id': 5, 'title': 'Show', 'tvdbId': None, 'tags': series_tags}})
    return r, mut


def test_sonarr_seriesadd_uses_live_default_tag_id(client, mock_requests, monkeypatch):
    import episeerr_utils
    monkeypatch.setattr(episeerr_utils, 'EPISEERR_DEFAULT_TAG_ID', 7)
    monkeypatch.setattr(episeerr_utils, 'EPISEERR_SELECT_TAG_ID', None)
    mock_requests.get.side_effect = _sonarr_get([])
    mock_requests.put.return_value = mock.Mock(ok=True)
    r, mut = _series_add(client, [7])
    assert r.status_code == 200
    assert r.get_json().get('message') != 'Series has no episeerr tags, no processing needed'
    mut.assert_called_once()


API_SERIES = {'id': 5, 'title': 'Show', 'qualityProfileId': 1,
              'seasons': [{'seasonNumber': 1, 'monitored': True}], 'tags': [5, 9]}


def _sonarr_get_full(tags, api_series=API_SERIES):
    base = _sonarr_get(tags)

    def get(url, **k):
        if url.endswith('/api/v3/series/5'):
            resp = mock.Mock(ok=True, status_code=200)
            resp.json.return_value = json.loads(json.dumps(api_series))
            return resp
        return base(url, **k)
    return get


TAG_LIST = [{'id': 5, 'label': 'episeerr_default'}, {'id': 9, 'label': 'other'}]


def test_sonarr_seriesadd_removes_tag_when_tags_are_ids(client, mock_requests):
    mock_requests.get.side_effect = _sonarr_get_full(TAG_LIST)
    mock_requests.put.return_value = mock.Mock(ok=True)
    r, _ = _series_add(client, [5, 9])
    assert r.status_code == 200
    payload = mock_requests.put.call_args[1]['json']
    assert payload['qualityProfileId'] == 1
    assert payload['seasons'] == API_SERIES['seasons']
    assert payload['tags'] == [9]


def test_sonarr_seriesadd_removes_tag_when_tags_are_labels(client, mock_requests):
    mock_requests.get.side_effect = _sonarr_get_full(TAG_LIST)
    mock_requests.put.return_value = mock.Mock(ok=True)
    r, _ = _series_add(client, ['episeerr_default', 'other'])
    assert r.status_code == 200
    payload = mock_requests.put.call_args[1]['json']
    assert payload['qualityProfileId'] == 1
    assert payload['seasons'] == API_SERIES['seasons']
    assert payload['tags'] == [9]


def test_sonarr_seriesadd_skips_put_when_series_get_fails(client, mock_requests):
    base = _sonarr_get(TAG_LIST)

    def get(url, **k):
        if url.endswith('/api/v3/series/5'):
            return mock.Mock(ok=False, status_code=500)
        return base(url, **k)
    mock_requests.get.side_effect = get
    mock_requests.put.return_value = mock.Mock(ok=True)
    r, _ = _series_add(client, ['episeerr_default', 'other'])
    assert r.status_code == 200
    mock_requests.put.assert_not_called()
