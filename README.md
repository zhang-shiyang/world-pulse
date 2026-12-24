> **English** | [简体中文](README.zh-CN.md)

# 🌍 WorldPulse

> Local-first daily tech & engineering AI briefing hub — stay on top of **AI & LLMs, Software Engineering, Gaming & Engines, and Hardware/Tech** in 3 minutes a day.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-SSE%20Streaming-009688?style=flat-square&logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-Local--First-003B57?style=flat-square&logo=sqlite&logoColor=white)

## Key Features

- **20 Curated Primary Tech Feeds**: Covers OpenAI News, Hugging Face Blog, MIT Tech Review, TechCrunch, Ars Technica, Hacker News, GitHub Blog, Cloudflare Blog, Lobsters, InfoQ, Eurogamer, PC Gamer, IGN, The Verge, Tom's Hardware, IT之家, 少数派, 36氪, and more — toggle or add custom RSS/Atom feeds anytime in the UI.
- **Automatic Windows System Proxy Bridge**: Automatically detects system HTTP/HTTPS proxy via `winreg` so overseas feeds sync reliably out of the box.
- **Daily 3-Minute Streaming Briefing**: Per-source quota-balanced sampling prevents high-frequency wires from drowning out official lab releases; streams a structured Top-5 + 4-domain briefing over SSE with archive history and Markdown export.
- **Two-Level Instant Chinese Reading**:
  - **Outer Cards**: 8-way concurrent background pre-condensation (`asyncio.Semaphore(8)`) generates clean Chinese headlines and core takeaways per selected topic.
  - **Inner Reader**: Fetches full article bodies ahead of time and caches 350–500-word structured Chinese digests in SQLite for **zero-wait click-to-read** with direct source links.
- **Bright Editorial Light UI**: Clean paper-white layout with domain filters, live search, bookmarks, and OpenAI-compatible multi-provider support (DeepSeek / OpenAI / Qwen / Ollama).

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

Open [http://127.0.0.1:8095](http://127.0.0.1:8095) and configure your LLM API key in Settings.

## Run Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
