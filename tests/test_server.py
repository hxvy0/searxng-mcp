import asyncio
import socket

import pytest

import server


def test_validate_public_url_accepts_public_https(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 443))],
    )
    url = "https://example.com/article"
    assert server._validate_public_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://user:pass@example.com/article",
        "https://example.com:8443/article",
        "https://localhost/article",
        "https://service.local/article",
    ],
)
def test_validate_public_url_rejects_unsafe_shapes(url):
    with pytest.raises(ValueError):
        server._validate_public_url(url)


def test_validate_public_url_rejects_private_dns(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("192.168.1.10", 443))],
    )
    with pytest.raises(ValueError, match="private"):
        server._validate_public_url("https://example.com/article")


def test_validate_public_url_rejects_mixed_public_and_private_dns(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (None, None, None, None, ("93.184.216.34", 443)),
            (None, None, None, None, ("10.0.0.8", 443)),
        ],
    )
    with pytest.raises(ValueError, match="private"):
        server._validate_public_url("https://example.com/article")


def test_normalize_url_removes_tracking_and_fragment():
    normalized = server._normalize_url(
        "https://www.example.com/story/?utm_source=newsletter&b=2&a=1#section"
    )
    assert normalized == "https://example.com/story?a=1&b=2"


def test_deduplicate_results_merges_engines_and_keeps_best_snippet():
    raw = [
        {
            "title": "Python MCP server",
            "url": "https://www.example.com/guide?utm_source=a",
            "snippet": "Python MCP server guide",
            "engine": "engine-a",
            "published_date": None,
        },
        {
            "title": "Python MCP server guide",
            "url": "https://example.com/guide#intro",
            "snippet": "A longer Python MCP server architecture guide",
            "engine": "engine-b",
            "published_date": "2026-01-01",
        },
    ]
    results = server._deduplicate_results("Python MCP server", raw)
    assert len(results) == 1
    assert set(results[0]["engines"]) == {"engine-a", "engine-b"}
    assert "longer" in results[0]["snippet"]
    assert results[0]["engine_count"] == 2


def test_relevance_scoring_prefers_matching_title():
    query = "Python MCP server architecture"
    relevant = server._relevance_score(query, "Python MCP server architecture", "A server guide")
    weak = server._relevance_score(query, "Cooking ideas", "A general article")
    assert relevant > weak


def test_diversify_results_limits_consecutive_domain_concentration():
    items = [
        {"domain": "a.example", "id": 1},
        {"domain": "a.example", "id": 2},
        {"domain": "a.example", "id": 3},
        {"domain": "b.example", "id": 4},
    ]
    selected = server._diversify_results(items, limit=3, per_domain=1)
    assert [item["id"] for item in selected] == [1, 4, 2]


def test_extract_html_removes_scripts_and_navigation(monkeypatch):
    monkeypatch.setattr(server, "trafilatura", None)
    html = b"""<html><head><title>Useful page</title></head><body>
    <nav>menu noise</nav><script>secret()</script>
    <main><h1>Research</h1><p>Useful readable body text.</p></main>
    </body></html>"""
    title, text = server._extract_html(html, "https://example.com")
    assert title == "Useful page"
    assert "Useful readable body text" in text
    assert "menu noise" not in text
    assert "secret" not in text


def test_browser_allowlist_uses_exact_hostname():
    assert server._exact_host_for_url("https://www.example.com/page") == "www.example.com"
    assert server._exact_host_for_url("https://example.com/page") == "example.com"


def test_fetch_reports_forbidden_without_browser_fallback(monkeypatch):
    async def validate(url):
        return url

    async def request(url):
        return 403, url, "text/html", b"", "http_error"

    async def browser(url):
        raise AssertionError("Browser fallback must not retry an explicit 403")

    monkeypatch.setattr(server, "_validate_url_async", validate)
    monkeypatch.setattr(server, "_request_page", request)
    monkeypatch.setattr(server, "_browser_render", browser)
    result = asyncio.run(server._fetch_page_result("https://example.com/private"))
    assert result["status"] == "blocked"
    assert result["http_status"] == 403
    assert result["browser_attempted"] is False


def test_deep_search_deduplicates_and_fetches_selected_pages(monkeypatch):
    async def fake_search(query, categories="general", *, page=1, language="auto", time_range=None):
        common = {
            "title": "Python MCP server architecture",
            "url": "https://example.com/guide?utm_source=search",
            "snippet": "A guide to Python MCP server architecture",
            "engine": f"engine-{page}",
            "published_date": None,
        }
        other = {
            "title": "Python MCP server deployment",
            "url": "https://docs.example.org/deploy",
            "snippet": "Deploy a Python MCP server",
            "engine": f"engine-{page}",
            "published_date": None,
        }
        return {"results": [common, other] if page == 1 else [common], "number_of_results": 25}

    async def fake_fetch(url, *, allow_browser=True):
        return {
            "url": url,
            "status": "success",
            "fetch_method": "http",
            "http_status": 200,
            "content_type": "text/html",
            "title": "Fetched title",
            "text": "Fetched full page content",
            "truncated": False,
        }

    monkeypatch.setattr(server, "_search", fake_search)
    monkeypatch.setattr(server, "_fetch_page_result", fake_fetch)
    result = asyncio.run(
        server.deep_search("Python MCP server", max_results=5, pages=2, fetch_top=2)
    )

    assert result["raw_results"] == 3
    assert result["unique_results"] == 2
    assert result["reported_result_count_per_query"] == 25
    assert result["fetched_successfully"] == 2
    assert all(item["fetch_status"] == "success" for item in result["results"])
    assert all(item["content"] == "Fetched full page content" for item in result["results"])


def test_tokens_ignore_common_english_and_turkish_stopwords():
    assert server._tokens("How to use Python and MCP için bir project") == {
        "use", "python", "mcp", "project"
    }


def test_deep_search_filters_low_relevance_results(monkeypatch):
    async def fake_search(query, categories="general", *, page=1, language="auto", time_range=None):
        return {
            "results": [
                {
                    "title": "Python MCP server guide",
                    "url": "https://example.com/guide",
                    "snippet": "Python MCP server setup and usage",
                    "engine": "engine-a",
                    "published_date": None,
                },
                {
                    "title": "Celebrity gossip",
                    "url": "https://gossip.example/story",
                    "snippet": "An unrelated entertainment story",
                    "engine": "engine-b",
                    "published_date": None,
                },
            ],
            "number_of_results": 2,
        }

    async def fake_fetch(url, *, allow_browser=True):
        return {
            "url": url, "status": "success", "fetch_method": "http", "http_status": 200,
            "content_type": "text/html", "title": "Page", "text": "Article body",
            "truncated": False,
        }

    monkeypatch.setattr(server, "_search", fake_search)
    monkeypatch.setattr(server, "_fetch_page_result", fake_fetch)
    result = asyncio.run(
        server.deep_search("Python MCP server", max_results=10, pages=1, fetch_top=1)
    )
    assert result["unique_results"] == 2
    assert result["returned_results"] == 1
    assert result["filtered_low_relevance"] == 1
    assert result["results"][0]["url"] == "https://example.com/guide"
