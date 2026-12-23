from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.ai_engine import (
    LLMConfigError,
    precompute_article_bundle,
    stream_article_analysis,
    stream_daily_briefing,
    translate_articles_batch,
)
from backend.config import ROOT_DIR
from backend.database import Database
from backend.fetcher import fetch_all_feeds, fetch_article_body

FRONTEND_DIR = ROOT_DIR / "frontend"


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


class SettingsUpdate(BaseModel):
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None


class FeedCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    url: str = Field(..., min_length=8, max_length=500)
    category: str = Field(default="ai")


class FeedToggle(BaseModel):
    enabled: bool


class BookmarkUpdate(BaseModel):
    bookmarked: bool


class TranslateBatchRequest(BaseModel):
    article_ids: list[str] = Field(default_factory=list)


def create_app(db_path: Path | str | None = None, seed_feeds: bool = True) -> FastAPI:
    app = FastAPI(title="WorldPulse", version="1.0.0")
    db = Database(db_path, seed_feeds=seed_feeds) if db_path is not None else Database(seed_feeds=seed_feeds)
    app.state.db = db
    app.state.precompute = {"running": False, "done": 0, "total": 0, "error": ""}

    async def _run_precompute_job(limit: int = 0, category: str = "all") -> None:
        settings = db.get_effective_settings()
        is_local = "localhost" in settings.llm_base_url or "127.0.0.1" in settings.llm_base_url
        if not settings.llm_api_key and not is_local:
            app.state.precompute = {"running": False, "done": 0, "total": 0, "error": "尚未配置 LLM API Key"}
            return

        targets = db.list_unprocessed_articles(limit=limit, category=category)
        if not targets:
            app.state.precompute = {"running": False, "done": 0, "total": 0, "error": ""}
            return

        app.state.precompute = {"running": True, "done": 0, "total": len(targets), "error": ""}
        sem = asyncio.Semaphore(8)

        async def process_one(art: dict[str, Any]) -> None:
            async with sem:
                try:
                    body = await fetch_article_body(art["url"], fallback=art.get("summary", ""))
                    bundle = await precompute_article_bundle(art, settings, body_text=body)
                    if bundle.get("title_zh") and bundle.get("detail_md"):
                        db.save_article_bundle(
                            art["id"],
                            bundle["title_zh"],
                            bundle["summary_zh"],
                            bundle["detail_md"],
                        )
                except Exception as exc:
                    app.state.precompute["error"] = str(exc)
                finally:
                    app.state.precompute["done"] += 1

        try:
            await asyncio.gather(*(process_one(a) for a in targets))
        finally:
            app.state.precompute["running"] = False

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    async def serve_index() -> FileResponse:
        index_path = FRONTEND_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="index.html not found")
        return FileResponse(index_path)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "WorldPulse"}

    # ---------- Settings ----------

    @app.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        s = db.get_effective_settings()
        is_local = "localhost" in s.llm_base_url or "127.0.0.1" in s.llm_base_url
        return {
            "llm_base_url": s.llm_base_url,
            "llm_model": s.llm_model,
            "has_api_key": bool(s.llm_api_key) or is_local,
            "api_key_preview": (s.llm_api_key[:4] + "****" + s.llm_api_key[-4:]) if len(s.llm_api_key) >= 10 else ("已配置" if s.llm_api_key else ""),
        }

    @app.put("/api/settings")
    async def update_settings(body: SettingsUpdate) -> dict[str, Any]:
        updates = body.model_dump(exclude_none=True)
        if updates.get("llm_api_key") == "":
            updates.pop("llm_api_key", None)
        db.save_settings(updates)
        return await get_settings()

    # ---------- Sync Global Feeds ----------

    @app.post("/api/sync")
    async def sync_feeds(category: str = Query(default="all")) -> dict[str, Any]:
        feeds = db.list_feeds(only_enabled=True)
        result = await fetch_all_feeds(feeds)
        for feed_id, err in result["feed_statuses"]:
            db.update_feed_status(feed_id, err)
        inserted = db.upsert_articles(result["articles"])
        # Pre-condense up to 24 newest unprocessed articles in the active category
        s = db.get_effective_settings()
        has_llm = bool(s.llm_api_key) or ("localhost" in s.llm_base_url or "127.0.0.1" in s.llm_base_url)
        if has_llm and not app.state.precompute["running"]:
            app.state.precompute = {"running": True, "done": 0, "total": 24, "error": ""}
            asyncio.create_task(_run_precompute_job(limit=24, category=category))
        return {
            "ok_feeds": result["ok_feeds"],
            "total_feeds": result["total_feeds"],
            "fetched_count": len(result["articles"]),
            "inserted_count": inserted,
            "proxy_used": result["proxy_used"],
            "stats": db.get_stats(),
            "precompute_started": has_llm,
        }

    @app.get("/api/precompute/status")
    async def precompute_status() -> dict[str, Any]:
        return dict(app.state.precompute)

    @app.post("/api/precompute/start")
    async def start_precompute(
        limit: int = Query(default=24, ge=0, le=500),
        category: str = Query(default="all"),
    ) -> dict[str, Any]:
        s = db.get_effective_settings()
        has_llm = bool(s.llm_api_key) or ("localhost" in s.llm_base_url or "127.0.0.1" in s.llm_base_url)
        if not has_llm:
            raise HTTPException(status_code=400, detail="请先在右上角「模型」配置 API Key")
        if not app.state.precompute["running"]:
            app.state.precompute = {"running": True, "done": 0, "total": 0, "error": ""}
            asyncio.create_task(_run_precompute_job(limit=limit, category=category))
        return {"started": True, "status": dict(app.state.precompute)}

    # ---------- Articles ----------

    @app.get("/api/articles")
    async def list_articles(
        category: str = Query(default="all"),
        q: str = Query(default=""),
        bookmarked: bool = Query(default=False),
        limit: int = Query(default=80, ge=1, le=200),
    ) -> dict[str, Any]:
        items = db.list_articles(category=category, query=q, bookmarked_only=bookmarked, limit=limit)
        return {
            "articles": items,
            "stats": db.get_stats(),
        }

    @app.post("/api/articles/{article_id}/bookmark")
    async def bookmark_article(article_id: str, body: BookmarkUpdate) -> dict[str, bool]:
        ok = db.set_bookmark(article_id, body.bookmarked)
        if not ok:
            raise HTTPException(status_code=404, detail="文章不存在")
        return {"bookmarked": body.bookmarked}

    @app.post("/api/articles/{article_id}/analyze/stream")
    async def analyze_article_stream(article_id: str) -> StreamingResponse:
        article = db.get_article(article_id)
        if not article:
            raise HTTPException(status_code=404, detail="文章不存在")
        settings = db.get_effective_settings()

        async def event_gen() -> AsyncGenerator[str, None]:
            try:
                yield _sse("status", {"message": "正在抓取原文正文并为你生成中文精读版..."})
                body_text = await fetch_article_body(article["url"], fallback=article.get("summary", ""))
                chunks: list[str] = []
                async for token in stream_article_analysis(article, settings, body_text=body_text):
                    chunks.append(token)
                    yield _sse("delta", {"content": token})
                full = "".join(chunks).strip()
                db.save_article_analysis(article_id, full)
                yield _sse("done", {"article_id": article_id, "analysis_md": full})
            except LLMConfigError as exc:
                yield _sse("error", {"message": str(exc)})
            except Exception as exc:
                yield _sse("error", {"message": f"生成中文精读失败：{exc}"})

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/articles/translate-batch")
    async def translate_batch(body: TranslateBatchRequest) -> dict[str, Any]:
        settings = db.get_effective_settings()
        targets: list[dict[str, Any]] = []
        if body.article_ids:
            for aid in body.article_ids[:15]:
                art = db.get_article(aid)
                if art and not art.get("title_zh") and not _has_cjk(art.get("title", "")):
                    targets.append(art)
        else:
            for art in db.list_articles(limit=40):
                if not art.get("title_zh") and not _has_cjk(art.get("title", "")):
                    targets.append(art)
                if len(targets) >= 15:
                    break

        if not targets:
            return {"translated": 0}

        try:
            translated = await translate_articles_batch(targets, settings)
        except LLMConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"批量翻译失败：{exc}") from exc

        count = 0
        for item in translated:
            aid = str(item.get("id", "")).strip()
            t_zh = str(item.get("title_zh", "")).strip()
            s_zh = str(item.get("summary_zh", "")).strip()
            if aid and t_zh:
                db.save_article_translation(aid, t_zh, s_zh)
                count += 1
        return {"translated": count}

    # ---------- Daily 3-Minute Briefing ----------

    @app.get("/api/briefings")
    async def list_briefings() -> dict[str, Any]:
        return {
            "briefings": db.list_briefings(),
            "latest": db.get_latest_briefing(),
        }

    @app.get("/api/briefings/{briefing_id}")
    async def get_briefing(briefing_id: str) -> dict[str, Any]:
        b = db.get_briefing(briefing_id)
        if not b:
            raise HTTPException(status_code=404, detail="简报不存在")
        return b

    @app.get("/api/briefings/{briefing_id}/export")
    async def export_briefing(briefing_id: str) -> PlainTextResponse:
        b = db.get_briefing(briefing_id)
        if not b:
            raise HTTPException(status_code=404, detail="简报不存在")
        md = f"# {b['title']}\n\n> 生成于 WorldPulse · 综合 {b['article_count']} 条全球一手信源\n\n{b['content_md']}\n"
        encoded = quote(f"WorldPulse_{b['date_str']}.md")
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename=\"briefing.md\"; filename*=UTF-8''{encoded}"},
        )

    @app.post("/api/briefings/generate/stream")
    async def generate_briefing_stream() -> StreamingResponse:
        settings = db.get_effective_settings()

        async def event_gen() -> AsyncGenerator[str, None]:
            try:
                # Pick balanced freshest items across all 4 tech domains:
                # cap per-source quota so high-frequency wires (TechCrunch/IT之家)
                # never drown out official labs (OpenAI/Hugging Face/GitHub/Cloudflare).
                def _pick_balanced() -> list[dict[str, Any]]:
                    selected: list[dict[str, Any]] = []
                    for cat in ("ai", "coding", "gaming", "tech"):
                        candidates = db.list_articles(category=cat, limit=45)
                        per_source: dict[str, int] = {}
                        cat_picked: list[dict[str, Any]] = []
                        for art in candidates:
                            src = art.get("source_name", "")
                            if per_source.get(src, 0) >= 4:
                                continue
                            per_source[src] = per_source.get(src, 0) + 1
                            cat_picked.append(art)
                            if len(cat_picked) >= 15:
                                break
                        selected.extend(cat_picked)
                    return selected

                picked = _pick_balanced()

                if not picked:
                    yield _sse("status", {"message": "情报库为空，正在先为你拉取全球科技一手信源..."})
                    feeds = db.list_feeds(only_enabled=True)
                    sync_res = await fetch_all_feeds(feeds)
                    for feed_id, err in sync_res["feed_statuses"]:
                        db.update_feed_status(feed_id, err)
                    db.upsert_articles(sync_res["articles"])
                    picked = _pick_balanced()

                if not picked:
                    yield _sse("error", {"message": "未能抓取到任何情报源，请检查网络连接或代理设置。"})
                    return

                yield _sse("status", {"message": f"已筛选 {len(picked)} 条全球高信号情报，首席主编正在撰写今日 3 分钟简报..."})

                chunks: list[str] = []
                async for token in stream_daily_briefing(picked, settings):
                    chunks.append(token)
                    yield _sse("delta", {"content": token})

                content_md = "".join(chunks).strip()
                today = datetime.now().strftime("%Y-%m-%d")
                title = f"WorldPulse 全球脉搏简报 · {today}"
                saved = db.save_briefing(today, title, content_md, len(picked))
                yield _sse("done", {"briefing": saved})
            except LLMConfigError as exc:
                yield _sse("error", {"message": str(exc)})
            except Exception as exc:
                yield _sse("error", {"message": f"生成简报失败：{exc}"})

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ---------- Feeds Management ----------

    @app.get("/api/feeds")
    async def list_feeds() -> dict[str, Any]:
        return {"feeds": db.list_feeds()}

    @app.post("/api/feeds")
    async def add_feed(body: FeedCreate) -> dict[str, Any]:
        cat = body.category if body.category in {"ai", "coding", "gaming", "tech"} else "ai"
        return db.add_feed(body.name, body.url, cat)

    @app.put("/api/feeds/{feed_id}/toggle")
    async def toggle_feed(feed_id: str, body: FeedToggle) -> dict[str, bool]:
        ok = db.toggle_feed(feed_id, body.enabled)
        if not ok:
            raise HTTPException(status_code=404, detail="订阅源不存在")
        return {"enabled": body.enabled}

    @app.delete("/api/feeds/{feed_id}")
    async def delete_feed(feed_id: str) -> dict[str, bool]:
        ok = db.delete_feed(feed_id)
        if not ok:
            raise HTTPException(status_code=404, detail="订阅源不存在")
        return {"deleted": True}

    return app


app = create_app()
