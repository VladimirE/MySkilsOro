"""The provider contract every discovery source implements.

{@link registry} lists providers; {@link manager} runs them. Adding a source is a new module plus one registry line.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..net import Fetcher


@dataclass
class DiscoveryContext:
    domain: str | None
    company_name: str | None = None
    storefront_url: str | None = None
    corporate_domains: list = field(default_factory=list)
    alternative_names: list = field(default_factory=list)
    asset_types: tuple = ('logo', 'symbol', 'favicon')

    @property
    def names(self) -> list:
        out = [n for n in [self.company_name, *self.alternative_names] if n]
        return list(dict.fromkeys(out))

    @property
    def official_hosts(self) -> set:
        hosts = {d.lower().lstrip('.') for d in [self.domain, *self.corporate_domains] if d}
        return hosts


@dataclass
class ProviderResult:
    provider_id: str
    status: str  # ok | empty | error | unavailable | missing-credentials | delegated | deprecated | skipped
    candidates: list = field(default_factory=list)
    message: str | None = None
    duration_ms: int | None = None
    brand_data: dict | None = None
    queries: list | None = None


class Provider:
    id: str = ''
    name: str = ''
    kind: str = ''  # site | brand-platform | logo-api | favicon-cdn | repository | image-search
    website: str | None = None
    env_keys: tuple = ()
    terms: str = ''
    # What the provider's own terms allow for files it returns; see store.DOWNLOAD_POLICIES.
    download_policy: str = 'allowed'
    vector_capable: bool = False
    favicon_only: bool = False
    deprecated: bool = False

    def availability(self, ctx: DiscoveryContext | None, env: dict) -> tuple[str, str | None]:
        """('ok', None) or (status, reason) without making any request."""
        missing = [k for k in self.env_keys if not env.get(k)]
        if missing:
            return 'missing-credentials', 'set ' + ', '.join(missing)
        return 'ok', None

    def discover(self, ctx: DiscoveryContext, fetcher: Fetcher, env: dict) -> ProviderResult:
        raise NotImplementedError
