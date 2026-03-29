"""
KB 딱좋은 e-건강보험(갱신형)(355) 2차 isReCal API 캡처
- 초기 계산 후 응답(results IDs) 확인
- insuranceTerm/paymentTerm 옵션 수집
- isReCal 호출 payload 캡처
"""

import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
CAPTURE_URL = "premium-calculate"
PLANS_URL = "insuranceplans"

captured_requests = []
captured_responses = []

PRODUCT_CODE = "331600104"


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, slow_mo=200)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900}
        )
        page = await context.new_page()

        async def handle_request(request):
            if (CAPTURE_URL in request.url or PLANS_URL in request.url) and request.method in ["POST", "GET"]:
                try:
                    body = request.post_data_json
                except Exception:
                    body = request.post_data
                captured_requests.append({"url": request.url, "method": request.method, "payload": body})

        async def handle_response(response):
            if CAPTURE_URL in response.url or PLANS_URL in response.url:
                try:
                    body = await response.json()
                    captured_responses.append({"url": response.url, "body": body})
                    print(f"\n[응답] {response.url.split('/')[-1]}")
                    print(json.dumps(body, ensure_ascii=False, indent=2)[:500])
                except Exception as e:
                    pass

        page.on("request", handle_request)
        page.on("response", handle_response)

        print("페이지 로드 중...")
        await page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
        print("페이지 로드 완료\n")

        # 생년월일 + 성별 설정
        await page.evaluate("""() => {
            document.querySelectorAll('#birthday, input[placeholder*="생년월일"]').forEach(el => {
                el.value = '19860101';
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));
            });
            document.querySelectorAll('input[name="genderCode"]').forEach(r => {
                if (r.value === '1') { r.checked = true; r.click(); r.dispatchEvent(new Event('change', {bubbles: true})); }
            });
        }""")
        await page.wait_for_timeout(500)

        # 가입금액 선택 (첫 번째: 1,000)
        await page.evaluate("""() => {
            const a = document.getElementById('mainAmount2'); if(a) a.click();
        }""")
        await page.wait_for_timeout(200)
        await page.evaluate("""() => {
            const ul = document.getElementById('selectAmount');
            if (!ul) return;
            const first = ul.querySelector('li a'); if (first) first.click();
        }""")
        await page.wait_for_timeout(300)

        # 계산 버튼 클릭 (초기 API 호출)
        print("=== 초기 계산 버튼 클릭 ===")
        await page.evaluate("""() => {
            const btn = document.getElementById('calculateResult'); if (btn) btn.click();
        }""")
        await page.wait_for_timeout(5000)

        print(f"\n초기 캡처: {len(captured_requests)}개 요청, {len(captured_responses)}개 응답")

        # 초기 응답에서 플랜 ID 수집
        plan_ids = []
        for resp in captured_responses:
            body = resp.get("body", {})
            if isinstance(body, dict) and "results" in body:
                results = body["results"]
                if isinstance(results, list):
                    plan_ids.extend(results)
                    print(f"플랜 IDs: {results}")

        print(f"\n수집된 플랜 IDs: {plan_ids}")

        # 계산 결과 영역에서 insuranceTerm/paymentTerm 옵션 확인
        print("\n=== 계산 결과 영역 탐색 ===")
        result_section = await page.evaluate("""() => {
            const ids = ['calculationResultContent', 'calculationResultContentPok', 'premiumResult',
                         'premiumCalcResult', 'resultArea', 'calcResult'];
            const result = {};
            for (const id of ids) {
                const el = document.getElementById(id);
                if (!el) continue;
                const style = window.getComputedStyle(el);
                result[id] = {
                    display: style.display,
                    height: el.getBoundingClientRect().height,
                    innerHTML: el.innerHTML.substring(0, 300)
                };
            }
            // 새로 생긴 select/list 확인
            result['insuranceTerms_after'] = (() => {
                const ul = document.getElementById('insuranceTerms');
                if (!ul) return null;
                return Array.from(ul.querySelectorAll('li a'))
                    .map(a => ({text: a.textContent.trim(), index: a.getAttribute('index')}))
                    .filter(o => o.text);
            })();
            result['paymentTerms_after'] = (() => {
                const ul = document.getElementById('paymentTerms');
                if (!ul) return null;
                return Array.from(ul.querySelectorAll('li a'))
                    .map(a => ({text: a.textContent.trim(), index: a.getAttribute('index')}))
                    .filter(o => o.text);
            })();
            return result;
        }""")
        print(json.dumps(result_section, ensure_ascii=False, indent=2))

        # 결과 페이지에서 선택 가능한 보험기간/납입기간 찾기
        print("\n=== 결과 페이지 전체에서 새로운 옵션 탐색 ===")
        new_elements = await page.evaluate("""() => {
            const result = {
                visibleSelects: [],
                visibleLists: [],
                newButtons: []
            };
            // display:block인 모든 UL 탐색
            document.querySelectorAll('ul.panel, ul[id*="Term"], ul[id*="term"]').forEach(ul => {
                const items = Array.from(ul.querySelectorAll('li a'))
                    .map(a => a.textContent.trim()).filter(t => t);
                if (items.length > 0) {
                    const style = window.getComputedStyle(ul);
                    result.visibleLists.push({
                        id: ul.id,
                        class: (ul.className || '').substring(0, 40),
                        display: style.display,
                        items: items
                    });
                }
            });
            // 새로 생긴 버튼
            document.querySelectorAll('button:not([style*="display: none"])').forEach(btn => {
                const text = btn.textContent.trim();
                const rect = btn.getBoundingClientRect();
                if (text && rect.height > 0 && rect.width > 0) {
                    result.newButtons.push({id: btn.id, text: text.substring(0, 30), y: Math.round(rect.y)});
                }
            });
            return result;
        }""")
        print(json.dumps(new_elements, ensure_ascii=False, indent=2))

        # API로 직접 isReCal 호출 시도 (플랜 ID 이용)
        print("\n=== isReCal 직접 API 호출 시도 ===")
        if plan_ids:
            for plan_id in plan_ids[:2]:
                # 플랜 상세 정보 조회
                detail = await page.evaluate(f"""async () => {{
                    try {{
                        const res = await fetch('/api/insuranceplan/insuranceplans/{plan_id}');
                        return await res.json();
                    }} catch(e) {{ return {{error: e.message}}; }}
                }}""")
                print(f"\n플랜 {plan_id} 상세:")
                print(json.dumps(detail, ensure_ascii=False, indent=2)[:800])

        # isReCal payload 구성 테스트
        print("\n=== isReCal API 테스트 ===")
        # 갱신형 건강보험의 파라미터 패턴 시도
        test_payloads = [
            # 10년 만기, 전기납, 1000만원
            {
                "productCode": PRODUCT_CODE,
                "birthday": "19860101",
                "genderCode": "1",
                "isVariable": "false",
                "isAnnuity": "false",
                "pcOnline": "true",
                "isReCal": "true",
                "entryAmount": 1000000,
                "paymentMethod": "3",
                "insuranceTerm": "10",
                "insuranceTermType": "1",
                "paymentTerm": "10",
                "paymentTermType": "1",
                "annuityStartAge": None,
                "annuityGuaranteeTerm": None,
                "prmumCalMthdTpCd": "1",
                "prodCrncCd": "410",
                "planName": "든든"
            },
            # 20년 만기, 20년납
            {
                "productCode": PRODUCT_CODE,
                "birthday": "19860101",
                "genderCode": "1",
                "isVariable": "false",
                "isAnnuity": "false",
                "pcOnline": "true",
                "isReCal": "true",
                "entryAmount": 1000000,
                "paymentMethod": "3",
                "insuranceTerm": "20",
                "insuranceTermType": "1",
                "paymentTerm": "20",
                "paymentTermType": "1",
                "annuityStartAge": None,
                "annuityGuaranteeTerm": None,
                "prmumCalMthdTpCd": "1",
                "prodCrncCd": "410",
                "planName": "든든"
            },
        ]

        for i, payload in enumerate(test_payloads):
            print(f"\nisReCal 테스트 {i+1}:")
            result = await page.evaluate("""async (payload) => {
                try {
                    const res = await fetch('/api/insuranceplan/premium-calculate', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify(payload)
                    });
                    const text = await res.text();
                    return text.substring(0, 500);
                } catch(e) { return 'error: ' + e.message; }
            }""", payload)
            print(f"결과: {result}")
            await page.wait_for_timeout(1000)

        print("\n10초 대기...")
        await page.wait_for_timeout(10000)
        await browser.close()

    result = {
        "captured_requests": captured_requests,
        "captured_responses": captured_responses,
        "plan_ids": plan_ids,
        "result_section": result_section,
        "new_elements": new_elements,
    }
    with open("captured_yt01.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"\n저장 완료 → captured_yt01.json")


asyncio.run(main())
