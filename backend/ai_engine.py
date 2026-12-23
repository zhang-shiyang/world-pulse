from __future__ import annotations

import json
import re
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any

from openai import AsyncOpenAI

from backend.config import AppSettings
from backend.sources import CATEGORY_LABELS


class LLMConfigError(ValueError):
    """Raised when LLM credentials are missing."""


def _build_client(settings: AppSettings) -> AsyncOpenAI:
    is_local = "localhost" in settings.llm_base_url or "127.0.0.1" in settings.llm_base_url
    if not settings.llm_api_key and not is_local:
        raise LLMConfigError(
            "尚未配置 LLM API Key。请点击右上角「设置」填入 DeepSeek / OpenAI / 通义千问密钥，或配置本地 Ollama。"
        )
    return AsyncOpenAI(
        api_key=settings.llm_api_key or "ollama-local",
        base_url=settings.llm_base_url or "https://api.deepseek.com/v1",
        timeout=120.0,
    )


async def stream_daily_briefing(
    articles: list[dict[str, Any]],
    settings: AppSettings,
) -> AsyncGenerator[str, None]:
    client = _build_client(settings)
    today_str = datetime.now().strftime("%Y-%m-%d")

    lines = []
    for idx, a in enumerate(articles, start=1):
        cat_label = CATEGORY_LABELS.get(a["category"], a["category"])
        pub_short = (a.get("published_at") or "")[:16].replace("T", " ")
        lines.append(
            f"[{idx}] ({cat_label} | {a['source_name']} | {pub_short} UTC) {a['title']}\n"
            f"    摘要: {a.get('summary', '')[:220]}\n"
            f"    链接: {a['url']}"
        )
    feed_context = "\n".join(lines)

    system_prompt = (
        "你是 WorldPulse 的首席科技与工程情报主编。你的读者是热爱编程、AI、游戏与硬核科技的开发者，希望每天花 3 分钟，足不出户看懂全球科技圈真正重要、有技术含量的变化。\n"
        "写作要求：\n"
        "1. 全部使用**精准、自然、信息密度极高的中文**输出（自动翻译所有英文一手消息，重要专有名词/框架/游戏名保留英文）。\n"
        "2. **彻底忽略政治、地缘冲突、娱乐八卦与营销水文**；只聚焦 AI 突破、编程语言与开源工程、游戏开发/重磅新作、芯片与硬核科技产品。\n"
        "3. 每条重要动态必须说清两件事：**发生了什么（核心事实/技术亮点）** + **为什么值得关注（对开发者或玩家的影响）**，并在末尾附上发布日期和可点击来源，如 `[OpenAI News · 12-22](URL)`。\n"
        "4. 排版清晰克制，适合 3 分钟快速扫读。"
    )

    user_prompt = (
        f"今天是 {today_str}。请基于以下刚刚从全球科技一手渠道抓回来的 {len(articles)} 条最新资讯，为我撰写一份《今日 3 分钟科技脉搏简报》：\n\n"
        "请按以下结构输出：\n"
        "## ⚡ 今日科技圈最重磅 5 件事（Top 5）\n"
        "按技术影响力排序，每条 2~3 句话讲透「事实 + 价值」，附原文链接。\n\n"
        "## 🤖 AI 与大模型前沿\n"
        "精选 3~5 条大模型发布、开源权重、Agent 工具或 AI 工程突破。\n\n"
        "## 💻 编程、开源与架构工程\n"
        "精选 3~5 条值得开发者关注的开源项目、C++/系统底层、后端架构或开发工具动态。\n\n"
        "## 🎮 游戏开发与重磅动态\n"
        "精选 3~4 条游戏引擎技术、图形学、重磅新作或游戏行业大事件。\n\n"
        "## ⚡ 硬核科技与硬件产品\n"
        "精选 3~4 条 GPU/芯片、数码硬件或前沿科技产品发布。\n\n"
        "## 🧭 主编一句话趋势\n"
        "用 2 句话提炼今天科技与开发圈最值得留意的风向。\n\n"
        f"【最新抓取的原始情报】\n{feed_context}"
    )

    stream = await client.chat.completions.create(
        model=settings.llm_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.45,
        stream=True,
    )
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


