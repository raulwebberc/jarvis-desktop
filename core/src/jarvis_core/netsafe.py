"""Fetching web pages safely for the research agent.

Only public internet addresses may be read: never this computer (Jarvis, Ollama), your home
network, or your Tailscale devices. Every redirect is checked again before it is followed.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

MAX_REDIRECTS = 5
MAX_BYTES = 3_000_000
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh) JarvisResearch/1.0"}


class BlockedURL(ValueError):
    pass


def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedURL("only http and https addresses can be read")
    host = parts.hostname
    if not host:
        raise BlockedURL("no host name")
    if host.lower() in ("localhost",) or host.lower().endswith((".local", ".localhost", ".internal", ".ts.net", ".lan", ".home")):
        raise BlockedURL("local or private host names can't be read")
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise BlockedURL(f"can't resolve {host}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        # is_global is False for loopback, private (RFC 1918), link-local, CGNAT/Tailscale (100.64/10), etc.
        if not ip.is_global or ip.is_multicast:
            raise BlockedURL(f"{host} points to a private or local address")


def _check_peer(r: httpx.Response) -> None:
    """Check the address the connection actually reached (defeats DNS tricks after check_url)."""
    stream = r.extensions.get("network_stream")
    addr = stream.get_extra_info("server_addr") if stream else None
    if not addr:
        raise BlockedURL("couldn't confirm the server's address")
    ip = ipaddress.ip_address(str(addr[0]).split("%")[0])
    if not ip.is_global or ip.is_multicast:
        raise BlockedURL("the server turned out to be a private or local address")


def safe_get(url: str, timeout: float = 15) -> str:
    """GET a public web page, following up to 5 redirects. Each hop's address is checked before
    connecting, and the connected server's real address is checked before anything is read.
    Returns the page text."""
    with httpx.Client(timeout=timeout, follow_redirects=False, headers=HEADERS) as client:
        for _ in range(MAX_REDIRECTS + 1):
            check_url(url)
            with client.stream("GET", url) as r:
                _check_peer(r)
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise BlockedURL("page too large")
                return body.decode(r.encoding or "utf-8", errors="replace")
    raise BlockedURL("too many redirects")
