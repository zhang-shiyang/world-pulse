from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.fetcher import parse_feed_xml
from backend.main import create_app


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>Test Feed</title>
  <item>
    <title>Open Source Engine Hits 1.0</title>
    <link>https://example.com/engine-1-0</link>
    <description>&lt;p&gt;Major milestone for distributed backend systems.&lt;/p&gt;</description>
    <pubDate>Tue, 22 Dec 2026 08:00:00 GMT</pubDate>
  </item>
</channel></rss>"""


def test_parse_rss_xml() -> None:
    items = parse_feed_xml(SAMPLE_RSS, "TestBlog", "engineering")
    assert len(items) == 1
    assert items[0]["title"] == "Open Source Engine Hits 1.0"
    assert "Major milestone" in items[0]["summary"]


def test_sync_briefing_analyze_and_feeds(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "wp.db", seed_feeds=True)
    client = TestClient(app)

    assert client.get("/api/health").json()["status"] == "ok"
    assert "WorldPulse" in client.get("/").text

    async def fake_fetch_all(feeds):
        return {
            "articles": [
                {
                    "title": "Global AI Treaty Signed",
                    "summary": "Major nations agree on compute safety standards.",
                    "url": "https://example.com/ai-treaty",
                    "source_name": "OpenAI News",
                    "category": "ai",
                    "published_at": "2026-12-23T06:00:00+00:00",
                }
            ],
            "feed_statuses": [(feeds[0]["id"], "")],
            "ok_feeds": 1,
            "total_feeds": len(feeds),
            "proxy_used": "",
        }

    async def fake_briefing(articles, settings):
        yield "## ⚡ 今日全球最重磅 5 件事\n1. 全球 AI 安全协议签署。"

    async def fake_analysis(article, settings, body_text=""):
        yield "### 📌 核心主旨\n全球主要国家签署 AI 算力安全协议。"

    async def fake_body(url, fallback=""):
        return "Full article text about global AI compute safety treaty."

    with (
        patch("backend.main.fetch_all_feeds", side_effect=fake_fetch_all),
        patch("backend.main.fetch_article_body", side_effect=fake_body),
        patch("backend.main.stream_daily_briefing", side_effect=fake_briefing),
        patch("backend.main.stream_article_analysis", side_effect=fake_analysis),
    ):
        sync_resp = client.post("/api/sync")
        assert sync_resp.status_code == 200
        assert sync_resp.json()["inserted_count"] == 1

        arts = client.get("/api/articles").json()["articles"]
        assert len(arts) == 1
        art_id = arts[0]["id"]

        # Bookmark
        assert client.post(f"/api/articles/{art_id}/bookmark", json={"bookmarked": True}).json()["bookmarked"] is True

        # Analyze article stream
        with client.stream("POST", f"/api/articles/{art_id}/analyze/stream") as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())
        assert "AI 算力安全协议" in body

        # Generate daily briefing stream
        with client.stream("POST", "/api/briefings/generate/stream") as resp:
            assert resp.status_code == 200
            b_body = "".join(resp.iter_text())
        assert "event: done" in b_body

        briefings = client.get("/api/briefings").json()["briefings"]
        assert len(briefings) == 1
        exp = client.get(f"/api/briefings/{briefings[0]['id']}/export")
        assert exp.status_code == 200
        assert "WorldPulse" in exp.text
