"""
초기 API 호출 후 플랜 상세에서 premium 확인 + UI isReCal 트리거 시도
"""
import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
PRODUCT_CODE = "331600104"

all_requests = []
all_responses = []


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, slow_mo=200)
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900}
        )
        page = await ctx.new_page()

        # 모든 요청/응답 캡처
        async def handle_req(request):
            if "premium-calculate" in request.url or "insuranceplans" in request.url:
                try:
                    body = request.post_data_json or {}
                except Exception:
                    body = {}
                all_requests.append({
                    "url": request.url, "method": request.method,
                    "payload": body, "headers": dict(request.headers)
                })

        async def handle_resp(response):
            if "premium-calculate" in response.url or "insuranceplans" in response.url:
                try:
                    body = await response.json()
                    all_responses.append({"url": response.url, "body": body})
                except Exception:
                    pass

        page.on("request", handle_req)
        page.on("response", handle_resp)

        print("페이지 로드 중...")
        await page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
        title = await page.title()
        print(f"제목: {title}\n")

        # 생년월일 + 성별 입력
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

        # 계산 버튼 클릭
        print("계산 버튼 클릭...")
        await page.evaluate("() => { const btn = document.getElementById('calculateResult'); if(btn) btn.click(); }")
        await asyncio.sleep(6)

        print(f"\n캡처된 요청: {len(all_requests)}개, 응답: {len(all_responses)}개")

        # 결과 영역 스크린샷
        await page.screenshot(path="after_calc.png")
        print("스크린샷 → after_calc.png")

        # 결과 영역 DOM 상태
        dom_state = await page.evaluate("""() => {
            // 모든 visible 요소 (height > 0)
            const visible = [];
            document.querySelectorAll('*').forEach(el => {
                const rect = el.getBoundingClientRect();
                if (rect.height > 50 && rect.width > 100) {
                    const id = el.id;
                    const cls = (el.className || '').substring(0, 50);
                    if (id && (id.includes('result') || id.includes('Result') || id.includes('calc') || id.includes('premium') || id.includes('plan'))) {
                        visible.push({id, cls, height: Math.round(rect.height), y: Math.round(rect.y)});
                    }
                }
            });
            return visible;
        }""")
        print(f"\n결과 관련 visible 요소: {json.dumps(dom_state, ensure_ascii=False)}")

        # 응답에서 플랜 ID 추출 및 상세 조회
        plan_ids = []
        for resp in all_responses:
            body = resp.get("body", {})
            if isinstance(body, dict) and "results" in body:
                plan_ids.extend(body["results"])

        print(f"\n플랜 IDs: {plan_ids}")

        for pid in plan_ids:
            detail = await page.evaluate(f"""async () => {{
                const res = await fetch('/api/insuranceplan/insuranceplans/{pid}');
                return await res.json();
            }}""")
            print(f"\n플랜 {pid} 전체 상세:")
            print(json.dumps(detail, ensure_ascii=False, indent=2))

        # 결과 UI에서 보험기간 변경 시도 (isReCal 트리거)
        print("\n=== 결과 UI에서 보험기간 변경 시도 ===")
        await asyncio.sleep(2)

        # 결과 화면의 보험기간 관련 모든 클릭 가능 요소 찾기
        clickable = await page.evaluate("""() => {
            const result = [];
            // 모든 a, button 중 보험기간/납입기간/만기 포함
            document.querySelectorAll('a, button, li').forEach(el => {
                const text = (el.textContent || '').trim();
                const rect = el.getBoundingClientRect();
                if ((text.includes('년') || text.includes('납') || text.includes('만기')) &&
                    rect.height > 0 && text.length < 20) {
                    result.push({
                        tag: el.tagName, text, id: el.id,
                        class: (el.className || '').substring(0, 40),
                        y: Math.round(rect.y), height: Math.round(rect.height)
                    });
                }
            });
            return result;
        }""")
        print(f"보험기간 관련 클릭 요소: {json.dumps(clickable, ensure_ascii=False, indent=2)}")

        # 결과 영역 HTML 일부 확인
        result_html = await page.evaluate("""() => {
            const sections = document.querySelectorAll('section, div[class*="result"], div[class*="calc"], div[class*="premium"]');
            const out = [];
            sections.forEach(s => {
                const rect = s.getBoundingClientRect();
                if (rect.height > 100) {
                    out.push({
                        tag: s.tagName, id: s.id,
                        class: (s.className || '').substring(0, 60),
                        height: Math.round(rect.height),
                        y: Math.round(rect.y),
                        html: s.innerHTML.substring(0, 300)
                    });
                }
            });
            return out.slice(0, 10);
        }""")
        print(f"\nVisible sections:")
        for sec in result_html:
            print(f"  {sec['tag']}#{sec['id']} .{sec['class']} h={sec['height']} y={sec['y']}")
            print(f"  html: {sec['html'][:150]}")

        print("\n30초 대기 (브라우저 직접 확인)...")
        await asyncio.sleep(30)
        await browser.close()

    print(f"\n전체 요청: {len(all_requests)}개")
    for r in all_requests:
        print(f"  {r['method']} {r['url'][-50:]}: {json.dumps(r['payload'])[:100]}")

asyncio.run(main())
