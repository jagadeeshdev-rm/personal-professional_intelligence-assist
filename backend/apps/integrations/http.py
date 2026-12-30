import requests

from .errors import PermanentProviderError, TransientProviderError

TIMEOUT = 30


def http_json(method, url, *, token=None, params=None, json=None, data=None, headers=None, allow=()):
    """Returns (status, body). Raises coded errors; never leaks response bodies into errors."""
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    try:
        r = requests.request(method, url, params=params, json=json, data=data, headers=h, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise TransientProviderError("network_error") from e
    if r.status_code in allow:
        return r.status_code, _body(r)
    if 200 <= r.status_code < 300:
        return r.status_code, _body(r)
    if r.status_code == 401:
        raise PermanentProviderError("unauthorized")
    if r.status_code == 403:
        raise PermanentProviderError("forbidden")
    if r.status_code == 429:
        raise TransientProviderError("rate_limited")
    if r.status_code >= 500:
        raise TransientProviderError("provider_unavailable")
    raise PermanentProviderError("bad_request")


def _body(r):
    try:
        return r.json()
    except ValueError:
        return {}
