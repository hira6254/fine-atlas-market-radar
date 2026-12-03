#!/usr/bin/env python3
"""
ファインアトラス 5市場鮮魚市況レーダー 決定論検証ゲート（¥0・<0.2s）

検査項目:
1. data/market_data.json & data/history.json & data.js の構造・5市場完備・数値整合性
2. 公私隔離＆シークレット非露出＆Gate-5（占い語句ゼロ）検査
3. robots.txt / noindex 設定確認
4. index.html と app.js の DOM ID 配線整合性チェック
5. Node.js による app.js / data.js の構文検査（node が存在する場合）
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_MARKETS = ["tokyo", "fukuoka", "tsushima", "osaka", "kyoto"]

# 公私隔離・秘匿情報・Gate-5 禁止パターン
FORBIDDEN_PATTERNS = [
    r"Pine-A", r"Pine-B", r"TradingView", r"コツコツ手法", r"自動売買",
    r"vaultPepper", r"authKey", r"ENCv1:", r"\?key=AIza",
    r"ホロスコープ", r"占星術", r"四柱推命", r"タロット",
]


def fail(errors: list[str], msg: str) -> None:
    errors.append(msg)


def _has_balanced_parens(text: str) -> bool:
    pairs = {"(": ")", "（": "）", "[": "]", "［": "］"}
    closers = {v: k for k, v in pairs.items()}
    stack: list[str] = []
    for ch in text:
        if ch in pairs:
            # 同一種類の全角括弧の入れ子（例: （2立（8〜14入）基準））も表記崩れの元になるため禁止
            if ch == "（" and "（" in stack:
                return False
            stack.append(ch)
        elif ch in closers:
            if not stack or stack[-1] != closers[ch]:
                return False
            stack.pop()
    return len(stack) == 0


def main() -> int:
    errors: list[str] = []

    market_json_path = ROOT / "data" / "market_data.json"
    history_json_path = ROOT / "data" / "history.json"
    data_js_path = ROOT / "data.js"
    index_html_path = ROOT / "index.html"
    app_js_path = ROOT / "app.js"
    styles_css_path = ROOT / "styles.css"
    robots_path = ROOT / "robots.txt"

    for p in (market_json_path, history_json_path, data_js_path, index_html_path, app_js_path, styles_css_path, robots_path):
        if not p.exists():
            fail(errors, f"必須ファイルが存在しません: {p.relative_to(ROOT)}")

    if errors:
        for e in errors:
            print(f"[FAIL] {e}")
        return 1

    # 1. JSON 整合性
    try:
        data = json.loads(market_json_path.read_text(encoding="utf-8"))
    except Exception as exc:
        fail(errors, f"market_data.json のJSON解析失敗: {exc}")
        data = {}

    try:
        history = json.loads(history_json_path.read_text(encoding="utf-8"))
        if not isinstance(history, list) or len(history) < 1:
            fail(errors, "history.json が空または配列ではありません")
    except Exception as exc:
        fail(errors, f"history.json のJSON解析失敗: {exc}")

    markets = data.get("markets", [])
    market_ids = [m.get("id") for m in markets]
    for req_id in REQUIRED_MARKETS:
        if req_id not in market_ids:
            fail(errors, f"必須市場 '{req_id}' が market_data.json に含まれていません")

    for m in markets:
        mid = m.get("id", "unknown")
        if not m.get("items"):
            fail(errors, f"市場 '{mid}' の items が空です")
        if not m.get("sources"):
            fail(errors, f"市場 '{mid}' の sources が空です")
        if not m.get("dataDate"):
            fail(errors, f"市場 '{mid}' の dataDate が未設定です")
        for it in m.get("items", []):
            fish_lbl = it.get("fish", "unknown")
            lo, hi = it.get("priceLow"), it.get("priceHigh")
            if lo is not None and hi is not None and lo > hi:
                fail(errors, f"市場 '{mid}' の '{fish_lbl}' で priceLow({lo}) > priceHigh({hi})")
            size_spec = it.get("sizeSpec")
            if not isinstance(size_spec, str) or not size_spec.strip():
                fail(errors, f"市場 '{mid}' の '{fish_lbl}' に有効な sizeSpec がありません")
            p_range = str(it.get("priceRange") or "")
            if "円" not in p_range:
                fail(errors, f"市場 '{mid}' の '{fish_lbl}' の priceRange('{p_range}') に円表記がありません")
            if "perFishEstimate" not in it or not isinstance(it.get("perFishEstimate"), str):
                fail(errors, f"市場 '{mid}' の '{fish_lbl}' に文字列の perFishEstimate キーがありません")
            if "sizeBreakdown" not in it or not isinstance(it.get("sizeBreakdown"), list):
                fail(errors, f"市場 '{mid}' の '{fish_lbl}' にリスト型の sizeBreakdown キーがありません")
            for fld_name, fld_val in (("fish", fish_lbl), ("sizeSpec", size_spec), ("priceRange", p_range), ("perFishEstimate", it.get("perFishEstimate", ""))):
                if isinstance(fld_val, str) and not _has_balanced_parens(fld_val):
                    fail(errors, f"市場 '{mid}' の '{fish_lbl}' の {fld_name}('{fld_val}') に括弧不整合または入れ子括弧があります")
            for bd_row in it.get("sizeBreakdown") or []:
                for b_key in ("size", "price", "perUnit"):
                    b_val = str(bd_row.get(b_key) or "")
                    if b_val and not _has_balanced_parens(b_val):
                        fail(errors, f"市場 '{mid}' の '{fish_lbl}' の sizeBreakdown.{b_key}('{b_val}') に括弧不整合があります")

    summary = data.get("executiveSummary", {})
    if not summary.get("headline") or not summary.get("abundant"):
        fail(errors, "executiveSummary.headline または abundant が空です")
    for f_line in summary.get("fineAtlasFocus") or []:
        if not _has_balanced_parens(str(f_line)):
            fail(errors, f"executiveSummary.fineAtlasFocus('{f_line}') に括弧不整合があります")

    # 1-B. 重点7魚種スポットライト完備チェック
    spotlight = data.get("focusSpotlight", [])
    sp_by_id = {c.get("id"): c for c in spotlight if isinstance(c, dict)}
    for req_sp in ("amadai", "kinmedai", "anago", "nodoguro", "squid", "madai", "kue"):
        if req_sp not in sp_by_id:
            fail(errors, f"focusSpotlight に必須魚種 '{req_sp}' がありません")
    for core_sp in ("amadai", "kinmedai", "anago"):
        if sp_by_id.get(core_sp, {}).get("marketCount", 0) < 1:
            fail(errors, f"社長指定の重点魚種 '{core_sp}' の確認市場数が 0 です")
    for sp_card in spotlight:
        sp_id = sp_card.get("id", "unknown")
        for hit in sp_card.get("hits", []):
            h_mkt = hit.get("marketId", "unknown")
            if not isinstance(hit.get("sizeSpec"), str) or not hit["sizeSpec"].strip():
                fail(errors, f"focusSpotlight '{sp_id}' ({h_mkt}) の sizeSpec が空です")
            if "円" not in str(hit.get("priceRange") or ""):
                fail(errors, f"focusSpotlight '{sp_id}' ({h_mkt}) の priceRange('{hit.get('priceRange')}') に円表記がありません")
            if "perFishEstimate" not in hit or not isinstance(hit.get("sizeBreakdown"), list):
                fail(errors, f"focusSpotlight '{sp_id}' ({h_mkt}) に perFishEstimate / sizeBreakdown がありません")

    # 2. data.js 同期チェック
    data_js_text = data_js_path.read_text(encoding="utf-8")
    if "window.MARKET_RADAR_DATA =" not in data_js_text:
        fail(errors, "data.js に window.MARKET_RADAR_DATA 代入がありません")

    # 3. robots.txt & noindex チェック
    if "Disallow: /" not in robots_path.read_text(encoding="utf-8"):
        fail(errors, "robots.txt に Disallow: / がありません")
    html_text = index_html_path.read_text(encoding="utf-8")
    if "noindex" not in html_text.lower():
        fail(errors, "index.html に noindex メタタグがありません")

    # 4. DOM ID 配線整合性チェック（app.js の getElementById がすべて index.html に存在するか）
    app_js_text = app_js_path.read_text(encoding="utf-8")
    html_ids = set(re.findall(r'id=["\']([A-Za-z0-9_-]+)["\']', html_text))
    js_referenced_ids = set(re.findall(r'getElementById\(["\']([A-Za-z0-9_-]+)["\']\)', app_js_text))
    missing_ids = sorted(js_referenced_ids - html_ids)
    if missing_ids:
        fail(errors, f"app.js が参照する DOM ID が index.html にありません: {missing_ids}")

    # 5. 公私隔離・秘匿情報・Gate-5 スキャン
    scan_files = [
        market_json_path, history_json_path, data_js_path,
        index_html_path, app_js_path, styles_css_path,
    ]
    for sf in scan_files:
        txt = sf.read_text(encoding="utf-8")
        for pat in FORBIDDEN_PATTERNS:
            if re.search(pat, txt, re.IGNORECASE):
                fail(errors, f"禁止パターン '{pat}' を検出: {sf.relative_to(ROOT)}")

    # 6. JS 構文検査 ＆ 注文→買い付けナビ決定論テスト（Node.js がある場合）
    if shutil.which("node"):
        for js_file in (app_js_path, data_js_path):
            proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True)
            if proc.returncode != 0:
                fail(errors, f"JS構文エラー ({js_file.name}): {proc.stderr.strip()}")
        sourcing_test_path = ROOT / "scripts" / "test_sourcing_navi.mjs"
        if sourcing_test_path.exists():
            proc_test = subprocess.run(["node", str(sourcing_test_path)], capture_output=True, text=True)
            if proc_test.returncode != 0:
                fail(errors, f"買い付けナビ単体テスト失敗: {(proc_test.stderr or proc_test.stdout).strip()}")

    if errors:
        print(f"=== VALIDATION FAILED ({len(errors)} errors) ===")
        for e in errors:
            print(f"  [FAIL] {e}")
        return 1

    total_items = sum(len(m.get("items", [])) for m in markets)
    print(
        f"[PASS] validate_gate OK | markets={len(markets)} items={total_items} "
        f"history={len(data.get('history', []))} dom_ids={len(js_referenced_ids)}/{len(html_ids)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
