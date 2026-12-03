#!/usr/bin/env node
/**
 * 注文→最適漁港買い付けナビ（Sourcing Navigator）決定論ユニットテスト（¥0・<0.1s）
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const require = createRequire(import.meta.url);

const marketData = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "market_data.json"), "utf8"));
const {
  evaluateSourcingPlan,
  buildSourcingMessage,
  SOURCING_PRESETS,
  isCasePricedItem,
} = require(path.join(ROOT, "app.js"));

const FOCUS_FISH = ["甘鯛", "金目鯛", "穴子", "のどぐろ", "イカ", "真鯛", "クエ"];
const DESTS = ["kansai", "kanto", "kyushu"];
const TIMINGS = ["immediate", "auction"];

let checks = 0;

// 1. 全7魚種 × 3納品エリア × 2手配モード の網羅検査
for (const fish of FOCUS_FISH) {
  for (const destRegion of DESTS) {
    for (const timingMode of TIMINGS) {
      const plan = evaluateSourcingPlan(marketData, {
        fishQuery: fish,
        destRegion,
        timingMode,
        qtyValue: 5,
        qtyUnit: "tail",
        avgWeightKg: 0.8,
        targetMaxPriceKg: 6000,
        customerMemo: "テスト割烹様",
      });
      assert.equal(
        plan.candidates.length + plan.unlistedMarkets.length,
        marketData.markets.length,
        `${fish}/${destRegion}/${timingMode}: 候補数＋未掲載数が全市場数と一致すること`
      );
      assert.ok(plan.candidates.length >= 1, `${fish}: 少なくとも1市場以上で相場確認候補があること`);

      for (const c of plan.candidates) {
        assert.ok(!c.estimatedCostLabel.includes("NaN"), "NaNが含まれないこと");
        assert.ok(!c.estimatedCostLabel.includes("undefined"), "undefinedが含まれないこと");
        assert.ok(
          c.estimatedCostLabel.includes("送料"),
          `未確定送料を勝手に加算せず送料別を明記していること: ${c.estimatedCostLabel}`
        );
      }

      for (const tpl of ["broker_immediate", "broker_auction", "internal_memo"]) {
        const msg = buildSourcingMessage(plan, plan.candidates[0].marketId, tpl);
        assert.ok(msg.length > 40, "手配メッセージが生成されること");
        assert.ok(!msg.includes("undefined") && !msg.includes("NaN"), `メッセージに不正文字列がないこと (${tpl})`);
      }
      checks++;
    }
  }
}

// 2. お届け先エリア切替で最適候補が変化することの検証（甘鯛・最短即納）
{
  const deterministicData = {
    markets: marketData.markets.map((m) => ({
      ...m,
      items: [
        {
          fish: "甘鯛",
          unit: "円/kg",
          priceLow: 4000,
          priceHigh: 5000,
          priceMid: 4500,
          priceRange: "4,000〜5,000円/kg",
          supplyTrend: "normal",
          isFineAtlasFocus: true,
        },
      ],
    })),
  };
  const kansaiPlan = evaluateSourcingPlan(deterministicData, { fishQuery: "甘鯛", destRegion: "kansai", timingMode: "immediate" });
  const kantoPlan = evaluateSourcingPlan(deterministicData, { fishQuery: "甘鯛", destRegion: "kanto", timingMode: "immediate" });
  const kyushuPlan = evaluateSourcingPlan(deterministicData, { fishQuery: "甘鯛", destRegion: "kyushu", timingMode: "immediate" });

  assert.equal(kyushuPlan.candidates[0].marketId, "fukuoka", "全市場同条件・九州納品・即納では福岡長浜が第1候補になること");
  assert.ok(
    ["fukuoka", "osaka", "kyoto"].includes(kansaiPlan.candidates[0].marketId),
    `関西納品・即納では西日本拠点が第1候補になること (actual=${kansaiPlan.candidates[0].marketId})`
  );
  // 関東納品では豊洲のスコアが関西納品時より大幅に上がること
  const tokyoInKansai = kansaiPlan.candidates.find((c) => c.marketId === "tokyo");
  const tokyoInKanto = kantoPlan.candidates.find((c) => c.marketId === "tokyo");
  assert.ok(tokyoInKanto.score > tokyoInKansai.score, "関東納品切替で豊洲の適合スコアが上昇すること");
  checks++;
}

// 3. 翌朝セリ買い付け予約モードでは産地（対馬等）のスコアが即納モードより上がること
{
  const immKue = evaluateSourcingPlan(marketData, { fishQuery: "クエ", destRegion: "kansai", timingMode: "immediate" });
  const aucKue = evaluateSourcingPlan(marketData, { fishQuery: "クエ", destRegion: "kansai", timingMode: "auction" });
  const tsushimaImm = immKue.candidates.find((c) => c.marketId === "tsushima");
  const tsushimaAuc = aucKue.candidates.find((c) => c.marketId === "tsushima");
  assert.ok(tsushimaAuc.score > tsushimaImm.score, "翌朝セリ予約モードで対馬産地の適合スコアが上昇すること");
  assert.equal(aucKue.candidates[0].marketId, "tsushima", "関西向けクエ・翌朝セリ予約では対馬または九州産地ルートが最上位になること");
  checks++;
}

// 4. ケース単価表記（大阪ケンイカ等）をkg単価と誤認しないことの検証
{
  const squidPlan = evaluateSourcingPlan(marketData, { fishQuery: "イカ", destRegion: "kansai", timingMode: "immediate" });
  const osakaSquid = squidPlan.candidates.find((c) => c.marketId === "osaka");
  assert.ok(osakaSquid, "大阪のイカ候補が存在すること");
  assert.equal(osakaSquid.casePriced, true, "大阪のケース単価表記イカが casePriced=true と判定されること");
  assert.equal(osakaSquid.refKgPrice, null, "ケース単価をkg単価として誤抽出しないこと");
  assert.ok(osakaSquid.estimatedCostLabel.startsWith("ケース相場："), "ケース相場として正直に表示すること");
  assert.equal(isCasePricedItem({ unit: "円/ケース", priceRange: "8,500〜30,000円/ケース" }), true);
  checks++;
}

// 5. 未掲載魚種・未掲載拠点への個別確認メッセージ生成検証
{
  const rarePlan = evaluateSourcingPlan(marketData, { fishQuery: "幻の未掲載テスト魚", destRegion: "kansai", timingMode: "immediate" });
  assert.equal(rarePlan.candidates.length, 0, "未掲載魚は候補0件として正直に扱うこと");
  assert.equal(rarePlan.unlistedMarkets.length, 5, "全5拠点が個別確認枠に入ること");
  const msg = buildSourcingMessage(rarePlan, "tsushima", "broker_immediate");
  assert.ok(msg.includes("対馬"), "未掲載拠点宛ての個別在庫確認メッセージが生成できること");
  assert.ok(msg.includes("公開速報には未掲載"), "未掲載である旨が正直に添えられること");
  checks++;
}

// 6. プリセット定義の完全性検査
assert.ok(Array.isArray(SOURCING_PRESETS) && SOURCING_PRESETS.length >= 5, "5件以上の注文プリセットがあること");
for (const p of SOURCING_PRESETS) {
  const plan = evaluateSourcingPlan(marketData, p);
  assert.ok(plan.candidates.length >= 1, `プリセット ${p.id} で候補が1件以上出ること`);
  checks++;
}

// 7. 表記ゆれ辞書（カニ・タチウオ・ヒラス・全17クイックチップ）＆ 円/杯 単位計算の回帰検査
{
  const crabTail = evaluateSourcingPlan(marketData, { fishQuery: "カニ", qtyValue: 4, qtyUnit: "tail" });
  assert.equal(crabTail.candidates.length, 3, "カニ検索で東京・大阪・京都の3拠点すべてヒットすること");
  const tokyoCrabTail = crabTail.candidates.find((c) => c.marketId === "tokyo");
  assert.ok(tokyoCrabTail.estimatedCostLabel.includes("4尾・杯"), "円/杯×尾・杯指定時は杯数で試算すること");

  const crabKg = evaluateSourcingPlan(marketData, { fishQuery: "カニ", qtyValue: 4, qtyUnit: "kg" });
  const tokyoCrabKg = crabKg.candidates.find((c) => c.marketId === "tokyo");
  assert.ok(tokyoCrabKg.estimatedCostLabel.startsWith("単体相場："), "円/杯×kg指定時は単体相場としてkg誤換算を防ぐこと");

  const tachiPlan = evaluateSourcingPlan(marketData, { fishQuery: "タチウオ" });
  assert.ok(tachiPlan.candidates.some((c) => c.marketId === "kyoto"), "タチウオ検索で京都（太刀魚）がヒットすること");

  const hirasuPlan = evaluateSourcingPlan(marketData, { fishQuery: "ヒラス" });
  assert.ok(hirasuPlan.candidates.some((c) => c.marketId === "kyoto"), "ヒラス検索で京都（ヒラマサ）もヒットすること");

  const allQuickChips = ["甘鯛", "金目鯛", "穴子", "のどぐろ", "イカ", "真鯛", "クエ", "アジ", "サバ", "ブリ", "ヒラス", "サワラ", "カニ", "カキ", "フグ", "ヨコワ", "タチウオ"];
  for (const kw of allQuickChips) {
    const p = evaluateSourcingPlan(marketData, { fishQuery: kw });
    assert.ok(p.candidates.length >= 1, `クイックチップ '${kw}' で1拠点以上ヒットすること`);
    checks++;
  }
}

console.log(`[PASS] test_sourcing_navi OK | scenarios_verified=${checks}`);
