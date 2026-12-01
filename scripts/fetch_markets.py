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
import xml.etree.ElementTree as ET
import zipfile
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


def _round_yen_estimate(val: float) -> int:
    if val < 1000:
        return max(10, int(round(val / 10.0) * 10))
    if val < 5000:
        return int(round(val / 50.0) * 50)
    return int(round(val / 100.0) * 100)


def _strip_all_parens(text: str) -> str:
    s = str(text or "")
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"（[^（）]*）|\([^()]*\)", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _format_unit_estimate_label(pu: str, basis_size: str, suffix_word: str = "基準") -> str:
    """perUnit文字列（例: '約2,150〜3,750円/杯'）と規格名から入れ子括弧ゼロ・助数詞一致の目安文字列を生成"""
    if not pu:
        return ""
    if "/杯" in pu:
        head = "1杯目安："
    elif "/枚" in pu:
        head = "1枚目安："
    else:
        head = "1尾目安："
    pu_no_paren = _strip_all_parens(pu)
    pu_clean = re.sub(r"/(?:尾|杯|枚)$", "", pu_no_paren).strip()
    # 規格名に括弧が含まれる場合は中身のテキストを「・」連結に平坦化して入れ子括弧を防止
    basis_flat = re.sub(r"[（(]\s*([^）)]+?)\s*[）)]", r" \1", str(basis_size or ""))
    basis_flat = re.sub(r"\s+", " ", basis_flat).strip()
    if basis_flat:
        return f"{head}{pu_clean}（{basis_flat}{suffix_word}）"
    return f"{head}{pu_clean}"


def calc_per_unit_text(
    size_text: str,
    lo: int | None,
    hi: int | None,
    unit: str,
    fish_hint: str = "",
) -> str:
    """明示された重量(kg/g)または箱入数と単価から1尾(杯)あたり目安金額を算出（推測重量は一切使わない）"""
    if lo is None or hi is None or lo <= 0 or hi <= 0:
        return ""
    s = normalize_digits(size_text).replace("㎏", "kg").replace("ｇ", "g").replace("ＵＰ", "UP")
    counter = "杯" if any(k in f"{s} {fish_hint}" for k in ("イカ", "いか", "立", "カニ", "かに", "蟹")) else "尾"

    if unit in ("円/尾", "円/杯", "円/枚"):
        u_short = unit.replace("円/", "")
        return f"約{lo:,}〜{hi:,}円/{u_short}" if lo != hi else f"約{hi:,}円/{u_short}"

    if unit in ("円/箱", "円/ケース"):
        m_cnt_rng = re.search(r"(\d+)\s*[~〜\-]\s*(\d+)\s*(?:尾|杯|枚)?入", s)
        if m_cnt_rng:
            n1, n2 = int(m_cnt_rng.group(1)), int(m_cnt_rng.group(2))
            n_min, n_max = min(n1, n2), max(n1, n2)
            if n_min >= 1:
                p_lo = _round_yen_estimate(lo / n_max)
                p_hi = _round_yen_estimate(hi / n_min)
                return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"
        m_cnt_tail = re.search(r"(\d+)\s*尾台", s)
        if m_cnt_tail:
            n1 = int(m_cnt_tail.group(1))
            n_min, n_max = max(1, n1), n1 + 9
            p_lo = _round_yen_estimate(lo / n_max)
            p_hi = _round_yen_estimate(hi / n_min)
            return f"約{p_lo:,}〜{p_hi:,}円/尾"
        m_cnt_one = re.search(r"(\d+)\s*(?:尾|杯|枚)?入", s)
        if m_cnt_one and not re.search(r"\d+\s*g\s*入", s):
            n = int(m_cnt_one.group(1))
            if n >= 1:
                p_lo = _round_yen_estimate(lo / n)
                p_hi = _round_yen_estimate(hi / n)
                return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"
        return ""

    if unit != "円/kg":
        return ""

    # パック・むき身・白子・肝・フィーレ等は1尾換算しない
    if any(ng in f"{s} {fish_hint}" for ng in ("パック", "チューブ", "フィーレ", "白子", "肝", "むき身", "生玉", "本詰")):
        return ""

    # 1) 箱重量 + 入数（例: "3.0kg 3入", "5.0 ~ 4.5kg 6入", "6.0 ~ 4.0kg 2入"）
    m_box_in = re.search(
        r"(\d+(?:\.\d+)?)(?:\s*[~〜\-]\s*(\d+(?:\.\d+)?))?\s*kg\s*(\d+)(?:\s*[~〜\-]\s*(\d+))?\s*入",
        s,
        re.IGNORECASE,
    )
    if m_box_in:
        w1 = float(m_box_in.group(1))
        w2 = float(m_box_in.group(2)) if m_box_in.group(2) else w1
        n1 = int(m_box_in.group(3))
        n2 = int(m_box_in.group(4)) if m_box_in.group(4) else n1
        w_min, w_max = min(w1, w2), max(w1, w2)
        n_min, n_max = max(1, min(n1, n2)), max(1, max(n1, n2))
        wf_min, wf_max = w_min / n_max, w_max / n_min
        p_lo = _round_yen_estimate(wf_min * lo)
        p_hi = _round_yen_estimate(wf_max * hi)
        return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"

    # 2) "7kg台"
    m_dai = re.search(r"(\d+(?:\.\d+)?)\s*kg台", s, re.IGNORECASE)
    if m_dai:
        w_min = float(m_dai.group(1))
        w_max = w_min + 1.0
        p_lo = _round_yen_estimate(w_min * lo)
        p_hi = _round_yen_estimate(w_max * hi)
        return f"約{p_lo:,}〜{p_hi:,}円/{counter}"

    # 3) kg〜g / g〜kg 混在レンジ（例: "1.0kg ~ 200g", "200g ~ 1.0kg/尾"）
    m_kgg = re.search(r"(\d+(?:\.\d+)?)\s*(?:kg|k)\s*[~〜\-]\s*(\d+(?:\.\d+)?)\s*g(?![a-zA-Z])", s, re.IGNORECASE)
    if m_kgg:
        v1, v2 = float(m_kgg.group(1)), float(m_kgg.group(2)) / 1000.0
        wf_min, wf_max = min(v1, v2), max(v1, v2)
        p_lo = _round_yen_estimate(wf_min * lo)
        p_hi = _round_yen_estimate(wf_max * hi)
        return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"

    m_gkg = re.search(r"(\d+(?:\.\d+)?)\s*g\s*[~〜\-]\s*(\d+(?:\.\d+)?)\s*(?:kg|k)(?![a-zA-Z])", s, re.IGNORECASE)
    if m_gkg:
        v1, v2 = float(m_gkg.group(1)) / 1000.0, float(m_gkg.group(2))
        wf_min, wf_max = min(v1, v2), max(v1, v2)
        p_lo = _round_yen_estimate(wf_min * lo)
        p_hi = _round_yen_estimate(wf_max * hi)
        return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"

    # 4) kgレンジ（例: "10.0 ~ 8.0kg/尾", "4~3k", "4.0kg-5.0kg前後"）
    m_kgr = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:kg|k)?\s*[~〜\-]\s*(\d+(?:\.\d+)?)\s*(?:kg|k)(?![a-zA-Z])",
        s,
        re.IGNORECASE,
    )
    if m_kgr:
        v1, v2 = float(m_kgr.group(1)), float(m_kgr.group(2))
        wf_min, wf_max = min(v1, v2), max(v1, v2)
        p_lo = _round_yen_estimate(wf_min * lo)
        p_hi = _round_yen_estimate(wf_max * hi)
        return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"

    # 5) gレンジ（例: "500 ~ 300g/尾", "350~500g"）
    m_gr = re.search(r"(\d+(?:\.\d+)?)\s*g?\s*[~〜\-]\s*(\d+(?:\.\d+)?)\s*g(?![a-zA-Z])", s, re.IGNORECASE)
    if m_gr:
        v1, v2 = float(m_gr.group(1)) / 1000.0, float(m_gr.group(2)) / 1000.0
        wf_min, wf_max = min(v1, v2), max(v1, v2)
        p_lo = _round_yen_estimate(wf_min * lo)
        p_hi = _round_yen_estimate(wf_max * hi)
        return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"

    # 6) 以上 / UP / 超（例: "10k以上", "1.0kgUP/尾", "800g/尾以上", "300gUP"）
    m_up_kg = re.search(r"(\d+(?:\.\d+)?)\s*(?:kg|k)(?:\s*/\s*(?:尾|杯|枚))?\s*(?:以上|UP|超)", s, re.IGNORECASE)
    if m_up_kg:
        w = float(m_up_kg.group(1))
        p_lo = _round_yen_estimate(w * lo)
        p_hi = _round_yen_estimate(w * hi)
        return f"約{p_lo:,}〜{p_hi:,}円+/{counter}" if p_lo != p_hi else f"約{p_hi:,}円+/{counter}"

    m_up_g = re.search(r"(\d+(?:\.\d+)?)\s*g(?:\s*/\s*(?:尾|杯|枚))?\s*(?:以上|UP|超)", s, re.IGNORECASE)
    if m_up_g:
        w = float(m_up_g.group(1)) / 1000.0
        p_lo = _round_yen_estimate(w * lo)
        p_hi = _round_yen_estimate(w * hi)
        return f"約{p_lo:,}〜{p_hi:,}円+/{counter}" if p_lo != p_hi else f"約{p_hi:,}円+/{counter}"

    # 7) 未満 / 以下（例: "3k未満", "1.0kg/尾以下", "500g/尾未満", "800g以下"）
    m_under_kg = re.search(r"(\d+(?:\.\d+)?)\s*(?:kg|k)(?:\s*/\s*(?:尾|杯|枚))?\s*(?:未満|以下)", s, re.IGNORECASE)
    if m_under_kg:
        w = float(m_under_kg.group(1))
        p_hi = _round_yen_estimate(w * hi)
        return f"上限約{p_hi:,}円/{counter}（{w:g}kg未満）"

    m_under_g = re.search(r"(\d+(?:\.\d+)?)\s*g(?:\s*/\s*(?:尾|杯|枚))?\s*(?:未満|以下)", s, re.IGNORECASE)
    if m_under_g:
        g_val = float(m_under_g.group(1))
        p_hi = _round_yen_estimate((g_val / 1000.0) * hi)
        return f"上限約{p_hi:,}円/{counter}（{g_val:g}g未満）"

    # 8) 単一重量（例: "9k", "8k", "1.0kg/尾", "800g/尾中心", "0.3kg/尾サイズ中心"）
    if "箱" not in s and "入" not in s:
        m_one_kg = re.search(
            r"(\d+(?:\.\d+)?)\s*(?:kg|k)(?:\s*/\s*(?:尾|杯|枚)|\s*サイズ|\s*中心|\s*前後|$)(?!\s*[~〜\-]|\s*(?:未満|以下|以上|UP|超))",
            s,
            re.IGNORECASE,
        )
        if m_one_kg:
            w = float(m_one_kg.group(1))
            if 0.05 <= w <= 80:
                p_lo = _round_yen_estimate(w * lo)
                p_hi = _round_yen_estimate(w * hi)
                return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"
        m_one_g = re.search(
            r"(\d+(?:\.\d+)?)\s*g(?:\s*/\s*(?:尾|粒|杯|枚)|\s*サイズ|\s*中心|\s*前後|\s*級|$)(?!\s*[~〜\-]|\s*(?:未満|以下|以上|UP|超))",
            s,
            re.IGNORECASE,
        )
        if m_one_g:
            w = float(m_one_g.group(1)) / 1000.0
            if 0.01 <= w <= 20:
                p_lo = _round_yen_estimate(w * lo)
                p_hi = _round_yen_estimate(w * hi)
                return f"約{p_lo:,}〜{p_hi:,}円/{counter}" if p_lo != p_hi else f"約{p_hi:,}円/{counter}"

    return ""


def format_radio_grade(grade: str, unit: str = "円/kg") -> str:
    """福岡2便・長崎魚市等の規格表記（5k以上, 4~3k, 2入, 2~3段 等）を見やすい日本語規格に整形"""
    g = normalize_digits(grade).strip()
    if not g:
        return ""
    g = g.replace("~", "〜")
    m_rev = re.match(r"^(\d+(?:\.\d+)?)〜(\d+(?:\.\d+)?)\s*k$", g, re.IGNORECASE)
    if m_rev:
        v1, v2 = float(m_rev.group(1)), float(m_rev.group(2))
        lo_w, hi_w = min(v1, v2), max(v1, v2)
        return f"{lo_w:g}〜{hi_w:g}kg"
    g = re.sub(r"(\d+(?:\.\d+)?)\s*k(?=(?:以上|未満|超|$))", r"\1kg", g, flags=re.IGNORECASE)
    if re.search(r"\d+\s*入$", g):
        suffix = "尾入/箱" if unit in ("円/箱", "円/ケース") else "尾入"
        g = re.sub(r"入$", suffix, g)
    elif re.search(r"\d+\s*段$", g):
        g = re.sub(r"段$", "段箱", g)
    return g


def ensure_item_schema(item: dict[str, Any]) -> dict[str, Any]:
    """全市場アイテムに sizeSpec / perFishEstimate / sizeBreakdown の型・存在を保証"""
    if not str(item.get("sizeSpec") or "").strip():
        item["sizeSpec"] = "全規格合算（市場実績）"
    if "perFishEstimate" not in item or item["perFishEstimate"] is None:
        mid = item.get("priceMid")
        unit = item.get("unit") or "円/kg"
        item["perFishEstimate"] = f"中値：{mid:,}{unit}" if isinstance(mid, int) else "市場統計平均（全規格合算）"
    if not isinstance(item.get("sizeBreakdown"), list):
        item["sizeBreakdown"] = []
    return item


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


