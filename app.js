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
    {
      triggers: ["カニ", "かに", "ガニ", "がに", "蟹", "ズワイ", "松葉ガニ", "毛ガニ", "セコガニ", "コッペ"],
      terms: ["カニ", "かに", "ガニ", "蟹", "ズワイ", "毛ガニ", "毛蟹", "松葉", "セコ", "コッペ"],
    },
    {
      triggers: ["タチウオ", "たちうお", "太刀魚", "タチ"],
      terms: ["タチウオ", "たちうお", "太刀魚"],
    },
    {
      triggers: ["ヒラス", "ひらす", "ヒラマサ", "ひらまさ"],
      terms: ["ヒラス", "ひらす", "ヒラマサ", "ひらまさ"],
    },
    {
      triggers: ["ブリ", "ぶり", "鰤", "ハマチ", "ワラサ", "ツバス", "メジロ"],
      terms: ["ブリ", "ぶり", "ハマチ", "ワラサ", "ツバス", "メジロ"],
    },
    {
      triggers: ["サワラ", "さわら", "鰆", "サゴシ", "さごし"],
      terms: ["サワラ", "さわら", "鰆", "サゴシ", "さごし"],
    },
    {
      triggers: ["フグ", "ふぐ", "河豚", "トラフグ", "とらふぐ"],
      terms: ["フグ", "ふぐ", "トラフグ", "とらふぐ"],
    },
    {
      triggers: ["サバ", "さば", "鯖", "マサバ", "ゴマサバ"],
      terms: ["サバ", "さば", "マサバ", "ゴマサバ"],
    },
    {
      triggers: ["アジ", "あじ", "鯵", "マアジ", "真アジ", "平アジ", "丸アジ"],
      terms: ["アジ", "あじ", "マアジ", "真アジ", "平アジ", "丸アジ"],
    },
    {
      triggers: ["カキ", "かき", "牡蠣"],
      terms: ["カキ", "かき", "牡蠣"],
    },
  ];

  const rootWin = typeof window !== "undefined" ? window : {};

  const state = {
    data: rootWin.MARKET_RADAR_DATA || null,
    selectedMarket: "all",
    focusOnly: false,
    abundantOnly: false,
    searchQuery: "",
    activeTab: "panel-markets",
    guideOpen: true,
    sourcing: {
      fishQuery: "甘鯛",
      destRegion: "kansai",
      timingMode: "immediate",
      qtyValue: 5,
      qtyUnit: "tail",
      avgWeightKg: 0.8,
      targetMaxPriceKg: null,
      customerMemo: "",
      selectedMarketId: null,
      templateType: "broker_immediate",
      activePresetId: null,
    },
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
        el("button", {
          type: "button",
          className: "sc-sourcing-link",
          textContent: "この魚で買い付け先を判定 →",
          onClick: () => jumpToSourcingWithFish(stripAllParens(item.fish).split(/[・／/]/)[0].trim() || item.fish),
        }),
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

  /* ---- Order-to-Port Sourcing Navigator Engine (注文→買い付けナビ) ---- */
  const DEST_LABELS = {
    kansai: "関西（大阪・京都）",
    kanto: "関東（東京・首都圏）",
    kyushu: "九州（福岡・北部九州）",
  };

  const TIMING_LABELS = {
    immediate: "最短・即納優先（市場・当日キープ在庫）",
    auction: "翌朝セリ買い付け予約（産地・前浜ルート）",
  };

  const HUB_LOGISTICS_PROFILES = {
    osaka: {
      hubRole: "関西消費地ハブ・本場仲卸",
      contactTarget: "大阪本場 仲卸・荷受担当者",
      routes: {
        kansai: {
          immediateFit: 38,
          auctionFit: 18,
          routeBadge: "関西近距離・当日便本命",
          leadTime: "当日ピッキング〜翌日午前着（関西圏）",
          actionHint: "本場仲卸の当日在庫をキープして近距離便で即手配",
        },
        kanto: {
          immediateFit: 16,
          auctionFit: 12,
          routeBadge: "東海道冷蔵便（関西相場補完）",
          leadTime: "翌日午前着（関東向け幹線便）",
          actionHint: "関東欠品時のバックアップとして本場仲卸へ発送確認",
        },
        kyushu: {
          immediateFit: 10,
          auctionFit: 8,
          routeBadge: "広域転送（相場比較・緊急補完）",
          leadTime: "翌日着（山陽・九州便）",
          actionHint: "地元九州で揃わない場合のみ本場在庫を確認",
        },
      },
    },
    kyoto: {
      hubRole: "日本海産地（舞鶴港）＋京都中央市場",
      contactTarget: "舞鶴産地仲買・京都中央市場担当者",
      routes: {
        kansai: {
          immediateFit: 33,
          auctionFit: 32,
          routeBadge: "関西近距離＋舞鶴産地直結",
          leadTime: "当日〜翌日午前着（関西圏）",
          actionHint: "舞鶴定置網の朝セリまたは京都中央市場から関西へ直行手配",
        },
        kanto: {
          immediateFit: 17,
          auctionFit: 22,
          routeBadge: "日本海産地→関東幹線便",
          leadTime: "翌日午前着（北陸・東海道便）",
          actionHint: "丹後・若狭の旬魚を産地仲買または京都卸経由で発送",
        },
        kyushu: {
          immediateFit: 10,
          auctionFit: 12,
          routeBadge: "日本海旬魚の広域手配",
          leadTime: "翌日着（広域冷蔵便）",
          actionHint: "日本海銘柄魚が必要な場合の産地手配ルート",
        },
      },
    },
    tsushima: {
      hubRole: "自社拠点・産地前浜（対馬水産連携）",
      contactTarget: "対馬 現地仲買・対馬水産工場担当",
      routes: {
        kansai: {
          immediateFit: 22,
          auctionFit: 39,
          routeBadge: "自社拠点・産地前浜本命（空輸/福岡中継）",
          leadTime: "翌朝セリ→航空便または福岡中継便で翌日着",
          actionHint: "対馬の現地仲買・対馬水産ルートで朝セリ買い付け・鮮度処理手配",
        },
        kanto: {
          immediateFit: 22,
          auctionFit: 36,
          routeBadge: "産地空輸直結（対馬・福岡空港便）",
          leadTime: "翌朝セリ→航空便で当日夕〜翌日午前着",
          actionHint: "高鮮度の活〆・台物を対馬前浜から空輸手配",
        },
        kyushu: {
          immediateFit: 33,
          auctionFit: 40,
          routeBadge: "対馬2便・九州直結本命",
          leadTime: "高速船・フェリー（福岡2便）で当日〜翌日着",
          actionHint: "対馬前浜から九州へ最短・低コストで産地直結手配",
        },
      },
    },
    fukuoka: {
      hubRole: "九州最大集散・長浜鮮魚市場",
      contactTarget: "福岡・長浜市場 仲卸・荷受担当者",
      routes: {
        kansai: {
          immediateFit: 27,
          auctionFit: 33,
          routeBadge: "九州集散→関西幹線/空輸ルート",
          leadTime: "翌日午前着（山陽道冷蔵トラック/空輸）",
          actionHint: "玄界灘・五島・対馬の豊富な入荷から値頃なロットを選定",
        },
        kanto: {
          immediateFit: 25,
          auctionFit: 31,
          routeBadge: "福岡空港空輸・九州高級魚ルート",
          leadTime: "福岡空輸で当日夕〜翌日午前着",
          actionHint: "九州各地から長浜に集まる高級魚を福岡空港便で首都圏へ手配",
        },
        kyushu: {
          immediateFit: 39,
          auctionFit: 35,
          routeBadge: "北部九州・地元即納本命",
          leadTime: "当日ピッキング・当日配送圏",
          actionHint: "長浜仲卸の当日セリ落と分を即時キープしてスピード納品",
        },
      },
    },
    tokyo: {
      hubRole: "全国最大集散ハブ・豊洲市場",
      contactTarget: "豊洲市場 仲卸担当者",
      routes: {
        kansai: {
          immediateFit: 20,
          auctionFit: 15,
          routeBadge: "全国集散の最終確保砦（希少魚・欠品補完）",
          leadTime: "翌日午前着（東海道冷蔵便）",
          actionHint: "西日本市場で品薄の希少魚・太平洋産を豊洲仲卸で確実に押さえる",
        },
        kanto: {
          immediateFit: 39,
          auctionFit: 25,
          routeBadge: "首都圏当日即納・品揃え最大本命",
          leadTime: "当日配送・当日ピッキング圏",
          actionHint: "豊洲仲卸の圧倒的な品揃えから首都圏のお客さんへ即納手配",
        },
        kyushu: {
          immediateFit: 15,
          auctionFit: 11,
          routeBadge: "全国集散ハブ（他市場欠品時の確保砦）",
          leadTime: "羽田空輸/翌日便",
          actionHint: "九州・西日本で手に入らない魚種のみ豊洲から空輸補完",
        },
      },
    },
  };

  const SOURCING_PRESETS = [
    {
      id: "preset-kansai-amadai",
      label: "関西割烹｜甘鯛 800g級×5尾（即納）",
      fishQuery: "甘鯛",
      destRegion: "kansai",
      timingMode: "immediate",
      qtyValue: 5,
      qtyUnit: "tail",
      avgWeightKg: 0.8,
      targetMaxPriceKg: null,
      customerMemo: "大阪・梅田の割烹様（明日ディナー仕込み用）",
    },
    {
      id: "preset-kansai-kue",
      label: "関西料亭｜クエ 3kg級×2本（翌朝セリ産地予約）",
      fishQuery: "クエ",
      destRegion: "kansai",
      timingMode: "auction",
      qtyValue: 2,
      qtyUnit: "tail",
      avgWeightKg: 3.0,
      targetMaxPriceKg: 6500,
      customerMemo: "北新地の日本料理店様（コース鍋用・産地買い付け希望）",
    },
    {
      id: "preset-kanto-nodoguro",
      label: "東京寿司店｜のどぐろ 500g級×4尾（関東即納）",
      fishQuery: "のどぐろ",
      destRegion: "kanto",
      timingMode: "immediate",
      qtyValue: 4,
      qtyUnit: "tail",
      avgWeightKg: 0.5,
      targetMaxPriceKg: null,
      customerMemo: "銀座の寿司店様（最短便で確保希望）",
    },
    {
      id: "preset-kansai-anago",
      label: "京都和食｜穴子 10kg（翌朝セリ産地指値）",
      fishQuery: "穴子",
      destRegion: "kansai",
      timingMode: "auction",
      qtyValue: 10,
      qtyUnit: "kg",
      avgWeightKg: 0.5,
      targetMaxPriceKg: 1800,
      customerMemo: "京都の和食・仕出し店様（炊き穴子・天ぷら原料）",
    },
    {
      id: "preset-kyushu-squid",
      label: "博多海鮮｜イカ 6kg（九州即納）",
      fishQuery: "イカ",
      destRegion: "kyushu",
      timingMode: "immediate",
      qtyValue: 6,
      qtyUnit: "kg",
      avgWeightKg: 0.5,
      targetMaxPriceKg: 3500,
      customerMemo: "福岡市内の海鮮料理店様（刺身・活造り用）",
    },
  ];

  const SOURCING_FISH_SHORTCUTS = ["甘鯛", "金目鯛", "穴子", "のどぐろ", "イカ", "真鯛", "クエ", "ブリ", "サワラ", "フグ"];

  function isCasePricedItem(item) {
    const unitStr = String((item && item.unit) || "").trim();
    const rangeStr = String((item && item.priceRange) || "");
    if (unitStr && unitStr !== "円/kg") return true;
    return (
      rangeStr.includes("ケース") ||
      rangeStr.includes("箱") ||
      (rangeStr.includes("円/尾") && !rangeStr.includes("円/kg")) ||
      (rangeStr.includes("円/杯") && !rangeStr.includes("円/kg"))
    );
  }

  function isPerPieceUnitItem(item) {
    const unitStr = String((item && item.unit) || "").trim();
    return unitStr === "円/尾" || unitStr === "円/杯";
  }

  function extractRepresentativeKgPrice(item) {
    if (!item || isCasePricedItem(item)) return null;
    if (typeof item.priceMid === "number" && item.priceMid > 0) return item.priceMid;
    if (typeof item.priceLow === "number" && typeof item.priceHigh === "number" && item.priceHigh > 0) {
      return Math.round((item.priceLow + item.priceHigh) / 2);
    }
    if (typeof item.priceLow === "number" && item.priceLow > 0) return item.priceLow;
    return null;
  }

  function evaluateSourcingPlan(data, rawOrder) {
    const order = Object.assign(
      {
        fishQuery: "甘鯛",
        destRegion: "kansai",
        timingMode: "immediate",
        qtyValue: 5,
        qtyUnit: "tail",
        avgWeightKg: 0.8,
        targetMaxPriceKg: null,
        customerMemo: "",
      },
      rawOrder || {}
    );

    const fishQuery = String(order.fishQuery || "").trim() || "甘鯛";
    const destRegion = DEST_LABELS[order.destRegion] ? order.destRegion : "kansai";
    const timingMode = TIMING_LABELS[order.timingMode] ? order.timingMode : "immediate";
    const qtyValue = Math.max(0.5, Number(order.qtyValue) || 1);
    const qtyUnit = order.qtyUnit === "kg" ? "kg" : "tail";
    const avgWeightKg = Math.max(0.1, Number(order.avgWeightKg) || 0.8);
    const totalKg = qtyUnit === "kg" ? Math.round(qtyValue * 10) / 10 : Math.round(qtyValue * avgWeightKg * 10) / 10;
    const maxPrice =
      order.targetMaxPriceKg !== null && order.targetMaxPriceKg !== "" && Number(order.targetMaxPriceKg) > 0
        ? Math.round(Number(order.targetMaxPriceKg))
        : null;

    const markets = (data && Array.isArray(data.markets)) ? data.markets : [];
    const rawHits = [];
    const unlistedMarkets = [];

    markets.forEach((m) => {
      const profile = HUB_LOGISTICS_PROFILES[m.id] || {
        hubRole: m.region || "主要拠点",
        contactTarget: `${m.shortName} 担当者`,
        routes: {
          kansai: { immediateFit: 20, auctionFit: 20, routeBadge: "広域手配ルート", leadTime: "翌日着目安", actionHint: "在庫と便を確認" },
          kanto: { immediateFit: 20, auctionFit: 20, routeBadge: "広域手配ルート", leadTime: "翌日着目安", actionHint: "在庫と便を確認" },
          kyushu: { immediateFit: 20, auctionFit: 20, routeBadge: "広域手配ルート", leadTime: "翌日着目安", actionHint: "在庫と便を確認" },
        },
      };
      const routeInfo = profile.routes[destRegion] || profile.routes.kansai;

      const matchedItems = (m.items || []).filter((it) => matchesFishQuery(m, it, fishQuery));
      if (!matchedItems.length) {
        unlistedMarkets.push({
          marketId: m.id,
          marketName: m.name,
          shortName: m.shortName,
          dataDate: m.dataDate,
          hubRole: profile.hubRole,
          contactTarget: profile.contactTarget,
          routeBadge: routeInfo.routeBadge,
          leadTime: routeInfo.leadTime,
          actionHint: routeInfo.actionHint,
        });
        return;
      }

      const sortedItems = matchedItems.slice().sort((a, b) => {
        const focusDiff = (b.isFineAtlasFocus ? 1 : 0) - (a.isFineAtlasFocus ? 1 : 0);
        if (focusDiff !== 0) return focusDiff;
        const unitDiff = (!isCasePricedItem(b) ? 1 : 0) - (!isCasePricedItem(a) ? 1 : 0);
        if (unitDiff !== 0) return unitDiff;
        const midDiff = (extractRepresentativeKgPrice(b) !== null ? 1 : 0) - (extractRepresentativeKgPrice(a) !== null ? 1 : 0);
        return midDiff;
      });

      const bestItem = sortedItems[0];
      rawHits.push({
        market: m,
        item: bestItem,
        casePriced: isCasePricedItem(bestItem),
        perPiecePriced: isPerPieceUnitItem(bestItem),
        refKgPrice: extractRepresentativeKgPrice(bestItem),
        profile,
        routeInfo,
      });
    });

    const numericKgPrices = rawHits.map((h) => h.refKgPrice).filter((v) => typeof v === "number" && v > 0);
    const minKg = numericKgPrices.length ? Math.min(...numericKgPrices) : null;
    const maxKg = numericKgPrices.length ? Math.max(...numericKgPrices) : null;

    const candidates = rawHits.map((h) => {
      const m = h.market;
      const it = h.item;
      const routeScore = timingMode === "auction" ? h.routeInfo.auctionFit : h.routeInfo.immediateFit;
      const supplyScore = it.supplyTrend === "abundant" ? 10 : it.supplyTrend === "tight" ? -4 : 4;

      let priceScore = 8;
      if (h.refKgPrice !== null && minKg !== null && maxKg !== null) {
        if (maxKg > minKg) {
          priceScore = Math.round(20 * (1 - (h.refKgPrice - minKg) / (maxKg - minKg)));
        } else {
          priceScore = 14;
        }
      }

      let budgetStatus = "none";
      let budgetLabel = "";
      let budgetScore = 0;
      if (maxPrice !== null) {
        if (h.casePriced) {
          budgetStatus = "partial";
          budgetLabel = `${it.unit || "規格単位"}表記のため重量換算は現場確認`;
        } else if (h.refKgPrice !== null && h.refKgPrice <= maxPrice) {
          budgetStatus = "ok";
          budgetLabel = `指値圏内（中値 ${h.refKgPrice.toLocaleString()}円 ≤ 上限 ${maxPrice.toLocaleString()}円）`;
          budgetScore = 8;
        } else if (typeof it.priceLow === "number" && it.priceLow <= maxPrice) {
          budgetStatus = "partial";
          budgetLabel = `サイズ次第で圏内（安値 ${it.priceLow.toLocaleString()}円〜）`;
          budgetScore = 1;
        } else {
          budgetStatus = "over";
          budgetLabel = `相場高め（希望上限 ${maxPrice.toLocaleString()}円/kg 超過）`;
          budgetScore = -12;
        }
      }

      const totalScore = routeScore + supplyScore + priceScore + budgetScore;

      let estimatedCostLabel = "";
      let estimatedMidYen = null;
      if (h.perPiecePriced && qtyUnit === "tail" && typeof it.priceLow === "number" && typeof it.priceHigh === "number") {
        const lowPcs = Math.round(it.priceLow * qtyValue);
        const highPcs = Math.round(it.priceHigh * qtyValue);
        estimatedCostLabel = `魚代試算（${qtyValue}尾・杯）：約${lowPcs.toLocaleString()}〜${highPcs.toLocaleString()}円（送料・箱氷代別）`;
      } else if (h.casePriced) {
        const prefix = h.perPiecePriced ? "単体相場：" : "ケース相場：";
        estimatedCostLabel = `${prefix}${it.priceRange}（${it.perFishEstimate || "入数規格は現場確認"}・送料別）`;
      } else if (typeof it.priceLow === "number" && typeof it.priceHigh === "number" && it.priceLow > 0 && it.priceHigh > 0) {
        const lowTotal = Math.round(it.priceLow * totalKg);
        const highTotal = Math.round(it.priceHigh * totalKg);
        estimatedMidYen = h.refKgPrice !== null ? Math.round(h.refKgPrice * totalKg) : null;
        const midPart = estimatedMidYen !== null ? ` ／ 中値目安 約${estimatedMidYen.toLocaleString()}円` : "";
        estimatedCostLabel = `魚代試算（約${totalKg}kg）：約${lowTotal.toLocaleString()}〜${highTotal.toLocaleString()}円${midPart}（送料・箱氷代別）`;
      } else if (h.refKgPrice !== null) {
        estimatedMidYen = Math.round(h.refKgPrice * totalKg);
        estimatedCostLabel = `魚代試算（約${totalKg}kg）：約${estimatedMidYen.toLocaleString()}円前後（送料・箱氷代別）`;
      } else {
        estimatedCostLabel = `相場表記：${it.priceRange || "要確認"}（送料・箱氷代別）`;
      }

      const unitTag = h.perPiecePriced ? "［1尾・1杯単位表記］" : "［ケース単位表記］";
      const reasons = [
        `${DEST_LABELS[destRegion]}向け：${h.routeInfo.leadTime}（${h.routeInfo.actionHint}）`,
        h.casePriced
          ? `確認相場：${it.priceRange}${unitTag}｜${it.perFishEstimate || "規格確認"}`
          : `確認相場：${it.priceRange}${h.refKgPrice === minKg && numericKgPrices.length > 1 ? "（確認拠点の中で最も値頃な中値水準）" : ""}｜${it.perFishEstimate || ""}`,
        `水揚げ・規格：${it.supplyLabel || "安定"}（${it.sizeSpec || "規格確認中"}｜${it.quantity || "入荷あり"}）`,
      ];

      return {
        marketId: m.id,
        marketName: m.name,
        shortName: m.shortName,
        dataDate: it.dataDate || m.dataDate,
        sourceName: it.sourceName || "",
        hubRole: h.profile.hubRole,
        contactTarget: h.profile.contactTarget,
        routeBadge: h.routeInfo.routeBadge,
        leadTime: h.routeInfo.leadTime,
        actionHint: h.routeInfo.actionHint,
        fishName: it.fish,
        sizeSpec: it.sizeSpec || "規格確認中",
        priceRange: it.priceRange || "—",
        perFishEstimate: it.perFishEstimate || "",
        supplyTrend: it.supplyTrend || "stable",
        supplyLabel: it.supplyLabel || "安定",
        quantity: it.quantity || "入荷あり",
        casePriced: h.casePriced,
        refKgPrice: h.refKgPrice,
        estimatedMidYen,
        estimatedCostLabel,
        budgetStatus,
        budgetLabel,
        score: totalScore,
        reasons,
      };
    });

    candidates.sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      const pa = a.refKgPrice !== null ? a.refKgPrice : 999999;
      const pb = b.refKgPrice !== null ? b.refKgPrice : 999999;
      return pa - pb;
    });

    candidates.forEach((c, idx) => {
      c.rank = idx + 1;
    });

    return {
      fishQuery,
      destRegion,
      destLabel: DEST_LABELS[destRegion],
      timingMode,
      timingLabel: TIMING_LABELS[timingMode],
      qtyValue,
      qtyUnit,
      avgWeightKg,
      totalKg,
      maxPrice,
      customerMemo: String(order.customerMemo || "").trim(),
      candidates,
      unlistedMarkets,
    };
  }

  function buildSourcingMessage(plan, selectedMarketId, templateType) {
    if (!plan) return "";
    const qtyText =
      plan.qtyUnit === "kg"
        ? `約${plan.qtyValue}kg`
        : `${plan.qtyValue}尾/杯（1尾目安 約${plan.avgWeightKg >= 1 ? plan.avgWeightKg.toFixed(1) + "kg" : Math.round(plan.avgWeightKg * 1000) + "g"}・計 約${plan.totalKg}kg換算）`;
    const budgetText = plan.maxPrice ? `希望上限目安：${plan.maxPrice.toLocaleString()}円/kg前後` : "単価目安：当日相場ベースで相談";
    const memoLine = plan.customerMemo ? `用途・納品先メモ：${plan.customerMemo}` : `納品エリア：${plan.destLabel}`;

    const cand =
      plan.candidates.find((c) => c.marketId === selectedMarketId) ||
      plan.candidates[0] ||
      null;
    const unlisted = !cand
      ? plan.unlistedMarkets.find((u) => u.marketId === selectedMarketId) || plan.unlistedMarkets[0] || null
      : plan.unlistedMarkets.find((u) => u.marketId === selectedMarketId) || null;

    const targetHub = unlisted || cand;

    if (templateType === "internal_memo") {
      const lines = [
        `【ファインアトラス｜注文→最適買い付けルート試算】`,
        `■ ご注文内容：${plan.fishQuery} ／ ${qtyText}`,
        `■ お届け先：${plan.destLabel}（${plan.timingLabel}）`,
        `■ ${budgetText}`,
      ];
      if (plan.customerMemo) {
        lines.push(`■ お客様メモ：${plan.customerMemo}`);
      }
      lines.push("");
      if (plan.candidates.length > 0) {
        lines.push(`■ 公開データ照合による買い付け候補（${plan.candidates.length}拠点で確認）`);
        plan.candidates.slice(0, 3).forEach((c) => {
          lines.push(
            `【第${c.rank}候補】${c.shortName}（${c.routeBadge}）`,
            `  ・対象魚種：${c.fishName}［${c.sizeSpec}］`,
            `  ・確認相場：${c.priceRange}（基準日：${c.dataDate}）`,
            `  ・${c.estimatedCostLabel}`,
            `  ・手配動き：${c.actionHint}`
          );
        });
      } else {
        lines.push("■ 本日の公開日報では該当魚の掲載なし → 提携産地の仲買人へ直接LINE確認を推奨");
      }
      if (plan.unlistedMarkets.length > 0) {
        lines.push(
          "",
          `■ 公開日報に掲載なし（現地仲買へ個別確認枠）：${plan.unlistedMarkets.map((u) => u.shortName).join("・")}`
        );
      }
      return lines.join("\n");
    }

    if (!targetHub) {
      return `お疲れ様です。ファインアトラスです。\n「${plan.fishQuery}」（${qtyText}／${plan.destLabel}向け）の在庫・買い付け可否をご確認いただけますでしょうか。`;
    }

    const isUnlistedTarget = Boolean(unlisted);
    const refPriceNote = isUnlistedTarget
      ? "（本日の公開速報には未掲載のため、前浜・現場の入荷状況をお伺いしたくご連絡しました）"
      : `（直近相場確認：${cand.fishName} ${cand.priceRange}｜基準日 ${cand.dataDate}）`;

    if (templateType === "broker_auction") {
      return [
        `${targetHub.contactTarget} 様`,
        `お疲れ様です。株式会社ファインアトラスです。`,
        `お客様より下記オーダーが入っており、翌朝セリでの買い付け予約（指値相談）をお願いできますでしょうか。`,
        "",
        `■ 希望魚種：${plan.fishQuery}`,
        `■ 希望数量・サイズ：${qtyText}`,
        `■ ${budgetText}`,
        `■ お届け先エリア：${plan.destLabel}（${targetHub.leadTime}想定）`,
        `■ ${memoLine}`,
        refPriceNote,
        "",
        `【ご確認いただきたい点】`,
        `1. 明朝の出漁・水揚げ見込み（シケ等の有無）`,
        `2. 上記サイズ・ご予算感でのセリ買い付け可否と発送便の締切時間`,
        `お手数をおかけしますが、よろしくお願いいたします。`,
      ].join("\n");
    }

    return [
      `${targetHub.contactTarget} 様`,
      `お疲れ様です。株式会社ファインアトラスです。`,
      `大至急の手配相談で恐れ入ります。下記オーダーについて、本日のキープ在庫または最短出荷可能なロットはございますでしょうか？`,
      "",
      `■ 探している魚種：${plan.fishQuery}`,
      `■ 希望数量・サイズ：${qtyText}`,
      `■ ${budgetText}`,
      `■ 納品エリア：${plan.destLabel}（${targetHub.leadTime}希望）`,
      `■ ${memoLine}`,
      refPriceNote,
      "",
      `在庫がある場合は「サイズ・キロ単価（または箱単価）・本日の便に間に合うか」を一言ご返信いただけますと幸いです。よろしくお願いいたします！`,
    ].join("\n");
  }

  function jumpToSourcingWithFish(fishKeyword) {
    const clean = String(fishKeyword || "").trim() || "甘鯛";
    state.sourcing.fishQuery = clean;
    state.sourcing.selectedMarketId = null;
    state.sourcing.activePresetId = null;
    const input = document.getElementById("srcFishInput");
    if (input) input.value = clean;
    switchTab("panel-sourcing");
    renderSourcingNavigator();
    const target = document.getElementById("panel-sourcing");
    if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderSourcingPresetsAndShortcuts() {
    const presetWrap = document.getElementById("sourcingPresetChips");
    if (presetWrap) {
      clearNode(presetWrap);
      SOURCING_PRESETS.forEach((p) => {
        presetWrap.appendChild(
          el("button", {
            type: "button",
            className: "chip-btn" + (state.sourcing.activePresetId === p.id ? " active" : ""),
            textContent: p.label,
            onClick: () => {
              state.sourcing.fishQuery = p.fishQuery;
              state.sourcing.destRegion = p.destRegion;
              state.sourcing.timingMode = p.timingMode;
              state.sourcing.qtyValue = p.qtyValue;
              state.sourcing.qtyUnit = p.qtyUnit;
              state.sourcing.avgWeightKg = p.avgWeightKg;
              state.sourcing.targetMaxPriceKg = p.targetMaxPriceKg;
              state.sourcing.customerMemo = p.customerMemo;
              state.sourcing.selectedMarketId = null;
              state.sourcing.activePresetId = p.id;
              state.sourcing.templateType = p.timingMode === "auction" ? "broker_auction" : "broker_immediate";
              syncSourcingFormInputs();
              renderSourcingNavigator();
              showToast(`注文例「${p.label}」で最適ルートを試算しました`);
            },
          })
        );
      });
    }

    const fishChipWrap = document.getElementById("srcFishQuickChips");
    if (fishChipWrap) {
      clearNode(fishChipWrap);
      SOURCING_FISH_SHORTCUTS.forEach((kw) => {
        const isPrio = PRIORITY_CHIPS.has(kw);
        const isActive = state.sourcing.fishQuery.trim() === kw;
        fishChipWrap.appendChild(
          el("button", {
            type: "button",
            className: "chip-btn" + (isPrio ? " chip-priority" : "") + (isActive ? " active" : ""),
            textContent: isPrio ? "★ " + kw : kw,
            onClick: () => {
              state.sourcing.fishQuery = kw;
              state.sourcing.selectedMarketId = null;
              state.sourcing.activePresetId = null;
              const inp = document.getElementById("srcFishInput");
              if (inp) inp.value = kw;
              renderSourcingNavigator();
            },
          })
        );
      });
    }
  }

  function syncSourcingFormInputs() {
    const s = state.sourcing;
    const activeEl = typeof document !== "undefined" ? document.activeElement : null;

    const fishInp = document.getElementById("srcFishInput");
    if (fishInp && activeEl !== fishInp && fishInp.value !== s.fishQuery) {
      fishInp.value = s.fishQuery;
    }

    const qtyInp = document.getElementById("srcQtyInput");
    if (qtyInp && activeEl !== qtyInp) {
      qtyInp.value = String(s.qtyValue);
    }

    const unitSel = document.getElementById("srcUnitSelect");
    if (unitSel) unitSel.value = s.qtyUnit;

    const weightField = document.getElementById("srcAvgWeightField");
    if (weightField) weightField.hidden = s.qtyUnit === "kg";

    const weightSel = document.getElementById("srcWeightSelect");
    if (weightSel) weightSel.value = String(s.avgWeightKg);

    const maxInp = document.getElementById("srcMaxPriceInput");
    if (maxInp && activeEl !== maxInp) {
      maxInp.value = s.targetMaxPriceKg !== null ? String(s.targetMaxPriceKg) : "";
    }

    const memoInp = document.getElementById("srcCustomerMemo");
    if (memoInp && activeEl !== memoInp && memoInp.value !== s.customerMemo) {
      memoInp.value = s.customerMemo;
    }

    const destGroup = document.getElementById("srcDestGroup");
    if (destGroup) {
      destGroup.querySelectorAll("[data-dest]").forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-dest") === s.destRegion);
      });
    }

    const timingGroup = document.getElementById("srcTimingGroup");
    if (timingGroup) {
      timingGroup.querySelectorAll("[data-timing]").forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-timing") === s.timingMode);
      });
    }

    const tplGroup = document.getElementById("srcTemplateTabs");
    if (tplGroup) {
      tplGroup.querySelectorAll("[data-tpl]").forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-tpl") === s.templateType);
      });
    }
  }

  function renderSourcingNavigator() {
    const rankedList = document.getElementById("srcRankedList");
    if (!rankedList) return;

    renderSourcingPresetsAndShortcuts();
    syncSourcingFormInputs();

    const plan = evaluateSourcingPlan(state.data, state.sourcing);

    const totalKgHint = document.getElementById("srcTotalKgHint");
    if (totalKgHint) {
      totalKgHint.textContent =
        plan.qtyUnit === "kg"
          ? `換算目安：${plan.totalKg}kg分で各拠点の魚代（送料別）を比較中`
          : `換算目安：${plan.qtyValue}尾 × 約${plan.avgWeightKg >= 1 ? plan.avgWeightKg + "kg" : Math.round(plan.avgWeightKg * 1000) + "g"} ＝ 計 約${plan.totalKg}kg分で比較中`;
    }

    const headlineEl = document.getElementById("srcResultHeadline");
    if (headlineEl) {
      headlineEl.textContent = `「${plan.fishQuery}」× ${plan.destLabel}向けの買い付け候補ランキング`;
    }

    const summaryBadge = document.getElementById("srcResultSummaryBadge");
    if (summaryBadge) {
      summaryBadge.textContent =
        plan.candidates.length > 0
          ? `5拠点中 ${plan.candidates.length}拠点で相場確認済`
          : "公開日報に該当なし（個別確認モード）";
    }

    // Ensure valid selectedMarketId
    const validIds = plan.candidates.map((c) => c.marketId).concat(plan.unlistedMarkets.map((u) => u.marketId));
    if (!state.sourcing.selectedMarketId || !validIds.includes(state.sourcing.selectedMarketId)) {
      state.sourcing.selectedMarketId = plan.candidates.length > 0
        ? plan.candidates[0].marketId
        : (plan.unlistedMarkets[0] ? plan.unlistedMarkets[0].marketId : null);
    }

    clearNode(rankedList);
    if (plan.candidates.length === 0) {
      rankedList.appendChild(
        el("div", {
          className: "empty-state",
          textContent: `本日の5市場公開データには「${plan.fishQuery}」の掲載がありません。下の「個別確認枠」から現地仲買人宛ての在庫確認LINEを作成できます。`,
        })
      );
    } else {
      plan.candidates.forEach((c) => {
        const isSelected = state.sourcing.selectedMarketId === c.marketId;
        const rankLabel =
          c.rank === 1 ? "第1候補 おすすめ" : c.rank === 2 ? "第2候補 対抗" : `第${c.rank}候補`;
        const rankCls =
          "src-rank-badge" + (c.rank === 1 ? " rank-1" : c.rank === 2 ? " rank-2" : "");

        const reasonNodes = c.reasons.map((r) => el("li", { textContent: r }));

        const card = el(
          "article",
          {
            className:
              "src-candidate-card" +
              (c.rank === 1 ? " is-rank-1" : "") +
              (isSelected ? " is-selected" : ""),
            onClick: () => {
              state.sourcing.selectedMarketId = c.marketId;
              renderSourcingNavigator();
            },
          },
          [
            el("div", { className: "src-cand-top" }, [
              el("div", { className: "src-cand-title-wrap" }, [
                el("span", { className: rankCls, textContent: rankLabel }),
                el("strong", { className: "src-cand-market", textContent: c.marketName }),
                el("span", { className: "src-route-pill", textContent: c.routeBadge }),
              ]),
              el("span", { className: trendClass(c.supplyTrend), textContent: c.supplyLabel }),
            ]),
            el("div", { className: "src-cand-grid" }, [
              el("div", null, [
                el("span", { className: "src-metric-label", textContent: "対象魚・確認単価" }),
                el("span", { className: "src-metric-val tabular", textContent: `${c.fishName}｜${c.priceRange}` }),
                el("span", { className: "src-metric-sub tabular", textContent: `${c.sizeSpec}${c.perFishEstimate ? " ／ " + c.perFishEstimate : ""}` }),
              ]),
              el("div", null, [
                el("span", { className: "src-metric-label", textContent: "今回オーダーでの魚代目安" }),
                el("span", { className: "src-metric-val tabular", textContent: c.estimatedCostLabel }),
                c.budgetStatus !== "none"
                  ? el("span", { className: `src-budget-pill ${c.budgetStatus}`, textContent: c.budgetLabel })
                  : el("span", { className: "src-metric-sub", textContent: `リードタイム目安：${c.leadTime}` }),
              ]),
            ]),
            el("ul", { className: "src-reasons-list" }, reasonNodes),
            el("div", { className: "src-cand-foot" }, [
              el("span", { textContent: `基準日：${c.dataDate}（${c.sourceName || c.hubRole}）` }),
              el("span", {
                className: "src-select-cta",
                textContent: isSelected ? "✓ 下の手配メッセージに選択中" : "クリックしてこの拠点の手配文を作る →",
              }),
            ]),
          ]
        );
        rankedList.appendChild(card);
      });
    }

    const unlistedWrap = document.getElementById("srcUnlistedBlock");
    if (unlistedWrap) {
      clearNode(unlistedWrap);
      if (plan.unlistedMarkets.length > 0) {
        unlistedWrap.hidden = false;
        const btns = plan.unlistedMarkets.map((u) => {
          const isSel = state.sourcing.selectedMarketId === u.marketId;
          return el("button", {
            type: "button",
            className: "unlisted-port-btn" + (isSel ? " is-selected" : ""),
            textContent: `${u.shortName}に在庫確認LINEを作る`,
            onClick: () => {
              state.sourcing.selectedMarketId = u.marketId;
              renderSourcingNavigator();
            },
          });
        });
        unlistedWrap.appendChild(
          el("p", {
            className: "unlisted-title",
            textContent: `本日の公開日報に掲載がない拠点（${plan.unlistedMarkets.map((u) => u.shortName).join("・")}）`,
          })
        );
        unlistedWrap.appendChild(
          el("p", {
            className: "unlisted-desc",
            textContent:
              "※Web公開データに出ていないだけで、現地の仲買人が前浜で確保しているケースがあります。ボタンを押すと個別確認LINE文を作成できます。",
          })
        );
        unlistedWrap.appendChild(el("div", { className: "unlisted-pills" }, btns));
      } else {
        unlistedWrap.hidden = true;
      }
    }

    // Update Message Builder
    const selectedCand = plan.candidates.find((c) => c.marketId === state.sourcing.selectedMarketId);
    const selectedUnlisted = plan.unlistedMarkets.find((u) => u.marketId === state.sourcing.selectedMarketId);
    const portBadge = document.getElementById("srcSelectedPortBadge");
    const msgTitle = document.getElementById("srcMessageTitle");
    if (portBadge) {
      if (selectedCand) {
        portBadge.textContent = `第${selectedCand.rank}候補：${selectedCand.shortName} を選択中`;
      } else if (selectedUnlisted) {
        portBadge.textContent = `個別確認：${selectedUnlisted.shortName} を選択中`;
      } else {
        portBadge.textContent = "候補拠点を選択中";
      }
    }
    if (msgTitle) {
      msgTitle.textContent =
        state.sourcing.templateType === "internal_memo"
          ? "3. 社長・社内共有メモ（3候補まとめ）"
          : "3. 現地仲買・市場へそのまま送れる買い付け連絡文";
    }

    const msgOut = document.getElementById("srcMessageOutput");
    if (msgOut) {
      msgOut.value = buildSourcingMessage(plan, state.sourcing.selectedMarketId, state.sourcing.templateType);
    }
  }

  function initSourcingNavigator() {
    const bannerBtn = document.getElementById("btnJumpSourcingBanner");
    if (bannerBtn) {
      bannerBtn.addEventListener("click", () => {
        switchTab("panel-sourcing");
        renderSourcingNavigator();
        const panel = document.getElementById("panel-sourcing");
        if (panel) panel.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }

    const guideBtn = document.getElementById("btnToggleGuide");
    const guideBox = document.getElementById("sourcingGuideBox");
    if (guideBtn && guideBox) {
      guideBtn.addEventListener("click", () => {
        state.guideOpen = !state.guideOpen;
        guideBox.hidden = !state.guideOpen;
        guideBtn.setAttribute("aria-expanded", String(state.guideOpen));
        guideBtn.textContent = state.guideOpen ? "仕組みガイドを隠す" : "仕組みガイドを表示";
      });
    }

    const fishInp = document.getElementById("srcFishInput");
    if (fishInp) {
      fishInp.addEventListener("input", (e) => {
        state.sourcing.fishQuery = e.target.value;
        state.sourcing.selectedMarketId = null;
        state.sourcing.activePresetId = null;
        renderSourcingNavigator();
      });
    }

    const destGroup = document.getElementById("srcDestGroup");
    if (destGroup) {
      destGroup.querySelectorAll("[data-dest]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.sourcing.destRegion = btn.getAttribute("data-dest");
          state.sourcing.selectedMarketId = null;
          state.sourcing.activePresetId = null;
          renderSourcingNavigator();
        });
      });
    }

    const timingGroup = document.getElementById("srcTimingGroup");
    if (timingGroup) {
      timingGroup.querySelectorAll("[data-timing]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const mode = btn.getAttribute("data-timing");
          state.sourcing.timingMode = mode;
          state.sourcing.selectedMarketId = null;
          state.sourcing.activePresetId = null;
          if (state.sourcing.templateType !== "internal_memo") {
            state.sourcing.templateType = mode === "auction" ? "broker_auction" : "broker_immediate";
          }
          renderSourcingNavigator();
        });
      });
    }

    const qtyInp = document.getElementById("srcQtyInput");
    if (qtyInp) {
      qtyInp.addEventListener("input", (e) => {
        const parsed = Number(e.target.value);
        if (e.target.value.trim() !== "" && parsed > 0) {
          state.sourcing.qtyValue = Math.max(0.5, parsed);
        }
        state.sourcing.activePresetId = null;
        renderSourcingNavigator();
      });
      qtyInp.addEventListener("blur", (e) => {
        const parsed = Number(e.target.value);
        state.sourcing.qtyValue = parsed > 0 ? Math.max(0.5, parsed) : 1;
        e.target.value = String(state.sourcing.qtyValue);
        renderSourcingNavigator();
      });
    }

    const unitSel = document.getElementById("srcUnitSelect");
    if (unitSel) {
      unitSel.addEventListener("change", (e) => {
        state.sourcing.qtyUnit = e.target.value === "kg" ? "kg" : "tail";
        state.sourcing.activePresetId = null;
        renderSourcingNavigator();
      });
    }

    const weightSel = document.getElementById("srcWeightSelect");
    if (weightSel) {
      weightSel.addEventListener("change", (e) => {
        state.sourcing.avgWeightKg = Number(e.target.value) || 0.8;
        state.sourcing.activePresetId = null;
        renderSourcingNavigator();
      });
    }

    const maxInp = document.getElementById("srcMaxPriceInput");
    if (maxInp) {
      maxInp.addEventListener("input", (e) => {
        const raw = e.target.value.trim();
        state.sourcing.targetMaxPriceKg = raw && Number(raw) > 0 ? Number(raw) : null;
        state.sourcing.activePresetId = null;
        renderSourcingNavigator();
      });
      maxInp.addEventListener("blur", (e) => {
        e.target.value = state.sourcing.targetMaxPriceKg !== null ? String(state.sourcing.targetMaxPriceKg) : "";
      });
    }

    const memoInp = document.getElementById("srcCustomerMemo");
    if (memoInp) {
      memoInp.addEventListener("input", (e) => {
        state.sourcing.customerMemo = e.target.value;
        state.sourcing.activePresetId = null;
        renderSourcingNavigator();
      });
    }

    const tplGroup = document.getElementById("srcTemplateTabs");
    if (tplGroup) {
      tplGroup.querySelectorAll("[data-tpl]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.sourcing.templateType = btn.getAttribute("data-tpl");
          renderSourcingNavigator();
        });
      });
    }

    const copyBtn = document.getElementById("btnCopySourcingMsg");
    const msgOut = document.getElementById("srcMessageOutput");
    if (copyBtn && msgOut) {
      copyBtn.addEventListener("click", async () => {
        const txt = msgOut.value;
        try {
          await navigator.clipboard.writeText(txt);
          showToast("買い付け連絡文をコピーしました（LINE・メール・サイボウズに貼り付け可能）");
        } catch (_) {
          msgOut.select();
          document.execCommand("copy");
          showToast("買い付け連絡文をコピーしました");
        }
      });
    }
  }

  function renderAll() {
    renderHeaderAndBrief();
    renderSourcingNavigator();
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
  if (typeof document !== "undefined") {
    document.addEventListener("DOMContentLoaded", () => {
      initFontSwitcher();
      initTabs();
      initInteractions();
      initSourcingNavigator();
      initShareModal();
      if (state.data) {
        renderAll();
      }
      reloadLiveData(false);
    });
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      evaluateSourcingPlan,
      buildSourcingMessage,
      HUB_LOGISTICS_PROFILES,
      SOURCING_PRESETS,
      isCasePricedItem,
    };
  }
})();
