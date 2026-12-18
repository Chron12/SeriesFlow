"""Test configuration.

Environment and working directory must be set up BEFORE any app module is
imported: several modules read env vars and resolve paths relative to the
current working directory at import time.
"""
import atexit
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# Scratch directory for everything the modules would otherwise write.
_TMP_ROOT = tempfile.mkdtemp(prefix='seriesflow-tests-')
atexit.register(shutil.rmtree, _TMP_ROOT, ignore_errors=True)

os.environ.update({
    'SONARR_URL': 'http://sonarr.test',
    'SONARR_API_KEY': 'test-sonarr-key',
    'TMDB_API_KEY': 'test-tmdb-key',
    'TAUTULLI_URL': 'http://tautulli.test',
    'TAUTULLI_API_KEY': 'test-tautulli-key',
    'SERIESFLOW_DISABLE_SCHEDULER': '1',
    'LOG_PATH': os.path.join(_TMP_ROOT, 'logs', 'app.log'),
    'MISSING_LOG_PATH': os.path.join(_TMP_ROOT, 'logs', 'missing.log'),
    'CLEANUP_LOG_PATH': os.path.join(_TMP_ROOT, 'logs', 'cleanup.log'),
    'CONFIG_PATH': os.path.join(_TMP_ROOT, 'config', 'config.json'),
})

# Modules create ./logs, ./data, ./temp, ./config relative to the cwd.
os.chdir(_TMP_ROOT)


@pytest.fixture
def mock_requests():
    """Replace the shared session's get/put/post/delete with MagicMocks."""
    import http_client
    with mock.patch.object(http_client.session, 'get') as get, \
            mock.patch.object(http_client.session, 'put') as put, \
            mock.patch.object(http_client.session, 'post') as post, \
            mock.patch.object(http_client.session, 'delete') as delete:
        yield SimpleNamespace(get=get, put=put, post=post, delete=delete)


@pytest.fixture(autouse=True)
def reset_series_cache():
    """Clear the media_processor series cache so tests don't leak state."""
    import media_processor
    media_processor._series_cache = None
    media_processor._series_cache_time = 0
    yield
    media_processor._series_cache = None
    media_processor._series_cache_time = 0