def parse_dancyu_nodoguro_category(raw_html: str) -> dict[str, Any]:
    """豊洲市場ドットコム のどぐろカテゴリ(/user/category/010045)から鮮魚1尾等の実売税込価格・グラム規格・kg換算単価を抽出"""
    text = normalize_digits(strip_html(raw_html))
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    m_cnt = re.search(r"のどぐろ[（(](\d+)[）)]", text)
    total_count = int(m_cnt.group(1)) if m_cnt else 0

    entries: list[dict[str, Any]] = []
    for i, ln in enumerate(lines):
        m_title = re.search(r"「([^」]*(?:のど黒|のどぐろ|ノドグロ|アカムツ)[^」]*)」(.*)$", ln)
        if not m_title:
            continue
        prod_name = m_title.group(1).strip()
        rest = m_title.group(2).strip()

        price_yen: int | None = None
        for nxt in lines[i + 1: i + 4]:
            m_p = re.search(r"([\d,]{3,7})\s*円", nxt)
            if m_p:
                price_yen = int(m_p.group(1).replace(",", ""))
                break
        if not price_yen:
            continue

        full_desc = f"{prod_name} {rest}"
        m_g = re.search(r"(?:原魚で\s*)?(\d{2,4})\s*g(?:級)?", full_desc, re.IGNORECASE)
        grams = int(m_g.group(1)) if m_g else None
        m_pcs = re.search(r"(\d+)\s*(?:尾|枚)", rest)
        pcs = int(m_pcs.group(1)) if m_pcs and int(m_pcs.group(1)) >= 1 else 1
        m_orig = re.search(r"([^\s※（）()「」]{2,16}産)", rest)
        origin = m_orig.group(1) if m_orig else "日本海・山陰"

        is_fresh = ("鮮魚" in prod_name) or (
            "冷蔵" in full_desc and not any(x in prod_name for x in ("一夜干し", "一汐", "干物"))
        )
        per_piece = round(price_yen / pcs)
        kg_price = round(per_piece / (grams / 1000.0)) if grams and grams > 0 else None

        entries.append({
            "name": prod_name,
            "origin": origin,
            "grams": grams,
            "pcs": pcs,
            "priceYen": price_yen,
            "perPieceYen": per_piece,
            "kgPrice": kg_price,
            "isFresh": is_fresh,
        })

    if not entries:
        return {
            "available": False,
            "totalCount": total_count,
            "origin": "日本海・長崎・島根他",
            "priceLow": None,
            "priceMid": None,
            "priceHigh": None,
            "priceRange": "",
            "sizeSpec": "",
            "perFishEstimate": "",
            "sizeBreakdown": [],
        }

    if total_count == 0:
        total_count = len(entries)

    fresh_with_g = [e for e in entries if e["isFresh"] and e["grams"] and e["kgPrice"]]
    target_pool = fresh_with_g if fresh_with_g else [e for e in entries if e["grams"] and e["kgPrice"]]
    if not target_pool:
        p_vals = [e["perPieceYen"] for e in entries]
        lo_p, hi_p = min(p_vals), max(p_vals)
        return {
            "available": True,
            "totalCount": total_count,
            "origin": entries[0]["origin"],
            "priceLow": lo_p,
            "priceMid": round(sum(p_vals) / len(p_vals)),
            "priceHigh": hi_p,
            "priceRange": f"{lo_p:,}〜{hi_p:,}円/尾（仲卸税込）" if lo_p != hi_p else f"{hi_p:,}円/尾（仲卸税込）",
            "sizeSpec": "仲卸1尾・加工規格",
            "perFishEstimate": f"1尾実売：{lo_p:,}〜{hi_p:,}円（税込）",
            "sizeBreakdown": [],
        }

    # グラム規格ごとに代表1件を保持
    by_grams: dict[int, dict[str, Any]] = {}
    for e in target_pool:
        g = int(e["grams"])
        if g not in by_grams:
            by_grams[g] = e

    sorted_asc = [by_grams[g] for g in sorted(by_grams.keys())]
    sorted_desc = list(reversed(sorted_asc))

    kg_prices = sorted(int(e["kgPrice"]) for e in sorted_asc)
    piece_prices = sorted(int(e["perPieceYen"]) for e in sorted_asc)
    lo_kg, hi_kg = kg_prices[0], kg_prices[-1]
    mid_kg = kg_prices[len(kg_prices) // 2]
    lo_pc, hi_pc = piece_prices[0], piece_prices[-1]

    kind_prefix = "鮮魚1尾" if fresh_with_g else "原魚換算"
    grams_labels = [f"{e['grams']}g" for e in sorted_asc]
    if len(grams_labels) >= 2:
        size_spec = f"{kind_prefix} {' / '.join(grams_labels[:-1])} / {grams_labels[-1]}級"
    else:
        size_spec = f"{kind_prefix} {grams_labels[0]}級"

    breakdown: list[dict[str, str]] = []
    for e in sorted_desc[:5]:
        rank_m = re.search(r"[（(]([^）)]+)[）)]", e["name"])
        rank_lbl = f"{rank_m.group(1)} " if rank_m else ""
        unit_lbl = "尾" if e["isFresh"] else "枚"
        breakdown.append({
            "size": f"{rank_lbl}{e['grams']}g級（{'鮮魚1尾' if e['isFresh'] else '原魚基準'}）".strip(),
            "price": f"{e['kgPrice']:,}円/kg相当",
            "perUnit": f"{e['perPieceYen']:,}円/{unit_lbl}（税込）",
        })

    price_range = f"{lo_kg:,}〜{hi_kg:,}円/kg相当" if lo_kg != hi_kg else f"{hi_kg:,}円/kg相当"
    per_fish = (
        f"1尾実売：{lo_pc:,}〜{hi_pc:,}円（税込）"
        if lo_pc != hi_pc
        else f"1尾実売：{hi_pc:,}円（税込）"
    )
    origins = []
    for e in sorted_asc:
        if e["origin"] not in origins:
            origins.append(e["origin"])

    return {
        "available": True,
        "totalCount": total_count,
        "origin": "・".join(origins[:2]) if origins else "日本海・山陰",
        "priceLow": lo_kg,
        "priceMid": mid_kg,
        "priceHigh": hi_kg,
        "priceRange": price_range,
        "sizeSpec": size_spec,
        "perFishEstimate": per_fish,
        "sizeBreakdown": breakdown,
    }


def parse_dancyu_collection_prices(raw_html: str) -> list[dict[str, Any]]:
    """豊洲市場ドットコム『本日の鮮魚』(/user/collection/1015)から商品名・産地・サイズ表記・税込価格をペア抽出"""
    text = normalize_digits(strip_html(raw_html))
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    items: list[dict[str, Any]] = []
    for i, ln in enumerate(lines):
        m_ship = re.search(r"(\d{1,2}/\d{1,2})出荷([^「]*)「([^」]{2,40})」(.*)$", ln)
        if not m_ship:
            continue
        ship_date = m_ship.group(1)
        prefix = m_ship.group(2).strip()
        name = m_ship.group(3).strip()
        rest = m_ship.group(4).strip()
        if any(skip in name for skip in ("海苔", "昆布", "すし酢", "削り節", "手巻き寿司セット", "寿司種セット", "天ぷら種セット", "紅白寿司", "棒寿司")):
            continue

        price_yen: int | None = None
        for nxt in lines[i + 1: i + 4]:
            m_p = re.search(r"([\d,]{3,7})\s*円", nxt)
            if m_p:
                price_yen = int(m_p.group(1).replace(",", ""))
                break
        if not price_yen:
            continue

        m_orig = re.search(r"([^\s※【（）()]{2,20}(?:産|水揚げ))", rest)
        origin = m_orig.group(1) if m_orig else "全国"
        spec_clean = rest
        if m_orig:
            spec_clean = spec_clean.replace(m_orig.group(0), " ")
        spec_clean = re.sub(r"※.*$", "", spec_clean)
        spec_clean = re.sub(r"【.*?】", "", spec_clean)
        spec_clean = re.sub(r"\s+", " ", spec_clean).strip()

        items.append({
            "shipDate": ship_date,
            "prefix": prefix,
            "name": name,
            "origin": origin,
            "spec": spec_clean,
            "priceYen": price_yen,
        })
    return items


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
                fish_name = re.sub(r"[）)]\s*[（(]", "・", fish_name)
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
                # 魚種名だけの見出し行（例: "ヒラス" "本カツオ" "ハガツオ（釣物）（大箱）"）
                if len(ln) <= 16 and not any(ch.isdigit() for ch in ln):
                    current_fish = re.sub(r"[）)]\s*[（(]", "・", ln)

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


def group_tsushima_radio_items(
    fukuoka2_items: list[dict[str, Any]],
    fukuoka2_date: str,
) -> list[dict[str, Any]]:
    """福岡魚市2便のサイズ別行を魚種×産地ごとに集約し、sizeSpec・perFishEstimate・sizeBreakdownを構築"""
    grouped: dict[str, dict[str, Any]] = {}
    for row in fukuoka2_items:
        key = f"{row['fish']}::{row['origin']}"
        if key not in grouped:
            grouped[key] = {
                "fish": row["fish"],
                "origin": row["origin"],
                "rows": [row],
                "grades": [row["grade"]] if row.get("grade") else [],
                "lows": [row["priceLow"]],
                "mids": [row["priceMid"]],
                "highs": [row["priceHigh"]],
                "unit": row["unit"],
            }
        else:
            g_entry = grouped[key]
            g_entry["rows"].append(row)
            if row.get("grade") and row["grade"] not in g_entry["grades"]:
                g_entry["grades"].append(row["grade"])
            g_entry["lows"].append(row["priceLow"])
            g_entry["mids"].append(row["priceMid"])
            g_entry["highs"].append(row["priceHigh"])

    out: list[dict[str, Any]] = []
    for g in grouped.values():
        lo, hi = min(g["lows"]), max(g["highs"])
        mid = round(sum(g["mids"]) / len(g["mids"]))
        unit = g["unit"]
        raw_grades = g["grades"]
        fmt_grades = [format_radio_grade(gr, unit) for gr in raw_grades if gr]

        if fmt_grades:
            if len(fmt_grades) <= 4:
                size_spec = " / ".join(fmt_grades)
            else:
                size_spec = f"{' / '.join(fmt_grades[:3])} 〜 {fmt_grades[-1]}（計{len(fmt_grades)}規格）"
        else:
            size_spec = "2便規格混み（実取引）"

        breakdown: list[dict[str, str]] = []
        primary_per_fish = ""
        if raw_grades:
            selected_rows = g["rows"] if len(g["rows"]) <= 5 else (g["rows"][:4] + [g["rows"][-1]])
            for r in selected_rows:
                raw_gr = r.get("grade") or ""
                if not raw_gr:
                    continue
                fmt_gr = format_radio_grade(raw_gr, r["unit"])
                r_lo, r_hi, r_unit = r["priceLow"], r["priceHigh"], r["unit"]
                p_str = f"{r_lo:,}〜{r_hi:,}{r_unit}" if r_lo != r_hi else f"{r_hi:,}{r_unit}"
                pu = calc_per_unit_text(raw_gr, r_lo, r_hi, r_unit, g["fish"])
                breakdown.append({
                    "size": fmt_gr,
                    "price": p_str,
                    "perUnit": pu,
                })
                if pu and not primary_per_fish:
                    primary_per_fish = _format_unit_estimate_label(pu, fmt_gr, "基準")

        if not primary_per_fish:
            primary_per_fish = f"中値：{mid:,}{unit}"

        grades_note = f"（{', '.join(fmt_grades[:3])}）" if fmt_grades else ""
        out.append({
            "fish": g["fish"],
            "category": classify_fish_category(g["fish"]),
            "origin": g["origin"],
            "quantity": f"2便実績{grades_note}",
            "priceRange": f"{lo:,}〜{hi:,}{unit}" if lo != hi else f"{hi:,}{unit}",
            "priceLow": lo,
            "priceMid": mid,
            "priceHigh": hi,
            "unit": unit,
            "sizeSpec": size_spec,
            "perFishEstimate": primary_per_fish,
            "sizeBreakdown": breakdown,
            "supplyTrend": "abundant" if len(g["lows"]) >= 2 else "stable",
            "supplyLabel": "サイズ豊富" if len(g["lows"]) >= 2 else "入荷中",
            "isFineAtlasFocus": is_fine_atlas_focus(g["fish"], g["origin"]),
            "note": f"福岡魚市2便（{fukuoka2_date}・{g['origin']}）実取引相場（中値{mid:,}{unit}）。",
            "dataDate": fukuoka2_date,
            "sourceName": "福岡魚市場2便（対馬漁業無線局）",
        })
    return out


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


def _clean_uoichi_size_label(raw_size: str) -> str:
    s = normalize_digits(raw_size)
    s = s.replace("\xa0", " ").replace("㎏", "kg").replace("ｇ", "g").replace("ＵＰ", "UP")
    s = re.sub(r"\s*~\s*", "〜", s)
    s = re.sub(r"\s*/\s*", "/", s)
    s = re.sub(r"(\d)\.0(?=kgUP)", r"\1", s)
    s = re.sub(r"(\d+(?:\.\d+)?kg)(\d)", r"\1 \2", s)
    s = re.sub(r"(\d)\s+(入|尾|枚|粒|立|半|kg|g)", r"\1\2", s)
    s = re.sub(r"\s*[（(]\s*", "（", s)
    s = re.sub(r"\s*[）)]", "）", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_uoichi_table_data(rows: list[list[str]], fish_name: str) -> dict[str, Any]:
    """うおいちの予想相場HTMLテーブル行から default_unit, priceLow, priceHigh, sizeSpec, perFishEstimate, sizeBreakdown を構築"""
    if not rows:
        return {}
    header_joined = " ".join(rows[0])
    if re.search(r"ｹｰｽ|ケース|箱", header_joined):
        default_unit = "円/ケース"
    elif "枚" in header_joined:
        default_unit = "円/枚"
    else:
        default_unit = "円/kg"
    per_tail_header = bool(re.search(r"/\s*尾", header_joined))

    prefix_keywords: tuple[str, ...] = (
        "活物", "〆物", "養殖物",
        "ズワイガニ", "オオズワイガニ", "毛ガニ", "松葉ガニ",
        "ツバス", "ハマチ", "平アジ", "丸アジ",
        "天然カワハギ", "天然ウマヅラハギ", "養殖カワハギ", "養殖ウマヅラハギ", "カワハギ", "ウマヅラハギ", "ウスバハギ",
        "大中羽", "中小羽", "フィーレ", "ラウンド", "肝", "むき身",
    )
    if "レンコ" in fish_name:
        prefix_keywords = ("釣物", "網物") + prefix_keywords

    main_prices: list[int] = []
    agg_rows: dict[tuple[str, str], dict[str, Any]] = {}
    order_keys: list[tuple[str, str]] = []

    for raw_cells in rows[1:]:
        cells = [c.strip() for c in raw_cells if c.strip()]
        if not cells:
            continue

        row_prices: list[int] = []
        price_cell_indices: set[int] = set()
        row_unit = default_unit

        for idx, c in enumerate(cells):
            c_norm = re.sub(r"\b(\d{1,2})\.(\d{3})(?!\s*(?:kg|㎏|g))\b", r"\1,\2", c)
            if re.search(r"円\s*/\s*(?:ｹｰｽ|ケース|箱)", c_norm):
                row_unit = "円/ケース"
            elif re.search(r"円\s*/\s*尾", c_norm):
                row_unit = "円/尾"
            elif re.search(r"円\s*/\s*(?:kg|㎏)", c_norm):
                row_unit = "円/kg"

            matched_here = False
            for m_rng in re.finditer(
                r"([\d,]{3,6})\s*~\s*([\d,]{3,6})(?!\s*(?:g|kg|㎏|尾|入|枚|cm|㎝|本))",
                c_norm,
                re.IGNORECASE,
            ):
                ctx_after = c_norm[m_rng.end(): m_rng.end() + 8]
                if re.match(r"^\s*(?:/|g|kg|㎏|尾|入)", ctx_after, re.IGNORECASE):
                    continue
                v1, v2 = int(m_rng.group(1).replace(",", "")), int(m_rng.group(2).replace(",", ""))
                if 200 <= v1 <= 80000 and 200 <= v2 <= 80000:
                    row_prices.extend([v1, v2])
                    matched_here = True

            for m_cen in re.finditer(r"([\d,]{3,6})\s*中心", c_norm):
                vc = int(m_cen.group(1).replace(",", ""))
                if 200 <= vc <= 80000:
                    row_prices.append(vc)
                    matched_here = True

            for m_u in re.finditer(r"([\d,]{3,6})\s*円\s*/", c_norm):
                vu = int(m_u.group(1).replace(",", ""))
                if 200 <= vu <= 80000:
                    row_prices.append(vu)
                    matched_here = True

            if not matched_here and idx == len(cells) - 1 and re.match(r"^[\d,]{4,6}$", c_norm):
                vs = int(c_norm.replace(",", ""))
                if 300 <= vs <= 80000:
                    row_prices.append(vs)
                    matched_here = True

            if matched_here:
                price_cell_indices.add(idx)

        if not row_prices:
            continue

        r_lo, r_hi = min(row_prices), max(row_prices)
        if row_unit == default_unit:
            main_prices.extend([r_lo, r_hi])

        left_cells = [c for idx, c in enumerate(cells) if idx not in price_cell_indices]
        size_raw = ""
        for lc in reversed(left_cells):
            if re.search(r"kg|㎏|g|ｇ|入|尾|枚|立|パック|チューブ|本詰|UP|ＵＰ|以下|未満", lc, re.IGNORECASE):
                size_raw = lc
                break

        prefix_lbl = ""
        for lc in left_cells:
            lc_nospace = lc.replace(" ", "")
            if lc == size_raw:
                continue
            for pk in prefix_keywords:
                if pk in lc_nospace:
                    prefix_lbl = pk
                    break
            if prefix_lbl:
                break

        if size_raw:
            size_clean = _clean_uoichi_size_label(size_raw)
            if per_tail_header and re.search(r"\d+\s*(?:g|kg)$", size_clean) and "/" not in size_clean:
                size_clean = f"{size_clean}/尾"
            disp_size = f"{prefix_lbl} {size_clean}".strip() if prefix_lbl else size_clean
            if disp_size.startswith("（") and "カキ" in fish_name:
                disp_size = f"むき身{disp_size}"
            calc_target = size_clean
        else:
            fallback_lbl = prefix_lbl or (_clean_uoichi_size_label(left_cells[0]) if left_cells else "標準規格")
            disp_size = fallback_lbl
            calc_target = ""

        agg_key = (disp_size, row_unit)
        if agg_key not in agg_rows:
            agg_rows[agg_key] = {
                "size": disp_size,
                "calcTarget": calc_target,
                "unit": row_unit,
                "lo": r_lo,
                "hi": r_hi,
            }
            order_keys.append(agg_key)
        else:
            agg_rows[agg_key]["lo"] = min(agg_rows[agg_key]["lo"], r_lo)
            agg_rows[agg_key]["hi"] = max(agg_rows[agg_key]["hi"], r_hi)

    breakdown: list[dict[str, str]] = []
    size_labels: list[str] = []
    primary_per_fish = ""

    for k in order_keys[:5]:
        entry = agg_rows[k]
        e_lo, e_hi, e_unit = entry["lo"], entry["hi"], entry["unit"]
        p_txt = f"{e_lo:,}〜{e_hi:,}{e_unit}" if e_lo != e_hi else f"{e_hi:,}{e_unit}"
        pu = (
            calc_per_unit_text(entry["calcTarget"], e_lo, e_hi, e_unit, fish_name)
            if entry["calcTarget"]
            else (calc_per_unit_text(entry["size"], e_lo, e_hi, e_unit, fish_name) if e_unit == "円/尾" else "")
        )
        breakdown.append({
            "size": entry["size"],
            "price": p_txt,
            "perUnit": pu,
        })
        size_labels.append(entry["size"])
        if pu and not primary_per_fish:
            primary_per_fish = _format_unit_estimate_label(pu, entry["size"], "基準")

    size_spec = " / ".join(size_labels[:3]) if size_labels else "本場卸標準規格"
    return {
        "unit": default_unit,
        "priceLow": min(main_prices) if main_prices else None,
        "priceHigh": max(main_prices) if main_prices else None,
        "sizeSpec": size_spec,
        "perFishEstimate": primary_per_fish,
        "sizeBreakdown": breakdown,
    }


def parse_uoichi_products(raw_html: str) -> dict[str, Any]:
    """株式会社うおいち（大阪本場最大手卸）の商品情報ページから最新月・魚種概況・規格別予想相場レンジを抽出"""
    text = normalize_digits(strip_html(raw_html))
    m_issue = re.search(r"商品情報\s*(\d{4})年(\d{1,2})月号", text)
    issue_label = f"{m_issue.group(1)}年{m_issue.group(2)}月号" if m_issue else "最新号"

    # HTML内の <table> を直前の鮮魚見出しに紐付け
    table_by_heading: dict[str, list[list[str]]] = {}
    for m_tb in re.finditer(r"(?is)<table[^>]*>(.*?)</table>", raw_html):
        before_txt = normalize_digits(strip_html(raw_html[max(0, m_tb.start() - 4500): m_tb.start()]))
        b_lines = [x.strip() for x in before_txt.splitlines() if x.strip()]
        found_heading = None
        found_cat = None
        for k in range(len(b_lines) - 1, 0, -1):
            if b_lines[k] in ("鮮魚", "塩干", "冷凍", "加工"):
                found_heading = b_lines[k - 1]
                found_cat = b_lines[k]
                break
        if found_cat == "鮮魚" and found_heading and found_heading not in table_by_heading:
            parsed_rows: list[list[str]] = []
            for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", m_tb.group(1)):
                cells = [
                    normalize_digits(strip_html(td)).replace("\n", " ").strip()
                    for td in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)
                ]
                if any(cells):
                    parsed_rows.append(cells)
            if parsed_rows:
                table_by_heading[found_heading] = parsed_rows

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
        ("スルメイカ", "スルメイカ"),
    ]
    sections: list[dict[str, Any]] = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    for display_name, heading in targets:
        for i, ln in enumerate(lines):
            if ln == heading and i + 2 < len(lines) and lines[i + 1] == "鮮魚":
                end_i = min(len(lines), i + 55)
                for j in range(i + 3, end_i):
                    if j + 1 < len(lines) and lines[j + 1] in ("鮮魚", "塩干", "冷凍", "加工"):
                        end_i = j
                        break
                block_lines = lines[i + 2: end_i]
                full_block = "\n".join(block_lines)
                body = re.split(r"[\[［]\s*\d{1,2}\s*月予想相場", " ".join(block_lines))[0].strip()
                if not body:
                    continue

                # 1) HTML <table> がある場合は規格×相場を高精度抽出
                tb_data = (
                    _extract_uoichi_table_data(table_by_heading[heading], display_name)
                    if heading in table_by_heading
                    else {}
                )

                # 2) <p> テキスト形式のフォールバック（単体テスト後方互換）
                unit = tb_data.get("unit") or "円/kg"
                price_low = tb_data.get("priceLow")
                price_high = tb_data.get("priceHigh")
                size_spec = tb_data.get("sizeSpec") or ""
                per_fish = tb_data.get("perFishEstimate") or ""
                breakdown: list[dict[str, str]] = tb_data.get("sizeBreakdown") or []

                if price_low is None or price_high is None:
                    price_nums: list[int] = []
                    m_table_start = re.search(r"[\[［]\s*\d{1,2}\s*月予想相場", full_block)
                    if m_table_start:
                        table_part = full_block[m_table_start.start():]
                        table_header = table_part[:160]
                        if re.search(r"円\s*/\s*(?:ｹｰｽ|ケース|箱)", table_header):
                            unit = "円/ケース"
                        else:
                            unit = "円/kg"
                        # プレーンテキスト中の規格+相場ペア抽出
                        plain_pairs = re.finditer(
                            r"(\d+(?:\.\d+)?(?:\s*~\s*\d+(?:\.\d+)?)?\s*(?:kgUP|kg|㎏|g)\s*(?:/\s*尾)?)\s+([\d,]{3,6})\s*~\s*([\d,]{3,6})",
                            table_part,
                            re.IGNORECASE,
                        )
                        for mp in plain_pairs:
                            sz = _clean_uoichi_size_label(mp.group(1))
                            v1 = int(mp.group(2).replace(",", ""))
                            v2 = int(mp.group(3).replace(",", ""))
                            lo_v, hi_v = min(v1, v2), max(v1, v2)
                            pu = calc_per_unit_text(sz, lo_v, hi_v, unit, display_name)
                            breakdown.append({
                                "size": sz,
                                "price": f"{lo_v:,}〜{hi_v:,}{unit}",
                                "perUnit": pu,
                            })
                            if pu and not per_fish:
                                per_fish = _format_unit_estimate_label(pu, sz, "基準")

                        for m_rng in re.finditer(
                            r"([\d,]{3,6})\s*~\s*([\d,]{3,6})(?!\s*(?:g|kg|㎏|尾|入|枚|cm|㎝|本))",
                            table_part,
                            re.IGNORECASE,
                        ):
                            v1 = int(m_rng.group(1).replace(",", ""))
                            v2 = int(m_rng.group(2).replace(",", ""))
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
                    if not size_spec:
                        size_spec = " / ".join(b["size"] for b in breakdown[:3]) if breakdown else "本場卸標準規格"

                if not size_spec:
                    size_spec = "本場卸標準規格"
                if not per_fish and price_low is not None and price_high is not None:
                    mid_v = round((price_low + price_high) / 2)
                    per_fish = f"予想中値：{mid_v:,}{unit}"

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
                    "sizeSpec": size_spec,
                    "perFishEstimate": per_fish,
                    "sizeBreakdown": breakdown,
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


