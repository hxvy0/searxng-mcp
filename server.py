from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

SEARXNG_URL = os.getenv("SEARXNG_URL", "").strip().rstrip("/")
REQUEST_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT", "20"))
MAX_RESULTS = max(1, min(int(os.getenv("MAX_RESULTS", "10")), 20))
MAX_PAGE_BYTES = 2 * 1024 * 1024

mcp = FastMCP("searxng-search")


def _base_url() -> str:
    if not SEARXNG_URL or "YOUR_SEARXNG_URL_HERE" in SEARXNG_URL:
        raise ValueError(
            "Set SEARXNG_URL in .env to your own SearXNG instance URL."
        )
    parsed = urlparse(SEARXNG_URL)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("SEARXNG_URL must be a valid HTTPS URL.")
    return SEARXNG_URL


async def _search(query: str, categories: str = "general") -> dict:
    if not query.strip():
        raise ValueError("Search query cannot be empty.")
    url = f"{_base_url()}/search"
    params = {
        "q": query.strip(),
        "format": "json",
        "categories": categories,
        "language": "auto",
        "safesearch": 1,
    }
    timeout = httpx.Timeout(REQUEST_TIMEOUT)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()

    results = []
    for item in data.get("results", [])[:MAX_RESULTS]:
        results.append({
            "title": item.get("title") or "",
            "url": item.get("url") or "",
            "snippet": item.get("content") or "",
            "engine": item.get("engine") or "",
            "published_date": item.get("publishedDate"),
        })
    return {
        "query": query,
        "number_of_results": data.get("number_of_results", len(results)),
        "results": results,
    }


@mcp.tool()
async def web_search(query: str) -> dict:
    """Search the web through the configured SearXNG instance."""
    return await _search(query, "general")


@mcp.tool()
async def news_search(query: str) -> dict:
    """Search news sources through the configured SearXNG instance."""
    return await _search(query, "news")


def _validate_public_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Only HTTPS page URLs are supported.")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("URL credentials and non-standard ports are not allowed.")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Local and internal hosts are not allowed.")
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError("Could not resolve the page hostname.") from exc
    if not addresses:
        raise ValueError("Could not resolve the page hostname.")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("Local, private, and reserved IP addresses are not allowed.")
    return url


@mcp.tool()
async def fetch_page(url: str) -> dict:
    """Fetch readable text from a public HTTPS page (2 MiB response limit)."""
    safe_url = _validate_public_url(url)
    timeout = httpx.Timeout(REQUEST_TIMEOUT)
    chunks = bytearray()
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": "searxng-mcp/1.0"},
    ) as client:
        async with client.stream("GET", safe_url) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if not any(t in content_type for t in ("text/html", "text/plain", "application/xhtml+xml")):
                raise ValueError(f"Unsupported content type: {content_type or 'unknown'}")
            async for chunk in response.aiter_bytes():
                chunks.extend(chunk)
                if len(chunks) > MAX_PAGE_BYTES:
                    raise ValueError("Page exceeds the 2 MiB size limit.")

    soup = BeautifulSoup(bytes(chunks), "html.parser")
    for node in soup(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        node.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = soup.get_text(" ", strip=True)
    return {
        "url": safe_url,
        "title": title,
        "text": text[:30000],
        "truncated": len(text) > 30000,
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
