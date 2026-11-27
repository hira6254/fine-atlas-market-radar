#!/usr/bin/env python3
"""
scripts/fetch_markets.py の決定論単体テスト（外部通信ゼロ）
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_markets as fm


class TestMarketParsers(unittest.TestCase):
    def test_parse_quickfish_toyosu(self) -> None:
        sample = """
        <html><body>
        <p>トロえもん 今朝の豊洲入荷順位 11/26（木） 横綱 アジ（21.1トン）</p>
        <p>鮮魚の入荷予定 番付（豊洲市場・入荷の多い順）</p>
        <p>横綱 アジ 21.1トン 大関 ブリ・ワラサ 16.8トン 関脇 サバ 12トン 小結 カツオ 11.5トン 前頭 ハマチ 10.7トン 前頭 イワシ 9.8トン</p>
        <p>出典：東京都中央卸売市場日報「卸売予定数量（水産）」2026年11月26日・豊洲市場分</p>
        </body></html>
        """
        res = fm.parse_quickfish_toyosu(sample)
        self.assertEqual(res["date"], "2026-11-26")
        self.assertEqual(len(res["ranking"]), 6)
        self.assertEqual(res["ranking"][0]["fish"], "アジ")
        self.assertAlmostEqual(res["ranking"][0]["tons"], 21.1)
        self.assertEqual(res["ranking"][1]["fish"], "ブリ・ワラサ")
        self.assertAlmostEqual(res["ranking"][1]["tons"], 16.8)

    def test_parse_suikei_toyosu(self) -> None:
        sample = """
        <div class="box">
          <h3>豊洲市場概況 11月26日</h3>
          <table>
            <tr><th>魚種</th><th>入荷量</th><th>相場</th></tr>
            <tr><td>マアジ</td><td><img alt="upgreen" src="up.png"></td><td><img alt="keep">鳥取産などが強もちあい</td></tr>
            <tr><td>カツオ</td><td><img alt="downred" src="down.png"></td><td><img alt="upgreen">鹿児島産が２～３割上伸</td></tr>
            <tr><td>サンマ</td><td><img alt="downred" src="down.png"></td><td><img alt="downred">岩手産が１割下落</td></tr>
          </table>
        </div>
        """
        res = fm.parse_suikei_toyosu(sample)
        self.assertIsNotNone(res["date"])
        self.assertTrue(res["date"].endswith("-11-26"))
        self.assertEqual(len(res["rows"]), 3)
        self.assertEqual(res["rows"][0]["fish"], "マアジ")
        self.assertEqual(res["rows"][0]["qtyTrend"], "up")
        self.assertEqual(res["rows"][0]["origin"], "鳥取産")
        self.assertEqual(res["rows"][1]["qtyTrend"], "down")
        self.assertEqual(res["rows"][1]["priceDir"], "up")
        self.assertEqual(res["rows"][2]["priceDir"], "down")

    def test_parse_tsushima_radio(self) -> None:
        sample = """
        <html><body>
        <div>最近の記事
        福岡魚市（２便）令和８年１１月２６日 (11/26)
        </div>
        <h2>福岡魚市（２便）令和８年１１月２６日</h2>
        <p>福岡魚市（２便）令和８年１１月２６日<br>
        ヒラス５ｋ以上 ｋ １０００～ ５００<br>
        ３～４ｋ ｋ ９８０～ ５００<br>
        ブリ２入 ｋ １１００～ ５００<br>
        ヨコワ９ｋ ｋ １５００～ １０００<br>
        ８ｋ ｋ １２３０～ １０００<br>
        「産地長崎外」<br>
        アラ ｋ ６０００～ ２５００<br>
        アコ ｋ ３０００～ １０００<br>
        「産地大分外」<br>
        サワラ（釣物） ｋ １８００～ ８００<br>
        福岡魚市（サカナ 二便） | コメント：0</p>
        </body></html>
        """
        res = fm.parse_tsushima_radio(sample)
        self.assertEqual(res["fukuoka2Date"], "2026-11-26")
        items = res["fukuoka2Items"]
        self.assertGreaterEqual(len(items), 7)
        hirasu = [it for it in items if it["fish"] == "ヒラス"]
        self.assertEqual(len(hirasu), 2)
        self.assertEqual(hirasu[0]["priceHigh"], 1000)
        self.assertEqual(hirasu[0]["priceLow"], 500)
        ara = next(it for it in items if it["fish"] == "アラ")
        self.assertEqual(ara["origin"], "産地長崎外")
        self.assertEqual(ara["priceHigh"], 6000)
        sawara = next(it for it in items if it["fish"] == "サワラ")
        self.assertEqual(sawara["origin"], "産地大分外")

    def test_parse_nagasaki_pdf_text(self) -> None:
        sample = """
        鮮魚速報 2026年11月26日 （木） 長崎魚市株式会社
        ヒラス 900 700 1,200 2,200 Ｋ
        白アマ 7,000 3,500 20,000 180 Ｋ
        クエ 5,000 4,000 8,600 240 Ｋ
        対馬
        小網物 2隻 1,050箱 18.9ｔ
        本日入荷量 合計 29.6ｔ
        """
        res = fm.parse_nagasaki_pdf_text(sample)
        self.assertEqual(res["date"], "2026-11-26")
        self.assertAlmostEqual(res["totalTons"], 29.6)
        self.assertEqual(res["tsushimaKoami"], {"boats": 2, "boxes": 1050, "tons": 18.9})
        fish_names = {it["fish"] for it in res["items"]}
        self.assertIn("ヒラス", fish_names)
        self.assertIn("白アマ", fish_names)
        self.assertIn("クエ", fish_names)

    def test_parse_osaka_maintenance_and_uoichi(self) -> None:
        maint_html = "<div>市況情報ホームページの緊急メンテナンスのお知らせ 利用を一時停止</div>"
        ok_html = "<div>本場・東部市場（卸売結果）2026年12月1日</div>"
        self.assertTrue(fm.parse_osaka_maintenance(maint_html)["isMaintenance"])
        self.assertFalse(fm.parse_osaka_maintenance(ok_html)["isMaintenance"])

        uoichi_html = """
        <h1>株式会社うおいち 商品情報 2026年12月号</h1>
        <h2>サワラ・サゴシ</h2><p>鮮魚</p>
        <p>現在のところ、サワラは愛媛・北陸の水揚げが中心ですが、昨年より多めで推移しています。</p>
        <h2>カキ</h2><p>鮮魚</p>
        <p>広島産のみ成育が悪く、斃死の割合も多いため、例年の1/2にとどまっています。</p>
        """
        uo = fm.parse_uoichi_products(uoichi_html)
        self.assertEqual(uo["issue"], "2026年12月号")
        self.assertEqual(len(uo["sections"]), 2)
        self.assertEqual(uo["sections"][0]["supplyTrend"], "abundant")
        self.assertEqual(uo["sections"][1]["supplyTrend"], "tight")

    def test_parse_maizuru_blog_and_glossary(self) -> None:
        idx_html = '<a href="https://bellmart-iida.com/blog/39845">11月25日生魚入荷状況</a>'
        idx = fm.parse_maizuru_blog_index(idx_html)
        self.assertEqual(idx["url"], "https://bellmart-iida.com/blog/39845")
        self.assertTrue(idx["date"].endswith("-11-25"))

        post_html = """
        <div>2026年11月25日</div>
        <p>今日は、アジ(小)・エノミ鯛少量・ツバス・ツカヤ少量・ヒラメ・白イカ 入荷しました。</p>
        """
        parsed = fm.parse_maizuru_post(post_html)
        self.assertEqual(parsed["date"], "2026-11-25")
        self.assertFalse(parsed["stormNotice"])
        self.assertIn("コロダイ（エノミ鯛）少量", parsed["fishList"])
        self.assertIn("メジナ（ツカヤ）少量", parsed["fishList"])
        self.assertIn("白イカ（ケンサキイカ）", parsed["fishList"])

        storm_html = "<div>2026年11月21日</div><p>今日は、波が高くて 日本海からの生魚の入荷はありません。</p>"
        storm = fm.parse_maizuru_post(storm_html)
        self.assertTrue(storm["stormNotice"])
        self.assertEqual(storm["fishList"], [])

    def test_history_upsert_preserves_good_values(self) -> None:
        existing = [
            {
                "date": "2026-11-26",
                "label": "11/26(木)",
                "toyosuTopTons": {"アジ": 21.1},
                "fukuokaTsushimaPrices": {"ヒラス(5kg超)": 1000},
                "nagasakiTotalTons": 29.6,
                "highlights": "詳細な過去ハイライト文字列テスト用テキスト",
            }
        ]
        markets = [
            {"id": "tokyo", "dataDate": "2026-11-26", "volumeRanking": [], "headline": ""},
            {"id": "fukuoka", "dataDate": "2026-11-26", "items": [], "headline": ""},
        ]
        merged = fm.update_history(existing, markets, {"prices": {}, "nagasakiTons": None})
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["toyosuTopTons"]["アジ"], 21.1)
        self.assertEqual(merged[0]["nagasakiTotalTons"], 29.6)

    def test_parse_nagasaki_live_html(self) -> None:
        top = '<p>2026/11/27 07:22 現在</p><a href="/market/2026112700028/">活魚</a><a href="/market/2026112700011/">近海物</a>'
        katsu = "<p>ヒラス 2,200Ｋ/1,200-900-700<br>白アマ 180Ｋ/20,000-7,000-3,500</p>"
        kinkai = "<p>クエ 1入 130個/Ｋ4,000-3,500-2,500</p>"
        res = fm.parse_nagasaki_live_html(top, katsu, kinkai)
        self.assertEqual(res["date"], "2026-11-27")
        self.assertEqual(res["time"], "07:22")
        self.assertEqual(len(res["items"]), 3)
        self.assertEqual(res["items"][1]["fish"], "白アマ")
        self.assertEqual(res["items"][1]["priceHigh"], 20000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
