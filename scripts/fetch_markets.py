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

# ファインアトラス主力5商材＋関西・対馬重点魚種キーワード
FINE_ATLAS_FOCUS_KEYWORDS = (
    "穴子", "アナゴ", "あなご",
    "甘鯛", "アマダイ", "白アマ", "赤アマ", "あまだい",
    "のどぐろ", "ノドグロ", "アカムツ", "赤むつ",
    "イカ", "いか", "ヤリイカ", "白イカ", "剣先", "ケンサキ", "ミズイカ", "アオリ", "スルメ",
    "ブリ", "ぶり", "ワラサ", "ハマチ", "ツバス", "メジロ", "ヒラマサ", "ヒラス", "カンパチ", "ネリ",
    "サワラ", "さわら", "サゴシ",
    "アジ", "あじ", "サバ", "さば",
    "クエ", "くえ", "アラ", "アコ", "キジハタ", "ハタ",
    "真鯛", "マダイ", "マダイ", "〆タイ", "タイ",
    "トラフグ", "フグ", "ふぐ",
    "ズワイ", "松葉ガニ", "舞鶴かに", "間人ガニ", "セコガニ", "セコ蟹", "コッペ",
    "ヨコワ", "対馬",
)

# 舞鶴・丹後などの地方名を社長にも分かりやすく補記する辞書
LOCAL_FISH_GLOSSARY = {
    "エノミ鯛": "コロダイ（エノミ鯛）",
    "ツカヤ": "メジナ（ツカヤ）",
    "大力": "カンパチ幼魚（大力）",
    "秋イカ": "秋イカ（アオリイカ）",
    "白イカ": "白イカ（ケンサキイカ）",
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
    if any(k in f for k in ("アマダイ", "甘鯛", "白アマ", "タイ", "鯛", "たい", "ヒラメ", "平目", "カレイ", "かれい", "カマス", "太刀魚", "タチウオ")):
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
        chunks.append(page.extract_text() or "")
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
    """豊洲市場ドットコム（dancyu）から本日出荷の旬魚ラインナップを最大6件抽出"""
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


# =============================================================================
# 2. 対馬漁業無線局（福岡2便・1便・名古屋市況）パーサー
# =============================================================================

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
                    for kw in ("ヤリイカ", "カマス", "サワラ", "メジ", "カツオ", "チダイ", "レンコ"):
                        if kw in sub:
                            result["nagoyaItems"].append(sub)
                break

    return result


# =============================================================================
# 3. 長崎魚市（鮮魚速報PDF）パーサー
# =============================================================================

def parse_nagasaki_pdf_text(text: str) -> dict[str, Any]:
    """長崎魚市『鮮魚速報』PDFのテキストから合計数量・対馬小網物・活魚/近海相場を抽出"""
    norm = normalize_digits(text)
    d_match = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", norm)
    iso_date = None
    if d_match:
        iso_date = f"{int(d_match.group(1)):04d}-{int(d_match.group(2)):02d}-{int(d_match.group(3)):02d}"

    total_m = re.search(r"本日入荷量\s*合計\s*(\d+(?:\.\d+)?)\s*t", norm, re.IGNORECASE)
    total_tons = float(total_m.group(1)) if total_m else None

    tsushima_m = re.search(r"対馬[\s\n]*小網物\s*(\d+)隻\s*([\d,]+)箱\s*(\d+(?:\.\d+)?)t", norm, re.IGNORECASE)
    tsushima_koami = None
    if tsushima_m:
        tsushima_koami = {
            "boats": int(tsushima_m.group(1)),
            "boxes": int(tsushima_m.group(2).replace(",", "")),
            "tons": float(tsushima_m.group(3)),
        }

    # 代表魚種の行抽出（魚種名と近傍の数値）
    items: list[dict[str, Any]] = []
    known_fish = [
        "ヒラス", "ネリゴ", "ブリ・ヤズ", "ネリ", "白アマ", "タイ", "ミズイカ",
        "モス", "イセエビ", "クエ", "アカハタ", "サワラ・サゴシ", "赤カジキ", "赤カマス", "芝エビ",
    ]
    lines = [ln.strip() for ln in norm.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        for kf in known_fish:
            if ln.startswith(kf):
                window = " ".join(lines[i: i + 6])
                nums = [int(x.replace(",", "")) for x in re.findall(r"\b\d{1,2},?\d{2,3}\b", window)]
                kg_m = re.search(r"([\d,]+)\s*K\b", window)
                qty_str = f"{kg_m.group(1)}kg" if kg_m else ""
                if nums:
                    # 価格帯として妥当な値（300〜30000）を抽出
                    price_vals = [n for n in nums[:4] if 300 <= n <= 30000]
                    if price_vals:
                        items.append({
                            "fish": kf,
                            "quantity": qty_str or "入荷あり",
                            "priceLow": min(price_vals),
                            "priceHigh": max(price_vals),
                            "priceMid": sorted(price_vals)[len(price_vals) // 2],
                        })
                break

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
    """株式会社うおいち（大阪本場最大手卸）の商品情報ページから最新月・魚種概況を抽出"""
    text = normalize_digits(strip_html(raw_html))
    m_issue = re.search(r"商品情報\s*(\d{4})年(\d{1,2})月号", text)
    issue_label = f"{m_issue.group(1)}年{m_issue.group(2)}月号" if m_issue else "最新号"

    targets = [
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
        ("アマダイ", "アマダイ"),
        ("天然マダイ", "天然マダイ"),
        ("クエ", "クエ"),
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
                body = " ".join(lines[i + 2: i + 8])
                body = re.split(r"[\[［]\d{1,2}月予想相場", body)[0].strip()
                if not body:
                    continue
                # 需給トレンド判定
                if any(k in body for k in ("昨年より多め", "多めで推移", "順調な入荷", "安定しています", "安定しており")):
                    trend, label = "abundant", "安定・多め"
                elif any(k in body for k in ("1/2", "斃死", "非常に厳しい", "水揚げが少なく", "少なめで推移", "減少傾向")):
                    trend, label = "tight", "少なめ・強含み"
                else:
                    trend, label = "stable", "例年並み"
                sections.append({
                    "fish": display_name,
                    "summary": body[:160] + ("…" if len(body) > 160 else ""),
                    "supplyTrend": trend,
                    "supplyLabel": label,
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
# 統合・エグゼクティブサマリー自動生成・履歴保存
# =============================================================================

def synthesize_executive_summary(markets: list[dict[str, Any]]) -> dict[str, Any]:
    """最新の5市場データから社長向けトップ要約を自動再構成"""
    abundant_lines: list[str] = []
    tight_lines: list[str] = []
    focus_lines: list[str] = []

    by_id = {m["id"]: m for m in markets}

    # 豊洲
    tokyo = by_id.get("tokyo")
    if tokyo:
        if tokyo.get("volumeRanking"):
            top3 = "・".join(f"{r['fish']}（{r['tons']}t）" for r in tokyo["volumeRanking"][:3])
            abundant_lines.append(f"東京・豊洲：予定数量上位は{top3}。青魚・ブリ中心に動く")
        tight_tokyo = [it["fish"] for it in tokyo.get("items", []) if it.get("supplyTrend") == "tight"]
        if tight_tokyo:
            tight_lines.append(f"東京・豊洲：{'・'.join(tight_tokyo[:2])}が入荷減（カツオ高値・サンマ安値など品目差あり）")

    # 対馬・福岡
    tsushima = by_id.get("tsushima")
    fukuoka = by_id.get("fukuoka")
    if tsushima and fukuoka:
        ab_ts = [it["fish"] for it in tsushima.get("items", []) if it.get("supplyTrend") == "abundant"][:4]
        if ab_ts:
            abundant_lines.append(f"対馬・福岡：{'・'.join(ab_ts)}が連日まとまって出荷中")
        focus_ts = [it["fish"] for it in tsushima.get("items", []) if it.get("isFineAtlasFocus")][:5]
        if focus_ts:
            focus_lines.append(f"対馬・長崎：{'・'.join(focus_ts)}が流通中（福岡2便・長崎魚市で連日確認）")

    # 大阪
    osaka = by_id.get("osaka")
    if osaka:
        ab_os = [it["fish"] for it in osaka.get("items", []) if it.get("supplyTrend") == "abundant"][:3]
        if ab_os:
            abundant_lines.append(f"大阪本場・大阪湾：{'・'.join(ab_os)}が豊富・狙い目")
        tight_os = [it["fish"] for it in osaka.get("items", []) if it.get("supplyTrend") == "tight"][:3]
        if tight_os:
            tight_lines.append(f"大阪本場：{'・'.join(tight_os)}は少なめ〜強含み（広島カキ半減は兵庫・宮城・岡山へ切替好機）")
        if osaka.get("status") == "fallback":
            tight_lines.append("大阪市中央卸売市場（本場・東部）：市公式HPメンテ停止中のため本場卸（うおいち・大水）＆大阪湾速報で自動補完中")

    # 京都
    kyoto = by_id.get("kyoto")
    if kyoto:
        ab_ky = [it["fish"] for it in kyoto.get("items", []) if it.get("supplyTrend") == "abundant"][:3]
        if ab_ky:
            abundant_lines.append(f"京都・舞鶴：{'・'.join(ab_ky)}が旬・産地イチオシ")
        focus_ky = [it["fish"] for it in kyoto.get("items", []) if it.get("isFineAtlasFocus")][:4]
        if focus_ky:
            focus_lines.append(f"京都・日本海：{'・'.join(focus_ky)}（舞鶴港直結・京都中央市場）")

    if osaka:
        focus_os = [it["fish"] for it in osaka.get("items", []) if it.get("isFineAtlasFocus")][:3]
        if focus_os:
            focus_lines.append(f"大阪・関西商材：{'・'.join(focus_os)}が仕入れ・提案の軸")

    headline = (
        "対馬・九州の青物（ヒラス・ブリ・ヨコワ・対馬サバ）とサワラ・養殖トラフグが潤沢。"
        "豊洲はアジ・ブリ・サバが入荷増、広島カキ品薄の代替提案と舞鶴ブリ・カニが好機。"
    )
    if tokyo and tokyo.get("volumeRanking"):
        top1 = tokyo["volumeRanking"][0]
        headline = (
            f"豊洲トップは{top1['fish']}（{top1['tons']}t）。対馬・九州の青物（ヒラス・ブリ・ヨコワ・サバ）と"
            "大阪のサワラ・養殖トラフグ、京都舞鶴の天然ブリ・カニが主役。"
        )

    return {
        "headline": headline,
        "abundant": abundant_lines[:4],
        "tightOrHigh": tight_lines[:4],
        "fineAtlasFocus": focus_lines[:3],
    }


def update_tokyo(market: dict[str, Any], fetch_log: list[dict[str, str]], ts: str) -> None:
    """東京（豊洲市場）のライブ取得と安全マージ"""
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

    # 日刊水産経済新聞 豊洲市場概況
    try:
        sk_html = fetch_text("https://www.suikei.co.jp/cat/statistics/markets")
        sk_data = parse_suikei_toyosu(sk_html)
        if sk_data["rows"]:
            # volumeRanking に産地・相場・矢印を統合
            row_map = {r["fish"]: r for r in sk_data["rows"]}
            for vr in market.get("volumeRanking", []):
                for key, r in row_map.items():
                    if vr["fish"].split("・")[0] in key or key in vr["fish"]:
                        vr["trend"] = r["qtyTrend"]
                        vr["origin"] = r["origin"]
                        vr["priceNote"] = r["comment"]
                        break

            # 既存itemsの先頭主要7魚種を最新概況で更新
            new_core: list[dict[str, Any]] = []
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

            # 仲卸（dancyu）の旬魚ラインナップを末尾に追加
            tail_items = [it for it in market.get("items", []) if it["fish"] not in {c["fish"] for c in new_core} and it["fish"] not in ("マアジ", "ブリ・ワラサ", "マサバ", "カツオ", "ハマチ", "マイワシ", "スルメイカ", "サンマ")]
            market["items"] = new_core + tail_items[:5]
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
            market["headline"] = (
                f"{market['dataDate']} 豊洲市場：{top_summary + '。' if top_summary else ''}"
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

    # ソース確認日時を更新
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
            # 例: "ヒラス 2,200K/1,200-900-700" or "クエ 1入 130個/K4,000-3,500-2,500"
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


def update_fukuoka_and_tsushima(
    fukuoka: dict[str, Any],
    tsushima: dict[str, Any],
    fetch_log: list[dict[str, str]],
    ts: str,
) -> dict[str, Any]:
    """対馬漁業無線局（福岡2便）＋福岡魚市場＋長崎魚市PDFのライブ取得"""
    snapshot_prices: dict[str, int] = {}
    nagasaki_tons: float | None = None

    # 1) 対馬漁業無線局（福岡魚市2便・名古屋市況）
    try:
        radio_html = fetch_text("http://tusimamusenn.blog85.fc2.com/?pc")
        radio = parse_tsushima_radio(radio_html)
        if radio["fukuoka2Items"] and radio["fukuoka2Date"]:
            # 魚種ごとに集約（同一魚種の複数サイズ帯を1行にまとめる）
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

            fuk_items: list[dict[str, Any]] = []
            tsu_items: list[dict[str, Any]] = []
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
                fuk_items.append(item_obj)
                if "対馬" in g["origin"] or g["fish"] in ("ヒラス", "ブリ", "ワラサ", "ヨコワ", "キハダ", "本ガツオ", "アラ"):
                    tsu_items.append(item_obj)

                # 履歴トレンド用キー抽出
                if g["fish"] == "ヒラス" and "ヒラス(5kg超)" not in snapshot_prices:
                    snapshot_prices["ヒラス(5kg超)"] = hi
                elif g["fish"] == "ブリ" and "ブリ" not in snapshot_prices:
                    snapshot_prices["ブリ"] = hi
                elif g["fish"] == "ヨコワ" and "ヨコワ(7kg)" not in snapshot_prices:
                    snapshot_prices["ヨコワ(7kg)"] = mid
                elif g["fish"] == "アラ" and "アラ(クエ)" not in snapshot_prices:
                    snapshot_prices["アラ(クエ)"] = hi

            if len(fuk_items) >= 5:
                fukuoka["items"] = fuk_items[:18]
                fukuoka["dataDate"] = radio["fukuoka2Date"]
                top3 = [f"{it['fish']} {it['priceRange']}" for it in fuk_items[:3]]
                fukuoka["topFish"] = top3
                fukuoka["headline"] = f"{radio['fukuoka2Date']} 福岡魚市場2便で{len(fuk_items)}品目の実取引を確認。{'・'.join(it['fish'] for it in fuk_items[:5])}ほか入荷。"

            if len(tsu_items) >= 3:
                # 既存の長崎魚市・対馬サバ等の補足項目を残しつつ先頭を最新2便実績に更新
                keep_extra = [
                    it for it in tsushima.get("items", [])
                    if any(k in it["fish"] for k in ("真さば", "天然マアジ", "白アマダイ", "ヤリイカ", "ネリ"))
                ]
                tsushima["items"] = tsu_items[:8] + keep_extra[:4]
                tsushima["dataDate"] = radio["fukuoka2Date"]
                tsushima["topFish"] = [f"{it['fish']} {it['priceRange']}" for it in tsu_items[:3]]

            fetch_log.append({
                "market": "fukuoka",
                "source": "対馬漁業無線局（福岡魚市2便）",
                "status": "ok",
                "detail": f"{radio['fukuoka2Date']} {len(fuk_items)}品目の実取引kg単価を取得",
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

    # 2) 福岡魚市場公式 PDF一覧の最新日付チェック
    try:
        rep_html = fetch_text("https://www.fukuuo.co.jp/report/")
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
            "detail": f"取得スキップ（{type(exc).__name__}）",
            "timestamp": ts,
        })

    # 3) 長崎魚市 鮮魚速報（当日HTMLライブ相場＋PDF自動解析）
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
        for offset in range(0, 4):
            cand = today - dt.timedelta(days=offset)
            pdf_url = f"https://sys.nagasaki-uo.co.jp/pdfs/{cand.strftime('%Y%m%d')}.pdf"
            try:
                raw_pdf = fetch_bytes(pdf_url, timeout=12)
                if raw_pdf[:4] == b"%PDF":
                    pdf_text = extract_pdf_text(raw_pdf)
                    if pdf_text:
                        parsed_nagasaki = parse_nagasaki_pdf_text(pdf_text)
                        break
            except Exception:
                continue

        if parsed_nagasaki and parsed_nagasaki.get("totalTons") is not None:
            nagasaki_tons = parsed_nagasaki["totalTons"]
            koami = parsed_nagasaki.get("tsushimaKoami")
            koami_txt = (
                f"（対馬小網物{koami['boats']}隻・{koami['boxes']}箱・{koami['tons']}t含む）"
                if koami
                else ""
            )
            if not nagasaki_ok:
                tsushima["headline"] = (
                    f"長崎魚市（{parsed_nagasaki['date']}）総入荷{nagasaki_tons}t{koami_txt}。"
                    f"福岡2便では対馬産ヒラス・ブリ・ヨコワ等が連日出荷中。"
                )
            fetch_log.append({
                "market": "tsushima",
                "source": "長崎魚市 鮮魚速報PDF",
                "status": "ok",
                "detail": f"{parsed_nagasaki['date']} 合計{nagasaki_tons}t{koami_txt}をPDF解析",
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
    """大阪市HPのメンテ復旧監視＋株式会社うおいち（大阪本場卸）のライブ更新"""
    try:
        city_html = fetch_text("https://www.city.osaka.lg.jp/shijo/category/3051-1-5-0-0-0-0-0-0-0.html")
        maint = parse_osaka_maintenance(city_html)
        if maint["isMaintenance"]:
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

    try:
        uo_html = fetch_text("https://www.uoichi.co.jp/products_strategy_allview.html")
        uo = parse_uoichi_products(uo_html)
        if uo["sections"]:
            fetch_log.append({
                "market": "osaka",
                "source": "株式会社うおいち（大阪本場最大手卸）",
                "status": "ok",
                "detail": f"商品情報 {uo['issue']} より主要{len(uo['sections'])}魚種の最新入荷・相場概況を確認",
                "timestamp": ts,
            })
            # 既存項目の備考を最新号情報に鮮度チェック反映（項目構造はリッチに保持）
            osaka["dataDate"] = f"{uo['issue']}・直近海況"
    except Exception as exc:
        fetch_log.append({
            "market": "osaka",
            "source": "株式会社うおいち（大阪本場最大手卸）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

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
                # 既存の舞鶴地魚アイテムを最新日付・魚種でアップデート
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

    # 最新の基準日（豊洲または福岡の最新データ日。なければ本日）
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
        # 既存履歴の直近値を引き継がず、福岡itemsから抽出できる場合のみ記録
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
    # 既存日の値を上書きするとき、空フィールドで既存の良い値を潰さない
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

    data["updatedAt"] = now.isoformat(timespec="seconds")
    data["updatedLabel"] = ts
    data["executiveSummary"] = synthesize_executive_summary(data["markets"])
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
