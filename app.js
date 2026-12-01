/* ==========================================================================
   FINE ATLAS 5-Market Realtime Fish Radar — Interactive Application
   ========================================================================== */

(function () {
  "use strict";

  const FONT_STORAGE_KEY = "fine_atlas_market_radar_font_v1";
  const PRIORITY_CHIPS = new Set(["甘鯛", "金目鯛", "穴子", "のどぐろ", "イカ", "真鯛", "クエ"]);
  const QUICK_FISH_CHIPS = [
    "甘鯛", "金目鯛", "穴子", "のどぐろ", "イカ", "真鯛", "クエ",
    "アジ", "サバ", "ブリ", "ヒラス", "サワラ", "カニ", "カキ", "フグ", "ヨコワ", "タチウオ"
  ];

  /* 表記ゆれ自動吸収（漢字・カタカナ・ひらがな・市場略称のどれでも一発ヒット） */
  const FISH_SYNONYM_GROUPS = [
    {
      triggers: ["甘鯛", "アマダイ", "あまだい", "白アマ", "赤アマ", "グジ", "ぐじ"],
      terms: ["甘鯛", "アマダイ", "白アマ", "赤アマ", "あまだい", "グジ", "ぐじ"],
    },
    {
      triggers: ["金目鯛", "キンメダイ", "きんめだい", "キンメ", "金目", "本キンメ"],
      terms: ["金目鯛", "キンメダイ", "本キンメ", "キンメ", "きんめだい", "金目"],
    },
    {
      triggers: ["穴子", "アナゴ", "あなご", "活アナゴ", "活あなご"],
      terms: ["穴子", "アナゴ", "あなご"],
    },
    {
      triggers: ["のどぐろ", "ノドグロ", "アカムツ", "赤ムツ", "赤むつ"],
      terms: ["のどぐろ", "ノドグロ", "アカムツ", "赤ムツ", "赤むつ"],
    },
    {
      triggers: ["イカ", "いか", "剣先", "ケンサキ", "ケンイカ", "ヤリイカ", "やりいか", "ミズイカ", "アオリ"],
      terms: ["イカ", "いか", "ケンイカ", "赤イカ", "白イカ", "ヤリイカ", "やりいか", "ミズイカ", "アオリ", "スルメ"],
    },
    {
      triggers: ["真鯛", "マダイ", "まだい", "〆タイ", "天然マダイ"],
      terms: ["真鯛", "マダイ", "〆タイ", "天然マダイ", "タイ（"],
      exactFish: ["タイ", "たい", "マダイ", "真鯛", "〆タイ"],
      excludeFish: ["甘鯛", "アマダイ", "金目", "キンメ", "連子", "レンコ", "イシダイ", "イシガキ", "コショウ", "コロダイ", "チダイ", "エノミ"],
    },
    {
      triggers: ["クエ", "くえ", "アラ"],
      terms: ["クエ", "くえ", "アラ（クエ", "アラ("],
      exactFish: ["アラ", "クエ"],
    },
  ];

  const state = {
    data: window.MARKET_RADAR_DATA || null,
    selectedMarket: "all",
    focusOnly: false,
    abundantOnly: false,
    searchQuery: "",
    activeTab: "panel-markets",
  };

  /* ---- Safe DOM helper (XSS-safe: always uses textContent for user/external strings) ---- */
  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v === null || v === undefined || v === false) return;
        if (k === "className") node.className = v;
        else if (k === "textContent") node.textContent = String(v);
        else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
        else node.setAttribute(k, String(v));
      });
    }
    if (children) {
      (Array.isArray(children) ? children : [children]).forEach((ch) => {
        if (ch === null || ch === undefined) return;
        node.appendChild(typeof ch === "string" ? document.createTextNode(ch) : ch);
      });
    }
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  let toastTimer = null;
  function showToast(message) {
    const bar = document.getElementById("toastBar");
    if (!bar) return;
    bar.textContent = message;
    bar.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      bar.hidden = true;
    }, 2800);
  }

  /* ---- Font Size Switcher ---- */
  function applyFontSize(size) {
    const allowed = ["normal", "large", "xlarge"];
    const target = allowed.includes(size) ? size : "large";
    document.body.classList.remove("font-normal", "font-large", "font-xlarge");
    document.body.classList.add("font-" + target);
    document.querySelectorAll(".btn-font").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-size") === target);
    });
    try {
      localStorage.setItem(FONT_STORAGE_KEY, target);
    } catch (_) {}
  }

  function initFontSwitcher() {
    let saved = "large";
    try {
      saved = localStorage.getItem(FONT_STORAGE_KEY) || "large";
    } catch (_) {}
    applyFontSize(saved);
    document.querySelectorAll(".btn-font").forEach((btn) => {
      btn.addEventListener("click", () => applyFontSize(btn.getAttribute("data-size")));
    });
  }

  /* ---- Tab Navigation ---- */
  function switchTab(tabId) {
    state.activeTab = tabId;
    document.querySelectorAll(".mode-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-tab") === tabId);
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === tabId);
    });
  }

  function initTabs() {
    document.querySelectorAll(".mode-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });
  }

  function jumpToFishSearch(query) {
    state.searchQuery = query;
    const input = document.getElementById("fishSearchInput");
    if (input) input.value = query;
    switchTab("panel-search");
    renderQuickChips();
    renderCrossSearch();
    const target = document.getElementById("panel-search");
    if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  /* ---- Render Top Metadata & Executive Brief ---- */
  function renderHeaderAndBrief() {
    const d = state.data;
    if (!d) return;

    const totalItems = (d.markets || []).reduce((sum, m) => sum + (m.items ? m.items.length : 0), 0);
    document.getElementById("metaUpdatedAt").textContent = d.updatedLabel || d.updatedAt || "未確認";
    document.getElementById("metaSchedule").textContent = d.nextScheduledUpdate || "毎日定時自動更新";
    document.getElementById("metaTotalItems").textContent = `${totalItems}品目（5市場）`;

    const latestHist = (d.history && d.history.length) ? d.history[d.history.length - 1] : null;
    document.getElementById("briefDateNote").textContent = latestHist
      ? `直近市況 ${latestHist.label}〜最新ベース`
      : "最新公開市況ベース";

    const sum = d.executiveSummary || {};
    document.getElementById("summaryHeadline").textContent = sum.headline || "";

    const fillList = (id, arr) => {
      const ul = document.getElementById(id);
      clearNode(ul);
      (arr || []).forEach((line) => ul.appendChild(el("li", { textContent: line })));
    };
    fillList("summaryAbundant", sum.abundant);
    fillList("summaryTight", sum.tightOrHigh);
    fillList("summaryFocus", sum.fineAtlasFocus);

    renderFocusSpotlight();
    renderQuickMarketGrid();
  }

  /* ---- Size & Price Helpers (with graceful fallback for cached JSON) ---- */
  function stripAllParens(text) {
    let s = String(text || "");
    let prev = null;
    while (prev !== s) {
      prev = s;
      s = s.replace(/（[^（）]*）|\([^()]*\)/g, "");
    }
    return s.replace(/\s+/g, " ").trim();
  }

  function compactSizeLabel(sizeSpec) {
    const raw = String(sizeSpec || "").trim();
    if (!raw) return "規格確認中";
    const cleaned = stripAllParens(raw).replace(/\s*[/／]\s*/g, "/").trim();
    const base = cleaned || raw;
    if (base.length <= 22) return base;
    const parts = base.split("/").filter(Boolean);
    if (parts.length >= 2) {
      const two = parts.slice(0, 2).join("/");
      if (two.length <= 21) return two + "他";
    }
    return base.slice(0, 21) + "…";
  }

  function perFishBadgeClass(estimateText) {
    const txt = String(estimateText || "");
    if (txt.includes("中値") || txt.includes("平均") || txt.includes("統計")) {
      return "per-fish-badge tabular is-mid";
    }
    if (txt.includes("実売") || txt.includes("ケース") || txt.includes("箱")) {
      return "per-fish-badge tabular is-actual";
    }
    return "per-fish-badge tabular is-estimate";
  }

  function buildSizeBreakdownList(sizeBreakdown, isCompact) {
    if (!Array.isArray(sizeBreakdown) || sizeBreakdown.length === 0) {
      return null;
    }
    const rows = sizeBreakdown.map((b) => {
      const pu = String(b.perUnit || "").trim();
      return el("div", { className: "sb-row" }, [
        el("span", { className: "sb-size", textContent: b.size || "規格" }),
        el("span", { className: "sb-price tabular", textContent: b.price || "—" }),
        pu ? el("span", { className: "sb-unit tabular", textContent: pu }) : null,
      ]);
    });
    return el(
      "div",
      { className: "size-breakdown-list" + (isCompact ? " is-compact" : "") },
      rows
    );
  }

  function renderFocusSpotlight() {
    const container = document.getElementById("focusSpotlightGrid");
    if (!container) return;
    clearNode(container);
    const cards = (state.data && state.data.focusSpotlight) || [];
    if (!cards.length) return;

    cards.forEach((sp) => {
      const hits = sp.hits || [];
      const countCls = hits.length > 0 ? "sp-count has-hits" : "sp-count no-hits";
      const countTxt = hits.length > 0 ? `${hits.length}市場で確認` : "本日掲載待ち";

      const hitNodes = hits.length
        ? hits.slice(0, 5).map((h) => {
            const shortQty = String(h.quantity || "").replace(/（[^）]*）/g, "").trim();
            const hasPrice = Boolean(h.priceRange && h.priceRange !== "—");
            const mainPriceText = hasPrice ? h.priceRange : (shortQty || "入荷確認");
            const sizeFull = String(h.sizeSpec || "").trim() || "規格確認中";

            return el("div", { className: "sp-hit-row" }, [
              el("div", { className: "sp-row-head" }, [
                el("span", { className: "sp-mkt", textContent: h.marketName || "" }),
                el("span", {
                  className: "sp-size tabular",
                  title: sizeFull,
                  textContent: compactSizeLabel(h.sizeSpec),
                }),
              ]),
              el("div", { className: "sp-row-price" }, [
                el("span", { className: "sp-val tabular", textContent: mainPriceText }),
                hasPrice && shortQty
                  ? el("span", { className: "sp-qty tabular", textContent: shortQty })
                  : null,
              ]),
              h.perFishEstimate
                ? el("div", { className: "sp-per-fish tabular", textContent: h.perFishEstimate })
                : null,
            ]);
          })
        : [el("p", { className: "sp-empty", textContent: "本日の公式日報に新規掲載なし（次回巡回で自動確認）" })];

      const card = el(
        "button",
        {
          type: "button",
          className: "spotlight-card" + (hits.length > 0 ? " is-live" : ""),
          onClick: () => jumpToFishSearch(sp.searchQuery || sp.name),
        },
        [
          el("div", { className: "sp-top" }, [
            el("span", { className: "sp-badge", textContent: sp.badge || "主力" }),
            el("span", { className: countCls, textContent: countTxt }),
          ]),
          el("div", { className: "sp-name", textContent: sp.name }),
          el("div", { className: "sp-hits" }, hitNodes),
        ]
      );
      container.appendChild(card);
    });
  }

  function renderQuickMarketGrid() {
    const container = document.getElementById("marketOverviewGrid");
    clearNode(container);
    const markets = (state.data && state.data.markets) || [];

    markets.forEach((m) => {
      const statusCls = m.status === "fallback" ? "fallback" : "live";
      const fishLis = (m.topFish || []).slice(0, 3).map((tf) => el("li", { textContent: "・" + tf }));
      const card = el(
        "button",
        {
          type: "button",
          className: "market-quick-card" + (state.selectedMarket === m.id ? " is-active" : ""),
          onClick: () => {
            state.selectedMarket = m.id;
            switchTab("panel-markets");
            renderMarketFilterPills();
            renderQuickMarketGrid();
            renderMarketDetails();
            const target = document.getElementById("panel-markets");
            if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
          },
        },
        [
          el("div", { className: "mq-top" }, [
            el("span", { className: "mq-name", textContent: m.shortName }),
            el("span", { className: "mq-date", textContent: m.dataDate }),
          ]),
          el("span", { className: `mq-status ${statusCls}`, textContent: m.statusLabel }),
          el("ul", { className: "mq-fish-list" }, fishLis),
        ]
      );
      container.appendChild(card);
    });
  }

  /* ---- Render Tab 1: 5-Market Details ---- */
  function renderMarketFilterPills() {
    const wrap = document.getElementById("marketFilterPills");
    clearNode(wrap);
    const markets = (state.data && state.data.markets) || [];
    const options = [{ id: "all", label: "全5市場を表示" }].concat(
      markets.map((m) => ({ id: m.id, label: m.shortName }))
    );

    options.forEach((opt) => {
      const btn = el("button", {
        type: "button",
        className: "pill-btn" + (state.selectedMarket === opt.id ? " active" : ""),
        textContent: opt.label,
        onClick: () => {
          state.selectedMarket = opt.id;
          renderMarketFilterPills();
          renderQuickMarketGrid();
          renderMarketDetails();
        },
      });
      wrap.appendChild(btn);
    });
  }

  function buildVolumeRankingWidget(market) {
    const ranking = market.volumeRanking || [];
    if (!ranking.length) return null;
    const maxTons = Math.max(...ranking.map((r) => Number(r.tons) || 0), 1);

    const rows = ranking.map((r) => {
      const pct = Math.max(8, Math.round(((Number(r.tons) || 0) / maxTons) * 100));
      const arrow = r.trend === "up" ? "↑" : (r.trend === "down" ? "↓" : "→");
      const fillCls = "vr-fill" + (r.trend === "down" ? " is-down" : "");
      return el("div", { className: "vr-row" }, [
        el("span", { className: "vr-rank", textContent: r.rank }),
        el("span", { className: "vr-fish", textContent: r.fish }),
        el("div", { className: "vr-track" }, [
          el("div", { className: fillCls, style: `width: ${pct}%;` }),
        ]),
        el("span", { className: "vr-tons", textContent: `${r.tons}t ${arrow}` }),
        el("span", { className: "vr-note", textContent: `${r.origin}｜${r.priceNote}` }),
      ]);
    });

    return el("div", { className: "volume-ranking-box" }, [
      el("h4", { className: "vr-title", textContent: `豊洲市場 鮮魚入荷予定量トップ${ranking.length}（東京都中央卸売市場日報 基準）` }),
      el("div", { className: "vr-bars" }, rows),
    ]);
  }

  function buildPriceBar(item) {
    if (typeof item.priceLow !== "number" || typeof item.priceHigh !== "number" || item.priceHigh <= 0) {
      return null;
    }
    const maxRef = Math.max(item.priceHigh, 3000);
    const leftPct = Math.min(85, Math.round((item.priceLow / maxRef) * 100));
    const widthPct = Math.max(12, Math.min(100 - leftPct, Math.round(((item.priceHigh - item.priceLow) / maxRef) * 100)));
    return el("div", { className: "price-range-bar", title: `安値 ${item.priceLow.toLocaleString()}〜高値 ${item.priceHigh.toLocaleString()}` }, [
      el("div", { className: "price-range-fill", style: `left: ${leftPct}%; width: ${widthPct}%;` }),
    ]);
  }

  function trendClass(trend) {
    if (trend === "abundant") return "trend-badge trend-abundant";
    if (trend === "tight") return "trend-badge trend-tight";
    return "trend-badge trend-stable";
  }

  function renderMarketDetails() {
    const container = document.getElementById("marketDetailList");
    clearNode(container);
    const markets = ((state.data && state.data.markets) || []).filter(
      (m) => state.selectedMarket === "all" || m.id === state.selectedMarket
    );

    let renderedCount = 0;
    markets.forEach((m) => {
      const items = (m.items || []).filter((it) => {
        if (state.focusOnly && !it.isFineAtlasFocus) return false;
        if (state.abundantOnly && it.supplyTrend !== "abundant") return false;
        return true;
      });
      if (!items.length) return;
      renderedCount++;

      const statusCls = m.status === "fallback" ? "fallback" : "live";
      const header = el("div", { className: "ms-header" }, [
        el("div", { className: "ms-title-group" }, [
          el("h3", { className: "ms-title", textContent: m.name }),
          el("span", { className: "ms-region", textContent: m.region }),
        ]),
        el("div", { className: "ms-meta-right" }, [
          el("span", { className: `mq-status ${statusCls}`, textContent: m.statusLabel }),
          el("span", { className: "ms-date-tag", textContent: `基準日：${m.dataDate}` }),
        ]),
      ]);

      const tbody = el("tbody");
      items.forEach((it) => {
        const breakdownArr = Array.isArray(it.sizeBreakdown) ? it.sizeBreakdown : [];

        const fishCell = el("td", { className: "fish-name-cell", "data-label": "魚種" }, [
          el("div", { className: "fish-name-main", textContent: it.fish }),
          it.isFineAtlasFocus ? el("span", { className: "fa-badge", textContent: "★ FA主力関連" }) : null,
        ]);

        const originCell = el("td", { className: "origin-cell", "data-label": "区分・産地" }, [
          el("span", { className: "cat-tag", textContent: it.category || "鮮魚" }),
          el("div", { className: "origin-text", textContent: it.origin || "各地" }),
        ]);

        const sizeCell = el("td", { className: "size-spec-cell", "data-label": "サイズ・規格" }, [
          el("span", { className: "size-pill tabular", textContent: it.sizeSpec || "規格確認中" }),
          breakdownArr.length > 1
            ? el("span", { className: "size-subcount tabular", textContent: `サイズ別単価 ${breakdownArr.length}区分` })
            : null,
        ]);

        const qtyCell = el("td", { className: "qty-cell", "data-label": "水揚げ・入荷状況" }, [
          el("div", { className: "qty-text tabular", textContent: it.quantity || "入荷あり" }),
          el("span", { className: trendClass(it.supplyTrend), textContent: it.supplyLabel || "安定" }),
        ]);

        const priceCell = el("td", { className: "price-cell", "data-label": "金額・単価（1尾目安）" }, [
          el("div", { className: "price-main tabular", textContent: it.priceRange || "—" }),
          it.perFishEstimate
            ? el("div", { className: perFishBadgeClass(it.perFishEstimate), textContent: it.perFishEstimate })
            : null,
          buildPriceBar(it),
          buildSizeBreakdownList(breakdownArr, false),
        ]);

        const noteCell = el("td", { className: "note-cell", "data-label": "現場メモ・出典" }, [
          el("span", { className: "note-body", textContent: it.note || "" }),
          el("span", { className: "source-caption", textContent: `${it.dataDate || m.dataDate}｜${it.sourceName || ""}` }),
        ]);

        tbody.appendChild(el("tr", null, [fishCell, originCell, sizeCell, qtyCell, priceCell, noteCell]));
      });

      const table = el("div", { className: "fish-table-wrap" }, [
        el("table", { className: "fish-table" }, [
          el("thead", null, [
            el("tr", null, [
              el("th", { textContent: "魚種" }),
              el("th", { textContent: "区分・産地" }),
              el("th", { textContent: "サイズ・規格" }),
              el("th", { textContent: "水揚げ・入荷状況" }),
              el("th", { textContent: "金額・単価（1尾目安）" }),
              el("th", { textContent: "現場メモ・出典" }),
            ]),
          ]),
          tbody,
        ]),
      ]);

      const sourceLinks = [el("span", { textContent: "原本ソース：" })];
      (m.sources || []).forEach((s) => {
        sourceLinks.push(
          el("a", {
            href: s.url,
            target: "_blank",
            rel: "noopener noreferrer",
            textContent: s.name + " ↗",
          })
        );
      });

      const sectionChildren = [
        header,
        el("p", { className: "ms-headline", textContent: m.headline }),
        m.notice ? el("p", { className: "ms-notice", textContent: m.notice }) : null,
        buildVolumeRankingWidget(m),
        table,
        el("div", { className: "ms-footer-sources" }, sourceLinks),
      ];

      container.appendChild(el("article", { className: "market-section", id: `market-${m.id}` }, sectionChildren));
    });

    if (renderedCount === 0) {
      container.appendChild(
        el("div", {
          className: "empty-state",
          textContent: "現在の絞り込み条件に一致する魚種がありません。フィルタを解除してお試しください。",
        })
      );
    }
  }

  /* ---- Render Tab 2: Cross-Market Fish Search ---- */
  function matchesSingleToken(fish, hay, token) {
    for (const grp of FISH_SYNONYM_GROUPS) {
      const triggered = grp.triggers.some((t) => {
        const tl = t.toLowerCase();
        return token === tl || token.includes(tl);
      });
      if (!triggered) continue;
      if (grp.excludeFish && grp.excludeFish.some((ex) => fish.includes(ex))) {
        return false;
      }
      if (grp.exactFish && grp.exactFish.includes(fish)) {
        return true;
      }
      if (grp.terms.some((term) => fish.toLowerCase().includes(term.toLowerCase()) || hay.includes(term.toLowerCase()))) {
        return true;
      }
      return false;
    }
    return hay.includes(token);
  }

  function matchesFishQuery(market, item, rawQuery) {
    const q = rawQuery.trim().toLowerCase();
    if (!q) return true;
    const fish = String(item.fish || "");
    const breakdownText = Array.isArray(item.sizeBreakdown)
      ? item.sizeBreakdown.map((b) => `${b.size || ""} ${b.price || ""} ${b.perUnit || ""}`).join(" ")
      : "";
    const hay = [
      market.name,
      market.shortName,
      fish,
      item.category || "",
      item.origin || "",
      item.note || "",
      item.priceRange || "",
      item.sizeSpec || "",
      item.perFishEstimate || "",
      breakdownText,
    ]
      .join(" ")
      .toLowerCase();

    const tokens = q.split(/[\s\u3000]+/).filter(Boolean);
    return tokens.every((tok) => matchesSingleToken(fish, hay, tok));
  }

  function renderQuickChips() {
    const wrap = document.getElementById("quickFishChips");
    clearNode(wrap);
    QUICK_FISH_CHIPS.forEach((kw) => {
      const isPrio = PRIORITY_CHIPS.has(kw);
      const cls =
        "chip-btn" +
        (isPrio ? " chip-priority" : "") +
        (state.searchQuery === kw ? " active" : "");
      wrap.appendChild(
        el("button", {
          type: "button",
          className: cls,
          textContent: isPrio ? "★ " + kw : kw,
          onClick: () => {
            state.searchQuery = state.searchQuery === kw ? "" : kw;
            document.getElementById("fishSearchInput").value = state.searchQuery;
            renderQuickChips();
            renderCrossSearch();
          },
        })
      );
    });
  }

  function renderCrossSearch() {
    const wrap = document.getElementById("searchResultsContainer");
    const countEl = document.getElementById("searchResultCount");
    clearNode(wrap);

    const q = state.searchQuery.trim();
    const markets = (state.data && state.data.markets) || [];
    const matches = [];

    markets.forEach((m) => {
      (m.items || []).forEach((it) => {
        if (matchesFishQuery(m, it, q)) {
          matches.push({ market: m, item: it });
        }
      });
    });

    countEl.textContent = q
      ? `「${state.searchQuery}」の横断検索結果：${matches.length}件（表記ゆれ・サイズ検索対応）`
      : `全5市場の全品目（${matches.length}件）を表示中 — 上のチップまたは検索欄で絞り込めます`;

    if (!matches.length) {
      wrap.appendChild(
        el("div", {
          className: "empty-state",
          textContent: `「${state.searchQuery}」に一致する最新入荷データが見つかりませんでした。別の表記（カタカナ／ひらがな）やサイズ（1kg・特大など）でもお試しください。`,
        })
      );
      return;
    }

    matches.forEach(({ market, item }) => {
      const breakdownArr = Array.isArray(item.sizeBreakdown) ? item.sizeBreakdown : [];
      const card = el("article", { className: "search-card" }, [
        el("div", { className: "sc-top" }, [
          el("span", { className: "market-badge", textContent: market.shortName }),
          el("span", { className: trendClass(item.supplyTrend), textContent: item.supplyLabel || "安定" }),
        ]),
        el("h3", { className: "sc-fish", textContent: item.fish + (item.isFineAtlasFocus ? " ★" : "") }),
        el("div", { className: "sc-size-row" }, [
          el("span", { className: "sc-size-prefix", textContent: "サイズ：" }),
          el("span", { className: "size-pill tabular", textContent: item.sizeSpec || "規格確認中" }),
        ]),
        el("div", { className: "sc-price-box" }, [
          el("div", { className: "sc-price-main" }, [
            el("span", { className: "sc-price-label", textContent: "相場：" }),
            el("strong", { className: "sc-price-val tabular", textContent: item.priceRange || "—" }),
          ]),
          item.perFishEstimate
            ? el("div", { className: perFishBadgeClass(item.perFishEstimate), textContent: item.perFishEstimate })
            : null,
          buildSizeBreakdownList(breakdownArr, true),
        ]),
        el("div", { className: "sc-facts" }, [
          el("span", { textContent: `産地：${item.origin || "各地"}` }),
          el("span", { className: "tabular", textContent: `数量：${item.quantity || "入荷あり"}` }),
        ]),
        el("p", { className: "sc-note", textContent: `${item.note || ""}（${item.dataDate || market.dataDate}）` }),
      ]);
      wrap.appendChild(card);
    });
  }

  /* ---- Render Tab 3: Pure-SVG Trend Chart & Daily History ---- */
  function renderTrends() {
    const history = (state.data && state.data.history) || [];
    const chartWrap = document.getElementById("priceTrendChart");
    const legendWrap = document.getElementById("priceTrendLegend");
    const timelineWrap = document.getElementById("historyTimeline");
    clearNode(chartWrap);
    clearNode(legendWrap);
    clearNode(timelineWrap);

    const seriesDefs = [
      { key: "アラ(クエ)", label: "アラ（クエ）高値", color: "#b45309" },
      { key: "ブリ", label: "ブリ 高値", color: "#0f2c59" },
      { key: "ヨコワ(7kg)", label: "ヨコワ(7kg) 高値/中値", color: "#0f766e" },
      { key: "ヒラス(5kg超)", label: "ヒラス(5kg超) 高値", color: "#2563eb" },
    ];

    const validDays = history.filter((h) => h.fukuokaTsushimaPrices && Object.keys(h.fukuokaTsushimaPrices).length > 0);

    const buildMiniChart = (title, seriesList, minCeiling, stepUnit) => {
      const W = 520;
      const H = 230;
      const padL = 64;
      const padR = 26;
      const padT = 26;
      const padB = 34;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;

      let maxVal = minCeiling;
      validDays.forEach((d) => {
        seriesList.forEach((s) => {
          const v = d.fukuokaTsushimaPrices[s.key];
          if (typeof v === "number" && v > maxVal) maxVal = v;
        });
      });
      maxVal = Math.ceil((maxVal * 1.12) / stepUnit) * stepUnit;

      const svgNS = "http://www.w3.org/2000/svg";
      const svg = document.createElementNS(svgNS, "svg");
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.setAttribute("role", "img");
      svg.setAttribute("aria-label", title);

      const steps = 4;
      for (let i = 0; i <= steps; i++) {
        const y = padT + (plotH * i) / steps;
        const val = Math.round(maxVal * (1 - i / steps));
        const line = document.createElementNS(svgNS, "line");
        line.setAttribute("x1", String(padL));
        line.setAttribute("x2", String(W - padR));
        line.setAttribute("y1", String(y));
        line.setAttribute("y2", String(y));
        line.setAttribute("stroke", "#e2e8f0");
        line.setAttribute("stroke-dasharray", i === steps ? "none" : "3 3");
        svg.appendChild(line);

        const lbl = document.createElementNS(svgNS, "text");
        lbl.setAttribute("x", String(padL - 8));
        lbl.setAttribute("y", String(y + 4));
        lbl.setAttribute("text-anchor", "end");
        lbl.setAttribute("font-size", "11");
        lbl.setAttribute("fill", "#64748b");
        lbl.textContent = `${val.toLocaleString()}円`;
        svg.appendChild(lbl);
      }

      const xFor = (idx) =>
        validDays.length === 1
          ? padL + plotW / 2
          : padL + (plotW * idx) / (validDays.length - 1);
      const yFor = (val) => padT + plotH * (1 - val / maxVal);

      validDays.forEach((d, idx) => {
        const x = xFor(idx);
        const txt = document.createElementNS(svgNS, "text");
        txt.setAttribute("x", String(x));
        txt.setAttribute("y", String(H - 10));
        txt.setAttribute("text-anchor", "middle");
        txt.setAttribute("font-size", "11.5");
        txt.setAttribute("font-weight", "700");
        txt.setAttribute("fill", "#334155");
        txt.textContent = d.label || d.date;
        svg.appendChild(txt);
      });

      seriesList.forEach((s, sIdx) => {
        const pts = [];
        validDays.forEach((d, idx) => {
          const v = d.fukuokaTsushimaPrices[s.key];
          if (typeof v === "number") {
            pts.push({ x: xFor(idx), y: yFor(v), val: v });
          }
        });
        if (pts.length >= 2) {
          const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
          const path = document.createElementNS(svgNS, "path");
          path.setAttribute("d", pathD);
          path.setAttribute("fill", "none");
          path.setAttribute("stroke", s.color);
          path.setAttribute("stroke-width", "2.6");
          svg.appendChild(path);
        }
        pts.forEach((p) => {
          const c = document.createElementNS(svgNS, "circle");
          c.setAttribute("cx", p.x.toFixed(1));
          c.setAttribute("cy", p.y.toFixed(1));
          c.setAttribute("r", "4.5");
          c.setAttribute("fill", s.color);
          c.setAttribute("stroke", "#ffffff");
          c.setAttribute("stroke-width", "1.5");
          svg.appendChild(c);

          const dy = sIdx === 2 ? 15 : -9;
          const vTxt = document.createElementNS(svgNS, "text");
          vTxt.setAttribute("x", p.x.toFixed(1));
          vTxt.setAttribute("y", String(p.y + dy));
          vTxt.setAttribute("text-anchor", "middle");
          vTxt.setAttribute("font-size", "10.5");
          vTxt.setAttribute("font-weight", "700");
          vTxt.setAttribute("fill", s.color);
          vTxt.textContent = p.val.toLocaleString();
          svg.appendChild(vTxt);
        });
      });

      return el("div", { className: "chart-subcard" }, [
        el("h3", { textContent: title }),
        svg,
      ]);
    };

    if (validDays.length >= 2) {
      const bluefishSeries = seriesDefs.filter((s) => s.key !== "アラ(クエ)");
      const luxurySeries = seriesDefs.filter((s) => s.key === "アラ(クエ)");
      chartWrap.appendChild(
        el("div", { className: "dual-charts-grid" }, [
          buildMiniChart("青物・マグロ系（ブリ・ヨコワ・ヒラス）", bluefishSeries, 1600, 400),
          buildMiniChart("高級根魚（アラ・クエ）", luxurySeries, 6000, 1000),
        ])
      );

      seriesDefs.forEach((s) => {
        legendWrap.appendChild(
          el("span", { className: "legend-item" }, [
            el("span", { className: "legend-swatch", style: `background:${s.color};` }),
            el("span", { textContent: s.label }),
          ])
        );
      });
    } else {
      chartWrap.appendChild(el("div", { className: "empty-state", textContent: "2日以上のデータ蓄積でグラフが表示されます。" }));
    }

    // Timeline (newest first)
    [...history].reverse().forEach((h) => {
      const pills = [];
      if (h.toyosuTopTons && Object.keys(h.toyosuTopTons).length) {
        const topEntry = Object.entries(h.toyosuTopTons)[0];
        pills.push(el("span", { className: "hr-pill", textContent: `豊洲1位：${topEntry[0]} ${topEntry[1]}t` }));
      }
      if (typeof h.nagasakiTotalTons === "number") {
        pills.push(el("span", { className: "hr-pill", textContent: `長崎魚市計：${h.nagasakiTotalTons}t` }));
      }
      if (h.fukuokaTsushimaPrices) {
        Object.entries(h.fukuokaTsushimaPrices).forEach(([k, v]) => {
          pills.push(el("span", { className: "hr-pill", textContent: `${k}：${Number(v).toLocaleString()}円/kg` }));
        });
      }

      timelineWrap.appendChild(
        el("div", { className: "history-row" }, [
          el("div", { className: "hr-date", textContent: `${h.date} (${(h.label || "").replace(/^\d+\/\d+/, "")})`.replace("()", "") }),
          el("div", null, [
            el("div", { className: "hr-metrics" }, pills),
            el("p", { className: "hr-summary", textContent: h.highlights || "" }),
          ]),
        ])
      );
    });
  }

  /* ---- Render Tab 4: Sources & Fetch Log ---- */
  function renderSourcesAndLog() {
    const dir = document.getElementById("sourcesDirectory");
    const logList = document.getElementById("fetchLogList");
    clearNode(dir);
    clearNode(logList);

    const statusText = {
      ok: "正常取得",
      maintenance: "メンテ中（補完）",
      delayed: "更新待ち",
      cached: "前回確認保持",
    };

    ((state.data && state.data.markets) || []).forEach((m) => {
      const lis = (m.sources || []).map((s) =>
        el("li", null, [
          el("a", {
            href: s.url,
            target: "_blank",
            rel: "noopener noreferrer",
            textContent: s.name + " ↗",
          }),
          el("div", { className: "ms-meta-right" }, [
            el("span", { className: `log-status ${s.status || "ok"}`, textContent: statusText[s.status] || "確認済" }),
            el("span", { className: "mq-date", textContent: s.checkedAt || "" }),
          ]),
        ])
      );
      dir.appendChild(
        el("div", { className: "source-market-group" }, [
          el("h3", { textContent: m.name }),
          el("ul", { className: "source-links-list" }, lis),
        ])
      );
    });

    const marketNameMap = {};
    ((state.data && state.data.markets) || []).forEach((m) => {
      marketNameMap[m.id] = m.shortName;
    });

    ((state.data && state.data.fetchLog) || []).forEach((row) => {
      logList.appendChild(
        el("div", { className: "fetch-log-row" }, [
          el("strong", { textContent: marketNameMap[row.market] || row.market }),
          el("span", { className: `log-status ${row.status || "ok"}`, textContent: statusText[row.status] || row.status }),
          el("span", { textContent: `${row.source}：${row.detail}` }),
          el("span", { className: "mq-date", textContent: row.timestamp || "" }),
        ])
      );
    });
  }

  /* ---- President 30-Second Share Memo Builder ---- */
  function buildShareText() {
    const d = state.data;
    if (!d) return "";
    const lines = [
      `【ファインアトラス 5市場 鮮魚リアルタイム市況】`,
      `更新：${d.updatedLabel || ""}`,
      "",
      `■ ひと目結論`,
      d.executiveSummary ? d.executiveSummary.headline : "",
    ];
    if (Array.isArray(d.focusSpotlight) && d.focusSpotlight.length) {
      lines.push("", "■ 主力7魚種（サイズ・金額・1尾目安）");
      d.focusSpotlight.forEach((sp) => {
        if (sp.hits && sp.hits.length) {
          const summaryBits = sp.hits.slice(0, 3).map((h) => {
            const rawSize = String(h.sizeSpec || "").trim();
            const szTag = rawSize ? `[${compactSizeLabel(rawSize)}]` : "";
            const pClean = stripAllParens(h.priceRange || "入荷確認");
            const pfShort = stripAllParens(h.perFishEstimate || "");
            const isDup =
              !pfShort ||
              pClean.replace(/[:：\s]/g, "") === pfShort.replace(/[:：\s]/g, "") ||
              (pClean.includes("月報平均") && pfShort.includes("月報平均"));
            const pfTag = isDup ? "" : `（${pfShort}）`;
            return `${h.marketName}${szTag} ${h.priceRange || "入荷確認"}${pfTag}`;
          });
          lines.push(`・${sp.name}：${summaryBits.join(" ／ ")}`);
        }
      });
    }
    lines.push("", "■ 5市場の最新状況");
    (d.markets || []).forEach((m) => {
      lines.push(`・${m.name}（${m.dataDate}）：${(m.topFish || []).join(" / ")}`);
    });
    if (d.executiveSummary && d.executiveSummary.abundant && d.executiveSummary.abundant.length) {
      lines.push("", "■ いま豊富・狙い目");
      d.executiveSummary.abundant.slice(0, 3).forEach((s) => lines.push(`・${s}`));
    }
    if (d.executiveSummary && d.executiveSummary.tightOrHigh && d.executiveSummary.tightOrHigh.length) {
      lines.push("", "■ 品薄・注意点");
      d.executiveSummary.tightOrHigh.slice(0, 2).forEach((s) => lines.push(`・${s}`));
    }
    lines.push("", `詳細レーダー：${window.location.href}`);
    return lines.join("\n");
  }

  function initShareModal() {
    const modal = document.getElementById("shareModal");
    const textarea = document.getElementById("shareTextarea");
    const open = () => {
      textarea.value = buildShareText();
      modal.hidden = false;
    };
    const close = () => {
      modal.hidden = true;
    };
    document.getElementById("btnOpenShare").addEventListener("click", open);
    document.getElementById("btnCloseShare").addEventListener("click", close);
    document.getElementById("btnCloseShareFooter").addEventListener("click", close);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) close();
    });
    document.getElementById("btnCopyShare").addEventListener("click", async () => {
      const txt = textarea.value;
      try {
        await navigator.clipboard.writeText(txt);
        showToast("共有メモをコピーしました（LINE・サイボウズに貼り付けできます）");
      } catch (_) {
        textarea.select();
        document.execCommand("copy");
        showToast("共有メモをコピーしました");
      }
    });
  }

  /* ---- Live Cache-Busted JSON Reload ---- */
  async function reloadLiveData(manual) {
    if (window.location.protocol === "file:") {
      if (manual) showToast("ローカル表示中です（本番URLでは最新JSONを自動取得します）");
      return;
    }
    try {
      const resp = await fetch(`data/market_data.json?t=${Date.now()}`, { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const fresh = await resp.json();
      if (fresh && Array.isArray(fresh.markets) && fresh.markets.length > 0) {
        state.data = fresh;
        renderAll();
        if (manual) showToast(`最新データを反映しました（${fresh.updatedLabel}）`);
      }
    } catch (_) {
      if (manual) showToast("通信を確認できなかったため、画面の最新データを維持しています");
    }
  }

  function renderAll() {
    renderHeaderAndBrief();
    renderMarketFilterPills();
    renderMarketDetails();
    renderQuickChips();
    renderCrossSearch();
    renderTrends();
    renderSourcesAndLog();
  }

  function initInteractions() {
    document.getElementById("chkFocusOnly").addEventListener("change", (e) => {
      state.focusOnly = e.target.checked;
      renderMarketDetails();
    });
    document.getElementById("chkAbundantOnly").addEventListener("change", (e) => {
      state.abundantOnly = e.target.checked;
      renderMarketDetails();
    });
    const searchInput = document.getElementById("fishSearchInput");
    searchInput.addEventListener("input", (e) => {
      state.searchQuery = e.target.value;
      renderQuickChips();
      renderCrossSearch();
    });
    document.getElementById("btnClearSearch").addEventListener("click", () => {
      state.searchQuery = "";
      searchInput.value = "";
      renderQuickChips();
      renderCrossSearch();
    });
    document.getElementById("btnReloadLive").addEventListener("click", () => reloadLiveData(true));
  }

  /* ---- Bootstrap ---- */
  document.addEventListener("DOMContentLoaded", () => {
    initFontSwitcher();
    initTabs();
    initInteractions();
    initShareModal();
    if (state.data) {
      renderAll();
    }
    reloadLiveData(false);
  });
})();
