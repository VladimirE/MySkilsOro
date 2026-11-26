"""Guarded HTTP fetching: http(s) only, public addresses only, size cap, per-host pacing, manual redirects."""
from __future__ import annotations

import ipaddress
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field


class FetchError(Exception):
    """A fetch that was refused or failed; the message is safe to show and log."""


@dataclass
class Response:
    url: str
    status: int
    headers: dict
    body: bytes
    redirects: list = field(default_factory=list)

    @property
    def content_type(self) -> str:
        return self.headers.get('content-type', '').split(';')[0].strip().lower()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib signature
        return None


class Fetcher:
    """One fetcher per run: it carries the pacing state shared by every provider thread."""

    def __init__(self, timeout: float, max_bytes: int, host_delay: float, user_agent: str,
                 allow_private: bool = False, max_redirects: int = 5) -> None:
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.host_delay = host_delay
        self.user_agent = user_agent
        self.allow_private = allow_private
        self.max_redirects = max_redirects
        self._last_hit: dict[str, float] = {}
        self._lock = threading.Lock()
        self._opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def get(self, url: str, headers: dict | None = None) -> Response:
        hops = []
        current = url
        for _ in range(self.max_redirects + 1):
            self._check_url(current)
            self._pace(urllib.parse.urlsplit(current).hostname or '')
            resp = self._once(current, headers or {})
            if resp.status in (301, 302, 303, 307, 308) and resp.headers.get('location'):
                hops.append(current)
                current = urllib.parse.urljoin(current, resp.headers['location'])
                continue
            resp.redirects = hops
            return resp
        raise FetchError(f'too many redirects from {url}')

    def _once(self, url: str, headers: dict) -> Response:
        req = urllib.request.Request(url, headers={'User-Agent': self.user_agent, 'Accept': '*/*', **headers})
        try:
            raw = self._opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as err:  # 3xx (no redirect handler) and 4xx/5xx land here
            raw = err
        except (urllib.error.URLError, socket.timeout, ConnectionError, ssl.SSLError) as err:
            raise FetchError(f'{url}: {getattr(err, "reason", err)}') from None
        try:
            hdrs = {k.lower(): v for k, v in raw.headers.items()}
            declared = hdrs.get('content-length')
            if declared and declared.isdigit() and int(declared) > self.max_bytes:
                raise FetchError(f'{url}: {declared} bytes exceeds the {self.max_bytes}-byte limit')
            body = raw.read(self.max_bytes + 1) if raw.fp is not None else b''
            if len(body) > self.max_bytes:
                raise FetchError(f'{url}: body exceeds the {self.max_bytes}-byte limit')
            return Response(url=url, status=raw.getcode() or 0, headers=hdrs, body=body)
        finally:
            raw.close()

    def _check_url(self, url: str) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ('http', 'https'):
            raise FetchError(f'refused scheme {parts.scheme!r}: only http and https are fetched')
        if not parts.hostname:
            raise FetchError(f'no host in {url!r}')
        if parts.username or parts.password:
            raise FetchError('refused a URL that carries credentials')
        if self.allow_private:
            return
        try:
            infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == 'https' else 80))
        except socket.gaierror as err:
            raise FetchError(f'{parts.hostname}: cannot resolve ({err})') from None
        for info in infos:
            addr = ipaddress.ip_address(info[4][0])
            if not addr.is_global:
                raise FetchError(f'{parts.hostname} resolves to non-public {addr}; pass --allow-private for a local site')

    def _pace(self, host: str) -> None:
        while True:
            with self._lock:
                wait = self._last_hit.get(host, 0.0) + self.host_delay - time.monotonic()
                if wait <= 0:
                    self._last_hit[host] = time.monotonic()
                    return
            time.sleep(wait)
