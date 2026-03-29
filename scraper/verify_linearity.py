"""
가입금액 선형성 검증 스크립트
- 동일 조건에서 가입금액만 1000만/2000만/3000만 변경
- 보험료가 정확히 2배, 3배인지 확인
- 여러 조건(나이, 성별, 플랜, 보험기간)에서 반복 검증
"""

import asyncio
import json
import random

from playwright.async_api import async_playwright

TARGET_URL = (
    "https://www.kblife.co.kr/insurance-product/productDetails.do"
    "?linkCd=ON_PD_YT_01&productType=5"
)
API_URL = "https://www.kblife.co.kr/api/insuranceplan/premium-calculate"
PLANS_URL_BASE = "https://www.kblife.co.kr/api/insuranceplan/insuranceplans"
PRODUCT_CODE = "331600104"

# 검증할 조건 (다양한 나이/성별/플랜/기간 조합)
TEST_CASES = [
    {"gender": "1", "age": 30, "plan": "든든", "ins_term": "10", "pay_term": "10"},
    {"gender": "2", "age": 30, "plan": "든든", "ins_term": "10", "pay_term": "10"},
    {"gender": "1", "age": 45, "plan": "실속", "ins_term": "20", "pay_term": "20"},
    {"gender": "2", "age": 45, "plan": "실속", "ins_term": "20", "pay_term": "20"},
    {"gender": "1", "age": 55, "plan": "뇌심", "ins_term": "30", "pay_term": "30"},
    {"gender": "1", "age": 25, "plan": "입원", "ins_term": "20", "pay_term": "20"},
]

AMOUNTS = [10_000_000, 20_000_000, 30_000_000]  # 1000만, 2000만, 3000만


def age_to_birthday(age: int) -> str:
    return f"{2026 - age}0101"


async def capture_headers(page) -> dict:
    captured = {}

    async def intercept(route, request):
        if "premium-calculate" in request.url and request.method == "POST":
            captured.update(dict(request.headers))
        await route.continue_()

    await page.route("**/*premium-calculate*", intercept)
    await page.evaluate("""() => {
        document.querySelectorAll('#birthday, input[placeholder*="생년월일"]').forEach(el => {
            el.value = '19860101';
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));
        });
        document.querySelectorAll('input[name="genderCode"]').forEach(r => {
            if (r.value === '1') { r.checked = true; r.click(); }
        });
    }""")
    await asyncio.sleep(0.5)
    await page.evaluate(
        "() => { const btn = document.getElementById('calculateResult'); if (btn) btn.click(); }"
    )
    await asyncio.sleep(5)
    await page.unroute("**/*premium-calculate*")
    captured.setdefault("content-type", "application/json;charset=UTF-8")
    return captured


async def get_premium(page, headers, gender, age, plan, ins_term, pay_term, amount) -> int | None:
    payload = {
        "productCode": PRODUCT_CODE,
        "productCode2": "",
        "birthday": age_to_birthday(age),
        "genderCode": gender,
        "isVariable": False,
        "isAnnuity": False,
        "pcOnline": True,
        "keywords": [],
        "prmumCalMthdTpCd": "1",
        "prodCrncCd": "410",
        "grade": "",
        "planName": plan,
        "isReCal": "true",
        "entryAmount": amount,
        "paymentMethod": "3",
        "insuranceTerm": ins_term,
        "insuranceTermType": "1",
        "paymentTerm": pay_term,
        "paymentTermType": "1",
        "annuityStartAge": None,
        "annuityGuaranteeTerm": None,
    }

    text = await page.evaluate(
        """async ({url, payload, headers}) => {
            try {
                const res = await fetch(url, {
                    method: 'POST', headers: headers,
                    body: JSON.stringify(payload)
                });
                return await res.text();
            } catch(e) { return 'ERROR:' + e.message; }
        }""",
        {"url": API_URL, "payload": payload, "headers": headers},
    )

    if not text or "firewall" in text.lower() or "blocked" in text.lower() or text.startswith("ERROR:"):
        return None

    try:
        data = json.loads(text)
    except Exception:
        return None

    plan_ids = data.get("results", [])
    if not plan_ids:
        return None

    # 플랜 상세에서 보험료 추출
    await asyncio.sleep(1)
    detail_text = await page.evaluate(
        f"""async () => {{
            const res = await fetch('{PLANS_URL_BASE}/{plan_ids[0]}');
            return await res.text();
        }}"""
    )
    try:
        detail = json.loads(detail_text)
        return detail.get("premium")
    except Exception:
        return None


