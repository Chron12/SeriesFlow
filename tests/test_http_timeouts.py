"""No direct requests.* calls; shared session config; Sonarr failure isolation."""
import ast
import json
import os
import time
from unittest import mock

import pytest
import requests

import http_client
import media_processor

MODULES = ['episeerr.py', 'media_processor.py', 'episeerr_utils.py', 'sonarr_utils.py']
BANNED = {'get', 'post', 'put', 'delete', 'patch', 'request'}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize('module', MODULES)
def test_no_direct_requests_calls(module):
    with open(os.path.join(ROOT, module)) as f:
        tree = ast.parse(f.read())
    offenders = [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in BANNED
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == 'requests'
    ]
    assert offenders == []


def test_session_defaults():
    adapter = http_client.session.get_adapter('http://sonarr.test')
    retry = adapter.max_retries
    assert retry.total == 3
    assert 'POST' not in retry.allowed_methods
    assert 'GET' in retry.allowed_methods
    with mock.patch.object(requests.Session, 'request') as base:
        http_client.session.get('http://x.test')
        assert base.call_args.kwargs['timeout'] == http_client.DEFAULT_TIMEOUT
        http_client.session.get('http://x.test', timeout=3)
        assert base.call_args.kwargs['timeout'] == 3


def _resp(payload, ok=True):
    r = mock.Mock()
    r.ok = ok
    r.status_code = 200 if ok else 500
    r.json.return_value = payload
    return r


def _setup_dormant(monkeypatch):
    config = {'rules': {'r': {'dormant_days': 10, 'series': {'1': {}, '2': {}}}}}
    monkeypatch.setattr(media_processor, 'load_config', lambda: config)
    monkeypatch.setattr(media_processor, 'load_global_settings', lambda: {})
    monkeypatch.setattr(
        media_processor, 'get_activity_date_with_hierarchy',
        lambda *a, **k: int(time.time()) - 100 * 86400)
    monkeypatch.setattr(media_processor, 'delete_episodes_in_sonarr_with_logging',
                        mock.Mock())


def test_connection_error_skips_only_that_series(mock_requests, monkeypatch, caplog):
    _setup_dormant(monkeypatch)

    def fake_get(url, *a, **k):
        if url.endswith('/api/v3/series'):
            return _resp([{'id': 1, 'title': 'A'}, {'id': 2, 'title': 'B'}])
        if url.endswith('seriesId=1'):
            raise requests.exceptions.ConnectionError('reset')
        return _resp([{'id': 20, 'hasFile': True, 'episodeFileId': 200,
                       'seasonNumber': 1, 'episodeNumber': 1}])

    mock_requests.get.side_effect = fake_get
    with caplog.at_level('WARNING'):
        media_processor.run_dormant_cleanup()

    deleted = media_processor.delete_episodes_in_sonarr_with_logging
    assert deleted.call_count == 1
    assert deleted.call_args.args[2] == 'B'
    assert any(r.levelname == 'WARNING' and 'series 1' in r.getMessage()
               for r in caplog.records)


@pytest.mark.parametrize('failure', [
    requests.exceptions.ConnectionError('down'),
    requests.exceptions.Timeout('slow'),
    _resp(None, ok=False),
])
def test_sonarr_down_no_cache_makes_no_deletes(mock_requests, monkeypatch, failure):
    _setup_dormant(monkeypatch)
    if isinstance(failure, Exception):
        mock_requests.get.side_effect = failure
    else:
        mock_requests.get.return_value = failure

    with pytest.raises(media_processor.SonarrUnavailable):
        media_processor.get_cached_series()
    assert media_processor.run_unified_cleanup() == 0
    assert media_processor.run_dormant_cleanup() == 0
    assert media_processor.run_grace_watched_cleanup() == 0
    assert media_processor.run_grace_unwatched_cleanup() == 0
    mock_requests.delete.assert_not_called()
    assert media_processor.delete_episodes_in_sonarr_with_logging.call_count == 0


def test_stale_cache_used_when_sonarr_down(mock_requests):
    series = [{'id': 1}]
    media_processor._series_cache = series
    media_processor._series_cache_time = time.time() - 1800
    mock_requests.get.side_effect = requests.exceptions.ConnectionError('x')
    assert media_processor.get_cached_series() == series


def test_stale_cache_too_old_raises(mock_requests):
    media_processor._series_cache = [{'id': 1}]
    media_processor._series_cache_time = time.time() - 7200
    mock_requests.get.side_effect = requests.exceptions.ConnectionError('x')
    with pytest.raises(media_processor.SonarrUnavailable):
        media_processor.get_cached_series()


def test_disk_space_failure_logs_warning_returns_none(mock_requests, caplog):
    mock_requests.get.side_effect = ConnectionResetError('reset')
    with caplog.at_level('WARNING'):
        assert media_processor.get_sonarr_disk_space() is None
    levels = [r.levelname for r in caplog.records if 'disk space' in r.getMessage()]
    assert levels == ['WARNING']


def test_activity_update_unknown_series_logs_info(tmp_path, monkeypatch, caplog):
    cfg = tmp_path / 'config.json'
    cfg.write_text(json.dumps({'rules': {'r': {'series': {}}}}))
    monkeypatch.setenv('CONFIG_PATH', str(cfg))
    with caplog.at_level('INFO'):
        media_processor.update_activity_date(99)
    recs = [r for r in caplog.records if 'not found in any rule' in r.getMessage()]
    assert recs and all(r.levelname == 'INFO' for r in recs)
