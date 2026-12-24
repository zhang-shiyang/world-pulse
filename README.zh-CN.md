> [English](README.md) | **简体中文**

# 🌍 WorldPulse — 全球科技与工程每日情报站

> 足不出户，每天 3 分钟看清 **AI 与大模型 / 编程与工程 / 游戏与引擎 / 硬核科技与硬件** 领域的一手变化。

## 核心特性

- **📡 20 个精选科技一手信源**：覆盖 OpenAI News、Hugging Face、MIT Tech Review、TechCrunch、Ars Technica、Hacker News、GitHub Blog、Cloudflare Blog、Lobsters、InfoQ、阮一峰、Eurogamer、PC Gamer、IGN、机核、The Verge、Tom's Hardware、IT之家、少数派、36氪，支持在网页自由增删和开关。
- **🌐 自动适配本机代理**：Windows 下自动检测系统代理（Clash / v2rayN 等），海外一手 RSS 源一键并发拉取。
- **✨ 每日「3 分钟科技脉搏简报」**：按来源均衡采样，AI 首席主编自动翻译并提炼今日 Top 5 与四大板块核心动态，支持历史归档、一键复制与 Markdown 导出。
- **📖 两级纯中文秒读体验**：
  - **外层卡片**：按主题后台 8 路并发预精编，直接展示精炼中文标题 + 核心要点；
  - **内层精读**：自动抓取原文正文并提前生成 350~500 字中文精读版，点击卡片 **0 等待秒开**，底部附原文直达链接。
- **☀️ 明亮极简阅读界面**：纸感浅色排版，支持按板块筛选、关键词检索、收藏沉淀到本地 SQLite。
- **⚡ 极轻单进程**：纯 Python FastAPI + SQLite，无 Docker / PostgreSQL 重依赖，支持任意 OpenAI 兼容接口（DeepSeek / OpenAI / 通义千问 / Ollama）。

## 快速开始

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

浏览器访问 [http://127.0.0.1:8095](http://127.0.0.1:8095)，点击右上角「模型」填入 API Key 即可使用。

## 运行测试

```powershell
.\.venv\Scripts\pytest.exe -v
```
