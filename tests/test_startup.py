"""Startup wiring: background services start once per process."""
import os
from unittest import mock

import pytest

import episeerr


@pytest.fixture
def services(monkeypatch):
    monkeypatch.setattr(episeerr, '_background_services_started', False)
    monkeypatch.delenv('SERIESFLOW_DISABLE_SCHEDULER', raising=False)
    with mock.patch.object(episeerr, 'cleanup_config_rules') as cleanup, \
            mock.patch.object(episeerr, 'initialize_episeerr') as init, \
            mock.patch.object(episeerr.cleanup_scheduler, 'start_scheduler') as sched:
        yield cleanup, init, sched


def test_start_background_services_runs_once_when_called_twice(services):
    cleanup, init, sched = services

    episeerr.start_background_services()
    episeerr.start_background_services()

    cleanup.assert_called_once_with()
    init.assert_called_once_with()
    sched.assert_called_once_with()


def test_import_does_not_start_services_when_scheduler_disabled():
    # conftest sets SERIESFLOW_DISABLE_SCHEDULER=1 before importing episeerr.
    assert os.environ.get('SERIESFLOW_DISABLE_SCHEDULER') == '1'
    assert episeerr._background_services_started is False
