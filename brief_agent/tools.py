"""Read-only web tools for the research-brief agent.

No API keys, no paid services: web search runs against the public Bing
HTML endpoint and page fetching is a plain HTTP GET. Both tools are
read-only and idempotent, so the OpenMinion action policy runs them
without a confirmation prompt.
"""

from __future__ import annotations

import html as html_lib
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from openminion import tool

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
SEARCH_TIMEOUT_SECONDS = 20
FETCH_TIMEOUT_SECONDS = 20
MAX_FETCH_CHARS = 6000
MAX_RESULTS = 5

# URLs the tools actually returned during this process, in first-seen
# order. run_brief uses this as the citation source, because the model
# sometimes forgets to list its sources in the final answer even though
# it searched. Only real tool-returned URLs ever land here.
RETURNED_URLS: list[str] = []


def _record_url(url: str) -> None:
    if url and url not in RETURNED_URLS:
        RETURNED_URLS.append(url)


def recorded_urls() -> list[str]:
    """URLs returned by the tools so far, in first-seen order."""
    return list(RETURNED_URLS)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean(text: str) -> str:
    """Strip tags/entities and collapse whitespace."""
    text = _TAG_RE.sub(" ", text)
    text = html_lib.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def _get(url: str, timeout: int) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(200_000)
    return raw.decode("utf-8", errors="ignore")


def _unwrap_bing_link(href: str) -> str:
    """Bing wraps result URLs in /ck/a?...&u=<base64-target>."""
    href = html_lib.unescape(href)
    if "/ck/a" in href:
        query = urllib.parse.urlparse(href).query
        encoded = urllib.parse.parse_qs(query).get("u", [""])[0]
        if encoded:
            import base64

            # Bing prefixes the base64 target with a 2-char version ("a1").
            candidates = [encoded[2:], encoded] if encoded.startswith("a1") else [encoded]
            for candidate in candidates:
                padded = candidate + "=" * (-len(candidate) % 4)
                try:
                    target = base64.urlsafe_b64decode(padded).decode(
                        "utf-8", "ignore"
                    )
                except (ValueError, UnicodeDecodeError):
                    continue
                if target.startswith("http"):
                    return target
            return ""
    return href


def _parse_bing(html: str) -> list[tuple[str, str, str]]:
    """Parse Bing HTML results into (url, title, snippet) triples."""
    results = []
    for block in re.findall(r'<li class="b_algo"[^>]*>(.*?)</li>', html, re.S):
        link = re.search(
            r'<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>(.*?)</a></h2>', block, re.S
        )
        if not link:
            continue
        url = _unwrap_bing_link(link.group(1))
        title = _clean(link.group(2))
        if not url or not title:
            continue
        if "bing.com" in urllib.parse.urlparse(url).netloc:
            continue
        snippet_match = re.search(
            r'<div class="b_caption"><p[^>]*>(.*?)</p>', block, re.S
        )
        snippet = _clean(snippet_match.group(1)) if snippet_match else ""
        results.append((url, title, snippet))
        if len(results) >= MAX_RESULTS:
            break
    return results


def _search_once(query: str) -> list[tuple[str, str, str]]:
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query})
    html = _get(url, SEARCH_TIMEOUT_SECONDS)
    return _parse_bing(html)


def _now_iso() -> str:
    """UTC timestamp for tool results.

    The OpenMinion freshness gate requires dated evidence in tool
    outputs (a ``retrieved_at`` key) before it accepts a current-events
    answer, so every tool result carries one.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _result(data: str) -> dict:
    return {"data": data, "retrieved_at": _now_iso()}


@tool(min_scope="READ_ONLY", idempotent=True)
def search_web(query: str, count: int = 5) -> dict:
    """Search the public web and return the top results with URLs.

    Use this first to find sources about a topic, then open the most
    relevant ones with fetch_url. Returns one line per result:
    "title - url - snippet", plus the retrieval timestamp.
    Returns an error message when search fails.
    """
    query = (query or "").strip()
    if not query:
        return _result("SEARCH FAILED: empty query.")
    count = max(1, min(int(count), MAX_RESULTS))
    try:
        results = _search_once(query)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return _result(f"SEARCH FAILED: {exc}")
    if not results:
        return _result(f"SEARCH FAILED: no results for {query!r}.")
    lines = []
    for url, title, snippet in results[:count]:
        _record_url(url)
        lines.append(f"- {title} | {url} | {snippet}")
    return _result("\n".join(lines))


@tool(min_scope="READ_ONLY", idempotent=True)
def fetch_url(url: str) -> dict:
    """Fetch one public web page and return its readable text.

    Pass a URL returned by search_web. Returns the page text truncated
    to a few thousand characters, plus the retrieval timestamp,
    or an error message when it fails.
    """
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        return _result(f"FETCH FAILED: not a web URL: {url!r}.")
    try:
        html = _get(url, FETCH_TIMEOUT_SECONDS)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return _result(f"FETCH FAILED: {url} ({exc})")
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    text = _clean(html)
    if not text:
        return _result(f"FETCH FAILED: no readable text at {url}.")
    if len(text) > MAX_FETCH_CHARS:
        text = text[:MAX_FETCH_CHARS] + "… [truncated]"
    _record_url(url)
    return _result(text)
