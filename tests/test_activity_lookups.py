"""Activity lookups: a failed lookup must never look like 'never watched'."""
import json
import os
import time
from unittest import mock

import pytest
import requests

import media_processor as mp

DAY = 86400


def _resp(payload, ok=True, status=200):
    response = mock.Mock()
    response.ok = ok
    response.status_code = status
    response.json.return_value = payload
    return response


def _tautulli_rows(*rows):
    return _resp({'response': {'result': 'success', 'data': {'data': list(rows)}}})


def _row(title, ts, season=1, episode=1):
    return {'grandparent_title': title, 'date': ts,
            'parent_media_index': season, 'media_index': episode}


EPISODES = [
    {'id': 10, 'seasonNumber': 0, 'episodeNumber': 1, 'hasFile': True, 'episodeFileId': 100},
    {'id': 11, 'seasonNumber': 1, 'episodeNumber': 1, 'hasFile': True, 'episodeFileId': 101},
    {'id': 12, 'seasonNumber': 2, 'episodeNumber': 1, 'hasFile': True, 'episodeFileId': 102},
    {'id': 13, 'seasonNumber': 2, 'episodeNumber': 2, 'hasFile': True, 'episodeFileId': 103},
]


@pytest.fixture
def world(mock_requests, monkeypatch):
    """Fake Sonarr + Tautulli. Set world.tautulli to a callable or response."""
    now = int(time.time())

    class World:
        pass

    w = World()
    w.now = now
    w.tautulli = _tautulli_rows()
    w.tautulli_calls = 0
    w.sonarr_file_date = '2000-01-01T00:00:00Z'

    def route(url, **kwargs):
        if 'tautulli.test' in url:
            w.tautulli_calls += 1
            if isinstance(w.tautulli, Exception):
                raise w.tautulli
            return w.tautulli
        if url.endswith('/api/v3/series'):
            return _resp([{'id': 1, 'title': 'Show'}])
        if '/api/v3/episodefile' in url:
            return _resp([{'seasonNumber': 1, 'dateAdded': w.sonarr_file_date,
                           'episodes': [{'episodeNumber': 1}]}])
        if '/api/v3/episode?' in url:
            return _resp([dict(e) for e in EPISODES])
        return _resp([])

    mock_requests.get.side_effect = route
    mock_requests.delete.return_value = _resp({})
    w.requests = mock_requests

    def set_config(rule, series_entry):
        path = os.environ['CONFIG_PATH']
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            json.dump({'rules': {'r': dict(rule, series={'1': series_entry})}}, f)

    w.set_config = set_config
    mp._activity_cache = None
    yield w
    mp._activity_cache = None


def _deleted_ids(w):
    return sorted(int(c.args[0].rsplit('/', 1)[1]) for c in w.requests.delete.call_args_list)


OLD = int(time.time()) - 400 * DAY
RULE = {'grace_unwatched': 30, 'grace_watched': 30, 'dormant_days': 60}
FAILURES = [requests.exceptions.Timeout('t'), requests.exceptions.ConnectionError('c')]


@pytest.mark.parametrize('failure', FAILURES + ['http500', 'api_error'])
@pytest.mark.parametrize('config_entry', [
    [],  # no config activity
    ['old'],  # stale config activity
])
@pytest.mark.parametrize('runner', ['run_grace_unwatched_cleanup', 'run_dormant_cleanup',
                                    'run_grace_watched_cleanup'])
def test_lookup_failure_skips_series(world, failure, config_entry, runner):
    if failure == 'http500':
        failure = _resp({}, ok=False, status=500)
    elif failure == 'api_error':
        failure = _resp({'response': {'result': 'error'}})
    world.tautulli = failure
    entry = {'activity_date': OLD, 'last_season': 1, 'last_episode': 1} if config_entry else {}
    world.set_config(RULE, entry)

    getattr(mp, runner)()

    assert _deleted_ids(world) == []


def test_no_history_never_uses_sonarr_date_as_position(world):
    world.set_config(RULE, {})
    world.tautulli = _tautulli_rows()

    assert mp.run_grace_unwatched_cleanup() == 0
    assert mp.run_grace_watched_cleanup() == 0
    assert _deleted_ids(world) == []
    # date-only fallback still drives dormant
    assert mp.get_activity_date_with_hierarchy(1, 'Show', return_complete=True) == (
        mp.parse_date_fixed(world.sonarr_file_date, 'x'), None, None)
    assert mp.run_dormant_cleanup() == 1
    assert _deleted_ids(world) == [100, 101, 102, 103]


def test_title_matching_is_exact(world):
    ts = world.now - DAY
    world.tautulli = _tautulli_rows(_row('Lost in Space', ts))
    assert mp.get_tautulli_last_watched('Lost') is None
    world.tautulli = _tautulli_rows(_row('Lost in Space', ts))
    assert mp.get_tautulli_last_watched('') is None
    world.tautulli = _tautulli_rows(_row('', ts))
    assert mp.get_tautulli_last_watched('Show') is None
    world.tautulli = _tautulli_rows(_row('Show', ts))
    assert mp.get_tautulli_last_watched('Show (2016)') == ts
    world.tautulli = _tautulli_rows(_row('Show (2016)', ts))
    assert mp.get_tautulli_last_watched('Show') == ts


def test_match_found_past_first_row(world):
    ts = world.now - DAY
    world.tautulli = _tautulli_rows(_row('Lost in Space', ts), _row('Lost', ts - 5, 3, 4))
    assert mp.get_tautulli_last_watched('Lost', return_complete=True) == (ts - 5, 3, 4)


def test_season_zero_position_is_kept(world):
    ts = world.now - DAY
    world.tautulli = _tautulli_rows(_row('Show', ts, 0, 3))
    assert mp.get_tautulli_last_watched('Show', return_complete=True) == (ts, 0, 3)
    world.set_config(RULE, {'activity_date': OLD, 'last_season': 0, 'last_episode': 0})
    world.tautulli = _tautulli_rows()
    assert mp.get_activity_date_with_hierarchy(1, 'Show', return_complete=True) == (OLD, 0, 0)


def test_specials_not_deleted_when_later_season_watched(world):
    world.set_config({'grace_watched': 30}, {'activity_date': OLD, 'last_season': 2, 'last_episode': 1})
    world.tautulli = _tautulli_rows()

    mp.run_grace_watched_cleanup()

    assert _deleted_ids(world) == [101, 102]


def test_newer_of_config_and_tautulli_wins(world):
    recent = world.now - DAY
    world.set_config(RULE, {'activity_date': OLD, 'last_season': 1, 'last_episode': 1})
    world.tautulli = _tautulli_rows(_row('Show', recent, 2, 2))
    assert mp.get_activity_date_with_hierarchy(1, 'Show', return_complete=True) == (recent, 2, 2)
    assert mp.get_activity_date_with_hierarchy(1, 'Show') == recent
    mp._activity_cache = None

    world.set_config(RULE, {'activity_date': recent, 'last_season': 3, 'last_episode': 3})
    world.tautulli = _tautulli_rows(_row('Show', OLD, 1, 1))
    assert mp.get_activity_date_with_hierarchy(1, 'Show', return_complete=True) == (recent, 3, 3)


def test_unified_cleanup_queries_tautulli_once_per_series(world):
    world.set_config(RULE, {})
    world.tautulli = _tautulli_rows(_row('Show', world.now - DAY, 2, 1))

    mp.run_unified_cleanup()
    assert world.tautulli_calls == 1
    mp.run_unified_cleanup()  # cache is cleared at the start of each run
    assert world.tautulli_calls == 2
    assert _deleted_ids(world) == []
