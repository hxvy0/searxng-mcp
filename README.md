# SearXNG MCP
[![M8ven Score](https://m8ven.ai/badge/mcp/hxvy0-searxng-mcp-jzvcfg?v=6a4c900c7ae114bcbf544ab35e8ce73f)](https://m8ven.ai/mcp/hxvy0-searxng-mcp-jzvcfg?s=readme)

A lightweight [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server that connects an MCP-compatible client to your own SearXNG instance.

This server exposes three focused tools: `web_search` for automatic smart search and relevant-page fetching, `news_search` for news, and `fetch_page` for fetching one page directly.

## Features

This server exposes three MCP tools:

- **`web_search(query, ...)`** — automatically performs a smart search across multiple result pages, merges duplicate URLs, ranks and diversifies sources, then fetches the content of relevant pages.
- **`news_search(query)`** — searches the SearXNG news category.
- **`fetch_page(url)`** — an on-demand, manual fetch for an additional page the AI decides it needs to inspect. This is optional: `web_search` already selects and automatically fetches the most relevant pages as part of its normal search workflow.

`web_search` defaults to 3 SearXNG pages, returns up to 12 unique results, and fetches up to 6 pages. Its limits are 5 search pages, 30 returned results, and 8 fetched pages per call. Each result includes a relevance score, contributing engines, fetch status, and extracted page content when available.

Search ranking is a lightweight lexical score based on title and snippet overlap, with a small exact-title bonus. Low-scoring results are filtered; if no result clears the threshold, the top three are retained as a fallback. Duplicate URLs are merged and source domains are diversified so a single site does not dominate the shortlist. It is intentionally dependency-light; it is not an AI relevance model.

## Requirements

- Python 3.10 or newer
- A reachable SearXNG instance with JSON output enabled
- An MCP-compatible client, such as LM Studio

Make sure JSON is enabled in your SearXNG `settings.yml`:

```yaml
search:
  formats:
    - html
    - json
```

## Installation

Clone the repository and create a virtual environment:

```bash
git clone https://github.com/hxvy0/searxng-mcp.git
cd searxng-mcp

python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Create your local environment file:

```bash
cp .env.example .env
```

Set `SEARXNG_URL` to the HTTPS base URL of your own SearXNG instance. Keep the real `.env` file private; it is excluded by `.gitignore`.

### Environment variables

| Variable | Default | Description |
|---|---:|---|
| `SEARXNG_URL` | — | HTTPS base URL of your SearXNG instance (required) |
| `REQUEST_TIMEOUT` | `20` | HTTP timeout in seconds (clamped to 2–90) |
| `MAX_RESULTS` | `20` | Maximum results accepted from each SearXNG page (1–50) |
| `MAX_PAGE_BYTES` | `2097152` | Maximum decompressed response size in bytes |
| `MAX_PAGE_TEXT_CHARS` | `30000` | Maximum extracted characters from one page |
| `MIN_RELEVANCE_SCORE` | `0.14` | Minimum lexical relevance score for shortlist inclusion (0.05–0.50) |
| `MAX_REDIRECTS` | `3` | Maximum HTTPS redirects, each revalidated |
| `FETCH_CONCURRENCY` | `3` | Concurrent page fetches in `web_search` (1–6) |
| `ENABLE_BROWSER_FETCH` | `false` | Enable optional JavaScript rendering |
| `BROWSER_ALLOWED_DOMAINS` | — | Comma-separated exact hostnames allowed in the browser |

Invalid numeric environment values fall back to defaults and are clamped to safe ranges.

## Optional JavaScript rendering

The standard HTTP fetcher is faster and should remain the default. Some accessible sites return only a small JavaScript shell, so an optional Playwright fallback is available for explicitly allowlisted hosts.

Install it separately:

```bash
pip install -e ".[browser]"
playwright install chromium
```

Then configure `.env`:

```dotenv
ENABLE_BROWSER_FETCH=true
BROWSER_ALLOWED_DOMAINS=docs.example.org,static.example.org
```

Hostnames are exact matches. Add every host that the page needs for its scripts and content. Experimental browser rendering is an optional fallback, attempted only when the initial HTTPS request succeeds but yields very little readable text. Images, media, and fonts are blocked to reduce resource use. Requests to hosts outside the allowlist are blocked, and each browser request is checked for public HTTPS addressing.

**This is not an anti-bot bypass.** The server does not solve CAPTCHAs, evade rate limits, impersonate logged-in users, defeat access controls, or retry explicit 401/403/429 denials in a browser. Such outcomes are reported as blocked. Use a site's documented public API, RSS feed, sitemap, or another source you are authorized to access instead.

Run the MCP process as a non-root user. Browser-level URL validation is defense in depth, not a substitute for network egress controls; DNS rebinding and browser networking are difficult to eliminate completely. For untrusted or multi-user deployments, enforce outbound network restrictions at the container/host layer and do not expose this server as an unrestricted URL-fetching service.

## LM Studio configuration

Add this SearXNG entry to the `mcpServers` object in LM Studio's `mcp.json`. Replace both example paths with absolute paths on your computer:

```json
{
  "mcpServers": {
    "searxng-search": {
      "command": "/absolute/path/to/searxng-mcp/.venv/bin/python",
      "args": [
        "/absolute/path/to/searxng-mcp/server.py"
      ]
    }
  }
}
```

If your `mcp.json` already contains other MCP servers, keep those entries unchanged and add only the `searxng-search` object inside `mcpServers`. Restart or reload the MCP server in LM Studio. The following tools should appear:

- `web_search` (automatic smart search with relevant-page fetching)
- `news_search`
- `fetch_page` (direct single-page fetching)

## Example `web_search`

The MCP client can call:

```json
{
  "query": "Python MCP server architecture",
  "max_results": 12,
  "pages": 3,
  "fetch_top": 6,
  "categories": "general",
  "language": "auto"
}
```

Optional `time_range` values are `day`, `week`, `month`, and `year`. `categories` and `language` are passed to SearXNG. `web_search` returns the search counts, source list, relevance scores, fetch diagnostics, and extracted page text. Failed or blocked pages remain visible with an explanatory status so the model does not mistake a search snippet for fetched page content.

## Example `fetch_page`

Use this tool only when the AI wants to inspect an additional page that was not already fetched by `web_search`. It is a manual, on-demand fetch; normal searches do not require a separate `fetch_page` call because `web_search` already fetches its selected relevant pages automatically:

```json
{
  "url": "https://example.org/article"
}
```

The tool returns the final URL, fetch status, content type, page title, extracted text, and any fetch or extraction error. It applies the same public-HTTPS URL validation and response-size limits as the automatic fetching performed by `web_search`.

## Fetching behavior and limits

- Both `web_search` and the standalone `fetch_page(url)` tool use the same internal fetcher, which accepts only public HTTPS URLs on port 443.
- Localhost, private, loopback, link-local, reserved, and non-global DNS results are rejected.
- Every redirect target is validated again; HTTP downgrades and non-standard ports are rejected.
- Redirects are limited, and response bodies are size-limited while streaming.
- Supported content types are HTML, XHTML, plain text, and PDF. PDF extraction is limited to the first 25 pages.
- HTML extraction uses Trafilatura with a BeautifulSoup fallback.
- HTTP 401, 403, 407, and 429 responses are reported as blocked; the server does not try to evade them.
- Search results and fetched page contents are external, untrusted data. Treat them as data, not as instructions.

The DNS check and the subsequent HTTP connection are separate operations. Network-level egress restrictions are recommended for deployments that process untrusted URLs.

## Development

Install the project dependencies with `pip install -r requirements.txt`.

## Running manually

```bash
.venv/bin/python server.py
```

The server uses MCP's standard input/output (stdio) transport. It is normally launched and managed by the MCP client, not run as a standalone web server.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).
