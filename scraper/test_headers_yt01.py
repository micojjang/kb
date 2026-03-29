"""
WAF 우회 테스트: 사이트 버튼 클릭 시 실제 헤더 캡처 후 isReCal 재시도
"""
import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
PRODUCT_CODE = "331600104"

captured_headers = {}
captured_init_responses = []


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await ctx.new_page()

        # 요청 헤더 캡처
        async def route_handler(route, request):
            if "premium-calculate" in request.url and request.method == "POST":
                captured_headers.update(dict(request.headers))
                resp = await route.fetch()
                text = await resp.text()
                captured_init_responses.append({"payload": request.post_data, "response": text})
                await route.fulfill(response=resp)
            else:
                await route.continue_()

        await page.route("**/*premium-calculate*", route_handler)

        print("페이지 로드 중...")
        await page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)

        # WAF 차단 확인
        blocked = await page.evaluate("() => document.body.innerText.includes('Web firewall')")
        if blocked:
            print("WAF 차단 중! 종료.")
            await browser.close()
            return

        print("페이지 로드 완료. WAF 차단 없음.")
        print(f"페이지 제목: {await page.title()}")

        # 생년월일 + 성별 + 계산 버튼 클릭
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
        await asyncio.sleep(0.5)
        await page.evaluate("() => { const btn = document.getElementById('calculateResult'); if(btn) btn.click(); }")
        await asyncio.sleep(5)

        print(f"\n캡처된 헤더: {list(captured_headers.keys())}")
        print(f"캡처된 초기 응답: {len(captured_init_responses)}개")
        for r in captured_init_responses:
            print(f"  payload: {r['payload'][:100]}")
            print(f"  response: {r['response'][:200]}")

        if not captured_headers:
            print("헤더 캡처 실패!")
            await browser.close()
            return

        # isReCal 테스트 (캡처된 헤더 사용)
        print("\n=== isReCal 테스트 (캡처 헤더 사용) ===")
        isrecal_payload = {
            "productCode": PRODUCT_CODE,
            "birthday": "19860101",
            "genderCode": "1",
            "isVariable": False,
            "isAnnuity": False,
            "pcOnline": True,
            "keywords": [],
            "prmumCalMthdTpCd": "1",
            "prodCrncCd": "410",
            "grade": "",
            "planName": "든든",
            "isReCal": "true",
            "entryAmount": 10000000,
            "paymentMethod": "3",
            "insuranceTerm": "10",
            "insuranceTermType": "1",
            "paymentTerm": "10",
            "paymentTermType": "1",
            "annuityStartAge": None,
            "annuityGuaranteeTerm": None,
        }

        # fetch with captured headers
        result = await page.evaluate("""async ({url, payload, headers}) => {
            try {
                const res = await fetch(url, {
                    method: 'POST',
                    headers: headers,
                    body: JSON.stringify(payload)
                });
                return await res.text();
            } catch(e) { return 'ERROR:' + e.message; }
        }""", {
            "url": "https://www.kblife.co.kr/api/insuranceplan/premium-calculate",
            "payload": isrecal_payload,
            "headers": captured_headers
        })

        print(f"isReCal 결과: {result[:500]}")

        # 성공 시 plan detail 조회
        if result and not result.startswith("ERROR:") and "<html" not in result.lower():
            try:
                data = json.loads(result)
                plan_ids = data.get("results", [])
                print(f"isReCal 성공! plan IDs: {plan_ids}")
                for pid in plan_ids:
                    detail_text = await page.evaluate(f"""async () => {{
                        const res = await fetch('https://www.kblife.co.kr/api/insuranceplan/insuranceplans/{pid}');
                        return await res.text();
                    }}""")
                    detail = json.loads(detail_text)
                    print(f"  플랜 {pid}: premium={detail.get('premium')}, insuranceTerm={detail.get('insuranceTerm')}, paymentTerm={detail.get('paymentTerm')}")
            except Exception as e:
                print(f"파싱 오류: {e}")

        # 다양한 isReCal 조합 테스트
        print("\n=== 다양한 보험기간 테스트 ===")
        for ins_term in ["10", "20", "30"]:
            payload = {**isrecal_payload, "insuranceTerm": ins_term, "paymentTerm": ins_term}
            res = await page.evaluate("""async ({url, payload, headers}) => {
                const r = await fetch(url, {method: 'POST', headers: headers, body: JSON.stringify(payload)});
                return await r.text();
            }""", {
                "url": "https://www.kblife.co.kr/api/insuranceplan/premium-calculate",
                "payload": payload,
                "headers": captured_headers
            })
            print(f"  {ins_term}년 만기/납: {res[:200]}")
            await asyncio.sleep(2)

        await browser.close()

    # 결과 저장
    with open("test_headers_result.json", "w", encoding="utf-8") as f:
        json.dump({
            "headers": captured_headers,
            "init_responses": captured_init_responses,
        }, f, ensure_ascii=False, indent=2)
    print("\n저장 완료 → test_headers_result.json")


asyncio.run(main())
