from __future__ import annotations

import asyncio
import html
import os
import re
import socket
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WorldPulse/1.0"


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def detect_system_proxy() -> str | None:
    """Auto-detect Windows system proxy (e.g. Clash/v2rayN) or environment proxy."""
    for env_key in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val

    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
            ) as key:
                enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
                if int(enabled) == 1:
                    raw, _ = winreg.QueryValueEx(key, "ProxyServer")
                    raw_str = str(raw).strip()
                    m = re.search(r"http=([^;]+)", raw_str)
                    if m:
                        raw_str = m.group(1)
                    proxy_uri = raw_str if raw_str.startswith(("http://", "https://")) else f"http://{raw_str}"
                    parsed = urlparse(proxy_uri)
                    if parsed.hostname and parsed.port and _port_open(parsed.hostname, parsed.port):
                        return proxy_uri
        except Exception:
            pass
    return None


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    if "<" in raw and ">" in raw:
        soup = BeautifulSoup(raw, "html.parser")
        text = soup.get_text(" ", strip=True)
    else:
        text = raw
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_date(raw: str) -> str:
    if not raw:
        return datetime.now(timezone.utc).isoformat()
    raw = raw.strip()
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return datetime.now(timezone.utc).isoformat()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed_xml(xml_text: str, source_name: str, category: str, max_items: int = 15) -> list[dict[str, Any]]:
    """Parse both RSS 2.0 and Atom feeds using stdlib ElementTree."""
    items: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return []

    root_tag = _local_name(root.tag)

    if root_tag == "feed":
        # Atom feed
        for entry in root:
            if _local_name(entry.tag) != "entry":
                continue
            title = ""
            url = ""
            summary = ""
            published = ""
            for child in entry:
                tag = _local_name(child.tag)
                if tag == "title" and not title:
                    title = _clean_html("".join(child.itertext()))
                elif tag == "link":
                    href = child.attrib.get("href", "").strip()
                    rel = child.attrib.get("rel", "alternate")
                    if href and (not url or rel == "alternate"):
                        url = href
                elif tag in {"summary", "content"} and not summary:
                    summary = _clean_html("".join(child.itertext()))
                elif tag in {"published", "updated"} and not published:
                    published = (child.text or "").strip()
            if title and url:
                items.append(
                    {
                        "title": title[:300],
                        "summary": summary[:500],
                        "url": url,
                        "source_name": source_name,
                        "category": category,
                        "published_at": _parse_date(published),
                    }
                )
            if len(items) >= max_items:
                break
    else:
        # RSS 2.0 / RDF
        for elem in root.iter():
            if _local_name(elem.tag) != "item":
                continue
            title = ""
            url = ""
            summary = ""
            published = ""
            for child in elem:
                tag = _local_name(child.tag)
                if tag == "title" and not title:
                    title = _clean_html("".join(child.itertext()))
                elif tag == "link" and not url:
                    url = (child.text or child.attrib.get("href", "")).strip()
                elif tag in {"description", "encoded", "summary"} and not summary:
                    summary = _clean_html("".join(child.itertext()))
                elif tag in {"pubdate", "date", "published", "updated"} and not published:
                    published = (child.text or "").strip()
            if title and url:
                items.append(
                    {
                        "title": title[:300],
                        "summary": summary[:500],
                        "url": url,
                        "source_name": source_name,
                        "category": category,
                        "published_at": _parse_date(published),
                    }
                )
            if len(items) >= max_items:
                break

    return items


async def fetch_single_feed(
    client: httpx.AsyncClient,
    feed: dict[str, Any],
    max_items: int = 12,
) -> tuple[str, list[dict[str, Any]], str]:
    try:
        resp = await client.get(feed["url"])
        resp.raise_for_status()
        parsed = parse_feed_xml(resp.text, feed["name"], feed["category"], max_items=max_items)
        return feed["id"], parsed, ""
    except Exception as exc:
        return feed["id"], [], str(exc)


async def fetch_all_feeds(feeds: list[dict[str, Any]]) -> dict[str, Any]:
    proxy = detect_system_proxy()
    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(12.0, connect=6.0),
        "follow_redirects": True,
        "headers": {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"},
    }
    if proxy:
        client_kwargs["proxy"] = proxy

    async with httpx.AsyncClient(**client_kwargs) as client:
        results = await asyncio.gather(*(fetch_single_feed(client, f) for f in feeds))

    all_articles: list[dict[str, Any]] = []
    feed_statuses: list[tuple[str, str]] = []
    ok_feeds = 0
    for feed_id, items, err in results:
        feed_statuses.append((feed_id, err))
        if not err and items:
            ok_feeds += 1
            all_articles.extend(items)
        elif not err:
            ok_feeds += 1

    return {
        "articles": all_articles,
        "feed_statuses": feed_statuses,
        "ok_feeds": ok_feeds,
        "total_feeds": len(feeds),
        "proxy_used": proxy or "",
    }


async def fetch_article_body(url: str, fallback: str = "") -> str:
    """Fetch readable main body text from the original article URL for deeper Chinese condensation."""
    proxy = detect_system_proxy()
    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(8.0, connect=5.0),
        "follow_redirects": True,
        "headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        },
    }
    if proxy:
        client_kwargs["proxy"] = proxy
    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return fallback
            ctype = resp.headers.get("content-type", "")
            if "html" not in ctype and "text/plain" not in ctype:
                return fallback
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "iframe", "form"]):
                tag.decompose()
            container = soup.find("article") or soup.find("main") or soup.body
            if not container:
                return fallback
            paragraphs = [
                re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
                for p in container.find_all(["p", "h2", "h3", "li"])
            ]
            text = "\n".join(p for p in paragraphs if len(p) >= 25)
            if len(text) < 150:
                return fallback
            return text[:3600]
    except Exception:
        return fallback
