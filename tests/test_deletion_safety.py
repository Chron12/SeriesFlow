"""Deletion safety: min retention, unified dry run, storage gate."""
import time
from datetime import datetime, timedelta, timezone

import pytest

import media_processor as mp

SERIES = {'id': 1, 'title': 'Show'}


def _iso(days_ago):
    dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def _ep(number, days_ago=2, **over):
    ep = {'id': number, 'seasonNumber': 1, 'episodeNumber': number,
          'hasFile': True, 'episodeFileId': 100 + number,
          'episodeFile': {'dateAdded': _iso(days_ago)}}
    ep.update(over)
    return ep


class Resp:
    def __init__(self, data):
        self._data = data
        self.ok = True

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


@pytest.fixture
def env(mock_requests, monkeypatch):
    """Wire up config/settings/episodes; returns a mutable state dict."""
    monkeypatch.delenv('CLEANUP_DRY_RUN', raising=False)
    state = {'episodes': [_ep(1), _ep(2)], 'rule': {}, 'settings': {},
             'free_gb': 10.0}

    def get(url, **kw):
        if 'diskspace' in url:
            if state['free_gb'] is None:
                return Resp([])
            return Resp([{'path': '/', 'totalSpace': 1000 * 1024**3,
                          'freeSpace': state['free_gb'] * 1024**3}])
        return Resp(state['episodes'])

    mock_requests.get.side_effect = get
    mock_requests.delete.return_value = Resp({})
    monkeypatch.setattr(mp, 'get_cached_series', lambda: [SERIES])
    monkeypatch.setattr(
        mp, 'load_config',
        lambda: {'rules': {'r': dict(state['rule'], series={'1': {}})}})
    monkeypatch.setattr(mp, 'load_global_settings',
                        lambda: dict(state['settings']))
    monkeypatch.setattr(mp, 'log_cleanup_activity', lambda **kw: None)
    monkeypatch.setattr(
        mp, 'get_activity_date_with_hierarchy',
        lambda *a, **kw: (int(time.time()) - 100 * 86400, 1, 1)
        if kw.get('return_complete') else int(time.time()) - 100 * 86400)
    state['mock'] = mock_requests
    return state


def _runners(rule):
    return {
        'watched': lambda: mp.run_grace_watched_cleanup(),
        'unwatched': lambda: mp.run_grace_unwatched_cleanup(),
        'dormant': lambda: mp.run_dormant_cleanup(),
        'webhook': lambda: mp.process_episodes_for_webhook(1, 1, 3, rule),
    }


def _prepare(env, path):
    rule = env['rule']
    rule.update({'grace_watched': 1, 'grace_unwatched': 1,
                 'dormant_days': 1, 'get_type': 'episodes', 'get_count': 1,
                 'keep_type': 'episodes', 'keep_count': 1})
    if path == 'webhook':
        # episode 3 is being watched; 1 and 2 leave a keep block of 0
        rule['keep_count'] = 0
        env['episodes'] = [_ep(1), _ep(2), _ep(3)]
    elif path == 'unwatched':
        env['episodes'] = [_ep(2), _ep(3)]
    return rule


PATHS = ['watched', 'unwatched', 'dormant', 'webhook']


@pytest.fixture(autouse=True)
def quiet_webhook(monkeypatch):
    monkeypatch.setattr(mp, 'update_activity_date', lambda *a, **kw: None)
    monkeypatch.setattr(mp, 'unmonitor_episodes', lambda *a, **kw: None)
    monkeypatch.setattr(mp, 'fetch_next_episodes_dropdown',
                        lambda *a, **kw: [])


def _run(env, path):
    rule = _prepare(env, path)
    _runners(rule)[path]()
    return env['mock'].delete


def test_fetch_all_episodes_requests_episode_file(env):
    mp.fetch_all_episodes(1)
    assert 'includeEpisodeFile=true' in env['mock'].get.call_args[0][0]


@pytest.mark.parametrize('path', PATHS)
def test_baseline_deletes(env, path):
    """Sanity: without protections the path really deletes."""
    assert _run(env, path).called


@pytest.mark.parametrize('path', PATHS)
def test_min_retention_protects_new_files(env, path):
    env['rule']['min_retention_days'] = 7
    assert not _run(env, path).called


@pytest.mark.parametrize('path', PATHS)
@pytest.mark.parametrize('bad', ['nodate', 'garbage', 'noepisodefile'])
def test_unknown_file_age_is_protected(env, path, bad):
    env['rule']['min_retention_days'] = 7
    _prepare(env, path)
    for ep in env['episodes']:
        if bad == 'nodate':
            ep['episodeFile'] = {}
        elif bad == 'garbage':
            ep['episodeFile'] = {'dateAdded': 'not-a-date'}
        else:
            del ep['episodeFile']
    _runners(env['rule'])[path]()
    assert not env['mock'].delete.called


def test_old_files_pass_min_retention(env):
    env['episodes'] = [_ep(1, days_ago=30)]
    env['rule']['min_retention_days'] = 7
    assert _run(env, 'dormant').called


@pytest.mark.parametrize('path', PATHS)
def test_ui_dry_run_toggle_blocks_all_paths(env, path):
    env['settings'] = {'dry_run_mode': True}
    assert not _run(env, path).called


@pytest.mark.parametrize('path', PATHS)
def test_env_and_rule_dry_run_block_all_paths(env, path, monkeypatch):
    env['rule']['dry_run'] = True
    assert not _run(env, path).called
    del env['rule']['dry_run']
    monkeypatch.setenv('CLEANUP_DRY_RUN', 'true')
    assert not _run(env, path).called


def test_is_dry_run_enabled_off_by_default(env):
    assert mp.is_dry_run_enabled({}) is False
    assert mp.is_dry_run_enabled(None) is False


@pytest.mark.parametrize('path', PATHS)
def test_gate_closed_blocks_delete(env, path):
    env['settings'] = {'global_storage_min_gb': 50}
    env['free_gb'] = 100.0
    assert not _run(env, path).called


@pytest.mark.parametrize('path', ['watched', 'unwatched', 'webhook'])
def test_gate_unknown_blocks_delete(env, path):
    env['settings'] = {'global_storage_min_gb': 50}
    env['free_gb'] = None
    assert not _run(env, path).called


@pytest.mark.parametrize('path', PATHS)
def test_gate_open_allows_delete(env, path):
    env['settings'] = {'global_storage_min_gb': 50}
    env['free_gb'] = 10.0
    assert _run(env, path).called


def test_dormant_stops_when_disk_lookup_fails_midrun(env, monkeypatch):
    env['settings'] = {'global_storage_min_gb': 50}
    _prepare(env, 'dormant')
    calls = {'n': 0}

    def disk():
        calls['n'] += 1
        # initial gate check OK, then lookup fails
        return {'free_space_gb': 10.0} if calls['n'] == 1 else None

    monkeypatch.setattr(mp, 'get_sonarr_disk_space', disk)
    assert mp.run_dormant_cleanup() == 0
    assert not env['mock'].delete.called


def test_dry_run_not_counted_as_deleted(env):
    env['rule']['dry_run'] = True
    _prepare(env, 'watched')
    assert mp.run_grace_watched_cleanup() == 0
    assert mp.run_grace_unwatched_cleanup() == 0
    assert mp.run_dormant_cleanup() == 0
    assert not env['mock'].delete.called


def test_live_run_counts_deleted(env):
    _prepare(env, 'watched')
    assert mp.run_grace_watched_cleanup() == 1
    assert env['mock'].delete.call_count == 1
