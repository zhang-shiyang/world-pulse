from __future__ import annotations

import hashlib
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import AppSettings, DB_PATH, ROOT_DIR, load_settings
from backend.sources import DEFAULT_FEEDS


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _url_hash(url: str) -> str:
    return hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:16]


class Database:
    def __init__(self, db_path: Path | str = DB_PATH, seed_feeds: bool = True) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()
        if seed_feeds:
            self._seed_default_feeds()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS feeds (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_fetched_at TEXT DEFAULT '',
                    last_error TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS articles (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    title_zh TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    summary_zh TEXT NOT NULL DEFAULT '',
                    ai_analysis_md TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL UNIQUE,
                    source_name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    is_bookmarked INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_articles_cat_pub ON articles(category, published_at DESC);
                CREATE INDEX IF NOT EXISTS idx_articles_pub ON articles(published_at DESC);

                CREATE TABLE IF NOT EXISTS briefings (
                    id TEXT PRIMARY KEY,
                    date_str TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content_md TEXT NOT NULL,
                    article_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _seed_default_feeds(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM feeds").fetchone()[0]
            if count > 0:
                return
            for f in DEFAULT_FEEDS:
                conn.execute(
                    "INSERT OR IGNORE INTO feeds (id, name, url, category, enabled) VALUES (?, ?, ?, ?, 1)",
                    (_url_hash(f["url"]), f["name"], f["url"], f["category"]),
                )

    # ---------- Settings (auto-inherits OmniTutor key as fallback if present) ----------

    def _read_omni_tutor_fallback(self) -> dict[str, str]:
        omni_db = ROOT_DIR.parent / "omni-tutor" / "data" / "omni_tutor.db"
        if not omni_db.exists():
            return {}
        try:
            conn = sqlite3.connect(omni_db)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
            conn.close()
            return {r["key"]: r["value"] for r in rows if r["key"] in {"llm_base_url", "llm_api_key", "llm_model"}}
        except Exception:
            return {}

    def get_effective_settings(self) -> AppSettings:
        base = load_settings().model_dump()
        # Inherit sibling OmniTutor settings if local .env has no API key
        if not base.get("llm_api_key"):
            for k, v in self._read_omni_tutor_fallback().items():
                if v:
                    base[k] = v

        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        for r in rows:
            if r["key"] in base and r["value"] is not None:
                base[r["key"]] = r["value"]
        return AppSettings(**base)

    def save_settings(self, updates: dict[str, Any]) -> AppSettings:
        allowed = {"llm_base_url", "llm_api_key", "llm_model"}
        with self._connect() as conn:
            for k, v in updates.items():
                if k in allowed and v is not None:
                    conn.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (k, str(v).strip()),
                    )
        return self.get_effective_settings()

    # ---------- Feeds ----------

    def list_feeds(self, only_enabled: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM feeds"
        if only_enabled:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY category ASC, name ASC"
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]

    def add_feed(self, name: str, url: str, category: str) -> dict[str, Any]:
        feed_id = _url_hash(url)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO feeds (id, name, url, category, enabled) VALUES (?, ?, ?, ?, 1) "
                "ON CONFLICT(url) DO UPDATE SET name = excluded.name, category = excluded.category, enabled = 1",
                (feed_id, name.strip(), url.strip(), category),
            )
            row = conn.execute("SELECT * FROM feeds WHERE url = ?", (url.strip(),)).fetchone()
        return dict(row)  # type: ignore[arg-type]

    def toggle_feed(self, feed_id: str, enabled: bool) -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE feeds SET enabled = ? WHERE id = ?", (1 if enabled else 0, feed_id))
            return cur.rowcount > 0

    def delete_feed(self, feed_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM feeds WHERE id = ?", (feed_id,))
            return cur.rowcount > 0

    def update_feed_status(self, feed_id: str, error: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE feeds SET last_fetched_at = ?, last_error = ? WHERE id = ?",
                (_now_iso(), error[:200], feed_id),
            )

    # ---------- Articles ----------

    def upsert_articles(self, items: list[dict[str, Any]]) -> int:
        if not items:
            return 0
        now = _now_iso()
        inserted = 0
        with self._connect() as conn:
            for item in items:
                url = (item.get("url") or "").strip()
                title = (item.get("title") or "").strip()
                if not url or not title:
                    continue
                art_id = _url_hash(url)
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO articles
                    (id, title, summary, url, source_name, category, published_at, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        art_id,
                        title[:300],
                        (item.get("summary") or "")[:600],
                        url,
                        item.get("source_name", "Unknown"),
                        item.get("category", "world"),
                        item.get("published_at") or now,
                        now,
                    ),
                )
                if cur.rowcount > 0:
                    inserted += 1
        return inserted

    def list_articles(
        self,
        category: str = "all",
        query: str = "",
        bookmarked_only: bool = False,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if category and category != "all":
            clauses.append("category = ?")
            params.append(category)
        if bookmarked_only:
            clauses.append("is_bookmarked = 1")
        if query.strip():
            like = f"%{query.strip()}%"
            clauses.append("(title LIKE ? OR title_zh LIKE ? OR summary LIKE ? OR summary_zh LIKE ? OR source_name LIKE ?)")
            params.extend([like, like, like, like, like])

        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM articles{where} ORDER BY published_at DESC, fetched_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_article(self, article_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
        return dict(row) if row else None

    def set_bookmark(self, article_id: str, bookmarked: bool) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE articles SET is_bookmarked = ? WHERE id = ?",
                (1 if bookmarked else 0, article_id),
            )
            return cur.rowcount > 0

    def save_article_analysis(self, article_id: str, analysis_md: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE articles SET ai_analysis_md = ? WHERE id = ?",
                (analysis_md, article_id),
            )

    def save_article_translation(self, article_id: str, title_zh: str, summary_zh: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE articles SET title_zh = ?, summary_zh = ? WHERE id = ?",
                (title_zh, summary_zh, article_id),
            )

    def save_article_bundle(self, article_id: str, title_zh: str, summary_zh: str, analysis_md: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE articles SET title_zh = ?, summary_zh = ?, ai_analysis_md = ? WHERE id = ?",
                (title_zh, summary_zh, analysis_md, article_id),
            )

    def list_unprocessed_articles(self, limit: int = 0, category: str = "all") -> list[dict[str, Any]]:
        """limit <= 0 means return ALL unprocessed articles in the target category (or all categories)."""
        with self._connect() as conn:
            if category and category not in {"all", "bookmarked"}:
                if limit <= 0:
                    rows = conn.execute(
                        """
                        SELECT * FROM articles
                        WHERE category = ? AND (title_zh = '' OR summary_zh = '' OR ai_analysis_md = '')
                        ORDER BY published_at DESC, fetched_at DESC
                        """,
                        (category,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT * FROM articles
                        WHERE category = ? AND (title_zh = '' OR summary_zh = '' OR ai_analysis_md = '')
                        ORDER BY published_at DESC, fetched_at DESC
                        LIMIT ?
                        """,
                        (category, limit),
                    ).fetchall()
                return [dict(r) for r in rows]

            if limit <= 0:
                rows = conn.execute(
                    """
                    SELECT * FROM articles
                    WHERE title_zh = '' OR summary_zh = '' OR ai_analysis_md = ''
                    ORDER BY published_at DESC, fetched_at DESC
                    """
                ).fetchall()
                return [dict(r) for r in rows]

            # Balanced across all 4 categories when a finite limit is requested
            per_cat = max(1, (limit + 3) // 4)
            collected: list[dict[str, Any]] = []
            for cat in ("ai", "coding", "gaming", "tech"):
                rows = conn.execute(
                    """
                    SELECT * FROM articles
                    WHERE category = ? AND (title_zh = '' OR summary_zh = '' OR ai_analysis_md = '')
                    ORDER BY published_at DESC, fetched_at DESC
                    LIMIT ?
                    """,
                    (cat, per_cat),
                ).fetchall()
                collected.extend(dict(r) for r in rows)
            return collected[:limit]

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            rows = conn.execute("SELECT category, COUNT(*) AS cnt FROM articles GROUP BY category").fetchall()
            latest_fetch = conn.execute("SELECT MAX(fetched_at) FROM articles").fetchone()[0] or ""
        counts = {r["category"]: r["cnt"] for r in rows}
        return {
            "total": total,
            "counts": counts,
            "last_sync": latest_fetch,
        }

    # ---------- Daily Briefings ----------

    def save_briefing(self, date_str: str, title: str, content_md: str, article_count: int) -> dict[str, Any]:
        bid = uuid.uuid4().hex[:12]
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO briefings (id, date_str, title, content_md, article_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (bid, date_str, title, content_md, article_count, now),
            )
        return {
            "id": bid,
            "date_str": date_str,
            "title": title,
            "content_md": content_md,
            "article_count": article_count,
            "created_at": now,
        }

    def list_briefings(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, date_str, title, article_count, created_at FROM briefings ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_briefing(self, briefing_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM briefings WHERE id = ?", (briefing_id,)).fetchone()
        return dict(row) if row else None

    def get_latest_briefing(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM briefings ORDER BY created_at DESC LIMIT 1").fetchone()
        return dict(row) if row else None
