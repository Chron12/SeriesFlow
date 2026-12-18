"""Smoke tests: core Sonarr helpers and the series-stats route, with HTTP mocked."""
import json
from unittest import mock

import episeerr
import media_processor


def _ok(payload):
    response = mock.Mock()
    response.ok = True
    response.status_code = 200
    response.json.return_value = payload
    return response


def test_fetch_all_episodes_returns_mocked_list(mock_requests):
    episodes = [{'id': 1, 'seasonNumber': 1, 'episodeNumber': 1}]
    mock_requests.get.return_value = _ok(episodes)

    result = media_processor.fetch_all_episodes(42)

    assert result == episodes
    url = mock_requests.get.call_args.args[0]
    assert url.endswith('/api/v3/episode?seriesId=42')


def test_get_cached_series_returns_mocked_list(mock_requests):
    series = [{'id': 7, 'title': 'Test Show'}]
    mock_requests.get.return_value = _ok(series)

    assert media_processor.get_cached_series() == series
    # Second call inside the TTL must come from the cache, not HTTP.
    assert media_processor.get_cached_series() == series
    assert mock_requests.get.call_count == 1


def test_series_stats_route_returns_200(mock_requests, tmp_path, monkeypatch):
    config_file = tmp_path / 'config.json'
    config_file.write_text(json.dumps({
        'rules': {'default': {'series': {'7': {}}}}
    }))
    monkeypatch.setattr(episeerr, 'config_path', str(config_file))
    monkeypatch.setattr(episeerr, '_config_cache', None)

    series = [{'id': 7, 'title': 'Assigned'}, {'id': 8, 'title': 'Unassigned'}]

    def fake_get(url, *args, **kwargs):
        if url.endswith('/api/v3/series'):
            return _ok(series)
        if url.endswith('/api/v3/tag'):
            return _ok([])
        raise AssertionError(f'unexpected request: {url}')

    mock_requests.get.side_effect = fake_get

    client = episeerr.app.test_client()
    response = client.get('/api/series-stats')

    assert response.status_code == 200
    body = response.get_json()
    assert body['total_series'] == 2
    assert body['assigned_series'] == 1
    assert body['unassigned_series'] == 1
