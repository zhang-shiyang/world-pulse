(() => {
  const CAT_LABELS = {
    ai: "🤖 AI 与大模型",
    coding: "💻 编程与工程",
    gaming: "🎮 游戏与引擎",
    tech: "⚡ 硬核科技与硬件",
  };

  const state = {
    category: "all",
    search: "",
    articles: [],
    currentBriefingId: null,
    currentBriefingMd: "",
    precomputeTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  function showToast(msg, ms = 2500) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add("hidden"), ms);
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatRelative(iso) {
    if (!iso) return "";
    const diffMs = Date.now() - new Date(iso).getTime();
    const mins = Math.max(0, Math.floor(diffMs / 60000));
    if (mins < 60) return `${mins} 分钟前`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs} 小时前`;
    return `${Math.floor(hrs / 24)} 天前`;
  }

  function renderMd(el, md) {
    el.innerHTML = window.marked ? window.marked.parse(md || "") : escapeHtml(md || "");
    // Open all markdown citation links in a new tab cleanly
    el.querySelectorAll("a").forEach((a) => {
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    });
  }

  async function consumeSSE(url, handlers) {
    const resp = await fetch(url, { method: "POST" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop() || "";
      for (const part of parts) {
        if (!part.trim()) continue;
        let ev = "message";
        const dataLines = [];
        for (const line of part.split("\n")) {
          if (line.startsWith("event:")) ev = line.slice(6).trim();
          else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
        }
        let parsed = dataLines.join("\n");
        try { parsed = JSON.parse(parsed); } catch {}
        if (handlers[ev]) await handlers[ev](parsed);
      }
    }
  }

  // ---------- Views ----------

  function switchView(name) {
    document.querySelectorAll(".nav-tab").forEach((t) => t.classList.toggle("active", t.dataset.view === name));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
    if (name === "stream") loadArticles();
    if (name === "feeds") loadFeeds();
    if (name === "briefing") loadBriefings();
  }

  // ---------- Settings ----------

  async function loadSettings() {
    const resp = await fetch("/api/settings");
    const data = await resp.json();
    $("set-base-url").value = data.llm_base_url || "";
    $("set-model").value = data.llm_model || "";
    $("set-api-key").value = "";
    $("key-hint").textContent = data.api_key_preview ? `（当前：${data.api_key_preview}）` : "";
    $("settings-dot").className = data.has_api_key ? "dot ok" : "dot warn";
    $("settings-text").textContent = data.has_api_key ? data.llm_model : "模型";
  }

  // ---------- Sync ----------

  const SHORT_CAT = {
    all: "全部",
    ai: "AI 与大模型",
    coding: "编程与工程",
    gaming: "游戏与引擎",
    tech: "硬核科技",
    bookmarked: "全部",
  };

  function updatePrecomputeBtnLabel() {
    const btn = $("btn-translate");
    if (!btn || btn.disabled) return;
    const name = SHORT_CAT[state.category] || "当前板块";
    btn.textContent = state.category === "all" || state.category === "bookmarked"
      ? "✦ 精编全部 (24篇)"
      : `✦ 精编「${name}」(24篇)`;
  }

  async function syncFeeds() {
    const btn = $("btn-sync");
    btn.disabled = true;
    btn.innerHTML = `<span class="btn-ico">↻</span> 同步中...`;
    try {
      const cat = state.category === "bookmarked" ? "all" : (state.category || "all");
      const resp = await fetch(`/api/sync?category=${encodeURIComponent(cat)}`, { method: "POST" });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "拉取失败");
      showToast(
        data.precompute_started
          ? `同步完成（新增 ${data.inserted_count} 条），正在后台自动精编中文卡片与精读全文...`
          : `同步完成：${data.ok_feeds}/${data.total_feeds} 个源成功，新增 ${data.inserted_count} 条情报`,
        3600
      );
      await loadArticles();
      if (data.precompute_started) startPrecomputePolling();
    } catch (err) {
      showToast(`⚠️ ${err.message}`, 3200);
    } finally {
      btn.disabled = false;
      btn.innerHTML = `<span class="btn-ico">↻</span> 刷新信源`;
    }
  }

  // ---------- Briefings ----------

  async function loadBriefings() {
    const resp = await fetch("/api/briefings");
    const data = await resp.json();
    const list = $("briefing-list");
    const items = data.briefings || [];
    if (items.length === 0) {
      list.innerHTML = `<div class="muted-empty">暂无归档</div>`;
      return;
    }
    if (!state.currentBriefingId && data.latest) {
      showBriefing(data.latest);
    }
    list.innerHTML = "";
    for (const b of items) {
      const div = document.createElement("div");
      div.className = "briefing-item" + (state.currentBriefingId === b.id ? " active" : "");
      div.innerHTML = `
        <div class="briefing-item-date">${escapeHtml(b.date_str)}</div>
        <div class="briefing-item-meta">${b.article_count} 条信源 · ${(b.created_at || "").slice(11, 16)}</div>
      `;
      div.addEventListener("click", () => openBriefing(b.id));
      list.appendChild(div);
    }
  }

  function showBriefing(b) {
    state.currentBriefingId = b.id;
    state.currentBriefingMd = b.content_md || "";
    $("briefing-title").textContent = b.title;
    $("briefing-sub").textContent = `综合 ${b.article_count} 条全球科技一手信源 · 生成于 ${(b.created_at || "").slice(0, 16).replace("T", " ")} UTC`;
    $("btn-export-briefing").classList.remove("hidden");
    $("btn-copy-briefing").classList.remove("hidden");
    renderMd($("briefing-content"), b.content_md);
  }

  async function openBriefing(id) {
    const resp = await fetch(`/api/briefings/${id}`);
    if (!resp.ok) return;
    const b = await resp.json();
    showBriefing(b);
    loadBriefings();
  }

  async function generateBriefing() {
    switchView("briefing");
    const btn = $("btn-gen-briefing");
    const banner = $("briefing-banner");
    const statusText = $("briefing-status-text");
    btn.disabled = true;
    banner.classList.remove("hidden");
    statusText.textContent = "正在均衡筛选 AI、编程、游戏与硬核科技最新情报...";
    $("briefing-content").innerHTML = "";
    $("btn-export-briefing").classList.add("hidden");
    $("btn-copy-briefing").classList.add("hidden");

    let acc = "";
    let lastRender = 0;
    try {
      await consumeSSE("/api/briefings/generate/stream", {
        status: (d) => { statusText.textContent = d.message || "处理中..."; },
        delta: (d) => {
          acc += d.content || "";
          const now = Date.now();
          if (now - lastRender > 110) {
            lastRender = now;
            renderMd($("briefing-content"), acc);
          }
        },
        done: (d) => {
          banner.classList.add("hidden");
          showBriefing(d.briefing);
          loadBriefings();
          loadArticles();
          showToast("今日科技脉搏简报已生成！");
        },
        error: (d) => {
          banner.classList.add("hidden");
          $("briefing-content").innerHTML = `<p style="color:#dc2626;font-weight:600;">⚠️ ${escapeHtml(d.message)}</p>`;
          if ((d.message || "").includes("API Key")) $("settings-modal").classList.remove("hidden");
        },
      });
    } catch (err) {
      banner.classList.add("hidden");
      showToast(`生成失败：${err.message}`);
    } finally {
      btn.disabled = false;
    }
  }

  // ---------- Articles Stream ----------

  async function loadArticles() {
    const isBookmarked = state.category === "bookmarked";
    const cat = isBookmarked ? "all" : state.category;
    const url = `/api/articles?category=${encodeURIComponent(cat)}&q=${encodeURIComponent(state.search)}&bookmarked=${isBookmarked}`;
    const resp = await fetch(url);
    const data = await resp.json();
    state.articles = data.articles || [];

    const stats = data.stats || {};
    $("total-badge").textContent = String(stats.total || 0);
    if (stats.last_sync) {
      $("sync-meta").textContent = `已收录 ${stats.total} 条 · 更新于 ${formatRelative(stats.last_sync)}`;
    }

    const grid = $("articles-grid");
    if (state.articles.length === 0) {
      grid.innerHTML = `<div class="muted-empty" style="grid-column:1/-1;padding:56px;">暂无匹配情报，点击右上角「↻ 刷新信源」同步最新动态。</div>`;
      return;
    }

    grid.innerHTML = "";
    for (const a of state.articles) {
      const card = document.createElement("div");
      card.className = "article-card";
      const mainTitle = a.title_zh || a.title;
      const summary = a.summary_zh || a.summary || "";
      const catClass = `cat-${a.category}`;
      const isPrecomputed = Boolean(a.ai_analysis_md);

      card.innerHTML = `
        <div>
          <div class="art-top">
            <div class="art-badges">
              <span class="art-source ${catClass}">${escapeHtml(a.source_name)}</span>
            </div>
            <span class="art-time">${formatRelative(a.published_at)}</span>
          </div>
          <div class="art-title">${escapeHtml(mainTitle)}</div>
          <div class="art-summary">${escapeHtml(summary)}</div>
        </div>
        <div class="art-footer">
          <button class="art-btn-ai" data-analyze="${a.id}">${isPrecomputed ? "📖 秒开精读" : "✦ 生成精读"}</button>
          <div style="display:flex;gap:6px;">
            <button class="art-btn-ghost ${a.is_bookmarked ? "starred" : ""}" data-star="${a.id}">${a.is_bookmarked ? "★ 已藏" : "☆ 收藏"}</button>
            <a class="art-btn-ghost" data-ext="1" href="${escapeHtml(a.url)}" target="_blank" rel="noopener noreferrer">↗ 原文</a>
          </div>
        </div>
      `;

      // Clicking anywhere on the card opens the Chinese condensed article reader
      card.addEventListener("click", () => openAnalysis(a));
      card.querySelector("[data-analyze]").addEventListener("click", (e) => {
        e.stopPropagation();
        openAnalysis(a);
      });
      card.querySelector("[data-ext]").addEventListener("click", (e) => e.stopPropagation());
      card.querySelector("[data-star]").addEventListener("click", async (e) => {
        e.stopPropagation();
        await fetch(`/api/articles/${a.id}/bookmark`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ bookmarked: !a.is_bookmarked }),
        });
        loadArticles();
      });
      grid.appendChild(card);
    }
  }

  async function openAnalysis(article) {
    $("analysis-source").textContent = `${article.source_name} · ${CAT_LABELS[article.category] || article.category} · ${formatRelative(article.published_at)}`;
    $("analysis-title").textContent = article.title_zh || article.title;
    $("analysis-orig-title").textContent = article.title_zh && article.title_zh !== article.title ? article.title : "";
    $("analysis-origin-link").href = article.url;
    $("analysis-modal").classList.remove("hidden");

    if (article.ai_analysis_md) {
      renderMd($("analysis-content"), article.ai_analysis_md);
      return;
    }

    $("analysis-content").innerHTML = `<div class="status-banner"><div class="spinner"></div><span>正在抓取原文正文并生成中文精读版...</span></div>`;
    let acc = "";
    try {
      await consumeSSE(`/api/articles/${article.id}/analyze/stream`, {
        status: (d) => {
          if (!acc) {
            $("analysis-content").innerHTML = `<div class="status-banner"><div class="spinner"></div><span>${escapeHtml(d.message || "生成中...")}</span></div>`;
          }
        },
        delta: (d) => {
          acc += d.content || "";
          renderMd($("analysis-content"), acc);
        },
        done: () => {
          article.ai_analysis_md = acc;
          loadArticles();
        },
        error: (d) => {
          $("analysis-content").innerHTML = `<p style="color:#dc2626;">⚠️ ${escapeHtml(d.message)}</p>`;
        },
      });
    } catch (err) {
      $("analysis-content").textContent = `生成失败：${err.message}`;
    }
  }

  function startPrecomputePolling() {
    clearInterval(state.precomputeTimer);
    const btn = $("btn-translate");
    let idleTicks = 0;
    const poll = async () => {
      try {
        const resp = await fetch("/api/precompute/status");
        const st = await resp.json();
        if (st.running) {
          idleTicks = 0;
          btn.disabled = true;
          btn.textContent = `✦ 后台精编中 ${st.done}/${st.total}...`;
          await loadArticles();
        } else {
          idleTicks += 1;
          if (idleTicks < 2 && st.total === 0) return;
          clearInterval(state.precomputeTimer);
          btn.disabled = false;
          updatePrecomputeBtnLabel();
          await loadArticles();
          if (st.done > 0) {
            showToast(`已完成 ${st.done} 篇文章的中文标题、核心要点与精读预生成！`, 3200);
          }
        }
      } catch {
        clearInterval(state.precomputeTimer);
        btn.disabled = false;
        updatePrecomputeBtnLabel();
      }
    };
    setTimeout(poll, 350);
    state.precomputeTimer = setInterval(poll, 2200);
  }

  async function translateVisible() {
    const btn = $("btn-translate");
    btn.disabled = true;
    btn.textContent = "✦ 启动后台精编...";
    try {
      const cat = state.category === "bookmarked" ? "all" : (state.category || "all");
      const resp = await fetch(`/api/precompute/start?limit=24&category=${encodeURIComponent(cat)}`, { method: "POST" });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "启动失败");
      startPrecomputePolling();
    } catch (err) {
      showToast(`⚠️ ${err.message}`);
      btn.disabled = false;
      updatePrecomputeBtnLabel();
    }
  }

  // ---------- Feeds Management ----------

  async function loadFeeds() {
    const resp = await fetch("/api/feeds");
    const data = await resp.json();
    const box = $("feeds-table");
    box.innerHTML = "";
    for (const f of data.feeds || []) {
      const row = document.createElement("div");
      row.className = "feed-row";
      row.innerHTML = `
        <div class="feed-info">
          <div class="feed-name"><span class="art-source cat-${f.category}" style="margin-right:6px;">${CAT_LABELS[f.category] || f.category}</span>${escapeHtml(f.name)}</div>
          <div class="feed-url">${escapeHtml(f.url)}</div>
          ${f.last_error ? `<div class="feed-err">最近异常：${escapeHtml(f.last_error)}</div>` : ""}
        </div>
        <div class="feed-actions">
          <label style="font-size:12.5px;color:#475569;cursor:pointer;">
            <input type="checkbox" ${f.enabled ? "checked" : ""} data-toggle="${f.id}" /> 启用
          </label>
          <button class="btn btn-outline btn-sm" style="color:#dc2626;" data-del="${f.id}">删除</button>
        </div>
      `;
      row.querySelector("[data-toggle]").addEventListener("change", async (e) => {
        await fetch(`/api/feeds/${f.id}/toggle`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled: e.target.checked }),
        });
      });
      row.querySelector("[data-del]").addEventListener("click", async () => {
        await fetch(`/api/feeds/${f.id}`, { method: "DELETE" });
        loadFeeds();
      });
      box.appendChild(row);
    }
  }

  // ---------- Bind Events ----------

  document.querySelectorAll(".nav-tab").forEach((t) => {
    t.addEventListener("click", () => switchView(t.dataset.view));
  });

  document.querySelectorAll(".cat-btn").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll(".cat-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.category = b.dataset.cat;
      updatePrecomputeBtnLabel();
      loadArticles();
    });
  });

  $("search-input").addEventListener("input", (e) => {
    state.search = e.target.value;
    loadArticles();
  });

  $("btn-sync").addEventListener("click", syncFeeds);
  $("btn-gen-briefing").addEventListener("click", generateBriefing);
  $("btn-translate").addEventListener("click", translateVisible);

  $("btn-copy-briefing").addEventListener("click", async () => {
    if (!state.currentBriefingMd) return;
    await navigator.clipboard.writeText(state.currentBriefingMd);
    showToast("已复制 Markdown 简报到剪贴板");
  });

  $("btn-export-briefing").addEventListener("click", () => {
    if (state.currentBriefingId) window.location.href = `/api/briefings/${state.currentBriefingId}/export`;
  });

  $("btn-close-analysis").addEventListener("click", () => $("analysis-modal").classList.add("hidden"));
  $("btn-close-analysis-2").addEventListener("click", () => $("analysis-modal").classList.add("hidden"));

  $("btn-settings").addEventListener("click", () => {
    loadSettings();
    $("settings-modal").classList.remove("hidden");
  });
  $("btn-close-settings").addEventListener("click", () => $("settings-modal").classList.add("hidden"));
  $("btn-cancel-settings").addEventListener("click", () => $("settings-modal").classList.add("hidden"));

  document.querySelectorAll(".preset-btn").forEach((b) => {
    b.addEventListener("click", () => {
      $("set-base-url").value = b.dataset.url;
      $("set-model").value = b.dataset.model;
    });
  });

  $("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      llm_base_url: $("set-base-url").value.trim(),
      llm_model: $("set-model").value.trim(),
    };
    const key = $("set-api-key").value.trim();
    if (key) payload.llm_api_key = key;
    const resp = await fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (resp.ok) {
      $("settings-modal").classList.add("hidden");
      await loadSettings();
      showToast("模型配置已保存");
    }
  });

  $("add-feed-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const resp = await fetch("/api/feeds", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: $("feed-name").value.trim(),
        url: $("feed-url").value.trim(),
        category: $("feed-cat").value,
      }),
    });
    if (resp.ok) {
      $("feed-name").value = "";
      $("feed-url").value = "";
      showToast("已添加订阅源");
      loadFeeds();
    }
  });

  // Boot
  updatePrecomputeBtnLabel();
  loadSettings();
  loadBriefings();
  loadArticles();
  fetch("/api/precompute/status").then((r) => r.json()).then((st) => {
    if (st.running) startPrecomputePolling();
  }).catch(() => {});
})();
