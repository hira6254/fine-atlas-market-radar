#!/usr/bin/env python3
"""
ファインアトラス｜5市場（東京豊洲・福岡長浜・対馬・大阪・京都）
リアルタイム鮮魚市況 自動取得＆JSON/JSビルドエンジン

- 外部依存ゼロ（HTML取得・解析はすべてPython標準ライブラリ）
- pypdf がインストールされている環境（GitHub Actions等）では
  福岡魚市場・長崎魚市・大阪府中央卸売市場の公式PDFも自動解析
- いずれかの市場サイトが一時休市・メンテ・通信障害でも、既存の確認済みデータを
  消さずに安全マージし、出典・基準日・ステータスを正直に記録する（推測埋めゼロ）
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import io
import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo

    JST = ZoneInfo("Asia/Tokyo")
except Exception:  # pragma: no cover
    JST = dt.timezone(dt.timedelta(hours=9))

try:
    from pypdf import PdfReader  # type: ignore
except ImportError:
    PdfReader = None


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
MARKET_DATA_PATH = DATA_DIR / "market_data.json"
HISTORY_PATH = DATA_DIR / "history.json"
DATA_JS_PATH = ROOT_DIR / "data.js"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

WEEKDAYS_JA = ["月", "火", "水", "木", "金", "土", "日"]

# ファインアトラス主力商材（甘鯛・金目鯛・穴子・のどぐろ・剣先イカ・真鯛・クエ）＋関西・対馬重点魚種キーワード
FINE_ATLAS_FOCUS_KEYWORDS = (
    "穴子", "アナゴ", "あなご", "活アナゴ", "活あなご",
    "甘鯛", "アマダイ", "白アマ", "赤アマ", "あまだい", "グジ", "ぐじ",
    "金目鯛", "キンメダイ", "本キンメ", "キンメ", "きんめだい", "金目",
    "のどぐろ", "ノドグロ", "アカムツ", "赤ムツ", "赤むつ",
    "イカ", "いか", "ヤリイカ", "白イカ", "剣先", "ケンサキ", "ケンイカ", "赤イカ", "ミズイカ", "アオリ", "スルメ",
    "真鯛", "マダイ", "〆タイ", "タイ", "たい",
    "クエ", "くえ", "アラ", "アコ", "キジハタ", "ハタ",
    "ブリ", "ぶり", "ワラサ", "ハマチ", "ツバス", "メジロ", "ヒラマサ", "ヒラス", "カンパチ", "ネリ",
    "サワラ", "さわら", "サゴシ",
    "アジ", "あじ", "サバ", "さば",
    "トラフグ", "フグ", "ふぐ",
    "ズワイ", "松葉ガニ", "舞鶴かに", "間人ガニ", "セコガニ", "セコ蟹", "コッペ",
    "ヨコワ", "対馬",
)

# 社長・営業向け 重点7魚種スポットライト定義（検索キーワード群と表示順）
FOCUS_SPOTLIGHT_DEFS = (
    {
        "id": "amadai",
        "name": "甘鯛（アマダイ）",
        "searchQuery": "甘鯛",
        "badge": "看板主力",
        "keywords": ("甘鯛", "アマダイ", "白アマ", "赤アマ", "あまだい", "グジ", "ぐじ"),
    },
    {
        "id": "kinmedai",
        "name": "金目鯛（キンメダイ）",
        "searchQuery": "金目鯛",
        "badge": "高級鮮魚",
        "keywords": ("金目鯛", "キンメダイ", "本キンメ", "キンメ", "きんめだい", "金目"),
    },
    {
        "id": "anago",
        "name": "穴子（アナゴ）",
        "searchQuery": "穴子",
        "badge": "看板主力",
        "keywords": ("穴子", "アナゴ", "あなご"),
    },
    {
        "id": "nodoguro",
        "name": "のどぐろ（アカムツ）",
        "searchQuery": "のどぐろ",
        "badge": "看板主力",
        "keywords": ("のどぐろ", "ノドグロ", "アカムツ", "赤ムツ", "赤むつ"),
    },
    {
        "id": "squid",
        "name": "剣先・ヤリ・アオリイカ",
        "searchQuery": "イカ",
        "badge": "看板主力",
        "keywords": ("剣先", "ケンサキ", "ケンイカ", "白イカ", "赤イカ", "ヤリイカ", "やりいか", "ミズイカ", "アオリ"),
    },
    {
        "id": "madai",
        "name": "真鯛（マダイ）",
        "searchQuery": "真鯛",
        "badge": "定番白身",
        "keywords": ("真鯛", "マダイ", "〆タイ", "天然マダイ", "タイ（", "たい"),
        "exactNames": ("タイ", "たい", "マダイ", "真鯛", "〆タイ"),
    },
    {
        "id": "kue",
        "name": "クエ（アラ）",
        "searchQuery": "クエ",
        "badge": "高級根魚",
        "keywords": ("クエ", "くえ", "アラ（クエ", "アラ("),
        "exactNames": ("アラ", "クエ"),
    },
)

# 舞鶴・丹後などの地方名を社長にも分かりやすく補記する辞書
LOCAL_FISH_GLOSSARY = {
    "エノミ鯛": "コロダイ（エノミ鯛）",
    "ツカヤ": "メジナ（ツカヤ）",
    "大力": "カンパチ幼魚（大力）",
    "秋イカ": "秋イカ（アオリイカ）",
    "白イカ": "白イカ（ケンサキイカ）",
    "ぐじ": "甘鯛（ぐじ）",
    "グジ": "甘鯛（グジ）",
}


def now_jst() -> dt.datetime:
    return dt.datetime.now(JST)


def format_jst_label(d: dt.datetime) -> str:
    wd = WEEKDAYS_JA[d.weekday()]
    return f"{d.year}年{d.month}月{d.day}日({wd}) {d.strftime('%H:%M')} JST"


def format_short_date_label(iso_date: str) -> str:
    try:
        d = dt.date.fromisoformat(iso_date)
        wd = WEEKDAYS_JA[d.weekday()]
        return f"{d.month}/{d.day}({wd})"
    except ValueError:
        return iso_date


def strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|td|th|dt|dd)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\u3000]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def normalize_digits(text: str) -> str:
    return text.translate(str.maketrans("０１２３４５６７８９．，－〜～ｋＫｔＴ", "0123456789.,-~~kKtT"))


def is_fine_atlas_focus(fish: str, origin: str = "", note: str = "") -> bool:
    blob = f"{fish} {origin} {note}"
    return any(kw in blob for kw in FINE_ATLAS_FOCUS_KEYWORDS)


def classify_fish_category(fish: str) -> str:
    f = fish
    if any(k in f for k in ("穴子", "アナゴ", "あなご")):
        return "穴子・底物"
    if any(k in f for k in ("アマダイ", "甘鯛", "白アマ", "赤アマ", "グジ", "ぐじ", "キンメ", "金目", "のどぐろ", "ノドグロ", "アカムツ", "赤ムツ", "赤むつ")):
        return "高級魚・主力"
    if any(k in f for k in ("マグロ", "まぐろ", "ヨコワ", "キハダ", "コシナガ", "キメジ", "メジ")):
        return "マグロ"
    if any(k in f for k in ("イカ", "いか", "タコ", "たこ")):
        return "イカ・タコ"
    if any(k in f for k in ("カニ", "かに", "蟹", "エビ", "海老", "えび")):
        return "カニ・甲殻類"
    if any(k in f for k in ("カキ", "牡蠣", "かき", "アワビ", "サザエ", "ハマグリ", "バイ貝", "ホタテ", "シジミ", "しじみ", "あさり")):
        return "貝類"
    if any(k in f for k in ("ブリ", "ぶり", "ワラサ", "ハマチ", "ツバス", "ヤズ", "メジロ", "ヒラス", "ヒラマサ", "カンパチ", "ネリ", "大力")):
        return "青物"
    if any(k in f for k in ("アジ", "あじ", "サバ", "さば", "イワシ", "いわし", "サンマ", "さんま")):
        return "青魚"
    if any(k in f for k in ("クエ", "アラ", "アコ", "ハタ", "アオナ", "カサゴ")):
        return "高級根魚"
    if any(k in f for k in ("タイ", "鯛", "たい", "ヒラメ", "平目", "カレイ", "かれい", "カマス", "太刀魚", "タチウオ")):
        return "白身・近海"
    if any(k in f for k in ("フグ", "ふぐ", "タラ", "たら", "白子", "アンコウ", "あんこう", "キンキ")):
        return "冬商材"
    if any(k in f for k in ("サワラ", "さわら", "サゴシ", "カツオ", "かつお")):
        return "旬魚・回遊"
    return "鮮魚"


def fetch_bytes(url: str, timeout: int = 18) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
            "Accept-Language": "ja,en;q=0.7",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read()


def decode_html_bytes(raw: bytes) -> str:
    for enc in ("utf-8", "cp932", "euc_jp", "shift_jis"):
        try:
            text = raw.decode(enc)
            if "charset=euc-jp" in text.lower() and enc != "euc_jp":
                continue
            if ("charset=shift_jis" in text.lower() or "charset=x-sjis" in text.lower()) and enc not in ("cp932", "shift_jis"):
                continue
            return text
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def fetch_text(url: str, timeout: int = 18) -> str:
    return decode_html_bytes(fetch_bytes(url, timeout=timeout))


def extract_pdf_text(raw_pdf: bytes) -> str:
    if PdfReader is None:
        return ""
    reader = PdfReader(io.BytesIO(raw_pdf))
    chunks = []
    for page in reader.pages:
        try:
            txt = page.extract_text(extraction_mode="layout") or ""
        except TypeError:
            txt = page.extract_text() or ""
        chunks.append(txt)
    return "\n".join(chunks)


# =============================================================================
# 1. 東京（豊洲市場）パーサー
# =============================================================================

def parse_quickfish_toyosu(raw_html: str) -> dict[str, Any]:
    """Quickfish豊洲場内トップの『東京都中央卸売市場日報 卸売予定数量（水産）』番付を抽出"""
    text = normalize_digits(strip_html(raw_html))
    date_match = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日[・\s]*豊洲市場", text)
    iso_date = None
    if date_match:
        y, m, d = int(date_match.group(1)), int(date_match.group(2)), int(date_match.group(3))
        iso_date = f"{y:04d}-{m:02d}-{d:02d}"
    else:
        short_match = re.search(r"今朝の豊洲入荷順位\s*(\d{1,2})/(\d{1,2})", text)
        if short_match:
            now = now_jst()
            m, d = int(short_match.group(1)), int(short_match.group(2))
            iso_date = f"{now.year:04d}-{m:02d}-{d:02d}"

    ranking: list[dict[str, Any]] = []
    pattern = re.compile(r"(横綱|大関|関脇|小結|前頭)\s+([^\s\d]+(?:・[^\s\d]+)?)\s+(\d+(?:\.\d+)?)\s*トン")
    for m_obj in pattern.finditer(text):
        rank, fish, tons_str = m_obj.group(1), m_obj.group(2).strip(), m_obj.group(3)
        if any(r["fish"] == fish for r in ranking):
            continue
        ranking.append({
            "rank": rank,
            "fish": fish,
            "tons": float(tons_str),
            "trend": "flat",
            "origin": "各地",
            "priceNote": "予定数量公表",
        })
    return {"date": iso_date, "ranking": ranking}


def parse_suikei_toyosu(raw_html: str) -> dict[str, Any]:
    """日刊水産経済新聞サイドバーの『豊洲市場概況 MM月DD日』を抽出"""
    m_date = re.search(r"豊洲市場概況\s*(\d{1,2})月(\d{1,2})日", normalize_digits(raw_html))
    iso_date = None
    if m_date:
        now = now_jst()
        month, day = int(m_date.group(1)), int(m_date.group(2))
        year = now.year if month <= now.month + 1 else now.year - 1
        iso_date = f"{year:04d}-{month:02d}-{day:02d}"

    # 概況テーブル近傍を切り出し
    idx = raw_html.find("豊洲市場概況")
    if idx == -1:
        return {"date": iso_date, "rows": []}
    chunk = raw_html[idx:idx + 12000]
    rows: list[dict[str, Any]] = []

    # <tr> 単位で魚種・矢印（upgreen/downred/keep）・相場コメントを抽出
    for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", chunk):
        tds = re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)
        if len(tds) < 3:
            continue
        fish = strip_html(tds[0]).strip()
        if not fish or fish == "魚種":
            continue
        qty_cell = tds[1].lower()
        price_cell_raw = tds[2]
        price_text = strip_html(price_cell_raw).strip()

        if "up" in qty_cell:
            qty_trend = "up"
        elif "down" in qty_cell:
            qty_trend = "down"
        else:
            qty_trend = "flat"

        price_cell_lower = price_cell_raw.lower()
        if "up" in price_cell_lower or "高" in price_text or "上伸" in price_text or "堅調" in price_text or "続伸" in price_text:
            price_dir = "up"
        elif "down" in price_cell_lower or "下落" in price_text or "反落" in price_text or "軟調" in price_text:
            price_dir = "down"
        else:
            price_dir = "flat"

        origin_match = re.search(r"([^\s、。]+産)", price_text)
        origin = origin_match.group(1) if origin_match else "各地"
        rows.append({
            "fish": fish,
            "qtyTrend": qty_trend,
            "priceDir": price_dir,
            "origin": origin,
            "comment": price_text,
        })
        if len(rows) >= 10:
            break

    # もしテーブルタグではなくプレーンテキスト形式の場合のフォールバック
    if not rows:
        plain = strip_html(chunk)
        for fish_name in ("マアジ", "マサバ", "マイワシ", "スルメイカ", "ブリ", "カツオ", "サンマ"):
            m_row = re.search(rf"{fish_name}\s+([^\n]+)", plain)
            if m_row:
                comment = m_row.group(1).strip()
                qty_trend = "up" if "upgreen" in comment else ("down" if "downred" in comment else "flat")
                clean_comment = re.sub(r"\b(upgreen|downred|keep)\b", "", comment).strip()
                origin_match = re.search(r"([^\s、。]+産)", clean_comment)
                rows.append({
                    "fish": fish_name,
                    "qtyTrend": qty_trend,
                    "priceDir": "flat",
                    "origin": origin_match.group(1) if origin_match else "各地",
                    "comment": clean_comment,
                })

    return {"date": iso_date, "rows": rows}


def parse_dancyu_toyosu(raw_html: str) -> list[dict[str, str]]:
    """豊洲市場ドットコム（dancyu）から本日出荷の旬魚ラインナップを最大8件抽出"""
    text = strip_html(raw_html)
    found: list[dict[str, str]] = []
    seen = set()
    pattern = re.compile(r"(\d{1,2}/\d{1,2})出荷[^「]*「([^」]{2,30})」\s*([^\n]{2,24}産)?")
    for m in pattern.finditer(text):
        ship_date, name, origin = m.group(1), m.group(2).strip(), (m.group(3) or "").strip()
        if any(skip in name for skip in ("海苔", "昆布", "すし酢", "削り節", "セット")):
            continue
        if name in seen:
            continue
        seen.add(name)
        found.append({"shipDate": ship_date, "name": name, "origin": origin or "全国"})
        if len(found) >= 8:
            break
    return found


def parse_dancyu_toyosu_focus(raw_html: str) -> dict[str, Any]:
    """豊洲市場ドットコム（dancyu）から主力高級魚（のどぐろ・穴子・金目鯛・甘鯛・真鯛）の仲卸出荷状況・出品数を抽出"""
    text = normalize_digits(strip_html(raw_html))
    counts: dict[str, int] = {}
    for label in ("のどぐろ", "穴子", "金目鯛", "甘鯛", "真鯛", "クエ"):
        m_cnt = re.search(rf"{label}[（(](\d+)[）)]", text)
        if m_cnt:
            counts[label] = int(m_cnt.group(1))

    shipments: list[dict[str, str]] = []
    for ln in text.splitlines():
        m_ship = re.search(r"(\d{1,2}/\d{1,2})出荷.*?「([^」]{2,30})」\s*([^\s※【]{2,20}産)?", ln)
        if m_ship:
            name = m_ship.group(2).strip()
            if any(k in name for k in ("穴子", "アナゴ", "金目", "キンメ", "甘鯛", "アマダイ", "のどぐろ", "ノドグロ", "真鯛", "クエ")):
                shipments.append({
                    "shipDate": m_ship.group(1),
                    "name": name,
                    "origin": (m_ship.group(3) or "全国").strip(),
                })
    return {"counts": counts, "shipments": shipments}


def parse_gdfreak_price_page(raw_html: str) -> dict[str, Any]:
    """GD Freak（東京都中央卸売市場日報／大阪市中央卸売市場 準拠）の日別卸値ページから日付・高値・中値・安値を抽出"""
    plain = normalize_digits(strip_html(raw_html))
    if "ここ2週間以上記載されておりません" in plain or "取引については、実績なし" in plain:
        return {"available": False, "date": None, "priceHigh": None, "priceMid": None, "priceLow": None, "note": ""}

    m_sent = re.search(
        r"(\d{4})年(\d{1,2})月(\d{1,2})日[（(][月火水木金土日][）)]の(?:東京・)?(?:豊洲市場|大阪・本場市場)における[^。]+?卸値は、([^。]+)。",
        plain,
    )
    if not m_sent:
        return {"available": False, "date": None, "priceHigh": None, "priceMid": None, "priceLow": None, "note": ""}

    y, mo, da = int(m_sent.group(1)), int(m_sent.group(2)), int(m_sent.group(3))
    iso_date = f"{y:04d}-{mo:02d}-{da:02d}"
    body = m_sent.group(4)

    def _pick(pattern: str) -> int | None:
        m = re.search(pattern, body)
        return int(m.group(1).replace(",", "")) if m else None

    hi = _pick(r"高値が(?:1キロ当たり)?([\d,]+)円")
    mid = _pick(r"中値が(?:1キロ当たり)?([\d,]+)円")
    lo = _pick(r"安値が(?:1キロ当たり)?([\d,]+)円")

    # 高値・安値のみ等の整合補正
    vals = [v for v in (hi, mid, lo) if v is not None and v > 0]
    if not vals:
        return {"available": False, "date": iso_date, "priceHigh": None, "priceMid": None, "priceLow": None, "note": ""}
    hi_v = max(vals)
    lo_v = min(vals)
    mid_v = mid if mid is not None else round((hi_v + lo_v) / 2)

    # 直後の週比較コメント（任意）
    after_text = plain[m_sent.end(): m_sent.end() + 240]
    m_next = re.search(r"(今週[^。]+。)", after_text)
    trend_note = m_next.group(1).strip() if m_next else ""

    return {
        "available": True,
        "date": iso_date,
        "priceHigh": hi_v,
        "priceMid": mid_v,
        "priceLow": lo_v,
        "note": trend_note,
    }


def parse_gdfreak_volume_page(raw_html: str) -> dict[str, Any]:
    """GD Freak の日別卸売販売量ページから日付・卸売数量(kg)・前週/前年比トレンドを抽出"""
    plain = normalize_digits(strip_html(raw_html))
    m_vol = re.search(
        r"(\d{4})年(\d{1,2})月(\d{1,2})日[（(][月火水木金土日][）)]の(?:東京・)?(?:豊洲市場|大阪・本場市場)における[^。]+?の卸売数量は([\d,]+)キロ。",
        plain,
    )
    if not m_vol:
        return {"available": False, "date": None, "kg": None, "supplyTrend": "stable", "supplyLabel": "安定", "note": ""}

    y, mo, da = int(m_vol.group(1)), int(m_vol.group(2)), int(m_vol.group(3))
    iso_date = f"{y:04d}-{mo:02d}-{da:02d}"
    kg_val = int(m_vol.group(4).replace(",", ""))

    after = plain[m_vol.end(): m_vol.end() + 260]
    m_comp = re.search(r"(今週[^。]+。(?:昨年[^。]+。)?)", after)
    comp_note = m_comp.group(1).strip() if m_comp else ""

    if "増加" in comp_note or ("多い" in comp_note and "少ない" not in comp_note):
        trend, label = "abundant", "入荷増↑"
    elif "減少" in comp_note or "少ない" in comp_note:
        trend, label = "tight", "やや少なめ↓"
    else:
        trend, label = "stable", "安定"

    return {
        "available": True,
        "date": iso_date,
        "kg": kg_val,
        "supplyTrend": trend,
        "supplyLabel": label,
        "note": comp_note,
    }


def parse_gdfreak_monthly_avg_page(raw_html: str) -> dict[str, Any]:
    """GD Freak の月別平均卸売価格ページから直近月の平均単価(円/kg)を抽出（日別価格非掲載時の参考用）"""
    plain = normalize_digits(strip_html(raw_html))
    m_avg = re.search(
        r"(\d{4})年(\d{1,2})月の(?:東京・)?(?:豊洲市場|大阪・本場市場)における[^。]+?平均卸価格は1キロ当たり([\d,]+)円。",
        plain,
    )
    if not m_avg:
        return {"available": False, "monthLabel": None, "avgPrice": None}
    return {
        "available": True,
        "monthLabel": f"{int(m_avg.group(1))}年{int(m_avg.group(2))}月",
        "avgPrice": int(m_avg.group(3).replace(",", "")),
    }


# =============================================================================
# 2. 対馬漁業無線局（福岡2便・1便・名古屋市況）＆ 福岡長浜公式CSVパーサー
# =============================================================================

def parse_nagahama_orosi_date(raw_csv: str) -> str | None:
    """福岡魚市場(0001)／福岡中央魚市場(0002) の OROSI_DATE.txt から最新営業日 YYYYMMDD を取得"""
    for ln in raw_csv.splitlines()[1:]:
        clean = ln.replace('"', "").strip()
        if not clean:
            continue
        cols = [c.strip() for c in clean.split(",")]
        if len(cols) >= 2 and re.match(r"^\d{8}$", cols[1]):
            return cols[1]
    return None


def parse_nagahama_orosi_csv(raw_csv: str, source_label: str = "福岡魚市場") -> dict[str, Any]:
    """福岡魚市場／福岡中央魚市場の卸売結果公式CSV（OROSI.txt）を解析"""
    iso_date: str | None = None
    rows: list[dict[str, Any]] = []
    for ln in raw_csv.splitlines()[1:]:
        clean = ln.replace('"', "").strip()
        if not clean:
            continue
        cols = [c.strip() for c in clean.split(",")]
        if len(cols) < 13:
            continue
        raw_date, fish = cols[0], cols[1]
        if not fish or fish in ("合計", "その他"):
            continue
        m_d = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})$", raw_date)
        if m_d and iso_date is None:
            iso_date = f"{int(m_d.group(1)):04d}-{int(m_d.group(2)):02d}-{int(m_d.group(3)):02d}"

        origins = [o for o in (cols[2], cols[3]) if o]

        def _fnum(idx: int) -> float:
            try:
                return float(cols[idx]) if idx < len(cols) and cols[idx] else 0.0
            except ValueError:
                return 0.0

        total_kg = _fnum(4)
        if total_kg <= 0:
            continue

        # せり(5..8)と相対(9..12)から有効な高値・中値・安値を取得
        price_highs: list[int] = []
        price_mids: list[int] = []
        price_lows: list[int] = []
        for qty_i, hi_i, mid_i, lo_i in ((5, 6, 7, 8), (9, 10, 11, 12)):
            if _fnum(qty_i) > 0:
                hi_v, mid_v, lo_v = int(round(_fnum(hi_i))), int(round(_fnum(mid_i))), int(round(_fnum(lo_i)))
                if hi_v > 0:
                    price_highs.append(hi_v)
                if mid_v > 0:
                    price_mids.append(mid_v)
                if lo_v > 0:
                    price_lows.append(lo_v)

        all_p = price_highs + price_mids + price_lows
        if not all_p:
            continue
        hi = max(all_p)
        lo = min(all_p)
        mid = round(sum(price_mids) / len(price_mids)) if price_mids else round((hi + lo) / 2)

        rows.append({
            "fish": fish,
            "origins": origins,
            "origin": "・".join(origins) if origins else "九州各地",
            "kg": round(total_kg, 1),
            "priceLow": lo,
            "priceMid": mid,
            "priceHigh": hi,
            "source": source_label,
        })
    return {"date": iso_date, "rows": rows}


def parse_reiwa_date(text: str) -> str | None:
    norm = normalize_digits(text)
    m = re.search(r"令和\s*(\d{1,2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", norm)
    if not m:
        return None
    year = 2018 + int(m.group(1))
    month, day = int(m.group(2)), int(m.group(3))
    return f"{year:04d}-{month:02d}-{day:02d}"


def parse_tsushima_radio(raw_html: str) -> dict[str, Any]:
    """対馬漁業無線局ブログから最新の『福岡魚市（2便）』および『名古屋市況』を抽出"""
    text = normalize_digits(strip_html(raw_html))
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    result: dict[str, Any] = {
        "fukuoka2Date": None,
        "fukuoka2Items": [],
        "nagoyaDate": None,
        "nagoyaItems": [],
    }

    # 最新の「福岡魚市（2便）」ブロックを抽出
    start_idx = None
    for i, ln in enumerate(lines):
        if "福岡魚市" in ln and ("2便" in ln or "(2便)" in ln or "（2便）" in ln):
            d = parse_reiwa_date(ln)
            if d:
                # サイドバーの「最近の記事」リスト行（末尾に (11/26) など）はスキップ
                if re.search(r"\(\d{1,2}/\d{1,2}\)\s*$", ln):
                    continue
                start_idx = i
                result["fukuoka2Date"] = d
                break

    if start_idx is not None:
        current_origin = "産地対馬外"
        current_fish = ""
        for ln in lines[start_idx + 1: start_idx + 120]:
            if "福岡魚市（サカナ 二便）" in ln or "コメント：" in ln or "トラックバック：" in ln:
                break
            if re.match(r"^(名古屋市況|福岡中央魚市|福岡魚市（1便）)", ln):
                break

            origin_m = re.search(r"「([^」]+)」", ln)
            if origin_m:
                current_origin = origin_m.group(1).strip()
                ln = ln.replace(origin_m.group(0), "").strip()
                if not ln:
                    continue

            # 例: "ヒラス5k以上 k 1000~ 500" / "アラ k 6000~ 2500" / "8k k 1230~ 1000"
            price_m = re.search(
                r"(.*?)\s*(?:k|箱)\s+(\d{3,5})\s*(?:~|-)\s*(?:(\d{3,5})\s*(?:~|-)\s*)?(\d{2,5})?",
                ln,
            )
            if price_m:
                label_part = price_m.group(1).strip()
                p1 = int(price_m.group(2))
                p2 = int(price_m.group(3)) if price_m.group(3) else None
                p3 = int(price_m.group(4)) if price_m.group(4) else None
                prices = [p for p in (p1, p2, p3) if p is not None and p >= 100]
                if not prices:
                    continue
                high_p, low_p = max(prices), min(prices)
                mid_p = p2 if p2 is not None else round((high_p + low_p) / 2)

                # 先頭の魚種名を継承（"8k" や "3~4k" など規格のみ行は直前魚種を継承）
                if re.match(r"^[\d\.\-~]+k|^[\d\.~]+入|^（", label_part) or not label_part:
                    fish_name = current_fish or label_part
                    grade = label_part
                else:
                    # 魚種名とサイズ表記を分離
                    m_split = re.match(r"^([^\d\s（(]+)(.*)$", label_part)
                    if m_split:
                        fish_name = m_split.group(1).strip()
                        grade = m_split.group(2).strip()
                        current_fish = fish_name
                    else:
                        fish_name = label_part
                        grade = ""
                        current_fish = fish_name

                unit = "円/箱" if "箱" in ln else "円/kg"
                if fish_name:
                    result["fukuoka2Items"].append({
                        "fish": fish_name,
                        "grade": grade,
                        "origin": current_origin,
                        "priceLow": low_p,
                        "priceMid": mid_p,
                        "priceHigh": high_p,
                        "unit": unit,
                    })
            else:
                # 魚種名だけの見出し行（例: "ヒラス" "本カツオ"）
                if len(ln) <= 12 and not any(ch.isdigit() for ch in ln):
                    current_fish = ln

    # 最新の「名古屋市況（中部水産）」も抽出（対馬のヤリイカ等確認用）
    for i, ln in enumerate(lines):
        if "名古屋市況" in ln and not re.search(r"\(\d{1,2}/\d{1,2}\)\s*$", ln):
            d = parse_reiwa_date(ln)
            if d:
                result["nagoyaDate"] = d
                for sub in lines[i: i + 25]:
                    if "コメント：" in sub or "福岡魚市" in sub:
                        break
                    for kw in ("ヤリイカ", "カマス", "サワラ", "メジ", "カツオ", "チダイ", "レンコ", "アマダイ", "アナゴ"):
                        if kw in sub:
                            result["nagoyaItems"].append(sub)
                break

    return result


# =============================================================================
# 3. 長崎魚市（鮮魚速報PDF）パーサー
# =============================================================================

def parse_nagasaki_pdf_text(text: str) -> dict[str, Any]:
    """長崎魚市『鮮魚速報』PDFのテキスト（3段組レイアウト／1行形式両対応）から合計数量・対馬小網物・主力魚相場を抽出"""
    norm = normalize_digits(text)
    d_match = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", norm)
    iso_date = None
    if d_match:
        iso_date = f"{int(d_match.group(1)):04d}-{int(d_match.group(2)):02d}-{int(d_match.group(3)):02d}"

    total_m = re.search(r"本日入荷量[\s\u3000]*合計[\s\u3000]*(\d+(?:\.\d+)?)\s*t", norm, re.IGNORECASE)
    total_tons = float(total_m.group(1)) if total_m else None

    tsushima_m = re.search(
        r"対馬[\s\u3000\n]*小網物[\s\u3000]*(\d+)隻[\s\u3000]*([\d,]+)箱[\s\u3000]*(\d+(?:\.\d+)?)t",
        norm,
        re.IGNORECASE,
    )
    tsushima_koami = None
    if tsushima_m:
        tsushima_koami = {
            "boats": int(tsushima_m.group(1)),
            "boxes": int(tsushima_m.group(2).replace(",", "")),
            "tons": float(tsushima_m.group(3)),
        }

    # 長崎魚市PDFの3段組（左：台物/活魚k単価、中：近海物箱値、右：底曳物箱値）を横断抽出
    # 長い名称を先に並べて部分一致ミスを防ぐ
    known_fish = [
        "サワラ・サゴシ", "ヨコワ・シビ", "ブリ・ヤズ", "本キンメ", "キンメダイ", "キンメ",
        "白アマ", "赤アマ", "アマダイ", "赤ムツ", "アカムツ", "ノドグロ",
        "アナゴ", "穴子", "ミズイカ", "赤イカ", "ヤリイカ", "ケンサキ",
        "クエ", "アカハタ", "アコ", "ヒラス", "ネリゴ", "ネリ", "タイ",
        "イセエビ", "赤カジキ", "赤カマス", "芝エビ", "イトヨリ", "本カツオ", "レンコ",
    ]
    # 行中のセグメント境界になり得る全魚種トークン（非重点魚も含めて右隣の列が混入するのを防ぐ）
    boundary_fish = sorted(
        set(known_fish + [
            "ヤズ", "ウチワエビ", "タマメ", "ユメカサゴ", "ホタ", "ヤイト", "オキアジ",
            "キントキ", "アジ", "シズ", "マト", "メツキ", "ワキヤハタ", "ホタルイカ",
            "イズカサゴ", "ローソク", "サバ", "ハガツオ", "モス",
        ]),
        key=len,
        reverse=True,
    )
    boundary_re = re.compile("|".join(re.escape(k) for k in boundary_fish))

    items: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for raw_ln in norm.splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith(("鮮魚速報", "近海物(", "魚種", "底曳船", "近海船", "旋網船", "本日入荷量")):
            continue
        matches = list(boundary_re.finditer(ln))
        if not matches:
            continue

        for idx, m_obj in enumerate(matches):
            kf = m_obj.group(0)
            if kf not in known_fish:
                continue
            seg_start = m_obj.end()
            seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(ln)
            seg = ln[seg_start:seg_end].strip()
            if not seg:
                continue

            # 規格表記（6~12入, 3~6段, 2~3k など）を先に分離
            grade = ""
            m_grade = re.match(r"^([\d\.~]+(?:入|段|k))\s+", seg, re.IGNORECASE)
            if m_grade:
                grade = m_grade.group(1)
                seg_body = seg[m_grade.end():].strip()
            else:
                seg_body = seg

            # パターンA（3段組レイアウト形式）: "<数量|少々> [本] [K] <高値> [中値] [安値]"
            # パターンB（旧1行テスト形式）: "<中値> <安値> <高値> <数量> K"
            has_k = bool(re.search(r"\bK\b|Ｋ", seg_body))
            m_layout = re.match(
                r"^(少々|[\d,]+)\s*(?:本\s*)?(K)?\s+([\d,]+)(?:\s+([\d,]+))?(?:\s+([\d,]+))?",
                seg_body,
            )
            m_legacy = re.match(
                r"^([\d,]+)\s+([\d,]+)(?:\s+([\d,]+))?\s+([\d,]+)\s*K\b",
                seg_body,
            )

            qty_str = ""
            price_vals: list[int] = []
            unit = "円/kg" if has_k else "円/箱"

            if m_legacy:
                # 旧単体テスト形式（最後が "180 K"）
                p_tokens = [m_legacy.group(1), m_legacy.group(2), m_legacy.group(3)]
                price_vals = [int(x.replace(",", "")) for x in p_tokens if x and int(x.replace(",", "")) >= 200]
                qty_str = f"{m_legacy.group(4)}kg"
                unit = "円/kg"
            elif m_layout:
                raw_qty = m_layout.group(1)
                k_flag = m_layout.group(2) is not None
                p_tokens = [m_layout.group(3), m_layout.group(4), m_layout.group(5)]
                price_vals = [int(x.replace(",", "")) for x in p_tokens if x and int(x.replace(",", "")) >= 200]
                if k_flag:
                    unit = "円/kg"
                    qty_str = "少々" if raw_qty == "少々" else f"{raw_qty}kg"
                else:
                    unit = "円/箱"
                    qty_str = "少々" if raw_qty == "少々" else f"{raw_qty}箱"

            if not price_vals:
                continue

            # 価格の妥当範囲（kg: 200〜40,000 / 箱: 500〜150,000）
            max_cap = 150000 if unit == "円/箱" else 40000
            price_vals = [v for v in price_vals if 200 <= v <= max_cap]
            if not price_vals:
                continue

            key = (kf, unit)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            items.append({
                "fish": kf,
                "grade": grade,
                "quantity": f"{qty_str}（{grade}）" if (qty_str and grade) else (qty_str or "入荷あり"),
                "priceLow": min(price_vals),
                "priceHigh": max(price_vals),
                "priceMid": sorted(price_vals)[len(price_vals) // 2],
                "unit": unit,
            })

    return {
        "date": iso_date,
        "totalTons": total_tons,
        "tsushimaKoami": tsushima_koami,
        "items": items,
    }


def parse_fukuuo_index(raw_html: str) -> dict[str, str | None]:
    """福岡魚市場の入荷状況報告書・市況速報一覧から最新PDFファイル名と日付を取得"""
    m = re.search(r"(\d{4}-\d{2}-\d{2}).*?(\d{8}_(?:nyuuka|shikyo)\.pdf)", raw_html, re.DOTALL)
    if not m:
        return {"date": None, "filename": None}
    return {"date": m.group(1), "filename": m.group(2)}


# =============================================================================
# 4. 大阪（大阪市メンテ検知＋うおいち本場卸＋大阪湾）パーサー
# =============================================================================

def parse_osaka_maintenance(raw_html: str) -> dict[str, Any]:
    """大阪市中央卸売市場 市況HPがメンテナンス停止中か自動判定"""
    text = strip_html(raw_html)
    is_maint = ("緊急メンテナンス" in text) or ("利用を一時停止" in text)
    return {
        "isMaintenance": is_maint,
        "status": "maintenance" if is_maint else "ok",
        "detail": (
            "大阪市中央卸売市場 市況HPは現在メンテ停止中（場内掲示のみ）→本場卸＆大阪湾速報で自動補完"
            if is_maint
            else "大阪市中央卸売市場 市況HPの正常稼働を確認"
        ),
    }


def parse_uoichi_products(raw_html: str) -> dict[str, Any]:
    """株式会社うおいち（大阪本場最大手卸）の商品情報ページから最新月・魚種概況・予想相場レンジを抽出"""
    text = normalize_digits(strip_html(raw_html))
    m_issue = re.search(r"商品情報\s*(\d{4})年(\d{1,2})月号", text)
    issue_label = f"{m_issue.group(1)}年{m_issue.group(2)}月号" if m_issue else "最新号"

    targets = [
        ("キンメダイ", "キンメダイ"),
        ("アマダイ", "アマダイ"),
        ("ケンイカ", "ケンイカ"),
        ("クエ", "クエ"),
        ("天然マダイ", "天然マダイ"),
        ("サワラ・サゴシ", "サワラ・サゴシ"),
        ("養殖トラフグ", "養殖トラフグ"),
        ("マサバ・ゴマサバ", "サバ"),
        ("レンコダイ", "レンコダイ"),
        ("ズワイガニ・毛ガニ", "ズワイガニ・毛ガニ"),
        ("カキ", "カキ"),
        ("天然ブリ", "天然ブリ"),
        ("天然ツバス・ハマチ", "天然ツバス・ハマチ"),
        ("タラ", "タラ"),
        ("タラ白子", "タラ白子"),
        ("アンコウ", "アンコウ"),
        ("ハゲ類", "ハゲ類"),
        ("ヨコワ", "ヨコワ"),
        ("アジ", "アジ"),
        ("イワシ", "イワシ"),
    ]
    sections: list[dict[str, Any]] = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    for display_name, heading in targets:
        for i, ln in enumerate(lines):
            if ln == heading and i + 2 < len(lines) and lines[i + 1] == "鮮魚":
                # 次の見出し（次行が "鮮魚" / "塩干" 等）までのブロックを切り出す
                end_i = min(len(lines), i + 45)
                for j in range(i + 3, end_i):
                    if j + 1 < len(lines) and lines[j + 1] in ("鮮魚", "塩干", "冷凍", "加工"):
                        end_i = j
                        break
                block_lines = lines[i + 2: end_i]
                full_block = "\n".join(block_lines)
                body = re.split(r"[\[［]\s*\d{1,2}\s*月予想相場", " ".join(block_lines))[0].strip()
                if not body:
                    continue

                # 予想相場レンジをブロック内の予想相場テーブルから抽出（サイズ表記 500~300g 等は除外）
                unit = "円/kg"
                price_nums: list[int] = []
                m_table_start = re.search(r"[\[［]\s*\d{1,2}\s*月予想相場", full_block)
                if m_table_start:
                    table_part = full_block[m_table_start.start():]
                    table_header = table_part[:160]
                    if re.search(r"円\s*/\s*(?:ｹｰｽ|ケース|箱)", table_header):
                        unit = "円/ケース"
                    else:
                        unit = "円/kg"
                    for m_rng in re.finditer(
                        r"([\d,]{3,6})\s*~\s*([\d,]{3,6})(?!\s*(?:g|kg|㎏|尾|入|枚|cm|㎝|本))",
                        table_part,
                        re.IGNORECASE,
                    ):
                        v1 = int(m_rng.group(1).replace(",", ""))
                        v2 = int(m_rng.group(2).replace(",", ""))
                        # グラム規格の直前・直後ではない妥当な相場値のみ採用
                        ctx_after = table_part[m_rng.end(): m_rng.end() + 8]
                        if re.match(r"^\s*(?:/|g|kg|㎏|尾|入)", ctx_after, re.IGNORECASE):
                            continue
                        if 400 <= v1 <= 60000 and 400 <= v2 <= 60000:
                            price_nums.extend([v1, v2])
                    for m_cen in re.finditer(r"([\d,]{4,6})\s*中心", table_part):
                        vc = int(m_cen.group(1).replace(",", ""))
                        if 400 <= vc <= 60000:
                            price_nums.append(vc)

                price_low = min(price_nums) if price_nums else None
                price_high = max(price_nums) if price_nums else None

                # 需給トレンド判定
                if any(k in body for k in ("昨年より多め", "多めで推移", "順調な入荷", "安定しています", "安定しており")):
                    trend, label = "abundant", "安定・多め"
                elif any(k in body for k in ("1/2", "斃死", "非常に厳しい", "水揚げが少なく", "少なめで推移", "減少傾向")):
                    trend, label = "tight", "少なめ・強含み"
                else:
                    trend, label = "stable", "例年並み"

                sections.append({
                    "fish": display_name,
                    "summary": body[:170] + ("…" if len(body) > 170 else ""),
                    "supplyTrend": trend,
                    "supplyLabel": label,
                    "priceLow": price_low,
                    "priceHigh": price_high,
                    "unit": unit,
                })
                break

    return {"issue": issue_label, "sections": sections}


# =============================================================================
# 5. 京都（舞鶴港直結生魚速報＋京都府漁協＋魚ポチ）パーサー
# =============================================================================

def parse_maizuru_blog_index(raw_html: str) -> dict[str, str | None]:
    """舞鶴旬工房ブログ一覧から最新の『MM月DD日生魚入荷状況』URLと日付を取得"""
    m = re.search(
        r'href=["\'](https?://bellmart-iida\.com/blog/\d+|/blog/\d+)["\'][^>]*>[^<]*?(\d{1,2})月(\d{1,2})日生魚入荷状況',
        normalize_digits(raw_html),
        re.DOTALL,
    )
    if not m:
        # 記事ブロック構造が異なる場合の別パターン
        m2 = re.search(r"(\d{1,2})月(\d{1,2})日生魚入荷状況.*?href=[\"'](https?://bellmart-iida\.com/blog/\d+|/blog/\d+)[\"']", normalize_digits(raw_html), re.DOTALL)
        if not m2:
            return {"url": None, "date": None}
        month, day, href = int(m2.group(1)), int(m2.group(2)), m2.group(3)
    else:
        href, month, day = m.group(1), int(m.group(2)), int(m.group(3))

    if href.startswith("/"):
        href = "https://bellmart-iida.com" + href
    now = now_jst()
    year = now.year if month <= now.month + 1 else now.year - 1
    return {"url": href, "date": f"{year:04d}-{month:02d}-{day:02d}"}


def parse_maizuru_post(raw_html: str) -> dict[str, Any]:
    """舞鶴旬工房の個別記事から日付と本日の舞鶴入荷魚リストを抽出"""
    text = normalize_digits(strip_html(raw_html))
    m_date = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", text)
    iso_date = (
        f"{int(m_date.group(1)):04d}-{int(m_date.group(2)):02d}-{int(m_date.group(3)):02d}"
        if m_date
        else None
    )
    m_body = re.search(r"今日は、([^\n]+?)(?:入荷しました|入荷しています|ありません)", text)
    if not m_body:
        return {"date": iso_date, "fishList": [], "rawLine": ""}

    raw_line = m_body.group(0).strip()
    if "日本海からの生魚の入荷はありません" in raw_line:
        return {"date": iso_date, "fishList": [], "rawLine": raw_line, "stormNotice": True}

    # 「・」や「は」「、」で魚種リストを分解
    cleaned = m_body.group(1)
    cleaned = re.sub(r"その他[^は]*は", "・", cleaned)
    cleaned = re.sub(r"春日店は", "・", cleaned)
    parts = [p.strip(" ・、。") for p in re.split(r"[・、\s]+", cleaned) if p.strip(" ・、。")]
    fish_list: list[str] = []
    for p in parts:
        if len(p) < 2 or any(ng in p for ng in ("どうぞ", "お越し", "お待ち", "魚屋の")):
            continue
        for local_k, standard_v in LOCAL_FISH_GLOSSARY.items():
            if local_k in p:
                p = p.replace(local_k, standard_v)
        if p not in fish_list:
            fish_list.append(p)
    return {"date": iso_date, "fishList": fish_list, "rawLine": raw_line, "stormNotice": False}


def parse_kyoto_gyokyo_news(raw_html: str) -> str | None:
    """京都府漁業協同組合の新着から最新『漁模様（MM月DD日）』日付を抽出"""
    norm = normalize_digits(strip_html(raw_html))
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日[\s\n]*未分類[\s\n]*漁模様[（(](\d{1,2})月(\d{1,2})日[）)]", norm)
    if m:
        y = int(m.group(1))
        return f"{y:04d}-{int(m.group(4)):02d}-{int(m.group(5)):02d}"
    return None


def parse_uopochi_kyoto_pick(raw_html: str) -> list[str]:
    """魚ポチトップから京都・舞鶴や旬のおすすめ鮮魚を抽出"""
    text = strip_html(raw_html)
    picks = []
    for m in re.finditer(r"【([^】]+)】([^\n]{2,30})", text):
        area, item = m.group(1).strip(), m.group(2).strip()
        if any(k in area for k in ("京都", "舞鶴", "対馬", "長崎", "大阪", "福岡", "兵庫", "鳥取", "北海道", "徳島")):
            entry = f"【{area}】{item}"
            if entry not in picks:
                picks.append(entry)
    return picks[:10]


# =============================================================================
# 統合・重点7魚種スポットライト・エグゼクティブサマリー・履歴保存
# =============================================================================

def ensure_source(market: dict[str, Any], name: str, url: str, status: str, ts: str) -> None:
    sources = market.setdefault("sources", [])
    for s in sources:
        if s.get("url") == url or s.get("name") == name:
            s["status"] = status
            s["checkedAt"] = ts
            return
    sources.append({
        "name": name,
        "url": url,
        "status": status,
        "checkedAt": ts,
    })


def match_spotlight_item(item: dict[str, Any], sp_def: dict[str, Any]) -> bool:
    fish = str(item.get("fish") or "").strip()
    if not fish:
        return False
    sp_id = sp_def["id"]
    if sp_id == "madai":
        if any(ex in fish for ex in ("甘鯛", "アマダイ", "金目", "キンメ", "連子", "レンコ", "イシダイ", "イシガキ", "コショウ", "コロダイ", "チダイ", "エノミ")):
            return False
        exact = sp_def.get("exactNames", ())
        if fish in exact:
            return True
        return any(kw in fish for kw in ("真鯛", "マダイ", "〆タイ", "天然マダイ", "タイ（"))
    if sp_id == "kue":
        exact = sp_def.get("exactNames", ())
        if fish in exact:
            return True
        return any(kw in fish for kw in ("クエ", "くえ", "アラ（クエ", "アラ("))
    return any(kw in fish for kw in sp_def.get("keywords", ()))


def build_focus_spotlight(markets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """社長・営業向け 重点7魚種（甘鯛・金目鯛・穴子・のどぐろ・イカ・真鯛・クエ）の5市場横断サマリーを生成"""
    cards: list[dict[str, Any]] = []
    for sp_def in FOCUS_SPOTLIGHT_DEFS:
        market_hits: list[dict[str, Any]] = []
        for m in markets:
            matched = [it for it in m.get("items", []) if match_spotlight_item(it, sp_def)]
            if not matched:
                continue
            # 価格レンジが数値で入っている項目を優先（同条件は市場内の優先順を維持）
            matched.sort(key=lambda x: x.get("priceHigh") is None)
            top = matched[0]
            market_hits.append({
                "marketId": m["id"],
                "marketName": m["shortName"],
                "fish": top["fish"],
                "quantity": top.get("quantity") or "入荷あり",
                "priceRange": top.get("priceRange") or "—",
                "origin": top.get("origin") or "各地",
                "dataDate": top.get("dataDate") or m.get("dataDate") or "",
                "supplyTrend": top.get("supplyTrend") or "stable",
                "supplyLabel": top.get("supplyLabel") or "確認済",
            })

        cards.append({
            "id": sp_def["id"],
            "name": sp_def["name"],
            "searchQuery": sp_def["searchQuery"],
            "badge": sp_def["badge"],
            "marketCount": len(market_hits),
            "hits": market_hits,
        })
    return cards


def synthesize_executive_summary(
    markets: list[dict[str, Any]],
    spotlight: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """最新の5市場データから社長向けトップ要約を自動再構成"""
    abundant_lines: list[str] = []
    tight_lines: list[str] = []
    focus_lines: list[str] = []

    by_id = {m["id"]: m for m in markets}
    sp_list = spotlight if spotlight is not None else build_focus_spotlight(markets)
    sp_by_id = {c["id"]: c for c in sp_list}

    # 豊洲
    tokyo = by_id.get("tokyo")
    if tokyo:
        if tokyo.get("volumeRanking"):
            top3 = "・".join(f"{r['fish']}（{r['tons']}t）" for r in tokyo["volumeRanking"][:3])
            abundant_lines.append(f"東京・豊洲：予定数量上位は{top3}。青魚・ブリ中心に動く")
        tight_tokyo = [
            it["fish"] for it in tokyo.get("items", [])
            if it.get("supplyTrend") == "tight"
            and not any(k in it["fish"] for k in ("アマダイ", "キンメ", "アナゴ", "ヤリイカ", "マダイ"))
        ]
        if tight_tokyo:
            tight_lines.append(f"東京・豊洲：{'・'.join(tight_tokyo[:2])}が入荷減（品目差あり）")

    # 対馬・福岡
    tsushima = by_id.get("tsushima")
    fukuoka = by_id.get("fukuoka")
    if tsushima and fukuoka:
        ab_ts = [it["fish"] for it in tsushima.get("items", []) if it.get("supplyTrend") == "abundant"][:4]
        if ab_ts:
            abundant_lines.append(f"対馬・福岡：{'・'.join(ab_ts)}が連日まとまって出荷中")

    # 大阪
    osaka = by_id.get("osaka")
    if osaka:
        ab_os = [it["fish"] for it in osaka.get("items", []) if it.get("supplyTrend") == "abundant"][:3]
        if ab_os:
            abundant_lines.append(f"大阪本場・大阪湾：{'・'.join(ab_os)}が豊富・狙い目")
        tight_os = [it["fish"] for it in osaka.get("items", []) if it.get("supplyTrend") == "tight"][:3]
        if tight_os:
            tight_lines.append(f"大阪本場：{'・'.join(tight_os)}は少なめ〜強含み")
        if osaka.get("status") == "fallback":
            tight_lines.append("大阪市中央卸売市場（本場・東部）：市公式HPメンテ停止中のため本場卸（うおいち）＆大阪湾速報で自動補完中")

    # 京都
    kyoto = by_id.get("kyoto")
    if kyoto:
        ab_ky = [it["fish"] for it in kyoto.get("items", []) if it.get("supplyTrend") == "abundant"][:3]
        if ab_ky:
            abundant_lines.append(f"京都・舞鶴：{'・'.join(ab_ky)}が旬・産地イチオシ")

    # ★ ファインアトラス主力関連（甘鯛・金目鯛・穴子・のどぐろ・イカ・真鯛・クエを最優先表示）
    for sp_id, prefix in (
        ("amadai", "甘鯛"),
        ("kinmedai", "金目鯛"),
        ("anago", "穴子"),
        ("nodoguro", "のどぐろ"),
    ):
        card = sp_by_id.get(sp_id)
        if card and card["hits"]:
            parts = []
            for h in card["hits"][:3]:
                short_qty = re.sub(r"（[^）]*）", "", str(h["quantity"] or "")).strip()
                short_price = re.sub(r"（[^）]*）", "", str(h["priceRange"] or "")).strip()
                detail_bits = [b for b in (short_qty, short_price if short_price and short_price != "—" else "") if b]
                parts.append(f"{h['marketName']}（{'・'.join(detail_bits)}）")
            focus_lines.append(f"{prefix}：{' ／ '.join(parts)}")

    # 枠に余裕があればイカ・クエ・真鯛も1行要約で添える
    extra_parts = []
    for sp_id, label in (("squid", "剣先・ヤリイカ"), ("kue", "クエ"), ("madai", "真鯛")):
        card = sp_by_id.get(sp_id)
        if card and card["hits"]:
            mkts = "・".join(h["marketName"] for h in card["hits"][:3])
            extra_parts.append(f"{label}（{mkts}）")
    if extra_parts:
        focus_lines.append(f"主力その他：{' ／ '.join(extra_parts)}を5市場で確認中")

    headline_bits: list[str] = []
    if tokyo and tokyo.get("volumeRanking"):
        top1 = tokyo["volumeRanking"][0]
        headline_bits.append(f"豊洲トップは{top1['fish']}（{top1['tons']}t）")

    core_ready = [
        label for sp_id, label in (("amadai", "甘鯛"), ("kinmedai", "金目鯛"), ("anago", "穴子"), ("nodoguro", "のどぐろ"))
        if sp_by_id.get(sp_id, {}).get("hits")
    ]
    if core_ready:
        headline_bits.append(f"主力高級魚（{'・'.join(core_ready)}）も各市場の公式実績を自動集約中")
    headline_bits.append("対馬・福岡の青物＆底物、大阪のキンメ・アマダイ・サワラ、京都舞鶴の天然ブリ・カニが主役。")
    headline = "。".join(headline_bits).replace("。。", "。")

    return {
        "headline": headline,
        "abundant": abundant_lines[:4],
        "tightOrHigh": tight_lines[:4],
        "fineAtlasFocus": focus_lines[:5],
    }


def _fetch_gdfreak_toyosu_focus(
    prev_items: list[dict[str, Any]],
    fetch_log: list[dict[str, str]],
    ts: str,
) -> list[dict[str, Any]]:
    """東京都中央卸売市場日報準拠（GD Freak）から豊洲の甘鯛・金目鯛・活穴子・真鯛・ヤリイカを取得"""
    specs = [
        {
            "fish": "アマダイ（甘鯛）",
            "origin": "各地（国内・海外込）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100180/2",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100180/3",
            "monthlyUrl": None,
        },
        {
            "fish": "キンメダイ（金目鯛）",
            "origin": "国産（静岡・千葉・高知他）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100170/1",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100170/2",
            "monthlyUrl": None,
        },
        {
            "fish": "活アナゴ（穴子）",
            "origin": "各地（対馬・国内・海外込）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100620/1",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100620/2",
            "monthlyUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100620/3",
        },
        {
            "fish": "マダイ（真鯛）",
            "origin": "国産各地",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100160/2",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100160/3",
            "monthlyUrl": None,
        },
        {
            "fish": "ヤリイカ",
            "origin": "国産各地",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100310/1",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100310/2",
            "monthlyUrl": None,
        },
    ]

    prev_map = {it["fish"]: it for it in prev_items}
    results: list[dict[str, Any]] = []
    ok_names: list[str] = []
    latest_date = ""

    for sp in specs:
        try:
            vol_res = parse_gdfreak_volume_page(fetch_text(sp["volUrl"], timeout=12))
            price_res = parse_gdfreak_price_page(fetch_text(sp["priceUrl"], timeout=12))
            monthly_res = (
                parse_gdfreak_monthly_avg_page(fetch_text(sp["monthlyUrl"], timeout=12))
                if (not price_res["available"] and sp["monthlyUrl"])
                else {"available": False, "monthLabel": None, "avgPrice": None}
            )

            if not vol_res["available"] and not price_res["available"]:
                if sp["fish"] in prev_map:
                    results.append(prev_map[sp["fish"]])
                continue

            d_str = vol_res["date"] or price_res["date"] or ""
            if d_str > latest_date:
                latest_date = d_str
            qty_str = f"{vol_res['kg']:,}kg（卸売実績）" if vol_res["available"] and vol_res["kg"] is not None else "豊洲日報実績"

            if price_res["available"]:
                lo, mid, hi = price_res["priceLow"], price_res["priceMid"], price_res["priceHigh"]
                price_range = f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg"
                mid_note = f"（中値{mid:,}円/kg）" if mid and lo != hi else ""
                note_parts = [f"豊洲市場日報実績{mid_note}。"]
                if price_res["note"]:
                    note_parts.append(price_res["note"])
                elif vol_res["note"]:
                    note_parts.append(vol_res["note"])
            elif monthly_res["available"]:
                lo = mid = hi = None
                price_range = f"月報平均 {monthly_res['avgPrice']:,}円/kg（{monthly_res['monthLabel']}）"
                note_parts = [
                    "豊洲日報は相対単価非掲載のため直近月報平均を参考表示（数量は日別実測）。",
                    vol_res["note"],
                ]
            else:
                lo = mid = hi = None
                price_range = "日報単価非掲載（数量のみ公表）"
                note_parts = [vol_res["note"] or "豊洲市場日報で卸売数量を確認。"]

            results.append({
                "fish": sp["fish"],
                "category": classify_fish_category(sp["fish"]),
                "origin": sp["origin"],
                "quantity": qty_str,
                "priceRange": price_range,
                "priceLow": lo,
                "priceMid": mid,
                "priceHigh": hi,
                "unit": "円/kg",
                "supplyTrend": vol_res["supplyTrend"],
                "supplyLabel": vol_res["supplyLabel"],
                "isFineAtlasFocus": True,
                "note": " ".join(p for p in note_parts if p).strip(),
                "dataDate": d_str or "最新",
                "sourceName": "東京都中央卸売市場日報（豊洲・日別実績）",
            })
            ok_names.append(sp["fish"].split("（")[0])
        except Exception:
            if sp["fish"] in prev_map:
                results.append(prev_map[sp["fish"]])

    if ok_names:
        fetch_log.append({
            "market": "tokyo",
            "source": "東京都中央卸売市場日報（豊洲・主力高級魚日別実績）",
            "status": "ok",
            "detail": f"{latest_date or '最新'} {len(ok_names)}品目（{'・'.join(ok_names)}）の卸売数量・kg相場を取得",
            "timestamp": ts,
        })
    else:
        fetch_log.append({
            "market": "tokyo",
            "source": "東京都中央卸売市場日報（豊洲・主力高級魚日別実績）",
            "status": "cached",
            "detail": "取得スキップ→前回確認データを保持",
            "timestamp": ts,
        })
    return results


def update_tokyo(market: dict[str, Any], fetch_log: list[dict[str, str]], ts: str) -> None:
    """東京（豊洲市場）のライブ取得と安全マージ"""
    prev_items = list(market.get("items", []))
    qf_data = None
    try:
        qf_html = fetch_text("https://quickfishsystem.com/")
        qf_data = parse_quickfish_toyosu(qf_html)
        if qf_data["ranking"]:
            market["volumeRanking"] = qf_data["ranking"]
            market["topFish"] = [f"{r['fish']} {r['tons']}t" for r in qf_data["ranking"][:3]]
            if qf_data["date"]:
                market["dataDate"] = qf_data["date"]
            fetch_log.append({
                "market": "tokyo",
                "source": "Quickfish豊洲入荷番付（都日報準拠）",
                "status": "ok",
                "detail": f"{qf_data['date'] or '最新'} 予定数量トップ{len(qf_data['ranking'])}取得（1位:{qf_data['ranking'][0]['fish']} {qf_data['ranking'][0]['tons']}t）",
                "timestamp": ts,
            })
        else:
            fetch_log.append({
                "market": "tokyo",
                "source": "Quickfish豊洲入荷番付（都日報準拠）",
                "status": "cached",
                "detail": "休市日または表記変更のため前回確認データを保持",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "tokyo",
            "source": "Quickfish豊洲入荷番付（都日報準拠）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    # 1-B) 東京都中央卸売市場日報（豊洲）甘鯛・金目鯛・活穴子・真鯛・ヤリイカ日別実績
    focus_items = _fetch_gdfreak_toyosu_focus(prev_items, fetch_log, ts)
    if focus_items:
        ensure_source(
            market,
            "豊洲市場 品目別日次市況（都市場日報準拠／GD Freak）",
            "https://jp.gdfreak.com/meta/jp/sakana.html",
            "ok",
            ts,
        )

    # 1-C) 豊洲市場ドットコム（dancyu）仲卸ののどぐろ・対馬産穴子などの出荷確認
    dancyu_extra: list[dict[str, Any]] = []
    try:
        dc_html = fetch_text("https://www.dancyu.com/user/collection/1015", timeout=14)
        dc_focus = parse_dancyu_toyosu_focus(dc_html)
        nodo_cnt = dc_focus["counts"].get("のどぐろ", 0)
        anago_ships = [s for s in dc_focus["shipments"] if "穴子" in s["name"]]
        if nodo_cnt > 0:
            dancyu_extra.append({
                "fish": "のどぐろ（アカムツ・豊洲仲卸）",
                "category": "高級魚・主力",
                "origin": "日本海・長崎・島根他",
                "quantity": f"仲卸出品 {nodo_cnt}件流通中",
                "priceRange": "豊洲仲卸 時価出荷中",
                "priceLow": None,
                "priceMid": None,
                "priceHigh": None,
                "unit": "",
                "supplyTrend": "stable",
                "supplyLabel": "仲卸流通中",
                "isFineAtlasFocus": True,
                "note": f"豊洲市場ドットコム仲卸売場でのどぐろ関連{nodo_cnt}件の流通を確認（市場日報非集計品目の補完）。",
                "dataDate": now_jst().date().isoformat(),
                "sourceName": "豊洲市場ドットコム（仲卸売場）",
            })
        if anago_ships:
            # 活アナゴのnoteに対馬産仲卸出荷の事実を追記
            for fi in focus_items:
                if "アナゴ" in fi["fish"]:
                    ship0 = anago_ships[0]
                    fi["note"] = f"{fi['note']} 豊洲仲卸でも{ship0['origin']}「{ship0['name']}」（{ship0['shipDate']}出荷）流通確認。".strip()
                    break
        fetch_log.append({
            "market": "tokyo",
            "source": "豊洲市場ドットコム（仲卸主力魚チェック）",
            "status": "ok",
            "detail": f"仲卸流通確認（のどぐろ{nodo_cnt}件・金目鯛{dc_focus['counts'].get('金目鯛', 0)}件・穴子{dc_focus['counts'].get('穴子', 0)}件）",
            "timestamp": ts,
        })
    except Exception as exc:
        fetch_log.append({
            "market": "tokyo",
            "source": "豊洲市場ドットコム（仲卸主力魚チェック）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）",
            "timestamp": ts,
        })

    # 2) 日刊水産経済新聞 豊洲市場概況
    new_core: list[dict[str, Any]] = []
    sk_data = None
    try:
        sk_html = fetch_text("https://www.suikei.co.jp/cat/statistics/markets")
        sk_data = parse_suikei_toyosu(sk_html)
        if sk_data["rows"]:
            row_map = {r["fish"]: r for r in sk_data["rows"]}
            for vr in market.get("volumeRanking", []):
                for key, r in row_map.items():
                    if vr["fish"].split("・")[0] in key or key in vr["fish"]:
                        vr["trend"] = r["qtyTrend"]
                        vr["origin"] = r["origin"]
                        vr["priceNote"] = r["comment"]
                        break

            for r in sk_data["rows"]:
                tons_val = None
                for vr in market.get("volumeRanking", []):
                    if vr["fish"].split("・")[0] in r["fish"] or r["fish"] in vr["fish"]:
                        tons_val = vr["tons"]
                        break
                qty_str = f"{tons_val}トン（予定）" if tons_val is not None else ("前日比増" if r["qtyTrend"] == "up" else ("前日比減" if r["qtyTrend"] == "down" else "前日並み"))
                supply_trend = "abundant" if r["qtyTrend"] == "up" else ("tight" if r["qtyTrend"] == "down" else "stable")
                supply_label = "入荷増↑" if r["qtyTrend"] == "up" else ("入荷減↓" if r["qtyTrend"] == "down" else "安定")
                new_core.append({
                    "fish": r["fish"],
                    "category": classify_fish_category(r["fish"]),
                    "origin": r["origin"],
                    "quantity": qty_str,
                    "priceRange": r["comment"],
                    "priceLow": None,
                    "priceMid": None,
                    "priceHigh": None,
                    "unit": "トン" if tons_val is not None else "",
                    "supplyTrend": supply_trend,
                    "supplyLabel": supply_label,
                    "isFineAtlasFocus": is_fine_atlas_focus(r["fish"], r["origin"], r["comment"]),
                    "note": f"豊洲市場概況（{sk_data['date'] or '最新'}）：{r['comment']}",
                    "dataDate": sk_data["date"] or market["dataDate"],
                    "sourceName": "日刊水産経済新聞・東京都市場日報",
                })

            qf_date = qf_data.get("date") if qf_data else None
            sk_date = sk_data.get("date")
            if qf_date and sk_date and qf_date > sk_date:
                market["dataDate"] = f"{qf_date}（概況{sk_date[5:].replace('-', '/')}）"
            elif qf_date:
                market["dataDate"] = qf_date
            elif sk_date:
                market["dataDate"] = sk_date
            top_summary = "・".join(f"{r['fish']}（{r['tons']}t）" for r in market.get("volumeRanking", [])[:3])
            up_fish = [r["fish"] for r in sk_data["rows"] if r["qtyTrend"] == "up"]
            down_fish = [r["fish"] for r in sk_data["rows"] if r["qtyTrend"] == "down"]
            focus_summary = "・".join(it["fish"].split("（")[0] for it in focus_items[:3])
            market["headline"] = (
                f"{market['dataDate']} 豊洲市場：{top_summary + '。' if top_summary else ''}"
                f"{'主力高級魚（' + focus_summary + '）も日報実績を反映。' if focus_summary else ''}"
                f"{'・'.join(up_fish[:4]) + 'が入荷増。' if up_fish else ''}"
                f"{'・'.join(down_fish[:2]) + 'は入荷減。' if down_fish else ''}"
            ).strip()
            fetch_log.append({
                "market": "tokyo",
                "source": "日刊水産経済新聞 豊洲市場概況",
                "status": "ok",
                "detail": f"{sk_data['date'] or '最新'} 主要{len(sk_data['rows'])}魚種を取得",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "tokyo",
            "source": "日刊水産経済新聞 豊洲市場概況",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    # マージ（先頭：豊洲日報の主力高級魚 → 仲卸のどぐろ → 水産経済新聞の主要鮮魚 → 既存仲卸枠）
    existing_core_fallback = (
        new_core
        if new_core
        else [it for it in prev_items if "日刊水産経済新聞" in it.get("sourceName", "")]
    )
    taken_names = {it["fish"] for it in focus_items + dancyu_extra + existing_core_fallback}
    tail_items = [
        it for it in prev_items
        if it["fish"] not in taken_names
        and "東京都中央卸売市場日報（豊洲・日別実績）" not in it.get("sourceName", "")
        and "豊洲市場ドットコム（仲卸売場）" not in it.get("sourceName", "")
        and it["fish"] not in ("マアジ", "ブリ・ワラサ", "マサバ", "カツオ", "ハマチ", "マイワシ", "スルメイカ", "サンマ")
    ]
    merged_tokyo = focus_items + dancyu_extra + existing_core_fallback + tail_items[:4]
    if merged_tokyo:
        market["items"] = merged_tokyo

    for s in market.get("sources", []):
        s["checkedAt"] = ts


def parse_nagasaki_live_html(top_html: str, katsu_html: str = "", kinkai_html: str = "") -> dict[str, Any]:
    """長崎魚市トップ＆活魚・近海物HTMLからリアルタイム日付・品目を抽出"""
    top_txt = normalize_digits(strip_html(top_html))
    m_dt = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}:\d{2})\s*現在", top_txt)
    iso_date = f"{int(m_dt.group(1)):04d}-{int(m_dt.group(2)):02d}-{int(m_dt.group(3)):02d}" if m_dt else None
    time_str = m_dt.group(4) if m_dt else ""
    links = {}
    for m in re.finditer(r'href=["\']([^"\']*/market/\d+/?)["\'][^>]*>([^<]+)<', top_html):
        href, label = m.group(1), strip_html(m.group(2)).strip()
        if href.startswith("/"):
            href = "https://sys.nagasaki-uo.co.jp" + href
        elif not href.startswith("http"):
            href = "https://sys.nagasaki-uo.co.jp/" + href.lstrip("./")
        links[label] = href

    items: list[dict[str, Any]] = []
    for section_label, raw_page in (("活魚", katsu_html), ("近海", kinkai_html)):
        if not raw_page:
            continue
        txt = normalize_digits(strip_html(raw_page))
        for ln in txt.splitlines():
            m_row = re.match(r"^([^\s\d]+(?:・[^\s\d]+)?)\s+(.*?)/K?([\d,]+)(?:-([\d,]+))?(?:-([\d,]+))?", ln)
            if not m_row:
                continue
            fish = m_row.group(1).strip()
            qty = m_row.group(2).strip()
            vals = [int(v.replace(",", "")) for v in (m_row.group(3), m_row.group(4), m_row.group(5)) if v]
            if not vals:
                continue
            items.append({
                "fish": fish,
                "section": section_label,
                "quantity": qty or "入荷あり",
                "priceHigh": max(vals),
                "priceLow": min(vals),
                "priceMid": sorted(vals)[len(vals) // 2],
            })
    return {"date": iso_date, "time": time_str, "links": links, "items": items}


def _fetch_nagahama_official_csvs(
    fetch_log: list[dict[str, str]],
    ts: str,
) -> dict[str, Any]:
    """福岡魚市場(0001)＋福岡中央魚市場(0002)の公式卸売結果CSVを取得し、重点魚を合算抽出"""
    base = "https://nagahamafish.sub.jp/market-release/"
    endpoints = (
        ("0001_", "0001-data-1qaz2wsx3edc/", "福岡魚市場"),
        ("0002_", "0002-data-1qaz2wsx3edc/", "福岡中央魚市場"),
    )
    # 福岡公式CSVから優先抽出する品目マップ（CSV品名 → 表示名・表示優先度）
    priority_map = {
        "甘鯛": ("甘鯛（アマダイ）", 1),
        "アマダイ": ("甘鯛（アマダイ）", 1),
        "金目鯛": ("金目鯛（キンメダイ）", 2),
        "キンメダイ": ("金目鯛（キンメダイ）", 2),
        "きんめだい": ("金目鯛（キンメダイ）", 2),
        "穴子": ("穴子（アナゴ）", 3),
        "アナゴ": ("穴子（アナゴ）", 3),
        "あなご": ("穴子（アナゴ）", 3),
        "のどぐろ": ("のどぐろ（アカムツ）", 4),
        "ノドグロ": ("のどぐろ（アカムツ）", 4),
        "アカムツ": ("のどぐろ（アカムツ）", 4),
        "赤むつ": ("のどぐろ（アカムツ）", 4),
        "やりいか": ("ヤリイカ（槍・剣先系）", 5),
        "たい": ("真鯛（たい）", 6),
        "さわら": ("サワラ", 7),
        "クエ": ("クエ（アラ）", 8),
        "くえ": ("クエ（アラ）", 8),
        "ふぐ": ("天然・養殖フグ", 9),
    }

    combined: dict[str, dict[str, Any]] = {}
    tsushima_csv_items: list[dict[str, Any]] = []
    latest_date: str | None = None
    ok_sources: list[str] = []

    for code, subpath, label in endpoints:
        try:
            date_csv = fetch_bytes(base + subpath + f"{code}OROSI_DATE.txt", timeout=12).decode("cp932", errors="replace")
            ymd = parse_nagahama_orosi_date(date_csv)
            if not ymd:
                continue
            orosi_csv = fetch_bytes(base + subpath + f"{ymd}_{code}OROSI.txt", timeout=12).decode("cp932", errors="replace")
            parsed = parse_nagahama_orosi_csv(orosi_csv, source_label=label)
            if not parsed["rows"]:
                continue
            ok_sources.append(f"{label}({parsed['date'] or ymd})")
            if parsed["date"] and (latest_date is None or parsed["date"] > latest_date):
                latest_date = parsed["date"]

            for r in parsed["rows"]:
                match_entry = priority_map.get(r["fish"])
                if not match_entry:
                    continue
                disp_name, prio = match_entry
                if disp_name not in combined:
                    combined[disp_name] = {
                        "fish": disp_name,
                        "prio": prio,
                        "origins": list(r["origins"]),
                        "kg": r["kg"],
                        "lows": [r["priceLow"]],
                        "mids": [r["priceMid"]],
                        "highs": [r["priceHigh"]],
                        "sources": [label],
                        "date": parsed["date"] or latest_date or "",
                    }
                else:
                    entry = combined[disp_name]
                    entry["kg"] = round(entry["kg"] + r["kg"], 1)
                    for o in r["origins"]:
                        if o and o not in entry["origins"]:
                            entry["origins"].append(o)
                    entry["lows"].append(r["priceLow"])
                    entry["mids"].append(r["priceMid"])
                    entry["highs"].append(r["priceHigh"])
                    if label not in entry["sources"]:
                        entry["sources"].append(label)

                # 「対馬」産地が明記された主力魚（穴子・甘鯛・やりいか）を対馬側にも連携
                if any("対馬" in o for o in r["origins"]) and r["fish"] in ("穴子", "アナゴ", "甘鯛", "やりいか"):
                    kg_disp = f"{int(r['kg']):,}kg" if float(r["kg"]).is_integer() else f"{r['kg']:,}kg"
                    tsushima_csv_items.append({
                        "fish": f"対馬産 {disp_name}" if "穴子" in disp_name else disp_name,
                        "category": classify_fish_category(disp_name),
                        "origin": r["origin"],
                        "quantity": f"{kg_disp}（{label}実績）",
                        "priceRange": f"{r['priceLow']:,}〜{r['priceHigh']:,}円/kg",
                        "priceLow": r["priceLow"],
                        "priceMid": r["priceMid"],
                        "priceHigh": r["priceHigh"],
                        "unit": "円/kg",
                        "supplyTrend": "abundant" if r["kg"] >= 100 else "stable",
                        "supplyLabel": "対馬産確認" if "穴子" in disp_name else "入荷中",
                        "isFineAtlasFocus": True,
                        "note": f"{label} 卸売結果公式CSV（{parsed['date']}）で対馬産を確認（中値{r['priceMid']:,}円/kg）。",
                        "dataDate": parsed["date"] or latest_date or "",
                        "sourceName": f"{label} 公式卸売結果CSV",
                    })
        except Exception:
            continue

    fuk_csv_items: list[dict[str, Any]] = []
    for entry in sorted(combined.values(), key=lambda x: x["prio"]):
        lo, hi = min(entry["lows"]), max(entry["highs"])
        mid = round(sum(entry["mids"]) / len(entry["mids"]))
        kg_disp = f"{int(entry['kg']):,}kg" if float(entry["kg"]).is_integer() else f"{entry['kg']:,}kg"
        src_joined = "・".join(entry["sources"])
        fuk_csv_items.append({
            "fish": entry["fish"],
            "category": classify_fish_category(entry["fish"]),
            "origin": "・".join(entry["origins"][:3]) if entry["origins"] else "九州各地",
            "quantity": f"{kg_disp}（公式卸売実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": mid,
            "priceHigh": hi,
            "unit": "円/kg",
            "supplyTrend": "abundant" if entry["kg"] >= 500 else "stable",
            "supplyLabel": "まとまった入荷" if entry["kg"] >= 500 else "公式実績あり",
            "isFineAtlasFocus": True,
            "note": f"{src_joined} 公式卸売結果（{entry['date']}・中値{mid:,}円/kg）。",
            "dataDate": entry["date"] or latest_date or "",
            "sourceName": f"{src_joined} 公式CSV",
        })

    if ok_sources:
        picked_names = "・".join(it["fish"].split("（")[0] for it in fuk_csv_items[:6])
        fetch_log.append({
            "market": "fukuoka",
            "source": "福岡魚市場・福岡中央魚市場 公式卸売結果CSV",
            "status": "ok",
            "detail": f"{' / '.join(ok_sources)} より重点{len(fuk_csv_items)}品目（{picked_names}等）を取得",
            "timestamp": ts,
        })
    else:
        fetch_log.append({
            "market": "fukuoka",
            "source": "福岡魚市場・福岡中央魚市場 公式卸売結果CSV",
            "status": "cached",
            "detail": "取得スキップ→前回確認データを保持",
            "timestamp": ts,
        })

    return {
        "date": latest_date,
        "fukuokaItems": fuk_csv_items,
        "tsushimaItems": tsushima_csv_items,
    }


def _convert_nagasaki_pdf_items(parsed_nagasaki: dict[str, Any]) -> list[dict[str, Any]]:
    """長崎魚市PDFから抽出した主力魚（白アマ・赤アマ・本キンメ・赤ムツ・クエ・タイ・赤イカ・ミズイカ等）を画面アイテム化"""
    label_map = {
        "白アマ": ("白アマダイ（白アマ）", "長崎・対馬近海（台物）", 1),
        "赤アマ": ("赤アマダイ（赤アマ）", "長崎・対馬近海（台物）", 2),
        "アマダイ": ("アマダイ（甘鯛）", "長崎・対馬近海", 2),
        "本キンメ": ("本キンメ（金目鯛）", "長崎近海（箱物）", 3),
        "キンメダイ": ("金目鯛（キンメダイ）", "長崎近海", 3),
        "キンメ": ("金目鯛（キンメ）", "長崎近海", 3),
        "赤ムツ": ("のどぐろ（赤ムツ）", "長崎底曳（箱物）", 4),
        "アカムツ": ("のどぐろ（アカムツ）", "長崎近海", 4),
        "ノドグロ": ("のどぐろ（ノドグロ）", "長崎近海", 4),
        "穴子": ("穴子（アナゴ）", "長崎・対馬近海", 5),
        "アナゴ": ("穴子（アナゴ）", "長崎・対馬近海", 5),
        "クエ": ("クエ（活魚・泳ぎ）", "長崎・対馬近海（活魚）", 6),
        "赤イカ": ("赤イカ（剣先イカ系）", "長崎底曳（箱物）", 7),
        "ミズイカ": ("ミズイカ（アオリイカ）", "長崎・対馬近海", 8),
        "タイ": ("真鯛（タイ・近海台物）", "長崎・対馬近海", 9),
    }
    date_str = parsed_nagasaki.get("date") or ""
    out: list[tuple[int, dict[str, Any]]] = []
    seen_disp: set[str] = set()
    for it in parsed_nagasaki.get("items", []):
        kf = it["fish"]
        if kf not in label_map:
            continue
        disp, origin, prio = label_map[kf]
        if disp in seen_disp:
            continue
        seen_disp.add(disp)
        lo, mid, hi = it["priceLow"], it["priceMid"], it["priceHigh"]
        unit = it.get("unit") or "円/kg"
        price_range = f"{lo:,}〜{hi:,}{unit}" if lo != hi else f"{hi:,}{unit}"
        out.append((
            prio,
            {
                "fish": disp,
                "category": classify_fish_category(disp),
                "origin": origin,
                "quantity": it.get("quantity") or "入荷あり",
                "priceRange": price_range,
                "priceLow": lo,
                "priceMid": mid,
                "priceHigh": hi,
                "unit": unit,
                "supplyTrend": "abundant" if kf in ("ミズイカ", "タイ", "クエ") else "stable",
                "supplyLabel": "鮮魚速報確認",
                "isFineAtlasFocus": True,
                "note": f"長崎魚市 鮮魚速報PDF（{date_str}）実取引相場（中値{mid:,}{unit}）。",
                "dataDate": date_str,
                "sourceName": "長崎魚市 鮮魚速報PDF",
            },
        ))
    out.sort(key=lambda x: x[0])
    return [x[1] for x in out]


def update_fukuoka_and_tsushima(
    fukuoka: dict[str, Any],
    tsushima: dict[str, Any],
    fetch_log: list[dict[str, str]],
    ts: str,
) -> dict[str, Any]:
    """福岡公式CSV＋対馬漁業無線局（福岡2便）＋福岡魚市場＋長崎魚市PDFのライブ取得"""
    snapshot_prices: dict[str, int] = {}
    nagasaki_tons: float | None = None
    prev_fuk_items = list(fukuoka.get("items", []))
    prev_tsu_items = list(tsushima.get("items", []))

    # 0) 福岡魚市場(0001)・福岡中央魚市場(0002) 公式卸売結果CSV（甘鯛・穴子・真鯛・ヤリイカ等）
    nagahama_csv = _fetch_nagahama_official_csvs(fetch_log, ts)
    if nagahama_csv["fukuokaItems"]:
        ensure_source(
            fukuoka,
            "福岡魚市場・福岡中央魚市場 卸売結果公式CSV",
            "https://nagahamafish.sub.jp/market-release/chuuou/orosikekka.html",
            "ok",
            ts,
        )

    # 1) 対馬漁業無線局（福岡魚市2便・名古屋市況）
    fuk_radio_items: list[dict[str, Any]] = []
    tsu_radio_items: list[dict[str, Any]] = []
    radio_date: str | None = None
    try:
        radio_html = fetch_text("http://tusimamusenn.blog85.fc2.com/?pc")
        radio = parse_tsushima_radio(radio_html)
        if radio["fukuoka2Items"] and radio["fukuoka2Date"]:
            radio_date = radio["fukuoka2Date"]
            grouped: dict[str, dict[str, Any]] = {}
            for row in radio["fukuoka2Items"]:
                key = f"{row['fish']}::{row['origin']}"
                if key not in grouped:
                    grouped[key] = {
                        "fish": row["fish"],
                        "origin": row["origin"],
                        "grades": [row["grade"]] if row["grade"] else [],
                        "lows": [row["priceLow"]],
                        "mids": [row["priceMid"]],
                        "highs": [row["priceHigh"]],
                        "unit": row["unit"],
                    }
                else:
                    if row["grade"]:
                        grouped[key]["grades"].append(row["grade"])
                    grouped[key]["lows"].append(row["priceLow"])
                    grouped[key]["mids"].append(row["priceMid"])
                    grouped[key]["highs"].append(row["priceHigh"])

            for g in grouped.values():
                lo, hi = min(g["lows"]), max(g["highs"])
                mid = round(sum(g["mids"]) / len(g["mids"]))
                grades_note = f"（{', '.join(g['grades'][:3])}）" if g["grades"] else ""
                item_obj = {
                    "fish": g["fish"],
                    "category": classify_fish_category(g["fish"]),
                    "origin": g["origin"],
                    "quantity": f"2便実績{grades_note}",
                    "priceRange": f"{lo:,}〜{hi:,}{g['unit']}",
                    "priceLow": lo,
                    "priceMid": mid,
                    "priceHigh": hi,
                    "unit": g["unit"],
                    "supplyTrend": "abundant" if len(g["lows"]) >= 2 else "stable",
                    "supplyLabel": "サイズ豊富" if len(g["lows"]) >= 2 else "入荷中",
                    "isFineAtlasFocus": is_fine_atlas_focus(g["fish"], g["origin"]),
                    "note": f"福岡魚市2便（{radio['fukuoka2Date']}・{g['origin']}）実取引相場。",
                    "dataDate": radio["fukuoka2Date"],
                    "sourceName": "福岡魚市場2便（対馬漁業無線局）",
                }
                fuk_radio_items.append(item_obj)
                if "対馬" in g["origin"] or g["fish"] in ("ヒラス", "ブリ", "ワラサ", "ヨコワ", "キハダ", "本ガツオ", "アラ"):
                    tsu_radio_items.append(item_obj)

                # 履歴トレンド用キー抽出
                if g["fish"] == "ヒラス" and "ヒラス(5kg超)" not in snapshot_prices:
                    snapshot_prices["ヒラス(5kg超)"] = hi
                elif "ブリ" in g["fish"] and "ブリ" not in snapshot_prices:
                    snapshot_prices["ブリ"] = hi
                elif g["fish"] == "ヨコワ" and "ヨコワ(7kg)" not in snapshot_prices:
                    snapshot_prices["ヨコワ(7kg)"] = mid
                elif g["fish"] == "アラ" and "アラ(クエ)" not in snapshot_prices:
                    snapshot_prices["アラ(クエ)"] = hi

            fetch_log.append({
                "market": "fukuoka",
                "source": "対馬漁業無線局（福岡魚市2便）",
                "status": "ok",
                "detail": f"{radio['fukuoka2Date']} {len(fuk_radio_items)}品目の実取引kg単価を取得",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "fukuoka",
            "source": "対馬漁業無線局（福岡魚市2便）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    # 福岡のアイテム統合（先頭：公式CSVの主力魚（甘鯛・穴子・真鯛・ヤリイカ等）＋福岡2便（ヒラス・ブリ・アラ等））
    csv_fuk = nagahama_csv["fukuokaItems"] or [it for it in prev_fuk_items if "公式CSV" in it.get("sourceName", "")]
    radio_fuk = fuk_radio_items or [it for it in prev_fuk_items if "2便" in it.get("sourceName", "")]
    if csv_fuk or radio_fuk:
        merged_fuk = csv_fuk + radio_fuk[:16]
        fukuoka["items"] = merged_fuk[:22]
        fuk_date = nagahama_csv["date"] or radio_date or fukuoka.get("dataDate")
        if fuk_date:
            fukuoka["dataDate"] = fuk_date
        fukuoka["topFish"] = [f"{it['fish'].split('（')[0]} {it['priceRange']}" for it in merged_fuk[:3]]
        csv_names = "・".join(it["fish"].split("（")[0] for it in csv_fuk[:4])
        fukuoka["headline"] = (
            f"{fuk_date} 福岡（長浜）：公式卸売結果で{csv_names + 'ほか' if csv_names else ''}"
            f"2便{len(radio_fuk)}品目の実取引を確認。"
        )

    # 2) 福岡魚市場公式 PDF一覧の最新日付チェック
    try:
        rep_html = fetch_text("https://www.fukuuo.co.jp/report/", timeout=10)
        latest_rep = parse_fukuuo_index(rep_html)
        if latest_rep["date"]:
            fetch_log.append({
                "market": "fukuoka",
                "source": "福岡魚市場 入荷状況報告書PDF",
                "status": "ok",
                "detail": f"最新ファイル {latest_rep['filename']}（{latest_rep['date']}）を確認",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "fukuoka",
            "source": "福岡魚市場 入荷状況報告書PDF",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→公式CSVで補完中",
            "timestamp": ts,
        })

    # 3) 長崎魚市 鮮魚速報（当日HTMLライブ相場＋PDF自動解析）
    nagasaki_pdf_items: list[dict[str, Any]] = []
    try:
        nagasaki_ok = False
        try:
            top_html = fetch_text("https://sys.nagasaki-uo.co.jp/", timeout=14)
            live_meta = parse_nagasaki_live_html(top_html)
            katsu_html = fetch_text(live_meta["links"]["活魚"], timeout=14) if "活魚" in live_meta["links"] else ""
            kinkai_html = fetch_text(live_meta["links"]["近海物"], timeout=14) if "近海物" in live_meta["links"] else ""
            live_parsed = parse_nagasaki_live_html(top_html, katsu_html, kinkai_html)
            if live_parsed["items"]:
                nagasaki_ok = True
                date_str = live_parsed["date"] or now_jst().date().isoformat()
                tsushima["dataDate"] = f"{date_str}（長崎{live_parsed['time']}現在）" if live_parsed["time"] else date_str
                top_names = "・".join(f"{it['fish']}({it['quantity']})" for it in live_parsed["items"][:5])
                tsushima["headline"] = f"長崎魚市 {date_str} {live_parsed['time']}現在：{top_names}ほか取引中。対馬・長崎近海の活魚・近海物が稼働。"
                fetch_log.append({
                    "market": "tsushima",
                    "source": "長崎魚市 鮮魚速報（ライブHTML）",
                    "status": "ok",
                    "detail": f"{date_str} {live_parsed['time']}現在 活魚・近海{len(live_parsed['items'])}品目を取得",
                    "timestamp": ts,
                })
        except Exception as html_exc:
            fetch_log.append({
                "market": "tsushima",
                "source": "長崎魚市 鮮魚速報（ライブHTML）",
                "status": "cached",
                "detail": f"HTML取得スキップ（{type(html_exc).__name__}）",
                "timestamp": ts,
            })

        today = now_jst().date()
        parsed_nagasaki = None
        for offset in range(0, 6):
            cand = today - dt.timedelta(days=offset)
            pdf_url = f"https://sys.nagasaki-uo.co.jp/pdfs/{cand.strftime('%Y%m%d')}.pdf"
            try:
                raw_pdf = fetch_bytes(pdf_url, timeout=12)
                if raw_pdf[:4] == b"%PDF":
                    pdf_text = extract_pdf_text(raw_pdf)
                    if pdf_text and len(pdf_text.strip()) >= 40:
                        cand_parsed = parse_nagasaki_pdf_text(pdf_text)
                        if cand_parsed.get("totalTons") is not None or cand_parsed.get("items"):
                            parsed_nagasaki = cand_parsed
                            break
            except Exception:
                continue

        if parsed_nagasaki and (parsed_nagasaki.get("totalTons") is not None or parsed_nagasaki.get("items")):
            nagasaki_tons = parsed_nagasaki.get("totalTons")
            nagasaki_pdf_items = _convert_nagasaki_pdf_items(parsed_nagasaki)
            koami = parsed_nagasaki.get("tsushimaKoami")
            koami_txt = (
                f"（対馬小網物{koami['boats']}隻・{koami['boxes']}箱・{koami['tons']}t含む）"
                if koami
                else ""
            )
            pdf_names = "・".join(it["fish"].split("（")[0] for it in nagasaki_pdf_items[:5])
            if not nagasaki_ok:
                tons_txt = f"総入荷{nagasaki_tons}t" if nagasaki_tons is not None else ""
                tsushima["headline"] = (
                    f"長崎魚市（{parsed_nagasaki['date']}）{tons_txt}{koami_txt}。"
                    f"{pdf_names + 'ほか' if pdf_names else ''}対馬・長崎近海の主力魚を確認。"
                )
            fetch_log.append({
                "market": "tsushima",
                "source": "長崎魚市 鮮魚速報PDF",
                "status": "ok",
                "detail": f"{parsed_nagasaki['date']} 合計{nagasaki_tons}t{koami_txt}・主力{len(nagasaki_pdf_items)}品目（{pdf_names}等）を解析",
                "timestamp": ts,
            })
        elif not nagasaki_ok:
            fetch_log.append({
                "market": "tsushima",
                "source": "長崎魚市 鮮魚速報PDF",
                "status": "cached",
                "detail": "PDF未公開または休市日→前回確認データを保持",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "tsushima",
            "source": "長崎魚市 鮮魚速報",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    # 対馬・長崎のアイテム統合（長崎魚市PDF主力魚 ＋ 福岡公式CSV対馬産穴子等 ＋ 福岡2便対馬青物 ＋ 対馬サバ/アジ）
    pdf_tsu = nagasaki_pdf_items or [it for it in prev_tsu_items if "長崎魚市 鮮魚速報PDF" in it.get("sourceName", "")]
    # 福岡CSV対馬産から穴子を最優先、甘鯛がPDFにない場合も追加
    csv_tsu: list[dict[str, Any]] = []
    seen_csv_tsu: set[str] = set()
    for it in nagahama_csv["tsushimaItems"]:
        key = it["fish"].split("（")[0]
        if key in seen_csv_tsu:
            continue
        if "穴子" in key or "甘鯛" in key:
            seen_csv_tsu.add(key)
            csv_tsu.append(it)
    if not csv_tsu:
        csv_tsu = [it for it in prev_tsu_items if "公式卸売結果CSV" in it.get("sourceName", "")]

    radio_tsu = tsu_radio_items or [it for it in prev_tsu_items if "2便" in it.get("sourceName", "")]
    keep_extra = [
        it for it in prev_tsu_items
        if any(k in it["fish"] for k in ("真さば", "天然マアジ"))
    ]

    # 重複魚種を抑えつつ「甘鯛・金目・穴子・のどぐろ・クエ・イカ・真鯛」を上位に並べる
    merged_tsu: list[dict[str, Any]] = []
    seen_tsu_names: set[str] = set()
    for candidate in (pdf_tsu + csv_tsu + radio_tsu[:6] + keep_extra[:2]):
        if candidate["fish"] in seen_tsu_names:
            continue
        # PDFにクエがある場合は2便のアラとの重複は両方参考になるため残す
        seen_tsu_names.add(candidate["fish"])
        merged_tsu.append(candidate)

    if merged_tsu:
        tsushima["items"] = merged_tsu[:16]
        tsu_date = (pdf_tsu[0]["dataDate"] if pdf_tsu else None) or radio_date or nagahama_csv["date"]
        if tsu_date:
            tsushima["dataDate"] = tsu_date
        tsushima["topFish"] = [f"{it['fish'].split('（')[0]} {it['priceRange']}" for it in merged_tsu[:3]]

    # 4) 水産庁委託 JAFIC「本日の水揚げ情報」九州・長崎確認
    try:
        jafic_html = fetch_text("https://www.market.jafic.or.jp/today.htm", timeout=14)
        jafic_txt = normalize_digits(strip_html(jafic_html))
        m_jdate = re.search(r"作成[：:]\s*(\d{4})年(\d{1,2})月(\d{1,2})日", jafic_txt)
        if m_jdate:
            j_date = f"{int(m_jdate.group(1)):04d}-{int(m_jdate.group(2)):02d}-{int(m_jdate.group(3)):02d}"
            has_nagasaki = ("長崎" in jafic_txt) or ("松浦" in jafic_txt)
            fetch_log.append({
                "market": "tsushima",
                "source": "水産庁委託 JAFIC 本日の水揚げ情報",
                "status": "ok",
                "detail": f"{j_date} 作成データ取得（長崎・松浦含む九州産地{'確認済' if has_nagasaki else '掲載待ち'}）",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "tsushima",
            "source": "水産庁委託 JAFIC 本日の水揚げ情報",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）",
            "timestamp": ts,
        })

    for s in fukuoka.get("sources", []) + tsushima.get("sources", []):
        s["checkedAt"] = ts

    return {"prices": snapshot_prices, "nagasakiTons": nagasaki_tons}


def update_osaka(osaka: dict[str, Any], fetch_log: list[dict[str, str]], ts: str) -> None:
    """大阪市HPのメンテ復旧監視＋うおいち（キンメ・アマダイ・ケンイカ・クエ・真鯛独立更新）＋大阪本場アナゴ補完"""
    is_city_maint = True
    try:
        city_html = fetch_text("https://www.city.osaka.lg.jp/shijo/category/3051-1-5-0-0-0-0-0-0-0.html")
        maint = parse_osaka_maintenance(city_html)
        is_city_maint = maint["isMaintenance"]
        if is_city_maint:
            osaka["status"] = "fallback"
            osaka["statusLabel"] = "市HPメンテ中・卸速報で補完"
        else:
            osaka["status"] = "live"
            osaka["statusLabel"] = "市公式HP復旧・自動取得"
        fetch_log.append({
            "market": "osaka",
            "source": "大阪市中央卸売市場 市況HP",
            "status": maint["status"],
            "detail": maint["detail"],
            "timestamp": ts,
        })
        for s in osaka.get("sources", []):
            if "大阪市中央卸売市場" in s["name"]:
                s["status"] = maint["status"]
    except Exception as exc:
        fetch_log.append({
            "market": "osaka",
            "source": "大阪市中央卸売市場 市況HP",
            "status": "cached",
            "detail": f"接続確認スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    # 大阪本場卸（株式会社うおいち）から重点5品目（アマダイ・キンメダイ・ケンイカ・クエ・天然マダイ）を独立更新
    uo_focus_items: list[dict[str, Any]] = []
    uo_issue = ""
    try:
        uo_html = fetch_text("https://www.uoichi.co.jp/products_strategy_allview.html")
        uo = parse_uoichi_products(uo_html)
        uo_issue = uo["issue"]
        sec_map = {s["fish"]: s for s in uo["sections"]}
        uo_specs = (
            ("アマダイ", "赤アマダイ・白アマダイ（甘鯛）", "長崎・島根・山口・高知・和歌山・徳島"),
            ("キンメダイ", "キンメダイ（金目鯛）", "静岡（御前崎）・高知・千葉"),
            ("ケンイカ", "ケンイカ（剣先イカ）・ヤリイカ", "長崎（対馬）・山口（特牛）・宮城"),
            ("クエ", "クエ（天然活物・〆物・養殖）", "長崎・宮崎・島根・徳島・愛媛"),
            ("天然マダイ", "天然マダイ（活物・〆物）", "兵庫（淡路）・愛媛・長崎・福岡"),
        )
        for sec_key, disp_name, default_origin in uo_specs:
            sec = sec_map.get(sec_key)
            if not sec:
                continue
            lo, hi = sec.get("priceLow"), sec.get("priceHigh")
            unit = sec.get("unit") or "円/kg"
            price_range = f"{lo:,}〜{hi:,}{unit}" if (lo and hi) else "予想相場掲載中"
            mid = round((lo + hi) / 2) if (lo and hi) else None
            uo_focus_items.append({
                "fish": disp_name,
                "category": classify_fish_category(disp_name),
                "origin": default_origin,
                "quantity": f"うおいち{uo_issue}見通し",
                "priceRange": price_range,
                "priceLow": lo,
                "priceMid": mid,
                "priceHigh": hi,
                "unit": unit,
                "supplyTrend": sec["supplyTrend"],
                "supplyLabel": sec["supplyLabel"],
                "isFineAtlasFocus": True,
                "note": sec["summary"],
                "dataDate": uo_issue,
                "sourceName": f"株式会社うおいち（大阪本場・{uo_issue}）",
            })

        if uo["sections"]:
            fetch_log.append({
                "market": "osaka",
                "source": "株式会社うおいち（大阪本場最大手卸）",
                "status": "ok",
                "detail": f"商品情報 {uo_issue} よりキンメダイ・アマダイ・ケンイカ含む{len(uo['sections'])}魚種を取得",
                "timestamp": ts,
            })
            osaka["dataDate"] = f"{uo_issue}・直近海況"
    except Exception as exc:
        fetch_log.append({
            "market": "osaka",
            "source": "株式会社うおいち（大阪本場最大手卸）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    # 大阪本場 生鮮アナゴ（大阪市HPメンテ停止中のため、大阪市市場公表のメンテ前直近実勢を基準日明記で補完）
    osaka_anago_item: dict[str, Any] | None = None
    try:
        an_vol = parse_gdfreak_volume_page(
            fetch_text("https://jp.gdfreak.com/public/detail/jp011027999601100240/1", timeout=10)
        )
        an_price = parse_gdfreak_price_page(
            fetch_text("https://jp.gdfreak.com/public/detail/jp011027999601100240/2", timeout=10)
        )
        if an_vol["available"] or an_price["available"]:
            d_str = an_vol["date"] or an_price["date"] or ""
            qty_str = f"{an_vol['kg']:,}kg（市公表直近）" if an_vol["available"] and an_vol["kg"] is not None else "市公表直近"
            lo, mid, hi = an_price["priceLow"], an_price["priceMid"], an_price["priceHigh"]
            price_range = f"{lo:,}〜{hi:,}円/kg" if (lo and hi) else "—"
            maint_note = "大阪市HPメンテ停止前の最終公表実績（復旧次第自動更新）。" if is_city_maint else "大阪市中央卸売市場（本場）公表実績。"
            osaka_anago_item = {
                "fish": "生鮮アナゴ（穴子・大阪本場）",
                "category": "穴子・底物",
                "origin": "国産（長崎・瀬戸内・大阪湾他）",
                "quantity": qty_str,
                "priceRange": price_range,
                "priceLow": lo,
                "priceMid": mid,
                "priceHigh": hi,
                "unit": "円/kg",
                "supplyTrend": an_vol["supplyTrend"],
                "supplyLabel": "メンテ前直近" if is_city_maint else an_vol["supplyLabel"],
                "isFineAtlasFocus": True,
                "note": f"{maint_note} {an_price['note']}".strip(),
                "dataDate": f"{d_str}（市HPメンテ前）" if (is_city_maint and d_str) else d_str,
                "sourceName": "大阪市中央卸売市場 本場市況（GD Freak）",
            }
            fetch_log.append({
                "market": "osaka",
                "source": "大阪本場 生鮮アナゴ市況（大阪市公表データ）",
                "status": "ok",
                "detail": f"{d_str} 実勢 {qty_str} / {price_range} を確認",
                "timestamp": ts,
            })
    except Exception:
        pass

    # 大阪アイテムの安全マージ（古いひとまとめ行「赤アマダイ・白アマダイ・天然マダイ・クエ」を独立行で刷新）
    if uo_focus_items or osaka_anago_item:
        focus_block = list(uo_focus_items)
        if osaka_anago_item:
            focus_block.insert(2, osaka_anago_item)
        new_names = {it["fish"] for it in focus_block}
        keep_rest = [
            it for it in osaka.get("items", [])
            if it["fish"] not in new_names
            and "赤アマダイ・白アマダイ・天然マダイ・クエ" not in it["fish"]
            and not any(k in it["fish"] for k in ("キンメダイ", "ケンイカ（剣先イカ）", "生鮮アナゴ（穴子"))
        ]
        osaka["items"] = focus_block + keep_rest
        osaka["topFish"] = [
            f"{it['fish'].split('（')[0]} {it['priceRange']}"
            for it in osaka["items"][:3]
        ]

    for s in osaka.get("sources", []):
        s["checkedAt"] = ts


def update_kyoto(kyoto: dict[str, Any], fetch_log: list[dict[str, str]], ts: str) -> None:
    """舞鶴港直結（舞鶴旬工房）＋京都府漁協＋魚ポチのライブ更新"""
    try:
        blog_html = fetch_text("https://bellmart-iida.com/blog")
        latest_post = parse_maizuru_blog_index(blog_html)
        if latest_post["url"]:
            post_html = fetch_text(latest_post["url"])
            parsed = parse_maizuru_post(post_html)
            post_date = parsed["date"] or latest_post["date"]
            if parsed.get("fishList"):
                fish_joined = "・".join(parsed["fishList"][:10])
                maizuru_item = {
                    "fish": "舞鶴港 本日の生魚入荷（地魚速報）",
                    "category": "舞鶴地魚",
                    "origin": "京都・舞鶴漁港直結",
                    "quantity": f"{len(parsed['fishList'])}魚種入荷",
                    "priceRange": f"{post_date} 舞鶴市場バイヤー速報",
                    "priceLow": None,
                    "priceMid": None,
                    "priceHigh": None,
                    "unit": "",
                    "supplyTrend": "abundant",
                    "supplyLabel": f"{post_date[5:]}入荷",
                    "isFineAtlasFocus": is_fine_atlas_focus(fish_joined),
                    "note": f"最新入荷：{fish_joined}",
                    "dataDate": post_date or kyoto["dataDate"],
                    "sourceName": "舞鶴旬工房（舞鶴港直結）",
                }
                existing_other = [it for it in kyoto.get("items", []) if "舞鶴港 本日の生魚入荷" not in it["fish"]]
                kyoto["items"] = [maizuru_item] + existing_other[:7]
                kyoto["dataDate"] = f"{post_date}〜最新"
                kyoto["headline"] = f"{post_date} 舞鶴港直結で{fish_joined}が入荷。活〆天然ブリ・舞鶴かに/間人ガニも主役。"
                fetch_log.append({
                    "market": "kyoto",
                    "source": "舞鶴旬工房（舞鶴港直結・生魚入荷状況）",
                    "status": "ok",
                    "detail": f"{post_date} {len(parsed['fishList'])}魚種（{', '.join(parsed['fishList'][:5])}等）を取得",
                    "timestamp": ts,
                })
            elif parsed.get("stormNotice"):
                fetch_log.append({
                    "market": "kyoto",
                    "source": "舞鶴旬工房（舞鶴港直結・生魚入荷状況）",
                    "status": "ok",
                    "detail": f"{post_date} 日本海シケのため地魚入荷なしを確認",
                    "timestamp": ts,
                })
    except Exception as exc:
        fetch_log.append({
            "market": "kyoto",
            "source": "舞鶴旬工房（舞鶴港直結・生魚入荷状況）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    try:
        jf_html = fetch_text("http://ktgyokyo.jf-net.ne.jp/news/")
        jf_date = parse_kyoto_gyokyo_news(jf_html)
        if jf_date:
            fetch_log.append({
                "market": "kyoto",
                "source": "京都府漁業協同組合（今日の漁模様）",
                "status": "ok",
                "detail": f"最新『漁模様（{jf_date}）』掲載を確認",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "kyoto",
            "source": "京都府漁業協同組合（今日の漁模様）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）",
            "timestamp": ts,
        })

    for s in kyoto.get("sources", []):
        s["checkedAt"] = ts


def update_history(
    history: list[dict[str, Any]],
    markets: list[dict[str, Any]],
    extra: dict[str, Any],
) -> list[dict[str, Any]]:
    """本日の最新指標を history.json へ安全追記（同日はアップサート・最大14日保持）"""
    by_id = {m["id"]: m for m in markets}
    today_iso = now_jst().date().isoformat()
    tokyo = by_id.get("tokyo", {})
    fukuoka = by_id.get("fukuoka", {})

    target_date = today_iso
    for candidate in (fukuoka.get("dataDate", ""), tokyo.get("dataDate", "")):
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", str(candidate))
        if m:
            target_date = m.group(1)
            break

    tons_map = {
        r["fish"]: r["tons"]
        for r in tokyo.get("volumeRanking", [])
        if isinstance(r.get("tons"), (int, float))
    }
    prices = extra.get("prices") or {}
    if not prices:
        for it in fukuoka.get("items", []):
            if it.get("priceHigh") and "ヒラス" in it["fish"] and "ヒラス(5kg超)" not in prices:
                prices["ヒラス(5kg超)"] = int(it["priceHigh"])
            elif it.get("priceHigh") and "ブリ" in it["fish"] and "ブリ" not in prices:
                prices["ブリ"] = int(it["priceHigh"])
            elif it.get("priceMid") and "ヨコワ" in it["fish"] and "ヨコワ(7kg)" not in prices:
                prices["ヨコワ(7kg)"] = int(it["priceMid"])
            elif it.get("priceHigh") and ("アラ" in it["fish"] or "クエ" in it["fish"]) and "アラ(クエ)" not in prices:
                prices["アラ(クエ)"] = int(it["priceHigh"])

    new_entry = {
        "date": target_date,
        "label": format_short_date_label(target_date),
        "toyosuTopTons": tons_map,
        "fukuokaTsushimaPrices": prices,
        "nagasakiTotalTons": extra.get("nagasakiTons"),
        "highlights": f"{tokyo.get('headline', '')[:60]} {fukuoka.get('headline', '')[:60]}".strip(),
    }

    updated = [h for h in history if h.get("date") != target_date]
    prev_same = next((h for h in history if h.get("date") == target_date), None)
    if prev_same:
        if not new_entry["toyosuTopTons"] and prev_same.get("toyosuTopTons"):
            new_entry["toyosuTopTons"] = prev_same["toyosuTopTons"]
        if not new_entry["fukuokaTsushimaPrices"] and prev_same.get("fukuokaTsushimaPrices"):
            new_entry["fukuokaTsushimaPrices"] = prev_same["fukuokaTsushimaPrices"]
        if new_entry["nagasakiTotalTons"] is None and prev_same.get("nagasakiTotalTons") is not None:
            new_entry["nagasakiTotalTons"] = prev_same["nagasakiTotalTons"]
        if prev_same.get("highlights") and len(prev_same["highlights"]) > len(new_entry["highlights"]):
            new_entry["highlights"] = prev_same["highlights"]

    updated.append(new_entry)
    updated.sort(key=lambda x: x.get("date", ""))
    return updated[-14:]


def write_data_js(payload: dict[str, Any]) -> None:
    js_body = (
        "// 自動生成ファイル（scripts/fetch_markets.py により data/market_data.json から生成）\n"
        "// 手編集せず scripts/fetch_markets.py を実行してください。\n"
        f"window.MARKET_RADAR_DATA = {json.dumps(payload, ensure_ascii=False, indent=2)};\n"
    )
    DATA_JS_PATH.write_text(js_body, encoding="utf-8")


def run(build_only: bool = False, dry_run: bool = False) -> int:
    if not MARKET_DATA_PATH.exists():
        print(f"ERROR: {MARKET_DATA_PATH} not found", file=sys.stderr)
        return 1

    data = json.loads(MARKET_DATA_PATH.read_text(encoding="utf-8"))
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8")) if HISTORY_PATH.exists() else []

    if build_only:
        data["history"] = history
        if not data.get("focusSpotlight"):
            data["focusSpotlight"] = build_focus_spotlight(data.get("markets", []))
        if not dry_run:
            write_data_js(data)
        print(f"[build-only] data.js generated ({len(data.get('markets', []))} markets, {len(history)} history days)")
        return 0

    now = now_jst()
    ts = format_jst_label(now)
    fetch_log: list[dict[str, str]] = []
    by_id = {m["id"]: m for m in data["markets"]}

    update_tokyo(by_id["tokyo"], fetch_log, ts)
    ft_extra = update_fukuoka_and_tsushima(by_id["fukuoka"], by_id["tsushima"], fetch_log, ts)
    update_osaka(by_id["osaka"], fetch_log, ts)
    update_kyoto(by_id["kyoto"], fetch_log, ts)

    spotlight = build_focus_spotlight(data["markets"])
    data["updatedAt"] = now.isoformat(timespec="seconds")
    data["updatedLabel"] = ts
    data["focusSpotlight"] = spotlight
    data["executiveSummary"] = synthesize_executive_summary(data["markets"], spotlight)
    history = update_history(history, data["markets"], ft_extra)
    data["history"] = history
    data["fetchLog"] = fetch_log

    ok_count = sum(1 for item in fetch_log if item["status"] == "ok")
    print(f"[fetch_markets] completed at {ts} | ok={ok_count}/{len(fetch_log)} sources")
    for item in fetch_log:
        print(f"  - [{item['status']}] {item['market']} / {item['source']}: {item['detail']}")

    if not dry_run:
        HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        MARKET_DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        write_data_js(data)
        print(f"[fetch_markets] wrote {MARKET_DATA_PATH.name}, {HISTORY_PATH.name}, and {DATA_JS_PATH.name}")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ファインアトラス 5市場鮮魚市況 自動取得・ビルドツール")
    parser.add_argument("--build-only", action="store_true", help="通信せず data/market_data.json から data.js を再生成")
    parser.add_argument("--dry-run", action="store_true", help="ファイルを書き換えずに取得テストのみ実行")
    args = parser.parse_args()
    return run(build_only=args.build_only, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
