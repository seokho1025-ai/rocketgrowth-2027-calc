"""페이지에 포함된 실제 계산 코어를 QuickJS에서 독립 검증한다."""
import json
import re
from pathlib import Path

import quickjs


# 문자열 입력은 한국 날짜, 사전 입력은 기본 시나리오에서 바꿀 항목이다.
CASES = [
    ("01 프로모션", {}, {
        "perUnit.feePromo": 2376, "perUnit.logisticsPromo": 2420,
        "perUnit.contributionPromo": 7204, "perUnit.marginPromoPct": 36.0,
        "monthly.netPromo": 2106200}),
    ("02 정가", {}, {
        "perUnit.logisticsRegular": 4565, "perUnit.contributionRegular": 5059,
        "perUnit.marginRegularPct": 25.3, "monthly.netRegular": 1462700,
        "perUnit.deltaContribution": -2145, "monthly.deltaNet": -643500}),
    ("03 목표 판매가", {}, {"response.targetPrice": 22434, "response.targetPriceDiff": 2434}),
    ("04 판매자배송", {}, {
        "seller.sellerCost": 3500, "seller.rocketVsSellerPromo": -1080,
        "seller.rocketVsSellerRegular": 1065, "seller.breakevenCourierPromo": 1920,
        "seller.breakevenCourierRegular": 4065, "seller.contributionSeller": 6124}),
    ("05 세이버 불리", {"monthlyReturns": 50000, "monthlyStorage": 20000, "saver": False},
     {"saver.monthlySaving": -29000, "monthly.saverFee": 0, "monthly.returnsStorage": 70000}),
    ("06 세이버 유리", {"monthlyReturns": 150000, "saver": False}, {"saver.monthlySaving": 51000}),
    ("07 본전", {"perReturnCost": 3000}, {"saver.breakevenReturns": 53, "saver.breakevenReturnsRaw": 53}),
    ("08 기준 도달", {"qty": 50}, {"monthly.revenue": 1000000, "monthly.serviceFee": 55000,
                                  "monthly.serviceFeeRatePct": 5.5, "monthly.netPromo": 305200}),
    ("09 기준 직전", {"qty": 49}, {"monthly.revenue": 980000, "monthly.serviceFee": 0, "warnings": "100만원"}),
    ("10 저가", {"price": 12000}, {"lowPriceNotice": True, "notices": "14,000원 미만"}),
    # 24,565 ÷ 0.8812 = 27,876.7589… → 27,877원
    ("11 손실", {"cogs": 20000}, {"perUnit.contributionPromo": -4796, "warnings": "팔수록 손해",
                                "response.breakevenPromoPrice": 25443, "response.breakevenRegularPrice": 27877}),
    ("12a 마감 후", "2027-02-03", {"state": "passed", "promoEnded": True, "promotionEnded": True}),
    ("12b 마감 전", "2026-12-26", {"state": "open", "days": 36, "label": "D-36"}),
    ("13 직접 입력", {"price": 12000, "category": "직접 입력", "feeRate": 10.9}, {"perUnit.feePromo": 1439}),
    ("14a 가입", {"saver": True}, {"monthly.saverFee": 99000, "monthly.returnsStorage": 0, "warnings": "손해"}),
    ("14b 구독료 과세", {"saver": True, "saverVat": True, "monthlyReturns": 30000},
     {"monthly.saverFee": 108900, "monthly.returnsStorage": 0, "saver.breakevenReturns": 57}),
    ("15 최대 매출", {"price": 10000000, "qty": 100000}, {"monthly.revenue": 1000000000000}),
    ("16a 요율 상한", {"feeRate": 35}, {"inputs.feeRate": 30, "warnings": "Wing의 실제 요율"}),
    ("16b 요율 하한", {"feeRate": -1}, {"inputs.feeRate": 0, "perUnit.feePromo": 0}),
    ("17a 합계 역전", {"promoIn": 1750, "promoShip": 3000},
     {"promoAboveRegular": True, "warnings": "정가가 프로모션보다 낮습니다",
      "perUnit.deltaContribution": 0, "monthly.deltaNet": 0, "response.monthlyDrop": 0}),
    # 650 + 3,000 = 3,650원으로 정가 합계 4,150원 미만
    ("17b 배송비만 역전", {"promoShip": 3000}, {"promoAboveRegular": False, "perUnit.deltaContribution": -550}),
    ("18 VAT 포함", {"vat": False}, {"perUnit.feePromo": 2160, "perUnit.logisticsPromo": 2200, "notices": "VAT 포함"}),
    ("19 판매 없음", {"qty": 0}, {"monthly.serviceFeeRatePct": 0, "monthly.netPromo": 0, "monthly.serviceFee": 0}),
    ("20a 특례 미달", {"serviceThresholdHigh": True, "qty": 50}, {"monthly.threshold": 5000000, "monthly.serviceFee": 0}),
    ("20b 특례 도달", {"serviceThresholdHigh": True, "qty": 250}, {"monthly.serviceFee": 55000}),
    ("특례 직전", {"serviceThresholdHigh": True, "qty": 225}, {"warnings": "500만원"}),
    ("빈 판매가", {"price": ""}, {"valid": False}),
    ("음수 판매가", {"price": -1}, {"valid": False}),
    ("반품 단가 없음", {"perReturnCost": 0}, {"saver.breakevenReturns": None, "saver.breakevenReturnsRaw": None}),
    ("마감 당일", "2027-01-31", {"state": "open", "days": 0, "promoEnded": False}),
    ("마감 다음날", {"todayIso": "2027-02-01"}, {"dday.state": "passed", "dday.promoEnded": True}),
    ("정가 포장 축소", {}, {"response.downgrade.perUnitSaving": 330, "response.downgrade.monthlySaving": 99000}),
    ("극소형", {"size": "극소형"}, {"response.downgrade": None, "perUnit.logisticsPromo": 2145}),
    # Antigravity 교차 감사 반영 회귀 테스트
    ("21 적자 목표가", {"cogs": 20000}, {"response.targetIsBreakeven": True, "response.targetPrice": 27877,
                                      "response.targetPriceDiff": 7877}),
    ("22 역전 인하 금지", {"promoIn": 1750, "promoShip": 3000}, {"response.targetPrice": 20000, "response.targetPriceDiff": 0}),
    ("22b 극단 적자 역전", {"price": 1000, "cogs": 50000, "promoIn": 1750, "promoShip": 3000, "regIn": 0, "regShip": 0},
     {"response.targetPrice": 1000, "response.targetIsBreakeven": False}),
    # 1,700 + 2,300 = 4,000원 - 극소형 정가 3,850원 = 150원 × 1.1 = 165원
    ("23 수정 정가로 포장 축소", {"regIn": 1700, "regShip": 2300},
     {"response.downgrade.perUnitSaving": 165, "response.downgrade.monthlySaving": 49500}),
    ("24 수정 정가가 하위 등급 이하", {"regIn": 1600, "regShip": 2200}, {"response.downgrade": None}),
    ("25 마감 당일 문구", "2027-01-31", {"label": "D-DAY", "state": "open"}),
]


