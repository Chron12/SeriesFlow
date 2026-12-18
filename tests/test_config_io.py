"""Atomic, locked config writes: no torn files, no lost updates, cache isolation."""
import json
import threading

import pytest

import config_io
import episeerr
import media_processor


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    """A fresh config.json wired into both modules, with a clean web cache."""
    path = tmp_path / 'config.json'
    path.write_text(json.dumps({
        'rules': {'default': {
            'get_count': 1,
            'series': {'42': {'activity_date': None}},
        }},
        'default_rule': 'default',
    }))
    monkeypatch.setenv('CONFIG_PATH', str(path))
    monkeypatch.setattr(episeerr, 'config_path', str(path))
    monkeypatch.setattr(episeerr, '_config_cache', None)
    monkeypatch.setattr(episeerr, '_config_cache_time', 0)
    return path


def test_atomic_write_json_roundtrip_creates_missing_dirs(tmp_path):
    path = tmp_path / 'sub' / 'dir' / 'data.json'
    config_io.atomic_write_json(str(path), {'a': 1})
    assert json.loads(path.read_text()) == {'a': 1}


def test_atomic_write_json_failed_dump_keeps_original_and_leaves_no_temp(
        config_file, monkeypatch):
    original = json.loads(config_file.read_text())

    def boom(data, file, **kwargs):
        file.write('{"partial": ')
        raise RuntimeError('disk full')

    monkeypatch.setattr(config_io.json, 'dump', boom)
    with pytest.raises(RuntimeError):
        config_io.atomic_write_json(str(config_file), {'rules': {}})

    assert json.loads(config_file.read_text()) == original
    leftovers = [p.name for p in config_file.parent.iterdir()
                 if p.name != config_file.name]
    assert leftovers == []


def test_media_processor_save_config_failure_keeps_original(config_file, monkeypatch):
    original = json.loads(config_file.read_text())

    def boom(data, file, **kwargs):
        raise RuntimeError('disk full')

    monkeypatch.setattr(config_io.json, 'dump', boom)
    with pytest.raises(RuntimeError):
        media_processor.save_config({'rules': {}})

    assert json.loads(config_file.read_text()) == original


def test_locked_is_mutually_exclusive(tmp_path):
    path = tmp_path / 'config.json'
    first_held = threading.Event()
    release = threading.Event()
    second_acquired = threading.Event()

    def first():
        with config_io.locked(str(path)):
            first_held.set()
            release.wait(5)

    def second():
        with config_io.locked(str(path)):
            second_acquired.set()

    t1 = threading.Thread(target=first)
    t1.start()
    assert first_held.wait(5)
    t2 = threading.Thread(target=second)
    t2.start()
    # While the first holder is inside the lock, the second must block.
    assert not second_acquired.wait(0.3)
    release.set()
    t1.join(5)
    assert second_acquired.wait(5)
    t2.join(5)
    assert (tmp_path / 'config.json.lock').exists()


def test_load_config_returns_copy_and_save_invalidates_cache(config_file):
    first = episeerr.load_config()
    first['rules']['default']['get_count'] = 99

    # Second load hits the 30s cache and must hand out a copy, not the cache.
    second = episeerr.load_config()
    assert second['rules']['default']['get_count'] == 1

    episeerr.save_config(second)
    assert episeerr._config_cache is None


def test_update_activity_date_updates_in_place_and_keeps_other_keys(config_file):
    config_file.write_text(json.dumps({
        'rules': {'default': {'series': {'42': {
            'activity_date': None,
            'last_season': 1,
            'last_episode': 1,
            'note': 'keep me',
        }}}},
        'default_rule': 'default',
    }))

    media_processor.update_activity_date(42, 2, 3, timestamp=1000)

    final = json.loads(config_file.read_text())
    assert final['rules']['default']['series']['42'] == {
        'activity_date': 1000,
        'last_season': 2,
        'last_episode': 3,
        'note': 'keep me',
    }


def test_web_rule_save_over_stale_cache_keeps_concurrent_activity_update(config_file):
    # Prime the web cache; `stale` is writer B's view of the file.
    stale = episeerr.load_config()
    assert stale['rules']['default']['series']['42']['activity_date'] is None

    # Writer A (cleanup subprocess): records activity for series 42.
    media_processor.update_activity_date(42, 2, 3, timestamp=1000)

    # Writer B (web): applies a rule change to a fresh read under the lock.
    def _change_rule(cfg):
        cfg['rules']['default']['get_count'] = 9

    episeerr.mutate_config(_change_rule)

    final = json.loads(config_file.read_text())
    assert final['rules']['default']['get_count'] == 9
    assert final['rules']['default']['series']['42']['activity_date'] == 1000
    assert final['rules']['default']['series']['42']['last_season'] == 2


def test_set_default_rule_route_keeps_concurrent_activity_update(config_file):
    episeerr.load_config()  # prime cache with the pre-update copy
    media_processor.update_activity_date(42, 2, 3, timestamp=1000)

    client = episeerr.app.test_client()
    response = client.post('/set-default-rule', data={'rule_name': 'default'})

    assert response.status_code == 302
    final = json.loads(config_file.read_text())
    assert final['default_rule'] == 'default'
    assert final['rules']['default']['series']['42']['activity_date'] == 1000


def test_mutate_config_creates_defaults_when_file_missing(tmp_path, monkeypatch):
    path = tmp_path / 'missing' / 'config.json'
    monkeypatch.setenv('CONFIG_PATH', str(path))
    monkeypatch.setattr(episeerr, 'config_path', str(path))
    monkeypatch.setattr(episeerr, '_config_cache', None)

    episeerr.mutate_config(lambda cfg: cfg['rules'].setdefault('extra', {}))

    final = json.loads(path.read_text())
    assert final['default_rule'] == 'default'
    assert 'default' in final['rules']
    assert 'extra' in final['rules']


def test_global_settings_rmw_preserves_unrelated_keys(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings_path = tmp_path / 'config' / 'global_settings.json'
    settings_path.parent.mkdir()
    settings_path.write_text(json.dumps({
        'global_storage_min_gb': 50,
        'unmanaged_series': {'7': {'title': 'x'}},
    }))

    media_processor.add_unmanaged_series('9', 'Y')
    media_processor.mutate_global_settings(
        lambda s: s.update({'dry_run_mode': True}))

    final = json.loads(settings_path.read_text())
    assert final['global_storage_min_gb'] == 50
    assert final['dry_run_mode'] is True
    assert final['unmanaged_series']['7'] == {'title': 'x'}
    assert final['unmanaged_series']['9']['title'] == 'Y'


def test_update_global_settings_route_preserves_unmanaged_series(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings_path = tmp_path / 'config' / 'global_settings.json'
    settings_path.parent.mkdir()
    settings_path.write_text(json.dumps({
        'global_storage_min_gb': 50,
        'unmanaged_series': {'7': {'title': 'x'}},
    }))

    client = episeerr.app.test_client()
    response = client.post(
        '/api/global-settings', json={'global_storage_min_gb': 100})

    assert response.status_code == 200
    final = json.loads(settings_path.read_text())
    assert final['global_storage_min_gb'] == 100
    assert final['unmanaged_series']['7'] == {'title': 'x'}
