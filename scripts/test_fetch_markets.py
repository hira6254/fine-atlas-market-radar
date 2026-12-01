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

    def test_parse_gdfreak_price_volume_and_monthly(self) -> None:
        price_html = """
        <p>2026年11月28日(土)の豊洲市場における国産キンメダイの相対取引による卸値は、
        高値が1キロ当たり5,940円、中値が2,376円、安値が1,944円。
        今週(27日~28日)の国産の高値の平均は5,670円。</p>
        """
        pr = fm.parse_gdfreak_price_page(price_html)
        self.assertTrue(pr["available"])
        self.assertEqual(pr["date"], "2026-11-28")
        self.assertEqual(pr["priceHigh"], 5940)
        self.assertEqual(pr["priceMid"], 2376)
        self.assertEqual(pr["priceLow"], 1944)

        nodata_html = "<p>該当するデータが、「東京都中央卸売市場日報」にここ2週間以上記載されておりませんので、割愛させていただきます。</p>"
        self.assertFalse(fm.parse_gdfreak_price_page(nodata_html)["available"])

        vol_html = """
        <p>2026年11月28日(土)の豊洲市場におけるアマダイの卸売数量は554キロ。
        今週(27日~28日)の1日当たり平均は、先週(20日~26日)の同平均より103キロ減少して466キロ。</p>
        """
        vr = fm.parse_gdfreak_volume_page(vol_html)
        self.assertTrue(vr["available"])
        self.assertEqual(vr["kg"], 554)
        self.assertEqual(vr["supplyTrend"], "tight")

        mo_html = "<p>2026年10月の豊洲市場における活アナゴの平均卸価格は1キロ当たり2,319円。</p>"
        mr = fm.parse_gdfreak_monthly_avg_page(mo_html)
        self.assertTrue(mr["available"])
        self.assertEqual(mr["monthLabel"], "2026年10月")
        self.assertEqual(mr["avgPrice"], 2319)

    def test_parse_nagahama_orosi_csv(self) -> None:
        date_csv = '"日付","ファイル日付","更新"\n"2026/11/28 (土)","20261128","2026/11/28 0:00:00"\n'
        self.assertEqual(fm.parse_nagahama_orosi_date(date_csv), "20261128")

        orosi_csv = (
            "日付,品名,主要産地1,主要産地2,総数量,せり数量,せり高値,せり中値,せり安値,相対数量,相対高値,相対中値,相対安値\n"
            "2026/11/28,甘鯛,山口県,対馬,79.00,79.00,7000,4262,750,0.00,,0.00,0\n"
            "2026/11/28,穴子,対馬,,45.00,45.00,900,767,600,0.00,,0.00,0\n"
            "2026/11/28,合計,,,124.00,124.00,0,0,0,0,0,0,0\n"
        )
        res = fm.parse_nagahama_orosi_csv(orosi_csv, "福岡魚市場")
        self.assertEqual(res["date"], "2026-11-28")
        self.assertEqual(len(res["rows"]), 2)
        amadai = res["rows"][0]
        self.assertEqual(amadai["fish"], "甘鯛")
        self.assertEqual(amadai["kg"], 79.0)
        self.assertEqual(amadai["priceLow"], 750)
        self.assertEqual(amadai["priceHigh"], 7000)
        anago = res["rows"][1]
        self.assertEqual(anago["fish"], "穴子")
        self.assertEqual(anago["origin"], "対馬")
        self.assertEqual(anago["priceMid"], 767)

    def test_parse_nagasaki_pdf_layout_three_columns(self) -> None:
        sample = """
        鮮魚速報 2026年11月28日（土） 長崎魚市株式会社
        タイ     160 Ｋ  2,000  1,000   500 本キンメ 6～12入    50   35,000  29,000  25,000レンコ   1,350  4,000  2,500
        ネリゴ   600 Ｋ  1,000    900   600 ヨコワ・シビ 1～4入 40 Ｋ 1,500     900     700 赤ムツ      70 60,000 15,000
        白アマ    50 Ｋ  7,500  4,500 3,000 オキアジ 6～10入   30 Ｋ   900                  ワキヤハタ  30         1,500
        イトヨリ  70 Ｋ  1,800  1,500 1,300 キントキ 5～14入   30    8,000   6,800   5,000 赤イカ      30 13,000 10,000
        クエ     130 Ｋ  8,000  5,000 4,000 赤カマス 3ｋ       40   10,000   5,000   2,500
        対馬
        小網物 7隻 7,100箱 127.8ｔ
        本日入荷量　合計　287.1ｔ
        """
        res = fm.parse_nagasaki_pdf_text(sample)
        self.assertEqual(res["date"], "2026-11-28")
        self.assertAlmostEqual(res["totalTons"], 287.1)
        by_fish = {it["fish"]: it for it in res["items"]}
        self.assertIn("白アマ", by_fish)
        self.assertEqual(by_fish["白アマ"]["priceHigh"], 7500)
        self.assertEqual(by_fish["白アマ"]["unit"], "円/kg")
        self.assertIn("本キンメ", by_fish)
        self.assertEqual(by_fish["本キンメ"]["priceHigh"], 35000)
        self.assertEqual(by_fish["本キンメ"]["unit"], "円/箱")
        self.assertIn("赤ムツ", by_fish)
        self.assertEqual(by_fish["赤ムツ"]["priceLow"], 15000)
        self.assertEqual(by_fish["赤ムツ"]["priceHigh"], 60000)
        self.assertIn("赤イカ", by_fish)
        self.assertEqual(by_fish["クエ"]["priceHigh"], 8000)

    def test_parse_uoichi_kinmedai_and_kenika_prices(self) -> None:
        html_sample = """
        <h1>株式会社うおいち 商品情報 2026年12月号</h1>
        <h2>キンメダイ</h2><p>鮮魚</p>
        <p>静岡・高知・千葉方面からの入荷が中心です。入荷量は昨年より多めを見込んでいます。</p>
        <p>［12月予想相場］キンメダイ 千葉 8,000 ~ 3,000 静岡 3,000 ~ 1,800</p>
        <h2>ケンイカ</h2><p>鮮魚</p>
        <p>長崎(対馬)・山口中心で少量の水揚げになります。</p>
        <p>［12月予想相場］ケンイカ 予想相場(円/ｹｰｽ) 30,000 中心 15,000 ~ 8,500</p>
        <h2>アマダイ</h2><p>鮮魚</p>
        <p>【赤アマダイ】長崎・高知・山口・島根から入荷。</p>
        <p>［12月予想相場］アマダイ 予想相場（円/㎏） 500 ~ 300g/尾 4,500 ~ 2,000 1.0kgUP/尾 15,000 ~ 6,000</p>
        """
        uo = fm.parse_uoichi_products(html_sample)
        by_fish = {s["fish"]: s for s in uo["sections"]}
        self.assertIn("キンメダイ", by_fish)
        self.assertEqual(by_fish["キンメダイ"]["priceLow"], 1800)
        self.assertEqual(by_fish["キンメダイ"]["priceHigh"], 8000)
        self.assertEqual(by_fish["キンメダイ"]["unit"], "円/kg")
        self.assertIn("ケンイカ", by_fish)
        self.assertEqual(by_fish["ケンイカ"]["priceLow"], 8500)
        self.assertEqual(by_fish["ケンイカ"]["priceHigh"], 30000)
        self.assertEqual(by_fish["ケンイカ"]["unit"], "円/ケース")
        self.assertIn("アマダイ", by_fish)
        self.assertEqual(by_fish["アマダイ"]["priceLow"], 2000)
        self.assertEqual(by_fish["アマダイ"]["priceHigh"], 15000)
        self.assertEqual(by_fish["アマダイ"]["unit"], "円/kg")

    def test_build_focus_spotlight_and_madai_exclusion(self) -> None:
        markets = [
            {
                "id": "tokyo",
                "shortName": "東京・豊洲",
                "dataDate": "2026-11-28",
                "items": [
                    {"fish": "アマダイ（甘鯛）", "quantity": "554kg", "priceRange": "3,780〜10,800円/kg", "priceHigh": 10800},
                    {"fish": "キンメダイ（金目鯛）", "quantity": "3,979kg", "priceRange": "1,944〜5,940円/kg", "priceHigh": 5940},
                    {"fish": "活アナゴ（穴子）", "quantity": "3,403kg", "priceRange": "月報平均 2,319円/kg", "priceHigh": None},
                    {"fish": "レンコダイ", "quantity": "100kg", "priceRange": "500円/kg", "priceHigh": 500},
                ],
            }
        ]
        sp = {c["id"]: c for c in fm.build_focus_spotlight(markets)}
        self.assertEqual(sp["amadai"]["marketCount"], 1)
        self.assertEqual(sp["kinmedai"]["marketCount"], 1)
        self.assertEqual(sp["anago"]["marketCount"], 1)
        # アマダイ・キンメダイ・レンコダイは真鯛に誤ヒットしないこと
        self.assertEqual(sp["madai"]["marketCount"], 0)

    def test_parse_uoichi_html_table_size_breakdown(self) -> None:
        html_table = """
        <h1>株式会社うおいち 商品情報 2026年12月号</h1>
        <h2>アマダイ</h2><p>鮮魚</p>
        <p>長崎・島根・高知から入荷。水揚げはやや少なめで推移しています。</p>
        <p>[12月予想相場]</p>
        <table class="MsoNormalTable">
          <tr><td>種 類</td><td>産 地</td><td>漁 法</td><td>規 格</td><td>予想相場（円 / ㎏）</td></tr>
          <tr><td>赤アマダイ</td><td>秋田・高知他</td><td>釣物</td><td>1kgUP/ 尾</td><td>10,000 ~ 3,000</td></tr>
          <tr><td>800g/ 尾中心</td><td>7,000 ~ 3,500</td></tr>
          <tr><td>島根・山口</td><td>釣物</td><td>1.0kgUP/ 尾</td><td>15,000 ~ 6,000</td></tr>
          <tr><td>800g/ 尾中心</td><td>10,000 ~ 5,000</td></tr>
          <tr><td>長崎</td><td>釣物</td><td>4.0kg12 ~ 15 入</td><td>12,000 ~ 7,000 円 / ｹｰｽ</td></tr>
        </table>
        <h2>サバ</h2><p>鮮魚</p>
        <p>長崎巻網が安定しています。</p>
        <table class="MsoNormalTable">
          <tr><td>種 類</td><td>産 地</td><td>規 格</td><td>予想相場 ( 円 / ｹｰｽ )</td></tr>
          <tr><td>マサバ</td><td>長崎・京都</td><td>5.0kg 8 入</td><td>6,000 ~ 2,000</td></tr>
        </table>
        """
        uo = fm.parse_uoichi_products(html_table)
        by_fish = {s["fish"]: s for s in uo["sections"]}
        ama = by_fish["アマダイ"]
        self.assertEqual(ama["priceLow"], 3000)
        self.assertEqual(ama["priceHigh"], 15000)
        self.assertEqual(ama["unit"], "円/kg")
        self.assertIn("1kgUP/尾", ama["sizeSpec"])
        bd_map = {b["size"]: b for b in ama["sizeBreakdown"]}
        self.assertEqual(bd_map["800g/尾中心"]["price"], "3,500〜10,000円/kg")
        self.assertEqual(bd_map["800g/尾中心"]["perUnit"], "約2,800〜8,000円/尾")
        self.assertIn("4.0kg 12〜15入", bd_map)
        self.assertEqual(bd_map["4.0kg 12〜15入"]["price"], "7,000〜12,000円/ケース")

        saba = by_fish["マサバ・ゴマサバ"]
        self.assertEqual(saba["unit"], "円/ケース")
        self.assertEqual(saba["sizeBreakdown"][0]["perUnit"], "約250〜750円/尾")
        self.assertIn("約250〜750円", saba["perFishEstimate"])

    def test_parse_dancyu_nodoguro_category(self) -> None:
        sample = """
        <div>のどぐろ（11）</div>
        <div>そのまま 「のど黒 鮮魚（大）」 日本海山陰西部産 1尾 原魚で400g級 ※冷蔵</div>
        <div>10,800円 （税込）</div>
        <div>そのまま 「のど黒 鮮魚（特大）」 日本海山陰西部産 1尾 原魚で500g級 ※冷蔵</div>
        <div>15,120円 （税込）</div>
        <div>そのまま 「のど黒 鮮魚（超特大）」 日本海山陰西部産 1尾 原魚で600g級 ※冷蔵</div>
        <div>18,360円 （税込）</div>
        <div>「のど黒 一夜干し（大）」 日本海山陰西部産 2枚（原魚で400g級） ※冷凍</div>
        <div>19,440円 （税込）</div>
        """
        res = fm.parse_dancyu_nodoguro_category(sample)
        self.assertTrue(res["available"])
        self.assertEqual(res["totalCount"], 11)
        self.assertEqual(res["priceLow"], 27000)
        self.assertEqual(res["priceMid"], 30240)
        self.assertEqual(res["priceHigh"], 30600)
        self.assertEqual(res["priceRange"], "27,000〜30,600円/kg相当")
        self.assertEqual(res["sizeSpec"], "鮮魚1尾 400g / 500g / 600g級")
        self.assertEqual(res["perFishEstimate"], "1尾実売：10,800〜18,360円（税込）")
        self.assertEqual(len(res["sizeBreakdown"]), 3)

    def test_group_tsushima_radio_size_breakdown(self) -> None:
        raw_items = [
            {"fish": "ブリ", "grade": "10k以上", "origin": "産地対馬外", "priceLow": 1500, "priceMid": 2050, "priceHigh": 2600, "unit": "円/kg"},
            {"fish": "ブリ", "grade": "9k", "origin": "産地対馬外", "priceLow": 1000, "priceMid": 1400, "priceHigh": 1800, "unit": "円/kg"},
            {"fish": "ブリ", "grade": "8k", "origin": "産地対馬外", "priceLow": 800, "priceMid": 1100, "priceHigh": 1400, "unit": "円/kg"},
            {"fish": "アラ", "grade": "", "origin": "産地長崎外", "priceLow": 3000, "priceMid": 4300, "priceHigh": 5600, "unit": "円/kg"},
        ]
        grouped = {it["fish"]: it for it in fm.group_tsushima_radio_items(raw_items, "2026-12-01")}
        buri = grouped["ブリ"]
        self.assertEqual(buri["sizeSpec"], "10kg以上 / 9kg / 8kg")
        self.assertEqual(len(buri["sizeBreakdown"]), 3)
        self.assertEqual(buri["sizeBreakdown"][0]["perUnit"], "約15,000〜26,000円+/尾")
        self.assertEqual(buri["sizeBreakdown"][1]["perUnit"], "約9,000〜16,200円/尾")
        self.assertIn("1尾目安", buri["perFishEstimate"])

        ara = grouped["アラ"]
        self.assertEqual(ara["sizeSpec"], "2便規格混み（実取引）")
        self.assertEqual(ara["sizeBreakdown"], [])
        self.assertIn("中値：4,300円/kg", ara["perFishEstimate"])

    def test_parse_kyoto_central_xlsx_in_memory(self) -> None:
        import io
        import zipfile

        shared_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
          <si><t>月報（令和8年9月）</t></si>
          <si><t>027あまだい　　</t></si>
          <si><t>26京都　　</t></si>
          <si><t>66長崎　　</t></si>
          <si><t>008ぶり　　</t></si>
        </sst>"""
        sheet_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
          <sheetData>
            <row r="1"><c r="A1" t="s"><v>0</v></c></row>
            <row r="6">
              <c r="A6" t="s"><v>1</v></c>
              <c r="C6"><v>7850</v></c>
              <c r="D6"><v>37664918</v></c>
              <c r="E6"><v>4798.078</v></c>
            </row>
            <row r="7">
              <c r="B7" t="s"><v>2</v></c>
              <c r="C7"><v>10</v></c>
              <c r="D7"><v>70200</v></c>
              <c r="E7"><v>7020</v></c>
            </row>
            <row r="8">
              <c r="B8" t="s"><v>3</v></c>
              <c r="C8"><v>5000</v></c>
              <c r="D8"><v>19000000</v></c>
              <c r="E8"><v>3800</v></c>
            </row>
            <row r="10">
              <c r="A10" t="s"><v>4</v></c>
              <c r="C10"><v>18350</v></c>
              <c r="D10"><v>22735468</v></c>
              <c r="E10"><v>1238.99</v></c>
            </row>
          </sheetData>
        </worksheet>"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("xl/sharedStrings.xml", shared_xml)
            zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)

        parsed = fm.parse_kyoto_central_xlsx(buf.getvalue())
        self.assertIn("2026年9月", parsed["monthLabel"])
        ama = parsed["itemsByCode"]["027"]
        self.assertEqual(ama["name"], "あまだい")
        self.assertEqual(ama["totalKg"], 7850)
        self.assertEqual(ama["avgPrice"], 4798)
        self.assertEqual(ama["kyotoAvgPrice"], 7020)
        self.assertEqual(ama["priceLow"], 3800)
        self.assertEqual(ama["priceHigh"], 7020)
        buri = parsed["itemsByCode"]["008"]
        self.assertEqual(buri["avgPrice"], 1239)

    def test_calc_per_unit_edge_cases_and_label_flattening(self) -> None:
        # g〜kg 順の混在レンジでも先頭gを1,000分の1kgとして正確に計算すること
        self.assertEqual(fm.calc_per_unit_text("200g〜1kg", 1000, 2000, "円/kg"), "約200〜2,000円/尾")
        self.assertEqual(fm.calc_per_unit_text("800g〜1.2kg/尾", 1000, 2000, "円/kg"), "約800〜2,400円/尾")
        # g単位の /尾以上・/尾未満・以下
        self.assertEqual(fm.calc_per_unit_text("800g/尾以上", 1000, 2000, "円/kg"), "約800〜1,600円+/尾")
        self.assertEqual(fm.calc_per_unit_text("500g/尾未満", 1000, 2000, "円/kg"), "上限約1,000円/尾（500g未満）")
        # イカ・カニは「杯」助数詞になり、入れ子全角括弧が発生しないこと
        pu_squid = fm.calc_per_unit_text("8〜14入", 30000, 30000, "円/ケース", "ケンイカ")
        self.assertEqual(pu_squid, "約2,150〜3,750円/杯")
        lbl = fm._format_unit_estimate_label(pu_squid, "2立（8〜14入）", "基準")
        self.assertEqual(lbl, "1杯目安：約2,150〜3,750円（2立 8〜14入基準）")
        self.assertNotIn("（2立（", lbl)


if __name__ == "__main__":
    unittest.main(verbosity=2)

