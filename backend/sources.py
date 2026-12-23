from __future__ import annotations

# Curated high-signal Tech / AI / Coding / Gaming feeds (zero politics)
DEFAULT_FEEDS: list[dict[str, str]] = [
    # 🤖 AI 与大模型 (ai)
    {
        "name": "OpenAI News",
        "url": "https://openai.com/news/rss.xml",
        "category": "ai",
    },
    {
        "name": "Hugging Face Blog",
        "url": "https://huggingface.co/blog/feed.xml",
        "category": "ai",
    },
    {
        "name": "MIT Technology Review",
        "url": "https://www.technologyreview.com/feed/",
        "category": "ai",
    },
    {
        "name": "TechCrunch",
        "url": "https://techcrunch.com/feed/",
        "category": "ai",
    },
    {
        "name": "Ars Technica",
        "url": "https://feeds.arstechnica.com/arstechnica/technology-lab",
        "category": "ai",
    },
    # 💻 编程与架构工程 (coding)
    {
        "name": "Hacker News",
        "url": "https://hnrss.org/frontpage",
        "category": "coding",
    },
    {
        "name": "GitHub Blog",
        "url": "https://github.blog/feed/",
        "category": "coding",
    },
    {
        "name": "Cloudflare Blog",
        "url": "https://blog.cloudflare.com/rss/",
        "category": "coding",
    },
    {
        "name": "Lobsters",
        "url": "https://lobste.rs/rss",
        "category": "coding",
    },
    {
        "name": "InfoQ",
        "url": "https://feed.infoq.com/",
        "category": "coding",
    },
    {
        "name": "阮一峰的网络日志",
        "url": "https://www.ruanyifeng.com/blog/atom.xml",
        "category": "coding",
    },
    # 🎮 游戏开发与行业 (gaming)
    {
        "name": "Eurogamer",
        "url": "https://www.eurogamer.net/feed",
        "category": "gaming",
    },
    {
        "name": "PC Gamer",
        "url": "https://www.pcgamer.com/rss/",
        "category": "gaming",
    },
    {
        "name": "IGN",
        "url": "https://feeds.feedburner.com/ign/all",
        "category": "gaming",
    },
    {
        "name": "机核 GCORES",
        "url": "https://www.gcores.com/rss",
        "category": "gaming",
    },
    # ⚡ 硬核科技与硬件 (tech)
    {
        "name": "The Verge",
        "url": "https://www.theverge.com/rss/index.xml",
        "category": "tech",
    },
    {
        "name": "Tom's Hardware",
        "url": "https://www.tomshardware.com/feeds/all",
        "category": "tech",
    },
    {
        "name": "IT之家",
        "url": "https://www.ithome.com/rss/",
        "category": "tech",
    },
    {
        "name": "少数派 sspai",
        "url": "https://sspai.com/feed",
        "category": "tech",
    },
    {
        "name": "36氪",
        "url": "https://36kr.com/feed",
        "category": "tech",
    },
]

CATEGORY_LABELS: dict[str, str] = {
    "ai": "🤖 AI 与大模型",
    "coding": "💻 编程与工程",
    "gaming": "🎮 游戏与引擎",
    "tech": "⚡ 硬核科技与硬件",
}