async def main():
    print("=" * 60)
    print("가입금액 선형성 검증")
    print("=" * 60)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await ctx.new_page()

        print("\n페이지 로드 및 헤더 캡처 중...")
        await page.goto(TARGET_URL, wait_until="networkidle", timeout=60_000)
        headers = await capture_headers(page)
        print(f"헤더 캡처 완료: {list(headers.keys())}")

        # 헤더 캡처(버튼 클릭) 후 WAF 쿨다운 대기
        print("WAF 쿨다운 대기 중 (20초)...")
        await asyncio.sleep(20)
        print()

        results = []

        for i, tc in enumerate(TEST_CASES):
            gender_label = "남" if tc["gender"] == "1" else "여"
            label = f"{gender_label} {tc['age']}세 [{tc['plan']}] {tc['ins_term']}년만기"
            print(f"\n[케이스 {i+1}] {label}")
            print("-" * 40)

            premiums = {}
            for amount in AMOUNTS:
                # 컨텍스트 갱신 (5회마다)
                if i > 0 and i % 5 == 0 and amount == AMOUNTS[0]:
                    print("  → 컨텍스트 갱신...")
                    await ctx.close()
                    ctx = await browser.new_context(
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                    )
                    page = await ctx.new_page()
                    await page.goto(TARGET_URL, wait_until="networkidle", timeout=60_000)
                    headers = await capture_headers(page)

                premium = await get_premium(
                    page, headers,
                    tc["gender"], tc["age"], tc["plan"],
                    tc["ins_term"], tc["pay_term"], amount
                )
                premiums[amount] = premium
                amt_label = f"{amount // 10_000}만원"

                if premium:
                    print(f"  {amt_label}: {premium:,}원")
                else:
                    print(f"  {amt_label}: 수집 실패 (WAF 차단 or 미지원)")

                await asyncio.sleep(random.uniform(14, 18))

            # 선형성 판단
            p1 = premiums.get(10_000_000)
            p2 = premiums.get(20_000_000)
            p3 = premiums.get(30_000_000)

            if p1 and p2 and p3:
                ratio_2x = p2 / p1
                ratio_3x = p3 / p1
                is_linear = abs(ratio_2x - 2.0) < 0.01 and abs(ratio_3x - 3.0) < 0.01

                print(f"\n  2배 비율: {ratio_2x:.4f} (기대값: 2.0000) {'✓' if abs(ratio_2x - 2.0) < 0.01 else '✗'}")
                print(f"  3배 비율: {ratio_3x:.4f} (기대값: 3.0000) {'✓' if abs(ratio_3x - 3.0) < 0.01 else '✗'}")
                print(f"  → 선형성: {'✅ 확인됨' if is_linear else '❌ 비선형 (직접 수집 필요)'}")

                results.append({
                    "label": label,
                    "p1000": p1, "p2000": p2, "p3000": p3,
                    "ratio_2x": round(ratio_2x, 4),
                    "ratio_3x": round(ratio_3x, 4),
                    "is_linear": is_linear,
                })
            else:
                print("  → 선형성 판단 불가 (일부 수집 실패)")
                results.append({"label": label, "is_linear": None})

        await ctx.close()
        await browser.close()

    # 최종 요약
    print("\n" + "=" * 60)
    print("최종 요약")
    print("=" * 60)

    linear_count = sum(1 for r in results if r.get("is_linear") is True)
    nonlinear_count = sum(1 for r in results if r.get("is_linear") is False)
    failed_count = sum(1 for r in results if r.get("is_linear") is None)

    print(f"선형 확인: {linear_count}개")
    print(f"비선형:   {nonlinear_count}개")
    print(f"수집 실패: {failed_count}개")

    if nonlinear_count == 0 and linear_count > 0:
        saving = round((1 - 1/3) * 100)
        print(f"\n✅ 가입금액 선형성 검증 통과!")
        print(f"   → 가입금액 1개만 수집 후 ×2, ×3 계산 가능")
        print(f"   → 수집 조합 {saving}% 감소 (8,784 → 2,928개)")
    elif nonlinear_count > 0:
        print(f"\n❌ 비선형 케이스 존재 → 가입금액별 직접 수집 필요")
    else:
        print(f"\n⚠️  검증 실패 (WAF 차단). 딜레이 늘리고 재시도 필요.")


if __name__ == "__main__":
    asyncio.run(main())
