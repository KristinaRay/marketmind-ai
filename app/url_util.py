from __future__ import annotations

from urllib.parse import urlparse


def domain_from_url(url: str) -> str:
    host = (urlparse(str(url or "")).hostname or "").lower()
    return host.removeprefix("www.")
