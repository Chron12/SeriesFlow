"""Shared HTTP session: default timeout and retries for idempotent requests."""
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_TIMEOUT = 15


class _TimeoutSession(requests.Session):
    """Session that applies DEFAULT_TIMEOUT when the caller passes none."""

    def request(self, method, url, **kwargs):
        if kwargs.get('timeout') is None:
            kwargs['timeout'] = DEFAULT_TIMEOUT
        return super().request(method, url, **kwargs)


session = _TimeoutSession()
_adapter = HTTPAdapter(max_retries=Retry(
    total=3,
    backoff_factor=0.5,
    status_forcelist=(502, 503, 504),
    allowed_methods=frozenset({"GET", "HEAD", "OPTIONS"}),
))
session.mount('http://', _adapter)
session.mount('https://', _adapter)
