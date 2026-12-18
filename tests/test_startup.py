"""Startup wiring: background services start once per process."""
import os
import threading
from unittest import mock

import pytest

import episeerr


def _join_startup_threads():
    for thread in threading.enumerate():
        if thread.name == 'seriesflow-startup':
            thread.join(timeout=5)


@pytest.fixture
def services(monkeypatch):
    monkeypatch.setattr(episeerr, '_background_services_started', False)
    monkeypatch.delenv('SERIESFLOW_DISABLE_SCHEDULER', raising=False)
    with mock.patch.object(episeerr, 'cleanup_config_rules') as cleanup, \
            mock.patch.object(episeerr, 'initialize_episeerr') as init, \
            mock.patch.object(episeerr.cleanup_scheduler, 'start_scheduler') as sched:
        yield cleanup, init, sched
        _join_startup_threads()


def test_start_background_services_runs_once_when_called_twice(services):
    cleanup, init, sched = services

    episeerr.start_background_services()
    episeerr.start_background_services()
    _join_startup_threads()

    cleanup.assert_not_called()
    init.assert_called_once_with()
    sched.assert_called_once_with()


def test_start_background_services_does_not_run_config_cleanup(services):
    cleanup, _init, _sched = services

    episeerr.start_background_services()
    _join_startup_threads()

    cleanup.assert_not_called()


def test_start_background_services_returns_before_startup_work_finishes(services):
    _cleanup, init, sched = services
    release = threading.Event()
    started = threading.Event()

    def slow_init():
        started.set()
        release.wait(5)

    init.side_effect = slow_init
    try:
        episeerr.start_background_services()

        # Returned while initialize_episeerr is still blocked in the thread.
        assert not release.is_set()
        assert started.wait(5)
        sched.assert_not_called()
        threads = [t for t in threading.enumerate()
                   if t.name == 'seriesflow-startup']
        assert len(threads) == 1
        assert threads[0].daemon
    finally:
        release.set()
        _join_startup_threads()

    sched.assert_called_once_with()


def test_startup_thread_logs_exceptions_instead_of_raising(services):
    _cleanup, init, sched = services
    init.side_effect = RuntimeError('sonarr exploded')

    episeerr.start_background_services()
    _join_startup_threads()

    # The failure is contained in the thread; the scheduler still starts.
    sched.assert_called_once_with()


def test_cleanup_config_rules_skips_save_when_sonarr_returns_no_series():
    config = {
        'default_rule': 'default',
        'rules': {
            'default': {'series': {'1': {}}},
            'other': {'series': {'2': {}}},
        },
    }
    before = repr(config)
    with mock.patch.object(episeerr, 'load_config', return_value=config), \
            mock.patch.object(episeerr, 'get_sonarr_series', return_value=[]), \
            mock.patch.object(episeerr, 'save_config') as save:
        episeerr.cleanup_config_rules()

    save.assert_not_called()
    assert repr(config) == before


def test_import_does_not_start_services_when_scheduler_disabled():
    # conftest sets SERIESFLOW_DISABLE_SCHEDULER=1 before importing episeerr.
    assert os.environ.get('SERIESFLOW_DISABLE_SCHEDULER') == '1'
    assert episeerr._background_services_started is False