async def stream_article_analysis(
    article: dict[str, Any],
    settings: AppSettings,
    body_text: str = "",
) -> AsyncGenerator[str, None]:
    client = _build_client(settings)
    cat_label = CATEGORY_LABELS.get(article["category"], article["category"])
    source_material = body_text.strip() if body_text and len(body_text.strip()) > 120 else (article.get("summary") or "")

    messages = [
        {
            "role": "system",
            "content": (
                "你是顶级科技媒体的中文精编主编。用户刚刚在列表卡片里看过这篇文章的一句话总览，现在点进来想读一篇「稍微细一点、流畅好读的中文精读版」。\n"
                "写作要求：\n"
                "1. 全程用自然、地道、信息密度高的中文撰写（专有名词、模型名、开源项目名保留英文）。\n"
                "2. 忠于下方提供的【原文正文/摘要】，不编造未提及的数据或结论。\n"
                "3. 严格按以下清晰结构输出（总长度控制在 350~550 字，30 秒读完一篇长文）：\n"
                "### 📌 核心主旨\n"
                "用 1~2 句话讲透这篇文章最关键的结论或发布。\n\n"
                "### 📖 详细脉络与核心内容\n"
                "用 2~3 个精炼段落，把原文里的关键背景、技术做法、具体变化或数据完整梳理出来，让读者不看英文原文也能掌握 80% 精华。\n\n"
                "### 💡 值得关注的要点\n"
                "用 3 条简洁要点列出它的技术亮点、局限或对开发者/玩家/行业的实际意义。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"板块：{cat_label}\n"
                f"来源：{article['source_name']}\n"
                f"原标题：{article['title']}\n"
                f"原文链接：{article['url']}\n\n"
                f"【原文正文/摘要】\n{source_material}"
            ),
        },
    ]

    stream = await client.chat.completions.create(
        model=settings.llm_model,
        messages=messages,  # type: ignore[arg-type]
        temperature=0.4,
        stream=True,
    )
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


async def translate_articles_batch(
    articles: list[dict[str, Any]],
    settings: AppSettings,
) -> list[dict[str, str]]:
    client = _build_client(settings)
    payload = [
        {"id": a["id"], "title": a["title"], "summary": (a.get("summary") or "")[:240]}
        for a in articles
    ]
    prompt = (
        "你是科技资讯精编助手。请为以下每篇文章生成「列表卡片用的中文总览」：\n"
        "- `title_zh`：精准、一眼看懂核心意思的中文标题（不要生硬机翻，模型名/项目名保留英文）\n"
        "- `summary_zh`：1~2 句精炼中文概括（45~75 字），说清这篇文章主要讲了什么、核心变化是什么\n"
        "严格返回 JSON 数组，每项包含 `id`、`title_zh`、`summary_zh`，不要输出多余文字。\n\n"
        + json.dumps(payload, ensure_ascii=False)
    )
    resp = await client.chat.completions.create(
        model=settings.llm_model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        stream=False,
    )
    raw = (resp.choices[0].message.content or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    cleaned = fenced.group(1).strip() if fenced else raw
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end != -1:
        cleaned = cleaned[start : end + 1]
    data = json.loads(cleaned)
    return data if isinstance(data, list) else []


async def precompute_article_bundle(
    article: dict[str, Any],
    settings: AppSettings,
    body_text: str = "",
) -> dict[str, str]:
    """Generate Chinese title, concise card summary, AND full pre-condensed Chinese article in ONE call."""
    client = _build_client(settings)
    cat_label = CATEGORY_LABELS.get(article["category"], article["category"])
    material = body_text.strip() if body_text and len(body_text.strip()) > 120 else (article.get("summary") or "")

    prompt = (
        "你是顶级科技媒体中文精编主编。请基于以下文章，一次性输出外层卡片与内层精读所需的 3 项纯中文内容：\n"
        "1. `title_zh`：简洁有力的中文标题（专有名词/模型名/项目名保留英文，不要带“Article:”等前缀）\n"
        "2. `summary_zh`：卡片外层显示的「整篇文章最核心要点」（纯中文，50~85 字，直击核心结论，绝不出现 URL 或英文残片）\n"
        "3. `detail_md`：点进卡片后直接阅读的「中文精读版」（Markdown，300~450 字），包含：\n"
        "   - `### 📌 核心主旨`（1~2 句点破本质）\n"
        "   - `### 📖 详细脉络`（2 段流畅中文讲清关键背景、技术做法或数据）\n"
        "   - `### 💡 关键要点`（3 条简洁要点）\n\n"
        "严格返回 JSON 对象：`{\"title_zh\": \"...\", \"summary_zh\": \"...\", \"detail_md\": \"...\"}`，不要输出多余文字。\n\n"
        f"板块：{cat_label}\n"
        f"来源：{article['source_name']}\n"
        f"原标题：{article['title']}\n"
        f"正文/摘要：\n{material[:3000]}"
    )

    resp = await client.chat.completions.create(
        model=settings.llm_model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        stream=False,
    )
    raw = (resp.choices[0].message.content or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    cleaned = fenced.group(1).strip() if fenced else raw
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1:
        cleaned = cleaned[start : end + 1]
    obj = json.loads(cleaned)
    return {
        "title_zh": str(obj.get("title_zh") or article["title"]).strip(),
        "summary_zh": str(obj.get("summary_zh") or "").strip(),
        "detail_md": str(obj.get("detail_md") or "").strip(),
    }