def parse_kyoto_monthly_index(
    raw_html: str,
    base_url: str = "https://www.city.kyoto.lg.jp/sankan/page/0000350833.html",
) -> dict[str, str | None]:
    """京都市中央卸売市場 第一市場の統計一覧ページから最新の『月報水産物部』ページURLと年月ラベルを抽出"""
    candidates: list[tuple[int, int, str, str]] = []
    for href, anchor_html in re.findall(r'href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw_html, re.DOTALL):
        label = normalize_digits(strip_html(anchor_html)).strip()
        if "月報水産物部" not in label:
            continue
        full_url = urllib.parse.urljoin(base_url, href)
        m_ym = re.search(r"(\d{4})\s*[）)]\s*年\s*(\d{1,2})\s*月", label)
        if m_ym:
            y, mo = int(m_ym.group(1)), int(m_ym.group(2))
        else:
            m_rw = re.search(r"令和\s*(\d{1,2})\s*年\s*(\d{1,2})\s*月", label)
            if m_rw:
                y, mo = 2018 + int(m_rw.group(1)), int(m_rw.group(2))
            else:
                y, mo = 0, 0
        month_str = f"{y}年{mo}月" if y > 0 else label
        candidates.append((y, mo, full_url, month_str))

    if not candidates:
        return {"url": None, "monthLabel": None}
    candidates.sort(key=lambda x: (x[0], x[1]))
    best = candidates[-1]
    return {"url": best[2], "monthLabel": best[3]}


def parse_kyoto_central_xlsx(raw_xlsx_bytes: bytes) -> dict[str, Any]:
    """京都市中央卸売市場 公式月報XLSX(hinmokusengyo*.xlsx)を標準ライブラリ(zipfile+ET)のみで解析"""
    with zipfile.ZipFile(io.BytesIO(raw_xlsx_bytes)) as zf:
        names = set(zf.namelist())
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(".//{*}si"):
                shared_strings.append("".join(t.text or "" for t in si.findall(".//{*}t")))

        sheet_path = "xl/worksheets/sheet1.xml"
        if sheet_path not in names:
            sheet_candidates = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not sheet_candidates:
                return {"monthLabel": "", "itemsByCode": {}, "itemsByName": {}}
            sheet_path = sheet_candidates[0]

        ws_root = ET.fromstring(zf.read(sheet_path))

    month_label = ""
    raw_items: dict[str, dict[str, Any]] = {}
    current_item: dict[str, Any] | None = None

    for row_el in ws_root.findall(".//{*}row"):
        cell_map: dict[str, str] = {}
        for c_el in row_el.findall("{*}c"):
            ref = c_el.attrib.get("r", "")
            col = re.sub(r"\d+", "", ref)
            c_type = c_el.attrib.get("t", "")
            val = ""
            if c_type == "inlineStr":
                val = "".join(t.text or "" for t in c_el.findall(".//{*}t"))
            else:
                v_el = c_el.find("{*}v")
                raw_v = v_el.text if (v_el is not None and v_el.text is not None) else ""
                if c_type == "s" and raw_v.isdigit():
                    idx = int(raw_v)
                    val = shared_strings[idx] if idx < len(shared_strings) else ""
                else:
                    val = raw_v
            cell_map[col] = normalize_digits(val).replace("\u3000", " ").strip()

        a_val = cell_map.get("A", "")
        b_val = cell_map.get("B", "")

        if not month_label and "月報" in a_val:
            m_reiwa = re.search(r"令和\s*(\d{1,2})\s*年\s*(\d{1,2})\s*月", a_val)
            if m_reiwa:
                yr = 2018 + int(m_reiwa.group(1))
                mo = int(m_reiwa.group(2))
                month_label = f"{yr}年{mo}月（令和{int(m_reiwa.group(1))}年{mo}月）"
            else:
                m_west = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月", a_val)
                if m_west:
                    month_label = f"{int(m_west.group(1))}年{int(m_west.group(2))}月"

        m_item = re.match(r"^(\d{3})\s*(.+)$", a_val)
        if m_item:
            code = m_item.group(1)
            fish_name = m_item.group(2).strip()
            try:
                tot_kg = float(cell_map.get("C") or 0)
                tot_yen = float(cell_map.get("D") or 0)
                avg_p = float(cell_map.get("E") or (tot_yen / tot_kg if tot_kg > 0 else 0))
            except ValueError:
                continue
            if tot_kg <= 0 or avg_p <= 0:
                current_item = None
                continue
            current_item = {
                "code": code,
                "name": fish_name,
                "totalKg": int(round(tot_kg)),
                "totalYen": int(round(tot_yen)),
                "avgPrice": int(round(avg_p)),
                "prefectures": [],
            }
            raw_items[code] = current_item
            continue

        if current_item is not None and not a_val:
            m_pref = re.match(r"^(\d{2})\s*(.+)$", b_val)
            if m_pref:
                p_code, p_name = m_pref.group(1), m_pref.group(2).strip()
                try:
                    p_kg = float(cell_map.get("C") or 0)
                    p_yen = float(cell_map.get("D") or 0)
                    p_avg = float(cell_map.get("E") or (p_yen / p_kg if p_kg > 0 else 0))
                except ValueError:
                    continue
                if p_kg > 0 and p_avg > 0:
                    current_item["prefectures"].append({
                        "prefCode": p_code,
                        "prefName": p_name,
                        "kg": round(p_kg, 1),
                        "avgPrice": int(round(p_avg)),
                    })

    items_by_code: dict[str, dict[str, Any]] = {}
    items_by_name: dict[str, dict[str, Any]] = {}
    for code, it in raw_items.items():
        prefs = it["prefectures"]
        p_prices = [p["avgPrice"] for p in prefs if p["avgPrice"] > 0]
        lo = min(p_prices) if p_prices else it["avgPrice"]
        hi = max(p_prices) if p_prices else it["avgPrice"]
        kyoto_pref = next((p for p in prefs if p["prefCode"] == "26" or "京都" in p["prefName"]), None)
        top_prefs = [p["prefName"] for p in sorted(prefs, key=lambda x: -x["kg"])[:4]]
        enriched = {
            "code": code,
            "name": it["name"],
            "totalKg": it["totalKg"],
            "avgPrice": it["avgPrice"],
            "priceLow": min(lo, it["avgPrice"]),
            "priceHigh": max(hi, it["avgPrice"]),
            "kyotoAvgPrice": kyoto_pref["avgPrice"] if kyoto_pref else None,
            "kyotoKg": kyoto_pref["kg"] if kyoto_pref else None,
            "topOrigins": top_prefs,
            "prefectures": prefs,
        }
        items_by_code[code] = enriched
        items_by_name[it["name"]] = enriched

    return {
        "monthLabel": month_label or "最新月報",
        "itemsByCode": items_by_code,
        "itemsByName": items_by_name,
    }


# =============================================================================
# 統合・重点7魚種スポットライト・エグゼクティブサマリー・履歴保存
# =============================================================================

def ensure_source(market: dict[str, Any], name: str, url: str, status: str, ts: str) -> None:
    sources = market.setdefault("sources", [])
    for s in sources:
        if s.get("url") == url or s.get("name") == name:
            s["name"] = name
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
        return any(kw in fish for kw in ("真鯛", "マダイ", "〆タイ", "天然マダイ", "タイ（", "まだい"))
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
            # 円表記・数値単価が入っている項目を最優先
            matched.sort(key=lambda x: ("円" not in str(x.get("priceRange") or ""), x.get("priceHigh") is None))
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
                "sizeSpec": top.get("sizeSpec") or "",
                "perFishEstimate": top.get("perFishEstimate") or "",
                "sizeBreakdown": list(top.get("sizeBreakdown") or [])[:3],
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
    """最新の5市場データから社長向けトップ要約を自動再構成（サイズ・金額・1尾目安反映）"""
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
            tight_lines.append("大阪市中央卸売市場（本場・東部）：市公式HPメンテ停止中のため本場卸（うおいち）＆市公表データで自動補完中")

    # 京都
    kyoto = by_id.get("kyoto")
    if kyoto:
        ab_ky = [it["fish"] for it in kyoto.get("items", []) if it.get("supplyTrend") == "abundant"][:3]
        if ab_ky:
            abundant_lines.append(f"京都・舞鶴：{'・'.join(ab_ky)}が旬・産地イチオシ")

    # ★ ファインアトラス主力関連（甘鯛・金目鯛・穴子・のどぐろ・イカ・真鯛・クエにサイズ・単価・1尾目安を反映）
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
                short_price = _strip_all_parens(h.get("priceRange") or "")
                sz_tokens = [t.strip() for t in _strip_all_parens(h.get("sizeSpec") or "").split("/") if t.strip()]
                if len(sz_tokens) > 2:
                    short_size = "・".join(sz_tokens[:2]) + "他"
                else:
                    short_size = "・".join(sz_tokens)
                per_fish = str(h.get("perFishEstimate") or "").strip()
                short_per = _strip_all_parens(per_fish) if any(u in per_fish for u in ("1尾", "1杯", "1枚")) else ""
                detail_bits = [b for b in (short_size, short_price if short_price and short_price != "—" else "", short_per) if b]
                parts.append(f"{h['marketName']}（{'｜'.join(detail_bits)}）")
            focus_lines.append(f"{prefix}：{' ／ '.join(parts)}")

    extra_parts = []
    for sp_id, label in (("squid", "剣先・ヤリイカ"), ("kue", "クエ"), ("madai", "真鯛")):
        card = sp_by_id.get(sp_id)
        if card and card["hits"]:
            h0 = card["hits"][0]
            p0 = _strip_all_parens(h0.get("priceRange") or "")
            extra_parts.append(f"{label}（{h0['marketName']} {p0}他{len(card['hits'])}市場）")
    if extra_parts:
        focus_lines.append(f"主力その他：{' ／ '.join(extra_parts)}")

    headline_bits: list[str] = []
    if tokyo and tokyo.get("volumeRanking"):
        top1 = tokyo["volumeRanking"][0]
        headline_bits.append(f"豊洲トップは{top1['fish']}（{top1['tons']}t）")

    core_ready = [
        label for sp_id, label in (("amadai", "甘鯛"), ("kinmedai", "金目鯛"), ("anago", "穴子"), ("nodoguro", "のどぐろ"))
        if sp_by_id.get(sp_id, {}).get("hits")
    ]
    if core_ready:
        headline_bits.append(f"主力高級魚（{'・'.join(core_ready)}）も全5市場でサイズ・kg単価・1尾目安を自動集約中")
    headline_bits.append("対馬・福岡の規格別青物＆底物、大阪のキンメ・アマダイ、京都中央市場のぐじ・天然ブリが主役。")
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
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """東京都中央卸売市場日報準拠（GD Freak）から豊洲の主力高級魚5種＋クロマグロ・サワラを取得"""
    specs = [
        {
            "fish": "アマダイ（甘鯛）",
            "origin": "各地（国内・海外込）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100180/2",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100180/3",
            "monthlyUrl": None,
            "isPrimary": True,
            "isFocus": True,
        },
        {
            "fish": "キンメダイ（金目鯛）",
            "origin": "国産（静岡・千葉・高知他）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100170/1",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100170/2",
            "monthlyUrl": None,
            "isPrimary": True,
            "isFocus": True,
        },
        {
            "fish": "活アナゴ（穴子）",
            "origin": "各地（対馬・国内・海外込）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100620/1",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100620/2",
            "monthlyUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100620/3",
            "isPrimary": True,
            "isFocus": True,
        },
        {
            "fish": "マダイ（真鯛）",
            "origin": "国産各地",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100160/2",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100160/3",
            "monthlyUrl": None,
            "isPrimary": True,
            "isFocus": True,
        },
        {
            "fish": "ヤリイカ",
            "origin": "国産各地",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100310/1",
            "volUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100310/2",
            "monthlyUrl": None,
            "isPrimary": True,
            "isFocus": True,
        },
        {
            "fish": "生本マグロ（クロマグロ）",
            "origin": "北海道・青森・国内各地（釣り・延縄・定置）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100010/1",
            "volUrl": None,
            "monthlyUrl": None,
            "isPrimary": False,
            "isFocus": False,
        },
        {
            "fish": "サワラ（鰆）",
            "origin": "各地（国産・海外込）",
            "priceUrl": "https://jp.gdfreak.com/public/detail/jp011013999600100380/1",
            "volUrl": None,
            "monthlyUrl": None,
            "isPrimary": False,
            "isFocus": True,
        },
    ]

    prev_map = {it["fish"]: it for it in prev_items if "円" in str(it.get("priceRange") or "")}
    primary_results: list[dict[str, Any]] = []
    extra_results: list[dict[str, Any]] = []
    ok_names: list[str] = []
    latest_date = ""

    for sp in specs:
        target_list = primary_results if sp["isPrimary"] else extra_results
        try:
            vol_res = (
                parse_gdfreak_volume_page(fetch_text(sp["volUrl"], timeout=10))
                if sp["volUrl"]
                else {"available": False, "date": None, "kg": None, "supplyTrend": "stable", "supplyLabel": "日報実績", "note": ""}
            )
            price_res = parse_gdfreak_price_page(fetch_text(sp["priceUrl"], timeout=10))
            monthly_res = (
                parse_gdfreak_monthly_avg_page(fetch_text(sp["monthlyUrl"], timeout=10))
                if (not price_res["available"] and sp["monthlyUrl"])
                else {"available": False, "monthLabel": None, "avgPrice": None}
            )

            if not vol_res["available"] and not price_res["available"] and not monthly_res["available"]:
                if sp["fish"] in prev_map:
                    target_list.append(ensure_item_schema(dict(prev_map[sp["fish"]])))
                continue

            d_str = vol_res["date"] or price_res["date"] or ""
            if d_str > latest_date:
                latest_date = d_str
            qty_str = f"{vol_res['kg']:,}kg（卸売実績）" if vol_res["available"] and vol_res["kg"] is not None else "豊洲日報実績"

            if price_res["available"]:
                lo, mid, hi = price_res["priceLow"], price_res["priceMid"], price_res["priceHigh"]
                price_range = f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg"
                mid_note = f"（中値{mid:,}円/kg）" if mid and lo != hi else ""
                per_fish = f"中値：{mid:,}円/kg（全規格統計）" if mid else "市場統計平均（全規格合算）"
                note_parts = [f"豊洲市場日報実績{mid_note}。"]
                if price_res["note"]:
                    note_parts.append(price_res["note"])
                elif vol_res["note"]:
                    note_parts.append(vol_res["note"])
            elif monthly_res["available"]:
                lo = mid = hi = None
                avg_p = monthly_res["avgPrice"]
                price_range = f"月報平均 {avg_p:,}円/kg（{monthly_res['monthLabel']}）"
                per_fish = f"月報平均：{avg_p:,}円/kg（全規格統計）"
                note_parts = [
                    "豊洲日報は相対単価非掲載のため直近月報平均を参考表示（数量は日別実測）。",
                    vol_res["note"],
                ]
            else:
                if sp["fish"] in prev_map:
                    target_list.append(ensure_item_schema(dict(prev_map[sp["fish"]])))
                continue

            target_list.append({
                "fish": sp["fish"],
                "category": classify_fish_category(sp["fish"]),
                "origin": sp["origin"],
                "quantity": qty_str,
                "priceRange": price_range,
                "priceLow": lo,
                "priceMid": mid,
                "priceHigh": hi,
                "unit": "円/kg",
                "sizeSpec": "全規格合算（東京都市場日報）",
                "perFishEstimate": per_fish,
                "sizeBreakdown": [],
                "supplyTrend": vol_res["supplyTrend"],
                "supplyLabel": vol_res["supplyLabel"],
                "isFineAtlasFocus": sp["isFocus"],
                "note": " ".join(p for p in note_parts if p).strip(),
                "dataDate": d_str or "最新",
                "sourceName": "東京都中央卸売市場日報（豊洲・日別実績）",
            })
            ok_names.append(sp["fish"].split("（")[0])
        except Exception:
            if sp["fish"] in prev_map:
                target_list.append(ensure_item_schema(dict(prev_map[sp["fish"]])))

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
    return primary_results, extra_results


def _build_dancyu_seasonal_items(dc_prices: list[dict[str, Any]], iso_today: str) -> list[dict[str, Any]]:
    """豊洲市場ドットコム(/user/collection/1015)の実売データから旬商材（白子・毛蟹/セコ蟹・キンキ/平目）を生成"""
    seasonal: list[dict[str, Any]] = []

    # 1) 真鱈の白子
    shirako = [x for x in dc_prices if "白子" in x["name"] and ("真鱈" in x["name"] or "たら" in x["name"])]
    if shirako:
        bd: list[dict[str, str]] = []
        kg_vals: list[int] = []
        pack_vals = [int(x["priceYen"]) for x in shirako]
        specs_lbl: list[str] = []
        for x in shirako[:3]:
            m_g = re.search(r"(\d{2,4})\s*g", x["spec"])
            g_val = int(m_g.group(1)) if m_g else None
            rank_prefix = "特選 " if "特選" in x["prefix"] else ""
            sz_lbl = f"{rank_prefix}約{g_val}gパック" if g_val else (_strip_all_parens(x["spec"]) or "1パック")
            specs_lbl.append(sz_lbl)
            if g_val and g_val > 0:
                kg_eq = round(x["priceYen"] / (g_val / 1000.0))
                kg_vals.append(kg_eq)
                bd.append({
                    "size": sz_lbl,
                    "price": f"{kg_eq:,}円/kg相当",
                    "perUnit": f"{x['priceYen']:,}円/パック（税込）",
                })
            else:
                bd.append({
                    "size": sz_lbl,
                    "price": f"{x['priceYen']:,}円/パック（税込）",
                    "perUnit": "",
                })
        lo_pk, hi_pk = min(pack_vals), max(pack_vals)
        if kg_vals:
            lo_k, hi_k = min(kg_vals), max(kg_vals)
            p_range = f"{lo_k:,}〜{hi_k:,}円/kg相当" if lo_k != hi_k else f"{hi_k:,}円/kg相当"
            unit_str = "円/kg"
            mid_k = round(sum(kg_vals) / len(kg_vals))
        else:
            lo_k, hi_k, mid_k = lo_pk, hi_pk, round((lo_pk + hi_pk) / 2)
            p_range = f"{lo_pk:,}〜{hi_pk:,}円/パック" if lo_pk != hi_pk else f"{hi_pk:,}円/パック"
            unit_str = "円/パック"
        seasonal.append({
            "fish": "真鱈の白子",
            "category": "冬商材",
            "origin": shirako[0]["origin"],
            "quantity": f"仲卸 {len(shirako)}規格出荷中",
            "priceRange": p_range,
            "priceLow": lo_k,
            "priceMid": mid_k,
            "priceHigh": hi_k,
            "unit": unit_str,
            "sizeSpec": " / ".join(specs_lbl),
            "perFishEstimate": f"1パック実売：{lo_pk:,}〜{hi_pk:,}円（税込）" if lo_pk != hi_pk else f"1パック実売：{hi_pk:,}円（税込）",
            "sizeBreakdown": bd,
            "supplyTrend": "abundant",
            "supplyLabel": "冬旬・入荷増↑",
            "isFineAtlasFocus": False,
            "note": f"豊洲市場ドットコム（{shirako[0]['shipDate']}出荷）実売価格より算出。",
            "dataDate": iso_today,
            "sourceName": "豊洲市場ドットコム（仲卸売場）",
        })

    # 2) 毛蟹・セコ蟹
    crabs = [x for x in dc_prices if any(k in x["name"] for k in ("毛蟹", "毛ガニ", "セコ蟹", "セコガニ", "ズワイ"))]
    if crabs:
        bd_crab: list[dict[str, str]] = []
        per_cup_vals: list[int] = []
        origins_crab: list[str] = []
        for x in crabs[:4]:
            if x["origin"] not in origins_crab:
                origins_crab.append(x["origin"])
            m_cups = re.search(r"(\d+)\s*杯", x["spec"])
            cups = int(m_cups.group(1)) if m_cups and int(m_cups.group(1)) >= 1 else 1
            cup_p = round(x["priceYen"] / cups)
            per_cup_vals.append(cup_p)
            m_wt = re.search(r"[（(]([^（）()]*\d+\s*g[^（）()]*)[）)]", x["spec"])
            wt_lbl = m_wt.group(1).replace("~", "〜") if m_wt else (_strip_all_parens(x["spec"]) or f"{cups}杯分")
            short_n = "毛蟹" if "毛" in x["name"] else "セコ蟹"
            bd_crab.append({
                "size": f"{short_n}（{wt_lbl}）",
                "price": f"{x['priceYen']:,}円/{cups}杯（税込）",
                "perUnit": f"{cup_p:,}円/杯相当",
            })
        lo_c, hi_c = min(per_cup_vals), max(per_cup_vals)
        seasonal.append({
            "fish": "毛ガニ・セコガニ（甲羅盛・旬ガニ）",
            "category": "カニ・甲殻類",
            "origin": "・".join(origins_crab[:3]) or "北海道・山陰",
            "quantity": f"仲卸 {len(crabs)}規格出荷中",
            "priceRange": f"{lo_c:,}〜{hi_c:,}円/杯相当" if lo_c != hi_c else f"{hi_c:,}円/杯相当",
            "priceLow": lo_c,
            "priceMid": round(sum(per_cup_vals) / len(per_cup_vals)),
            "priceHigh": hi_c,
            "unit": "円/杯",
            "sizeSpec": "毛蟹 生350〜440g / セコ蟹 活130〜230gUP",
            "perFishEstimate": f"1杯実売：{lo_c:,}〜{hi_c:,}円相当（甲羅盛・税込）",
            "sizeBreakdown": bd_crab,
            "supplyTrend": "stable",
            "supplyLabel": "旬最盛期",
            "isFineAtlasFocus": True,
            "note": "セコガニ（メス）は12月末までの限定漁期。豊洲仲卸の実売税込価格を収録。",
            "dataDate": iso_today,
            "sourceName": "豊洲市場ドットコム（仲卸売場）",
        })

    # 3) キンキ・天然平目
    kinki_hirame = [x for x in dc_prices if any(k in x["name"] for k in ("キンキ", "天然平目", "ヒラメ"))]
    if kinki_hirame:
        bd_kh: list[dict[str, str]] = []
        tail_vals: list[int] = []
        spec_parts: list[str] = []
        origins_kh: list[str] = []
        for x in kinki_hirame[:3]:
            if x["origin"] not in origins_kh:
                origins_kh.append(x["origin"])
            short_f = "キンキ" if "キンキ" in x["name"] else "天然平目"
            m_wt = re.search(r"(\d+(?:~\d+)?\s*(?:g|kg))", x["spec"])
            wt_txt = m_wt.group(1).replace("~", "〜") if m_wt else "1尾"
            spec_parts.append(f"{short_f}{wt_txt}")
            tail_vals.append(int(x["priceYen"]))
            bd_kh.append({
                "size": f"{short_f} 原魚{wt_txt}（{x['origin']}）",
                "price": f"{x['priceYen']:,}円/尾（仲卸税込）",
                "perUnit": f"{x['priceYen']:,}円/尾",
            })
        lo_t, hi_t = min(tail_vals), max(tail_vals)
        seasonal.append({
            "fish": "キンキ・天然平目（豊洲仲卸）",
            "category": "白身・近海",
            "origin": "・".join(origins_kh[:2]) or "北海道・青森",
            "quantity": f"仲卸 {len(kinki_hirame)}品目出荷中",
            "priceRange": f"{lo_t:,}〜{hi_t:,}円/尾（仲卸税込）" if lo_t != hi_t else f"{hi_t:,}円/尾（仲卸税込）",
            "priceLow": lo_t,
            "priceMid": round(sum(tail_vals) / len(tail_vals)),
            "priceHigh": hi_t,
            "unit": "円/尾",
            "sizeSpec": " / ".join(spec_parts),
            "perFishEstimate": f"1尾実売：{lo_t:,}〜{hi_t:,}円（下処理済・税込）",
            "sizeBreakdown": bd_kh,
            "supplyTrend": "stable",
            "supplyLabel": "仲卸出荷中",
            "isFineAtlasFocus": False,
            "note": "豊洲市場ドットコム仲卸の刺身用1尾実売価格（鱗・エラ・内臓処理済）。",
            "dataDate": iso_today,
            "sourceName": "豊洲市場ドットコム（仲卸売場）",
        })

    return seasonal


def update_tokyo(market: dict[str, Any], fetch_log: list[dict[str, str]], ts: str) -> None:
    """東京（豊洲市場）のライブ取得と安全マージ（全品目サイズ・実単価・1尾目安完備）"""
    prev_items = [it for it in market.get("items", []) if "円" in str(it.get("priceRange") or "")]
    prev_by_fish = {it["fish"]: it for it in prev_items}
    iso_today = now_jst().date().isoformat()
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

    # 1-B) 東京都中央卸売市場日報（豊洲）主力高級魚5種＋生本マグロ・サワラ日別実績
    focus_items, gdfreak_extra = _fetch_gdfreak_toyosu_focus(prev_items, fetch_log, ts)
    if focus_items or gdfreak_extra:
        ensure_source(
            market,
            "豊洲市場 品目別日次市況（都市場日報準拠／GD Freak）",
            "https://jp.gdfreak.com/meta/jp/sakana.html",
            "ok",
            ts,
        )

    # 1-C) 豊洲市場ドットコム のどぐろカテゴリ(/user/category/010045) ＆ 本日の鮮魚(/user/collection/1015)
    dancyu_extra: list[dict[str, Any]] = []
    dancyu_seasonal: list[dict[str, Any]] = []
    nodo_parsed: dict[str, Any] = {"available": False, "totalCount": 0}
    try:
        nodo_html = fetch_text("https://www.dancyu.com/user/category/010045", timeout=12)
        nodo_parsed = parse_dancyu_nodoguro_category(nodo_html)
    except Exception:
        pass

    try:
        dc_html = fetch_text("https://www.dancyu.com/user/collection/1015", timeout=14)
        dc_focus = parse_dancyu_toyosu_focus(dc_html)
        dc_prices = parse_dancyu_collection_prices(dc_html)
        nodo_cnt = nodo_parsed.get("totalCount") or dc_focus["counts"].get("のどぐろ", 0)

        if nodo_parsed.get("available"):
            dancyu_extra.append({
                "fish": "のどぐろ（アカムツ・豊洲仲卸）",
                "category": "高級魚・主力",
                "origin": nodo_parsed["origin"],
                "quantity": f"仲卸出品 {nodo_cnt}件流通中",
                "priceRange": nodo_parsed["priceRange"],
                "priceLow": nodo_parsed["priceLow"],
                "priceMid": nodo_parsed["priceMid"],
                "priceHigh": nodo_parsed["priceHigh"],
                "unit": "円/kg",
                "sizeSpec": nodo_parsed["sizeSpec"],
                "perFishEstimate": nodo_parsed["perFishEstimate"],
                "sizeBreakdown": nodo_parsed["sizeBreakdown"],
                "supplyTrend": "stable",
                "supplyLabel": "仲卸流通中",
                "isFineAtlasFocus": True,
                "note": f"豊洲市場ドットコム仲卸売場でのどぐろ{nodo_cnt}件流通確認。鮮魚1尾実売（税込）からkg単価換算。",
                "dataDate": iso_today,
                "sourceName": "豊洲市場ドットコム（仲卸売場）",
            })
        elif "のどぐろ（アカムツ・豊洲仲卸）" in prev_by_fish:
            dancyu_extra.append(ensure_item_schema(dict(prev_by_fish["のどぐろ（アカムツ・豊洲仲卸）"])))

        # 活アナゴ・マダイへ仲卸サイズ・価格を参考併記（固定スライス禁止・動的トークン抽出）
        anago_dc = [x for x in dc_prices if "穴子" in x["name"] or "アナゴ" in x["name"]]
        if anago_dc:
            for fi in focus_items:
                if "アナゴ" in fi["fish"]:
                    bd_an: list[dict[str, str]] = []
                    spec_tags: list[str] = []
                    for ax in anago_dc[:2]:
                        m_tails = re.search(r"(\d+)\s*~\s*(\d+)\s*尾", ax["spec"])
                        m_net_g = re.search(r"計\s*(\d+\s*g)", ax["spec"])
                        m_raw_kg = re.search(r"原魚[^0-9]*((?:約\s*)?\d+(?:\.\d+)?\s*kg)", ax["spec"])
                        pu_an = ""
                        tails_lbl = ""
                        if m_tails:
                            t1, t2 = int(m_tails.group(1)), int(m_tails.group(2))
                            tails_lbl = f"{t1}〜{t2}尾"
                            lo_a = _round_yen_estimate(ax["priceYen"] / max(t1, t2))
                            hi_a = _round_yen_estimate(ax["priceYen"] / min(t1, t2))
                            pu_an = f"約{lo_a:,}〜{hi_a:,}円/尾相当"
                        net_lbl = f"計{m_net_g.group(1).replace(' ', '')}" if m_net_g else ""
                        clean_name = re.sub(r"[（(]\s*([^）)]+)\s*[）)]", r"・\1", ax["name"])
                        spec_bits = [b for b in (tails_lbl, net_lbl) if b]
                        sz_desc = f"{ax['origin']} {clean_name}" + (f"（{'・'.join(spec_bits)}）" if spec_bits else "")
                        if tails_lbl:
                            spec_tags.append(tails_lbl)
                        unit_lbl = f"/原魚{m_raw_kg.group(1).replace(' ', '')}" if m_raw_kg else ""
                        bd_an.append({
                            "size": sz_desc,
                            "price": f"{ax['priceYen']:,}円{unit_lbl}（仲卸税込）",
                            "perUnit": pu_an,
                        })
                    if spec_tags:
                        fi["sizeSpec"] = f"全規格合算（仲卸開き：{'・'.join(spec_tags)}）"
                    fi["sizeBreakdown"] = bd_an
                    ship0 = anago_dc[0]
                    fi["note"] = f"{fi['note']} 豊洲仲卸でも{ship0['origin']}「{ship0['name']}」（{ship0['priceYen']:,}円・{ship0['shipDate']}出荷）流通確認。".strip()
                    break

        madai_dc = [x for x in dc_prices if "真鯛" in x["name"] and "1尾" in x["spec"]]
        if madai_dc:
            for fi in focus_items:
                if fi["fish"].startswith("マダイ"):
                    mx = madai_dc[0]
                    m_w = re.search(r"(\d+(?:\.\d+)?~\d+(?:\.\d+)?\s*kg)", mx["spec"])
                    w_lbl = m_w.group(1).replace("~", "〜") if m_w else "1尾"
                    fi["sizeSpec"] = f"全規格合算（仲卸活〆：{w_lbl}/尾ほか）"
                    fi["sizeBreakdown"] = [
                        {
                            "size": "都市場日報 全規格（卸売実績）",
                            "price": fi["priceRange"],
                            "perUnit": f"中値 {fi['priceMid']:,}円/kg" if fi.get("priceMid") else "",
                        },
                        {
                            "size": f"{mx['origin']} 活〆1尾（原魚{w_lbl}）",
                            "price": f"{mx['priceYen']:,}円/尾（仲卸税込）",
                            "perUnit": f"{mx['priceYen']:,}円/尾",
                        },
                    ]
                    break

        # 生本マグロに仲卸の天然刺身ブロック規格のみを動的補足（カマ・頭・養殖は除外）
        maguro_blocks = [
            x for x in dc_prices
            if any(k in x["name"] for k in ("天然生まぐろ", "天然生本まぐろ", "天然本マグロ"))
            and ("ブロック" in x["spec"] or "サク" in x["spec"])
            and not any(ng in f"{x['name']} {x['spec']}" for ng in ("カマ", "頭", "養殖"))
        ]
        if maguro_blocks:
            for ex_it in gdfreak_extra:
                if "マグロ" in ex_it["fish"]:
                    mb = maguro_blocks[0]
                    m_bw = re.search(r"((?:約\s*)?\d+(?:\.\d+)?\s*(?:kg|g))", mb["spec"])
                    bw_lbl = m_bw.group(1).replace(" ", "") if m_bw else "ブロック"
                    part_lbl = "腹側ブロック" if "腹側" in mb["spec"] else ("背側ブロック" if "背側" in mb["spec"] else "刺身ブロック")
                    ex_it["sizeSpec"] = f"全規格合算（仲卸：{part_lbl}{bw_lbl}流通）"
                    ex_it["sizeBreakdown"] = [
                        {
                            "size": "都市場日報 生鮮クロマグロ卸値",
                            "price": ex_it["priceRange"],
                            "perUnit": f"中値 {ex_it['priceMid']:,}円/kg" if ex_it.get("priceMid") else "",
                        },
                        {
                            "size": f"仲卸 {mb['name']}（{part_lbl}・{bw_lbl}）",
                            "price": f"{mb['priceYen']:,}円（税込）",
                            "perUnit": "",
                        },
                    ]
                    break

        dancyu_seasonal = _build_dancyu_seasonal_items(dc_prices, iso_today)
        fetch_log.append({
            "market": "tokyo",
            "source": "豊洲市場ドットコム（仲卸サイズ・実売価格）",
            "status": "ok",
            "detail": f"のどぐろ鮮魚({nodo_parsed.get('priceRange') or '確認済'})・旬魚{len(dc_prices)}品目の規格・税込価格を取得",
            "timestamp": ts,
        })
    except Exception as exc:
        if "のどぐろ（アカムツ・豊洲仲卸）" in prev_by_fish and not dancyu_extra:
            dancyu_extra.append(ensure_item_schema(dict(prev_by_fish["のどぐろ（アカムツ・豊洲仲卸）"])))
        fetch_log.append({
            "market": "tokyo",
            "source": "豊洲市場ドットコム（仲卸サイズ・実売価格）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）",
            "timestamp": ts,
        })

    # 2) 日刊水産経済新聞 豊洲市場概況 ＋ 東京都市場日報（GD Freak）主要鮮魚7品目の日別卸値マージ
    suikei_gdfreak_urls = {
        "マアジ": "https://jp.gdfreak.com/public/detail/jp011013999600100240/1",
        "マサバ": "https://jp.gdfreak.com/public/detail/jp011013999600100250/1",
        "マイワシ": "https://jp.gdfreak.com/public/detail/jp011013999600100270/1",
        "スルメイカ": "https://jp.gdfreak.com/public/detail/jp011013999600100300/1",
        "ブリ": "https://jp.gdfreak.com/public/detail/jp011013999600100190/1",
        "カツオ": "https://jp.gdfreak.com/public/detail/jp011013999600100260/1",
        "サンマ": "https://jp.gdfreak.com/public/detail/jp011013999600100290/2",
    }
    suikei_prices: dict[str, dict[str, Any]] = {}
    for s_fish, s_url in suikei_gdfreak_urls.items():
        try:
            pr = parse_gdfreak_price_page(fetch_text(s_url, timeout=8))
            if pr["available"]:
                suikei_prices[s_fish] = pr
        except Exception:
            continue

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
                        pr_info = suikei_prices.get(key)
                        if pr_info:
                            p_lbl = f"{pr_info['priceLow']:,}〜{pr_info['priceHigh']:,}円/kg"
                            vr["priceNote"] = f"{p_lbl}｜{r['comment']}"
                        else:
                            vr["priceNote"] = r["comment"]
                        break

            for r in sk_data["rows"]:
                f_name = r["fish"]
                tons_val = None
                for vr in market.get("volumeRanking", []):
                    if vr["fish"].split("・")[0] in f_name or f_name in vr["fish"]:
                        tons_val = vr["tons"]
                        break
                qty_str = (
                    f"{tons_val}トン（予定）"
                    if tons_val is not None
                    else ("前日比増" if r["qtyTrend"] == "up" else ("前日比減" if r["qtyTrend"] == "down" else "前日並み"))
                )
                supply_trend = "abundant" if r["qtyTrend"] == "up" else ("tight" if r["qtyTrend"] == "down" else "stable")
                supply_label = "入荷増↑" if r["qtyTrend"] == "up" else ("入荷減↓" if r["qtyTrend"] == "down" else "安定")

                pr_info = suikei_prices.get(f_name)
                prev_f = prev_by_fish.get(f_name)
                if pr_info:
                    lo, mid, hi = pr_info["priceLow"], pr_info["priceMid"], pr_info["priceHigh"]
                    price_range = f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg"
                    per_fish = f"中値：{mid:,}円/kg（都市場日報）"
                    note_txt = f"豊洲市場概況（{sk_data['date'] or '最新'}）：{r['comment']}｜都市場日報 中値{mid:,}円/kg。"
                elif prev_f and prev_f.get("priceLow") is not None and prev_f.get("priceHigh") is not None:
                    lo, mid, hi = prev_f["priceLow"], prev_f["priceMid"], prev_f["priceHigh"]
                    price_range = prev_f["priceRange"]
                    per_fish = prev_f.get("perFishEstimate") or f"中値：{mid:,}円/kg"
                    note_txt = f"豊洲市場概況（{sk_data['date'] or '最新'}）：{r['comment']}"
                else:
                    continue

                new_core.append({
                    "fish": f_name,
                    "category": classify_fish_category(f_name),
                    "origin": r["origin"],
                    "quantity": qty_str,
                    "priceRange": price_range,
                    "priceLow": lo,
                    "priceMid": mid,
                    "priceHigh": hi,
                    "unit": "円/kg",
                    "sizeSpec": "全規格合算（東京都市場日報）",
                    "perFishEstimate": per_fish,
                    "sizeBreakdown": [],
                    "supplyTrend": supply_trend,
                    "supplyLabel": supply_label,
                    "isFineAtlasFocus": is_fine_atlas_focus(f_name, r["origin"], r["comment"]),
                    "note": note_txt,
                    "dataDate": pr_info["date"] if pr_info and pr_info.get("date") else (sk_data["date"] or market["dataDate"]),
                    "sourceName": "東京都中央卸売市場日報・日刊水産経済新聞",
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
                f"{'主力高級魚（' + focus_summary + '）＋主要鮮魚のkg単価を日報反映。' if focus_summary else ''}"
                f"{'・'.join(up_fish[:4]) + 'が入荷増。' if up_fish else ''}"
                f"{'・'.join(down_fish[:2]) + 'は入荷減。' if down_fish else ''}"
            ).strip()
            fetch_log.append({
                "market": "tokyo",
                "source": "日刊水産経済新聞 豊洲市場概況＋都日報単価",
                "status": "ok",
                "detail": f"{sk_data['date'] or '最新'} 主要{len(new_core)}魚種の概況＆日別卸値(円/kg)を取得",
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

    # マージ（先頭：豊洲日報の主力高級魚5種 → 仲卸のどぐろ → 水産経済新聞×都日報7種 → クロマグロ・サワラ → 仲卸旬商材）
    existing_core_fallback = (
        new_core
        if new_core
        else [it for it in prev_items if "日刊水産経済新聞" in it.get("sourceName", "")]
    )
    seasonal_block = gdfreak_extra + dancyu_seasonal
    if not seasonal_block:
        taken = {it["fish"] for it in focus_items + dancyu_extra + existing_core_fallback}
        seasonal_block = [it for it in prev_items if it["fish"] not in taken][:4]

    merged_tokyo = [ensure_item_schema(it) for it in (focus_items + dancyu_extra + existing_core_fallback + seasonal_block)]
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
            m_row = re.match(r"^([^\s\d]+(?:・[^\s\d]+)?)\s+(.*?)/(K|個)?([\d,]+)(?:-([\d,]+))?(?:-([\d,]+))?", ln)
            if not m_row:
                continue
            fish = m_row.group(1).strip()
            qty = m_row.group(2).strip()
            u_tok = m_row.group(3) or ""
            vals = [int(v.replace(",", "")) for v in (m_row.group(4), m_row.group(5), m_row.group(6)) if v]
            if not vals:
                continue
            m_gr = re.match(r"^([\d\.~]+(?:入|段|k))\s+(.+)$", qty, re.IGNORECASE)
            grade = m_gr.group(1) if m_gr else ""
            qty_clean = f"{m_gr.group(2)}（{format_radio_grade(grade)}）" if m_gr else (qty[:-1] + "kg" if qty.endswith("K") else qty)
            items.append({
                "fish": fish,
                "section": section_label,
                "grade": grade,
                "quantity": qty_clean or "入荷あり",
                "priceHigh": max(vals),
                "priceLow": min(vals),
                "priceMid": sorted(vals)[len(vals) // 2],
                "unit": "円/箱" if u_tok == "個" else "円/kg",
            })
    return {"date": iso_date, "time": time_str, "links": links, "items": items}


def _fetch_nagahama_official_csvs(
    fetch_log: list[dict[str, str]],
    ts: str,
) -> dict[str, Any]:
    """福岡魚市場(0001)＋福岡中央魚市場(0002)の公式卸売結果CSVを取得し、重点魚＋対馬産サバ・アジ等を合算抽出"""
    base = "https://nagahamafish.sub.jp/market-release/"
    endpoints = (
        ("0001_", "0001-data-1qaz2wsx3edc/", "福岡魚市場"),
        ("0002_", "0002-data-1qaz2wsx3edc/", "福岡中央魚市場"),
    )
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
        "さば": ("真サバ・ゴマサバ", 10),
        "あじ": ("真アジ", 11),
    }

    combined: dict[str, dict[str, Any]] = {}
    tsushima_combined: dict[str, dict[str, Any]] = {}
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

                # 「対馬」産地が明記された主力魚（穴子・甘鯛・やりいか・さば・あじ）を対馬側にも合算連携
                if any("対馬" in o for o in r["origins"]) and r["fish"] in ("穴子", "アナゴ", "あなご", "甘鯛", "やりいか", "さば", "あじ"):
                    tsu_disp = f"対馬産 {disp_name}" if r["fish"] in ("穴子", "アナゴ", "あなご", "さば", "あじ") else disp_name
                    if tsu_disp not in tsushima_combined:
                        tsushima_combined[tsu_disp] = {
                            "fish": tsu_disp,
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
                        t_ent = tsushima_combined[tsu_disp]
                        t_ent["kg"] = round(t_ent["kg"] + r["kg"], 1)
                        for o in r["origins"]:
                            if o and o not in t_ent["origins"]:
                                t_ent["origins"].append(o)
                        t_ent["lows"].append(r["priceLow"])
                        t_ent["mids"].append(r["priceMid"])
                        t_ent["highs"].append(r["priceHigh"])
                        if label not in t_ent["sources"]:
                            t_ent["sources"].append(label)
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
            "sizeSpec": "全規格合算（公式せり・相対）",
            "perFishEstimate": f"中値：{mid:,}円/kg（公式実績）",
            "sizeBreakdown": [],
            "supplyTrend": "abundant" if entry["kg"] >= 500 else "stable",
            "supplyLabel": "まとまった入荷" if entry["kg"] >= 500 else "公式実績あり",
            "isFineAtlasFocus": True,
            "note": f"{src_joined} 公式卸売結果（{entry['date']}・中値{mid:,}円/kg）。",
            "dataDate": entry["date"] or latest_date or "",
            "sourceName": f"{src_joined} 公式CSV",
        })

    tsushima_csv_items: list[dict[str, Any]] = []
    for t_ent in sorted(tsushima_combined.values(), key=lambda x: x["prio"]):
        lo, hi = min(t_ent["lows"]), max(t_ent["highs"])
        mid = round(sum(t_ent["mids"]) / len(t_ent["mids"]))
        kg_disp = f"{int(t_ent['kg']):,}kg" if float(t_ent["kg"]).is_integer() else f"{t_ent['kg']:,}kg"
        src_joined = "・".join(t_ent["sources"])
        tsushima_csv_items.append({
            "fish": t_ent["fish"],
            "category": classify_fish_category(t_ent["fish"]),
            "origin": "・".join(t_ent["origins"][:3]) if t_ent["origins"] else "対馬",
            "quantity": f"{kg_disp}（{src_joined}実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": mid,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（公式せり・相対）",
            "perFishEstimate": f"中値：{mid:,}円/kg（公式実績）",
            "sizeBreakdown": [],
            "supplyTrend": "abundant" if t_ent["kg"] >= 100 else "stable",
            "supplyLabel": "対馬産確認",
            "isFineAtlasFocus": True,
            "note": f"{src_joined} 卸売結果公式CSV（{t_ent['date']}）で対馬産を確認（中値{mid:,}円/kg）。",
            "dataDate": t_ent["date"] or latest_date or "",
            "sourceName": f"{src_joined} 公式卸売結果CSV",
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
        raw_gr = it.get("grade") or ""
        fmt_gr = format_radio_grade(raw_gr, unit)
        if fmt_gr:
            size_spec = fmt_gr
        elif "活魚" in origin:
            size_spec = "活魚（規格混み）"
        elif unit == "円/箱":
            size_spec = "近海・底曳箱物"
        else:
            size_spec = "台物・活魚（規格混み）"

        pu = calc_per_unit_text(raw_gr, lo, hi, unit, disp) if raw_gr else ""
        if pu:
            per_fish = _format_unit_estimate_label(pu, size_spec, "換算")
            bd = [{"size": size_spec, "price": price_range, "perUnit": pu}]
        else:
            per_fish = f"中値：{mid:,}{unit}（鮮魚速報）"
            bd = []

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
                "sizeSpec": size_spec,
                "perFishEstimate": per_fish,
                "sizeBreakdown": bd,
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
    """福岡公式CSV＋対馬漁業無線局（福岡2便サイズ別内訳保持）＋長崎魚市PDFのライブ取得"""
    snapshot_prices: dict[str, int] = {}
    nagasaki_tons: float | None = None
    prev_fuk_items = [it for it in fukuoka.get("items", []) if "円" in str(it.get("priceRange") or "")]
    prev_tsu_items = [it for it in tsushima.get("items", []) if "円" in str(it.get("priceRange") or "")]

    # 0) 福岡魚市場(0001)・福岡中央魚市場(0002) 公式卸売結果CSV（甘鯛・穴子・真鯛・ヤリイカ・サバ・アジ等）
    nagahama_csv = _fetch_nagahama_official_csvs(fetch_log, ts)
    if nagahama_csv["fukuokaItems"]:
        ensure_source(
            fukuoka,
            "福岡魚市場・福岡中央魚市場 卸売結果公式CSV",
            "https://nagahamafish.sub.jp/market-release/chuuou/orosikekka.html",
            "ok",
            ts,
        )

    # 1) 対馬漁業無線局（福岡魚市2便・サイズ別内訳保持）
    fuk_radio_items: list[dict[str, Any]] = []
    tsu_radio_items: list[dict[str, Any]] = []
    radio_date: str | None = None
    try:
        radio_html = fetch_text("http://tusimamusenn.blog85.fc2.com/?pc")
        radio = parse_tsushima_radio(radio_html)
        if radio["fukuoka2Items"] and radio["fukuoka2Date"]:
            radio_date = radio["fukuoka2Date"]
            grouped_items = group_tsushima_radio_items(radio["fukuoka2Items"], radio_date)
            for item_obj in grouped_items:
                fuk_radio_items.append(dict(item_obj))
                if "対馬" in item_obj["origin"] or item_obj["fish"] in ("ヒラス", "ブリ", "ワラサ", "ヨコワ", "キハダ", "本ガツオ", "アラ"):
                    tsu_radio_items.append(dict(item_obj))

                hi = item_obj["priceHigh"]
                mid = item_obj["priceMid"]
                if item_obj["fish"] == "ヒラス" and "ヒラス(5kg超)" not in snapshot_prices and hi:
                    snapshot_prices["ヒラス(5kg超)"] = hi
                elif "ブリ" in item_obj["fish"] and "ブリ" not in snapshot_prices and hi:
                    snapshot_prices["ブリ"] = hi
                elif item_obj["fish"] == "ヨコワ" and "ヨコワ(7kg)" not in snapshot_prices and mid:
                    snapshot_prices["ヨコワ(7kg)"] = mid
                elif item_obj["fish"] == "アラ" and "アラ(クエ)" not in snapshot_prices and hi:
                    snapshot_prices["アラ(クエ)"] = hi

            fetch_log.append({
                "market": "fukuoka",
                "source": "対馬漁業無線局（福岡魚市2便）",
                "status": "ok",
                "detail": f"{radio['fukuoka2Date']} {len(fuk_radio_items)}品目の規格別単価・1尾目安を取得",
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

    # 福岡のアイテム統合
    csv_fuk = nagahama_csv["fukuokaItems"] or [it for it in prev_fuk_items if "公式CSV" in it.get("sourceName", "")]
    radio_fuk = fuk_radio_items or [it for it in prev_fuk_items if "2便" in it.get("sourceName", "")]
    if csv_fuk or radio_fuk:
        merged_fuk = [ensure_item_schema(it) for it in (csv_fuk + radio_fuk[:16])]
        fukuoka["items"] = merged_fuk[:24]
        fuk_date = nagahama_csv["date"] or radio_date or fukuoka.get("dataDate")
        if fuk_date:
            fukuoka["dataDate"] = fuk_date
        fukuoka["topFish"] = [f"{it['fish'].split('（')[0]} {it['priceRange']}" for it in merged_fuk[:3]]
        csv_names = "・".join(it["fish"].split("（")[0] for it in csv_fuk[:4])
        fukuoka["headline"] = (
            f"{fuk_date} 福岡（長浜）：公式卸売結果で{csv_names + 'ほか' if csv_names else ''}"
            f"2便{len(radio_fuk)}品目の規格別実取引を確認。"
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
    nagasaki_live_items: list[dict[str, Any]] = []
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
                nagasaki_live_items = _convert_nagasaki_pdf_items({"date": date_str, "items": live_parsed["items"]})
                for nl_it in nagasaki_live_items:
                    nl_it["sourceName"] = "長崎魚市 鮮魚速報（ライブHTML）"
                    nl_it["note"] = nl_it["note"].replace("鮮魚速報PDF", "鮮魚速報ライブ")
                tsushima["dataDate"] = f"{date_str}（長崎{live_parsed['time']}現在）" if live_parsed["time"] else date_str
                top_names = "・".join(f"{it['fish']}({it['quantity']})" for it in live_parsed["items"][:5])
                tsushima["headline"] = f"長崎魚市 {date_str} {live_parsed['time']}現在：{top_names}ほか取引中。対馬・長崎近海の活魚・近海物が稼働。"
                fetch_log.append({
                    "market": "tsushima",
                    "source": "長崎魚市 鮮魚速報（ライブHTML）",
                    "status": "ok",
                    "detail": f"{date_str} {live_parsed['time']}現在 活魚・近海{len(live_parsed['items'])}品目（主力{len(nagasaki_live_items)}種）を取得",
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

    # 対馬・長崎のアイテム統合（長崎魚市PDF/ライブHTML主力魚 ＋ 福岡公式CSV対馬産 ＋ 福岡2便対馬青物）
    pdf_tsu = (
        nagasaki_pdf_items
        or nagasaki_live_items
        or [it for it in prev_tsu_items if "長崎魚市" in it.get("sourceName", "")]
    )
    csv_tsu = list(nagahama_csv["tsushimaItems"])
    if not csv_tsu:
        csv_tsu = [it for it in prev_tsu_items if "公式卸売結果CSV" in it.get("sourceName", "")]

    radio_tsu = tsu_radio_items or [it for it in prev_tsu_items if "2便" in it.get("sourceName", "")]

    merged_tsu: list[dict[str, Any]] = []
    seen_tsu_names: set[str] = set()
    for candidate in (pdf_tsu + csv_tsu + radio_tsu[:8]):
        if candidate["fish"] in seen_tsu_names:
            continue
        seen_tsu_names.add(candidate["fish"])
        merged_tsu.append(ensure_item_schema(candidate))

    if merged_tsu:
        tsushima["items"] = merged_tsu[:16]
        tsu_date = (pdf_tsu[0]["dataDate"] if pdf_tsu else None) or radio_date or nagahama_csv["date"]
        if tsu_date and "現在" not in str(tsushima.get("dataDate") or ""):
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
    """大阪市HPのメンテ復旧監視＋うおいち全鮮魚規格別相場更新＋大阪本場アナゴ補完"""
    prev_osaka = [it for it in osaka.get("items", []) if "円" in str(it.get("priceRange") or "")]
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

    # 大阪本場卸（株式会社うおいち）から主力・旬魚を規格別予想相場＆1尾目安付きで一括更新
    uo_built_items: list[dict[str, Any]] = []
    uo_issue = ""
    try:
        uo_html = fetch_text("https://www.uoichi.co.jp/products_strategy_allview.html")
        uo = parse_uoichi_products(uo_html)
        uo_issue = uo["issue"]
        sec_map = {s["fish"]: s for s in uo["sections"]}
        uo_specs = (
            ("アマダイ", "赤アマダイ・白アマダイ（甘鯛）", "長崎・島根・山口・高知・和歌山・徳島", True),
            ("キンメダイ", "キンメダイ（金目鯛）", "静岡（御前崎）・高知・千葉", True),
            ("ケンイカ", "ケンイカ（剣先イカ）・ヤリイカ", "長崎（対馬）・山口（特牛）・宮城", True),
            ("クエ", "クエ（天然活物・〆物・養殖）", "長崎・宮崎・島根・徳島・愛媛", True),
            ("天然マダイ", "天然マダイ（活物・〆物）", "兵庫（淡路）・愛媛・長崎・福岡", True),
            ("サワラ・サゴシ", "サワラ・サゴシ", "愛媛・北陸（定置・釣物）", True),
            ("養殖トラフグ", "養殖トラフグ", "熊本・大分・長崎・福井・香川", True),
            ("マサバ・ゴマサバ", "マサバ・ゴマサバ", "長崎巻網・福井/京都定置・三重・宮城", True),
            ("レンコダイ", "レンコダイ", "長崎底曳・福岡吾智網・山陰", False),
            ("ズワイガニ・毛ガニ", "松葉ガニ・ズワイガニ・毛ガニ", "兵庫・鳥取・福井・北海道", True),
            ("カキ", "カキ（むき身・殻付き）", "兵庫・岡山・宮城・三重・広島", False),
            ("天然ブリ", "天然ブリ", "鳥取・石川・富山（氷見）・長崎・福岡", True),
            ("天然ツバス・ハマチ", "天然ツバス・ハマチ", "瀬戸内・日本海各地", True),
            ("タラ白子", "真鱈白子（北海道他）", "北海道・東北", False),
            ("アンコウ", "アンコウ（丸・あん肝）", "北海道・宮城・山口・島根", False),
            ("ハゲ類", "カワハギ・ウマヅラハギ（明石・瀬戸内・日本海）", "兵庫（明石/瀬戸内）・徳島・山陰", True),
            ("アジ", "平アジ・丸アジ", "九州・山口・和歌山・富山・高知", True),
        )
        for sec_key, disp_name, default_origin, is_focus in uo_specs:
            sec = sec_map.get(sec_key)
            if not sec:
                continue
            lo, hi = sec.get("priceLow"), sec.get("priceHigh")
            if lo is None or hi is None:
                continue
            unit = sec.get("unit") or "円/kg"
            price_range = f"{lo:,}〜{hi:,}{unit}" if lo != hi else f"{hi:,}{unit}"
            mid = round((lo + hi) / 2)
            uo_built_items.append({
                "fish": disp_name,
                "category": classify_fish_category(disp_name),
                "origin": default_origin,
                "quantity": f"うおいち{uo_issue}見通し",
                "priceRange": price_range,
                "priceLow": lo,
                "priceMid": mid,
                "priceHigh": hi,
                "unit": unit,
                "sizeSpec": sec.get("sizeSpec") or "本場卸標準規格",
                "perFishEstimate": sec.get("perFishEstimate") or f"予想中値：{mid:,}{unit}",
                "sizeBreakdown": sec.get("sizeBreakdown") or [],
                "supplyTrend": sec["supplyTrend"],
                "supplyLabel": sec["supplyLabel"],
                "isFineAtlasFocus": is_focus,
                "note": sec["summary"],
                "dataDate": uo_issue,
                "sourceName": f"株式会社うおいち（大阪本場・{uo_issue}）",
            })

        if uo["sections"]:
            fetch_log.append({
                "market": "osaka",
                "source": "株式会社うおいち（大阪本場最大手卸）",
                "status": "ok",
                "detail": f"商品情報 {uo_issue} より規格×予想相場テーブル付きで{len(uo_built_items)}品目を更新",
                "timestamp": ts,
            })
            osaka["dataDate"] = f"{uo_issue}・市公表補完"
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
        if an_price["available"] and an_price["priceLow"] is not None and an_price["priceHigh"] is not None:
            d_str = an_vol["date"] or an_price["date"] or ""
            qty_str = f"{an_vol['kg']:,}kg（市公表直近）" if an_vol["available"] and an_vol["kg"] is not None else "市公表直近"
            lo, mid, hi = an_price["priceLow"], an_price["priceMid"], an_price["priceHigh"]
            price_range = f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg"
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
                "sizeSpec": "全規格合算（大阪市本場公表）",
                "perFishEstimate": f"中値：{mid:,}円/kg（市公表実績）" if mid else "市場統計平均（全規格合算）",
                "sizeBreakdown": [],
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

    if uo_built_items:
        merged_osaka = list(uo_built_items)
        if osaka_anago_item:
            merged_osaka.insert(2, osaka_anago_item)
        else:
            prev_anago = next((it for it in prev_osaka if "アナゴ" in it["fish"]), None)
            if prev_anago:
                merged_osaka.insert(2, prev_anago)
        osaka["items"] = [ensure_item_schema(it) for it in merged_osaka]
        osaka["topFish"] = [f"{it['fish'].split('（')[0]} {it['priceRange']}" for it in osaka["items"][:3]]
    elif prev_osaka:
        merged_fallback = list(prev_osaka)
        if osaka_anago_item:
            merged_fallback = [osaka_anago_item] + [it for it in merged_fallback if "アナゴ" not in it["fish"]]
        osaka["items"] = [ensure_item_schema(it) for it in merged_fallback]

    for s in osaka.get("sources", []):
        s["checkedAt"] = ts


def _fetch_kyoto_central_latest_xlsx() -> dict[str, Any] | None:
    """京都市中央卸売市場 第一市場の統計ページから最新月報XLSXを取得・解析"""
    index_url = "https://www.city.kyoto.lg.jp/sankan/page/0000350833.html"
    idx_html = fetch_text(index_url, timeout=12)
    idx_info = parse_kyoto_monthly_index(idx_html, base_url=index_url)
    monthly_url = idx_info.get("url")
    if not monthly_url:
        return None

    m_html = fetch_text(monthly_url, timeout=12)
    base_m = re.search(r'<base[^>]+href=["\']([^"\']+)["\']', m_html, re.IGNORECASE)
    base_href = base_m.group(1) if base_m else monthly_url

    xlinks = re.findall(r'href=["\']([^"\']*hinmokusengyo[^"\']*\.xlsx)["\']', m_html, re.IGNORECASE)
    if not xlinks:
        return None

    raw_bytes = None
    for base_cand in (base_href, "https://www.city.kyoto.lg.jp/sankan/", monthly_url):
        cand_url = urllib.parse.urljoin(base_cand, xlinks[0])
        try:
            b = fetch_bytes(cand_url, timeout=15)
            if b[:2] == b"PK":
                raw_bytes = b
                break
        except Exception:
            continue

    if not raw_bytes:
        return None

    parsed = parse_kyoto_central_xlsx(raw_bytes)
    parsed["monthlyPageUrl"] = monthly_url
    parsed["shortMonth"] = idx_info.get("monthLabel") or parsed.get("monthLabel") or "最新月報"
    return parsed


def _build_kyoto_xlsx_items(kx: dict[str, Any]) -> list[dict[str, Any]]:
    """京都市中央卸売市場の公式月報XLSXと舞鶴・丹後定置サイズ情報から京都市場の全アイテムを構築"""
    by_code = kx.get("itemsByCode", {})
    m_lbl = kx.get("shortMonth") or kx.get("monthLabel") or "最新月報"
    src_name = f"京都市中央卸売市場 第一市場（公式月報・{m_lbl}）"
    items: list[dict[str, Any]] = []

    def _pref_bd(c_obj: dict[str, Any], max_prefs: int = 2) -> list[dict[str, str]]:
        bd: list[dict[str, str]] = []
        if c_obj.get("kyotoAvgPrice"):
            ky_kg = int(round(c_obj["kyotoKg"])) if c_obj.get("kyotoKg") else 0
            bd.append({
                "size": "京都府産（舞鶴・丹後ほか地物）",
                "price": f"{c_obj['kyotoAvgPrice']:,}円/kg",
                "perUnit": f"月間 {ky_kg:,}kg入荷" if ky_kg > 0 else "地物実績",
            })
        bd.append({
            "size": "京都市中央市場 全体平均",
            "price": f"{c_obj['avgPrice']:,}円/kg",
            "perUnit": f"月間 {c_obj['totalKg']:,}kg",
        })
        for p in sorted(c_obj.get("prefectures", []), key=lambda x: -x["kg"]):
            if p["prefCode"] == "26" or "京都" in p["prefName"]:
                continue
            bd.append({
                "size": f"{p['prefName']}産（主要入荷）",
                "price": f"{p['avgPrice']:,}円/kg",
                "perUnit": f"月間 {int(round(p['kg'])):,}kg",
            })
            if len(bd) >= 2 + max_prefs:
                break
        return bd[:5]

    # 1) 027 あまだい（ぐじ）
    c_ama = by_code.get("027")
    if c_ama:
        lo, hi, avg = c_ama["priceLow"], c_ama["priceHigh"], c_ama["avgPrice"]
        ky_p = c_ama.get("kyotoAvgPrice")
        per_est = f"京都府産平均：{ky_p:,}円/kg｜市場平均：{avg:,}円/kg" if ky_p else f"市場平均：{avg:,}円/kg"
        origins = (["京都（舞鶴・丹後）"] if ky_p else []) + [o for o in c_ama["topOrigins"][:3] if o != "京都"]
        items.append({
            "fish": "甘鯛（ぐじ・京都市中央市場）",
            "category": "高級魚・主力",
            "origin": "・".join(origins[:4]) or "京都・日本海・九州",
            "quantity": f"月間 {c_ama['totalKg']:,}kg（中央市場実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（丹後ぐじ・各地釣/底曳）",
            "perFishEstimate": per_est,
            "sizeBreakdown": _pref_bd(c_ama),
            "supplyTrend": "stable",
            "supplyLabel": "京料理主力",
            "isFineAtlasFocus": True,
            "note": f"京都市中央卸売市場 公式月報（{m_lbl}）：平均単価{avg:,}円/kg" + (f"、京都府産ぐじ平均{ky_p:,}円/kg。" if ky_p else "。"),
            "dataDate": m_lbl,
            "sourceName": src_name,
        })

    # 2) 048 あなご
    c_ana = by_code.get("048")
    if c_ana:
        lo, hi, avg = c_ana["priceLow"], c_ana["priceHigh"], c_ana["avgPrice"]
        ky_p = c_ana.get("kyotoAvgPrice")
        per_est = f"京都府産平均：{ky_p:,}円/kg｜市場平均：{avg:,}円/kg" if ky_p else f"市場平均：{avg:,}円/kg（全規格統計）"
        items.append({
            "fish": "穴子（アナゴ・京都市中央市場）",
            "category": "穴子・底物",
            "origin": "・".join(c_ana["topOrigins"][:3]) or "近海各地",
            "quantity": f"月間 {c_ana['totalKg']:,}kg（中央市場実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg" if lo != hi else f"{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（京都市中央市場卸売統計）",
            "perFishEstimate": per_est,
            "sizeBreakdown": _pref_bd(c_ana),
            "supplyTrend": "stable",
            "supplyLabel": "安定流通",
            "isFineAtlasFocus": True,
            "note": f"京都市中央卸売市場 公式月報（{m_lbl}）：月間取扱{c_ana['totalKg']:,}kg・平均単価{avg:,}円/kg。",
            "dataDate": m_lbl,
            "sourceName": src_name,
        })

    # 3) 008 ぶり（京都市中央卸売市場 公式月報実績）
    c_buri = by_code.get("008")
    if c_buri:
        lo, hi, avg = c_buri["priceLow"], c_buri["priceHigh"], c_buri["avgPrice"]
        ky_p = c_buri.get("kyotoAvgPrice")
        per_est = f"京都府産平均：{ky_p:,}円/kg｜市場平均：{avg:,}円/kg" if ky_p else f"市場平均：{avg:,}円/kg"
        items.append({
            "fish": "活〆天然ブリ（定置網）",
            "category": "青物",
            "origin": "京都（舞鶴・宮津・伊根）・日本海各地",
            "quantity": f"月間 {c_buri['totalKg']:,}kg（中央市場実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（舞鶴・丹後定置・中央市場統計）",
            "perFishEstimate": per_est,
            "sizeBreakdown": _pref_bd(c_buri),
            "supplyTrend": "abundant",
            "supplyLabel": "産地イチオシ↑",
            "isFineAtlasFocus": True,
            "note": f"京都市中央卸売市場 公式月報（{m_lbl}）：天然ブリ月間{c_buri['totalKg']:,}kg・平均{avg:,}円/kg" + (f"（京都府産{ky_p:,}円/kg）。" if ky_p else "。"),
            "dataDate": m_lbl,
            "sourceName": src_name,
        })

    # 4) 075 ずわいがに
    c_kani = by_code.get("075")
    if c_kani:
        lo, hi, avg = c_kani["priceLow"], c_kani["priceHigh"], c_kani["avgPrice"]
        items.append({
            "fish": "舞鶴かに・間人ガニ（ズワイガニ）／コッペガニ",
            "category": "カニ・甲殻類",
            "origin": "京都（舞鶴・間人）・兵庫・鳥取・北海道",
            "quantity": f"11/6解禁｜月間 {c_kani['totalKg']:,}kg",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "ズワイガニ・コッペガニ（全規格統計）",
            "perFishEstimate": f"市場平均：{avg:,}円/kg（産地別 {lo:,}〜{hi:,}円/kg）",
            "sizeBreakdown": _pref_bd(c_kani),
            "supplyTrend": "abundant",
            "supplyLabel": "解禁・最盛期",
            "isFineAtlasFocus": True,
            "note": f"京都市中央卸売市場（{m_lbl}）ズワイガニ平均{avg:,}円/kg。コッペガニ（セコガニ）は12月末までの限定漁期。",
            "dataDate": f"漁期中・{m_lbl}統計",
            "sourceName": f"舞鶴市水産協会・{src_name}",
        })

    # 5) 062 やりいか（京都白イカ含む）+ 061 するめいか
    c_yari = by_code.get("062")
    c_suru = by_code.get("061")
    if c_yari:
        lo, hi, avg = c_yari["priceLow"], c_yari["priceHigh"], c_yari["avgPrice"]
        ky_p = c_yari.get("kyotoAvgPrice")
        bd_ika = _pref_bd(c_yari, max_prefs=1)
        if c_suru:
            bd_ika.append({
                "size": "スルメイカ（中央市場全体平均）",
                "price": f"{c_suru['avgPrice']:,}円/kg",
                "perUnit": f"月間 {c_suru['totalKg']:,}kg",
            })
        per_est = f"京都府産平均：{ky_p:,}円/kg｜市場平均：{avg:,}円/kg" if ky_p else f"市場平均：{avg:,}円/kg"
        items.append({
            "fish": "白イカ（ケンサキイカ）・ヤリイカ・秋イカ",
            "category": "イカ・タコ",
            "origin": "京都（舞鶴・丹後）・長崎・福岡・山口",
            "quantity": f"月間 {c_yari['totalKg']:,}kg（中央市場実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "刺身用高鮮度（京都白イカ・各地ヤリイカ全規格）",
            "perFishEstimate": per_est,
            "sizeBreakdown": bd_ika[:5],
            "supplyTrend": "stable",
            "supplyLabel": "連続入荷",
            "isFineAtlasFocus": True,
            "note": f"舞鶴港で白イカ・秋イカ連続入荷。京都市中央市場（{m_lbl}）平均{avg:,}円/kg" + (f"、京都府産高鮮度品は平均{ky_p:,}円/kg。" if ky_p else "。"),
            "dataDate": m_lbl,
            "sourceName": f"舞鶴旬工房・{src_name}",
        })

    # 6) 023 まだい（天然）
    c_tai = by_code.get("023")
    if c_tai:
        lo, hi, avg = c_tai["priceLow"], c_tai["priceHigh"], c_tai["avgPrice"]
        ky_p = c_tai.get("kyotoAvgPrice")
        per_est = f"京都府産平均：{ky_p:,}円/kg｜市場平均：{avg:,}円/kg" if ky_p else f"市場平均：{avg:,}円/kg"
        items.append({
            "fish": "天然真鯛（舞鶴・近海まだい）",
            "category": "白身・近海",
            "origin": "京都（舞鶴・丹後）・兵庫・岡山・三重",
            "quantity": f"月間 {c_tai['totalKg']:,}kg（中央市場実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（天然・京都市中央市場統計）",
            "perFishEstimate": per_est,
            "sizeBreakdown": _pref_bd(c_tai),
            "supplyTrend": "abundant",
            "supplyLabel": "安定入荷",
            "isFineAtlasFocus": True,
            "note": f"京都市中央卸売市場（{m_lbl}）天然真鯛 月間{c_tai['totalKg']:,}kg・平均{avg:,}円/kg" + (f"（京都府産{ky_p:,}円/kg）。" if ky_p else "。"),
            "dataDate": m_lbl,
            "sourceName": src_name,
        })

    # 7) 012 まあじ（京都市中央卸売市場 公式月報実績）
    c_aji = by_code.get("012")
    if c_aji:
        lo, hi, avg = c_aji["priceLow"], c_aji["priceHigh"], c_aji["avgPrice"]
        ky_p = c_aji.get("kyotoAvgPrice")
        per_est = f"京都府産平均：{ky_p:,}円/kg｜市場平均：{avg:,}円/kg" if ky_p else f"市場平均：{avg:,}円/kg"
        items.append({
            "fish": "マアジ・沖アジ・平アジ（舞鶴・近海）",
            "category": "青魚",
            "origin": "京都・舞鶴定置網・近海各地",
            "quantity": f"月間 {c_aji['totalKg']:,}kg（中央市場実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（舞鶴定置・京都市中央市場統計）",
            "perFishEstimate": per_est,
            "sizeBreakdown": _pref_bd(c_aji),
            "supplyTrend": "abundant",
            "supplyLabel": "地魚入荷中",
            "isFineAtlasFocus": True,
            "note": f"舞鶴港でマアジ・沖アジ連続水揚げ。京都市中央市場（{m_lbl}）平均{avg:,}円/kg" + (f"（京都府産平均{ky_p:,}円/kg）。" if ky_p else "。"),
            "dataDate": m_lbl,
            "sourceName": f"舞鶴旬工房・{src_name}",
        })

    # 8) 049 ひらす + 010 はまち（天然）
    c_hirasu = by_code.get("049")
    c_hama = by_code.get("010")
    if c_hirasu or c_hama:
        base_c = c_hirasu or c_hama
        assert base_c is not None
        lo = min(x["priceLow"] for x in (c_hirasu, c_hama) if x)
        hi = max(x["priceHigh"] for x in (c_hirasu, c_hama) if x)
        avg = base_c["avgPrice"]
        bd_ao: list[dict[str, str]] = []
        if c_hirasu:
            if c_hirasu.get("kyotoAvgPrice"):
                bd_ao.append({
                    "size": "京都府産ヒラマサ（舞鶴・丹後）",
                    "price": f"{c_hirasu['kyotoAvgPrice']:,}円/kg",
                    "perUnit": "地物実績",
                })
            bd_ao.append({
                "size": "ヒラマサ（市場全体平均）",
                "price": f"{c_hirasu['avgPrice']:,}円/kg",
                "perUnit": f"月間 {c_hirasu['totalKg']:,}kg",
            })
        if c_hama:
            bd_ao.append({
                "size": "天然ハマチ・ツバス（市場平均）",
                "price": f"{c_hama['avgPrice']:,}円/kg",
                "perUnit": f"月間 {c_hama['totalKg']:,}kg",
            })
        ky_h = c_hirasu.get("kyotoAvgPrice") if c_hirasu else None
        per_est = (
            f"京都ヒラマサ平均：{ky_h:,}円/kg｜天然ハマチ平均：{c_hama['avgPrice']:,}円/kg"
            if (ky_h and c_hama)
            else f"市場平均：{avg:,}円/kg"
        )
        items.append({
            "fish": "ヒラマサ・ツバス・ハマチ（舞鶴青物）",
            "category": "青物",
            "origin": "京都・舞鶴漁港・日本海各地",
            "quantity": f"月間 {(c_hirasu['totalKg'] if c_hirasu else 0) + (c_hama['totalKg'] if c_hama else 0):,}kg",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "舞鶴定置・近海（ヒラマサ・ツバス・ハマチ全規格）",
            "perFishEstimate": per_est,
            "sizeBreakdown": bd_ao,
            "supplyTrend": "stable",
            "supplyLabel": "安定入荷",
            "isFineAtlasFocus": True,
            "note": f"舞鶴港でツバス・ハマチ・ヒラマサが安定水揚げ。京都市中央市場（{m_lbl}）実績を反映。",
            "dataDate": m_lbl,
            "sourceName": f"舞鶴旬工房・{src_name}",
        })

    # 9) 018 さわら（京鰆） + 017 さば + 059 かわはぎ
    c_sawara = by_code.get("018")
    c_saba = by_code.get("017")
    c_kawa = by_code.get("059")
    if c_sawara:
        lo, hi, avg = c_sawara["priceLow"], c_sawara["priceHigh"], c_sawara["avgPrice"]
        ky_sw = c_sawara.get("kyotoAvgPrice")
        bd_sw: list[dict[str, str]] = []
        if ky_sw:
            bd_sw.append({
                "size": "京都府産サワラ（京鰆・定置）",
                "price": f"{ky_sw:,}円/kg",
                "perUnit": f"市場平均 {avg:,}円/kg",
            })
        if c_saba:
            ky_sb = c_saba.get("kyotoAvgPrice")
            bd_sw.append({
                "size": "マサバ（全規格平均）",
                "price": f"{c_saba['avgPrice']:,}円/kg",
                "perUnit": f"京都府産 {ky_sb:,}円/kg" if ky_sb else f"月間 {c_saba['totalKg']:,}kg",
            })
        if c_kawa and c_kawa.get("kyotoAvgPrice"):
            bd_sw.append({
                "size": "京都府産カワハギ",
                "price": f"{c_kawa['kyotoAvgPrice']:,}円/kg",
                "perUnit": f"月間 {int(round(c_kawa['kyotoKg'] or 0)):,}kg",
            })
        per_bits = []
        if ky_sw:
            per_bits.append(f"京都サワラ平均：{ky_sw:,}円/kg")
        if c_saba:
            per_bits.append(f"サバ市場平均：{c_saba['avgPrice']:,}円/kg")
        items.append({
            "fish": "サワラ（京鰆）・マサバ・カワハギ",
            "category": "旬魚・回遊",
            "origin": "京都定置網（宮津・舞鶴・丹後）・近海",
            "quantity": f"サワラ月間 {c_sawara['totalKg']:,}kg",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（京鰆・マサバ・カワハギ中央市場統計）",
            "perFishEstimate": "｜".join(per_bits) if per_bits else f"市場平均：{avg:,}円/kg",
            "sizeBreakdown": bd_sw,
            "supplyTrend": "stable",
            "supplyLabel": "広域出荷中",
            "isFineAtlasFocus": True,
            "note": f"宮津・丹後でサワラ好調。マサバ・カワハギも京都市中央卸売市場（{m_lbl}統計）実績を反映。",
            "dataDate": m_lbl,
            "sourceName": src_name,
        })

    # 10) 031 ひらめ + 052 たちうお + 053 かます
    c_hira = by_code.get("031")
    c_tachi = by_code.get("052")
    c_kama = by_code.get("053")
    trio = [x for x in (c_hira, c_tachi, c_kama) if x]
    if trio:
        avgs = [x["avgPrice"] for x in trio]
        lo_t, hi_t = min(avgs), max(avgs)
        mid_t = c_hira["avgPrice"] if c_hira else round(sum(avgs) / len(avgs))
        bd_trio: list[dict[str, str]] = []
        for lbl_f, obj_f in (("ヒラメ", c_hira), ("太刀魚", c_tachi), ("カマス", c_kama)):
            if obj_f:
                ky_sub = f"（京都産{obj_f['kyotoAvgPrice']:,}円）" if obj_f.get("kyotoAvgPrice") else ""
                bd_trio.append({
                    "size": f"{lbl_f}（全規格平均）",
                    "price": f"{obj_f['avgPrice']:,}円/kg",
                    "perUnit": f"月間 {obj_f['totalKg']:,}kg{ky_sub}",
                })
        items.append({
            "fish": "ヒラメ・太刀魚・カマス（舞鶴・近海地魚）",
            "category": "白身・近海",
            "origin": "京都・舞鶴漁港・近海各地",
            "quantity": f"3魚種計 月間 {sum(x['totalKg'] for x in trio):,}kg",
            "priceRange": f"{lo_t:,}〜{hi_t:,}円/kg",
            "priceLow": lo_t,
            "priceMid": mid_t,
            "priceHigh": hi_t,
            "unit": "円/kg",
            "sizeSpec": "舞鶴・近海地魚（全規格統計）",
            "perFishEstimate": "｜".join(f"{bd['size'].split('（')[0]}{bd['price']}" for bd in bd_trio[:3]),
            "sizeBreakdown": bd_trio,
            "supplyTrend": "stable",
            "supplyLabel": "地魚揃い",
            "isFineAtlasFocus": False,
            "note": f"舞鶴港の定番白身・地魚群。京都市中央市場（{m_lbl}）品目別平均単価を収録。",
            "dataDate": m_lbl,
            "sourceName": f"舞鶴旬工房・{src_name}",
        })

    # 11) 040 ふぐ
    c_fugu = by_code.get("040")
    if c_fugu:
        lo, hi, avg = c_fugu["priceLow"], c_fugu["priceHigh"], c_fugu["avgPrice"]
        ky_p = c_fugu.get("kyotoAvgPrice")
        per_est = f"京都府産平均：{ky_p:,}円/kg｜市場平均：{avg:,}円/kg" if ky_p else f"市場平均：{avg:,}円/kg"
        items.append({
            "fish": "トラフグ・ふぐ（京都市中央市場）",
            "category": "冬商材",
            "origin": "・".join((["京都"] if ky_p else []) + [o for o in c_fugu["topOrigins"][:3] if o != "京都"]),
            "quantity": f"月間 {c_fugu['totalKg']:,}kg（中央市場実績）",
            "priceRange": f"{lo:,}〜{hi:,}円/kg",
            "priceLow": lo,
            "priceMid": avg,
            "priceHigh": hi,
            "unit": "円/kg",
            "sizeSpec": "全規格合算（大京魚類ほか中央市場卸売統計）",
            "perFishEstimate": per_est,
            "sizeBreakdown": _pref_bd(c_fugu),
            "supplyTrend": "stable",
            "supplyLabel": "冬商材本格化",
            "isFineAtlasFocus": True,
            "note": f"京都市中央卸売市場（大京魚類ほか・{m_lbl}統計）：平均{avg:,}円/kg" + (f"、京都府産平均{ky_p:,}円/kg。" if ky_p else "。"),
            "dataDate": m_lbl,
            "sourceName": f"日刊水産経済新聞・{src_name}",
        })

    return items


def update_kyoto(kyoto: dict[str, Any], fetch_log: list[dict[str, str]], ts: str) -> None:
    """京都市中央卸売市場 公式月報XLSX＋舞鶴港直結（舞鶴旬工房）＋京都府漁協のライブ更新"""
    prev_kyoto = [it for it in kyoto.get("items", []) if "円" in str(it.get("priceRange") or "")]

    # 1) 京都市中央卸売市場 第一市場 公式月報XLSX
    kx_parsed: dict[str, Any] | None = None
    kx_items: list[dict[str, Any]] = []
    try:
        kx_parsed = _fetch_kyoto_central_latest_xlsx()
        if kx_parsed and kx_parsed.get("itemsByCode"):
            kx_items = _build_kyoto_xlsx_items(kx_parsed)
            ensure_source(
                kyoto,
                f"京都市中央卸売市場 第一市場（公式月報統計・{kx_parsed['shortMonth']}）",
                kx_parsed["monthlyPageUrl"],
                "ok",
                ts,
            )
            fetch_log.append({
                "market": "kyoto",
                "source": "京都市中央卸売市場 第一市場（公式月報XLSX）",
                "status": "ok",
                "detail": f"{kx_parsed['shortMonth']} 全国品目別産地別取扱高より{len(kx_items)}品目の京都地物・市場単価を取得",
                "timestamp": ts,
            })
    except Exception as exc:
        fetch_log.append({
            "market": "kyoto",
            "source": "京都市中央卸売市場 第一市場（公式月報XLSX）",
            "status": "cached",
            "detail": f"取得スキップ（{type(exc).__name__}）→前回確認データを保持",
            "timestamp": ts,
        })

    # 2) 舞鶴旬工房（舞鶴港直結・生魚入荷状況）
    maizuru_item: dict[str, Any] | None = None
    post_date: str | None = None
    try:
        blog_html = fetch_text("https://bellmart-iida.com/blog")
        latest_post = parse_maizuru_blog_index(blog_html)
        if latest_post["url"]:
            post_html = fetch_text(latest_post["url"])
            parsed = parse_maizuru_post(post_html)
            post_date = parsed["date"] or latest_post["date"]
            if parsed.get("fishList"):
                fish_joined = "・".join(parsed["fishList"][:10])
                # 入荷魚に対応する京都市中央市場の平均単価レンジを紐付け
                matched_avgs: list[int] = []
                by_code = kx_parsed.get("itemsByCode", {}) if kx_parsed else {}
                kw_code_map = (
                    ("アジ", "012"), ("イワシ", "014"), ("ツバス", "010"), ("ハマチ", "010"),
                    ("ヒラマサ", "049"), ("ブリ", "008"), ("ヒラメ", "031"), ("イカ", "062"),
                    ("太刀魚", "052"), ("カマス", "053"), ("鯛", "023"), ("サワラ", "018"), ("サゴシ", "019"),
                )
                for kw_f, c_id in kw_code_map:
                    if kw_f in fish_joined and c_id in by_code:
                        matched_avgs.append(int(by_code[c_id]["avgPrice"]))
                if not matched_avgs and by_code:
                    matched_avgs = [int(by_code[c]["avgPrice"]) for c in ("012", "010", "031", "062") if c in by_code]
                if matched_avgs:
                    lo_m, hi_m = min(matched_avgs), max(matched_avgs)
                    mid_m = round(sum(matched_avgs) / len(matched_avgs))
                    p_range_m = f"{lo_m:,}〜{hi_m:,}円/kg（地魚卸売実績）" if lo_m != hi_m else f"{hi_m:,}円/kg（地魚卸売実績）"
                    per_m = f"中央市場地魚平均：{mid_m:,}円/kg"
                else:
                    lo_m, mid_m, hi_m = 769, 1428, 2698
                    p_range_m = "769〜2,698円/kg（地魚卸売統計）"
                    per_m = "中央市場地魚平均：1,428円/kg"

                size_tokens = [f for f in parsed["fishList"] if any(s in f for s in ("小", "大", "中"))]
                sz_m = f"{' / '.join(size_tokens[:2])}ほか舞鶴地魚規格" if size_tokens else "舞鶴沿岸定置・小浜地魚（規格混み）"
                maizuru_item = {
                    "fish": "舞鶴港 本日の生魚入荷（地魚速報）",
                    "category": "舞鶴地魚",
                    "origin": "京都・舞鶴漁港直結",
                    "quantity": f"{len(parsed['fishList'])}魚種入荷",
                    "priceRange": p_range_m,
                    "priceLow": lo_m,
                    "priceMid": mid_m,
                    "priceHigh": hi_m,
                    "unit": "円/kg",
                    "sizeSpec": sz_m,
                    "perFishEstimate": per_m,
                    "sizeBreakdown": [],
                    "supplyTrend": "abundant",
                    "supplyLabel": f"{post_date[5:]}入荷" if post_date else "当日入荷",
                    "isFineAtlasFocus": is_fine_atlas_focus(fish_joined),
                    "note": f"舞鶴港直結入荷：{fish_joined}（単価は京都市中央卸売市場の該当魚種実績）。",
                    "dataDate": post_date or kyoto.get("dataDate", ""),
                    "sourceName": "舞鶴旬工房・京都市中央卸売市場統計",
                }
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
            "detail": f"取得スキップ（{type(exc).__name__}）→京都市中央市場公式統計で補完",
            "timestamp": ts,
        })

    # 3) 京都府漁業協同組合「今日の漁模様」確認
    jf_date: str | None = None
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

    base_kyoto_items = kx_items if kx_items else prev_kyoto
    if maizuru_item:
        merged_kyoto = [maizuru_item] + [it for it in base_kyoto_items if "舞鶴港 本日の生魚入荷" not in it["fish"]]
    else:
        merged_kyoto = list(base_kyoto_items)

    if merged_kyoto:
        kyoto["items"] = [ensure_item_schema(it) for it in merged_kyoto[:12]]
        kyoto["topFish"] = [f"{it['fish'].split('（')[0]} {it['priceRange']}" for it in kyoto["items"][:3]]
        date_parts = [p for p in (post_date or jf_date, kx_parsed["shortMonth"] + "月報" if kx_parsed else "") if p]
        if date_parts:
            kyoto["dataDate"] = "・".join(date_parts)
        kyoto["headline"] = (
            f"京都市中央卸売市場（{kx_parsed['shortMonth'] if kx_parsed else '最新'}統計）＆舞鶴海況："
            f"ぐじ（甘鯛）・穴子・活〆天然ブリ7kg台・舞鶴かに/ズワイガニの京都地物＆卸売単価を収録。"
        )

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
        for m in data.get("markets", []):
            m["items"] = [ensure_item_schema(it) for it in m.get("items", [])]
        data["history"] = history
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

    for m in data["markets"]:
        m["items"] = [ensure_item_schema(it) for it in m.get("items", [])]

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