def check(ctx, data, expected):
    method = "ddayInfo" if isinstance(data, str) else "compute"
    # JSON 변환 시 NaN과 Infinity가 null로 바뀌기 전에 검사한다.
    result = json.loads(ctx.eval(
        f"JSON.stringify(RGCalc.{method}({json.dumps(data)}), "
        """(k,v) => {
            if (typeof v === 'number' && !Number.isFinite(v)) throw Error(k);
            return v;
        })"""
    ))
    for path, want in expected.items():
        value = result
        for part in path.split("."):
            value = value[part]
        if path in ("warnings", "notices"):
            ok = any(want in item["text"] for item in value)
        else:
            ok = value == want and isinstance(value, bool) == isinstance(want, bool)
        if not ok:
            raise AssertionError(f"{path} 기대 {want!r}, 실제 {value!r}")


def main():
    html = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")
    script = re.search(r'<script id="rg-core">(.*?)</script>', html, re.S).group(1)
    ctx = quickjs.Context()
    ctx.eval(script + ";globalThis.__R = RGCalc;")
    failed = 0
    for name, data, expected in CASES:
        try:
            check(ctx, data, expected)
        except Exception as exc:
            failed += 1
            print(f"FAIL {name} — {exc}")
        else:
            print(f"PASS {name}")
    # JSON 변환으로는 −0을 구분할 수 없어 Object.is로 따로 확인한다.
    neg_zero = ctx.eval(
        """(() => {
          const a = RGCalc.compute({cogs: 20000, qty: 0});
          const b = RGCalc.compute({cogs: 15205});
          const c = RGCalc.compute({cogs: 20000});
          return Object.is(a.monthly.deltaNet, -0) || Object.is(a.monthly.netPromo, -0)
            || Object.is(a.monthly.contributionPromo, -0) || Object.is(b.perUnit.marginPromoPct, -0)
            || (b.perUnit.marginPromoPct !== 0) || Object.is(c.response.targetPriceDiffPct, -0);
        })()"""
    )
    if neg_zero:
        failed += 1
        print("FAIL 26 음의 0 방지 — −0이 남는다")
    else:
        print("PASS 26 음의 0 방지")
    total = len(CASES) + 1
    print(f"총 {total}건 | PASS {total - failed} | FAIL {failed}")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
