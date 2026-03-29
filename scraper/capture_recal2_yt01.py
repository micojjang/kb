"""
KB 딱좋은 e-건강보험(갱신형)(355) isReCal 헤더 캡처 및 결과 UI 탐색
- 계산 버튼 클릭 후 결과 UI에서 보험기간/납입기간 변경
- isReCal API의 실제 헤더 캡처
"""

import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
CAPTURE_URL = "premium-calculate"

all_requests = []


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, slow_mo=300)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900}
        )
        page = await context.new_page()

        async def handle_request(request):
            if CAPTURE_URL in request.url and request.method == "POST":
                try:
                    body = request.post_data_json
                except Exception:
                    body = request.post_data
                headers = dict(request.headers)
                all_requests.append({
                    "url": request.url,
                    "payload": body,
                    "headers": headers
                })
                print(f"\n[요청 {len(all_requests)}] headers: {list(headers.keys())}")
                print(json.dumps(body, ensure_ascii=False, indent=2))

        page.on("request", handle_request)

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

        # 계산 버튼 클릭
        print("=== 초기 계산 버튼 클릭 ===")
        await page.evaluate("() => { const btn = document.getElementById('calculateResult'); if(btn) btn.click(); }")
        await page.wait_for_timeout(8000)

        # 페이지 전체 변화 확인
        print("\n=== 계산 후 페이지 변화 ===")
        page_state = await page.evaluate("""() => {
            const result = {
                url: window.location.href,
                modalState: {},
                visibleSections: [],
                scrollHeight: document.documentElement.scrollHeight
            };

            // 모달/섹션 상태
            const checkIds = [
                'premiumCalculatorPop', 'popup_premiumCalculator', 'calculationResultContent',
                'calculationResultContentPok', 'premiumResult', 'calcResult',
                'reCalculateButton', 'buttonCalculationForOnlineHealth', 'buttonCalculationForOnlinProductType'
            ];
            for (const id of checkIds) {
                const el = document.getElementById(id);
                if (!el) continue;
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                result.modalState[id] = {
                    display: style.display,
                    visibility: style.visibility,
                    height: Math.round(rect.height),
                    y: Math.round(rect.y),
                    text: el.textContent.substring(0, 100).trim()
                };
            }

            // display:block으로 바뀐 section/div 찾기
            document.querySelectorAll('section, div.result, div.calc, div.premium').forEach(el => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                if (style.display !== 'none' && rect.height > 100) {
                    const id = el.id || el.className.substring(0, 40);
                    result.visibleSections.push({
                        id: id,
                        height: Math.round(rect.height),
                        y: Math.round(rect.y),
                        textPreview: el.textContent.substring(0, 80).trim()
                    });
                }
            });

            return result;
        }""")
        print(f"URL: {page_state['url']}")
        print(f"scrollHeight: {page_state['scrollHeight']}")
        print(f"\n모달/버튼 상태:")
        print(json.dumps(page_state['modalState'], ensure_ascii=False, indent=2))

        # 스크롤하면서 결과 찾기
        print("\n=== 스크롤하면서 결과 섹션 탐색 ===")
        for scroll_y in range(0, page_state['scrollHeight'], 500):
            await page.evaluate(f"window.scrollTo(0, {scroll_y})")
            await page.wait_for_timeout(100)

        # 전체 페이지 스크린샷 (디버깅용)
        await page.screenshot(path="debug_yt01.png", full_page=False)
        print("스크린샷 저장 → debug_yt01.png")

        # 결과 URL 변경 여부 (SPA로 페이지 이동했을 수도 있음)
        current_url = page.url
        print(f"\n현재 URL: {current_url}")

        # 결과 섹션 직접 찾기
        result_html = await page.evaluate("""() => {
            // 보험료가 표시된 영역 찾기
            const premiumElements = [];
            document.querySelectorAll('[class*="premium"], [class*="Premium"], [class*="result"], [id*="result"], [id*="Result"]').forEach(el => {
                const style = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                if (rect.height > 0) {
                    premiumElements.push({
                        tag: el.tagName,
                        id: el.id,
                        class: el.className.substring(0, 60),
                        display: style.display,
                        height: Math.round(rect.height),
                        y: Math.round(rect.y),
                        text: el.textContent.substring(0, 150).trim()
                    });
                }
            });
            return premiumElements.slice(0, 20);
        }""")
        print("\n보험료 관련 visible 요소:")
        print(json.dumps(result_html, ensure_ascii=False, indent=2))

        # 결과 보험기간/납입기간 변경 버튼 탐색 (결과 화면의 재계산)
        recal_elements = await page.evaluate("""() => {
            const result = {
                insuranceTermListAfterCalc: [],
                paymentTermListAfterCalc: [],
                visibleButtons: []
            };

            // 모든 ul에서 보험기간/납입기간 관련 찾기
            document.querySelectorAll('ul').forEach(ul => {
                const items = Array.from(ul.querySelectorAll('li a')).map(a => a.textContent.trim()).filter(t => t);
                if (items.some(t => t.includes('년') || t.includes('전기납'))) {
                    const rect = ul.getBoundingClientRect();
                    result.insuranceTermListAfterCalc.push({
                        id: ul.id,
                        class: (ul.className || '').substring(0, 40),
                        height: Math.round(rect.height),
                        y: Math.round(rect.y),
                        items: items
                    });
                }
            });

            // 보험기간/납입기간 관련 select
            document.querySelectorAll('select').forEach(sel => {
                const opts = Array.from(sel.options).map(o => o.text.trim()).filter(t => t);
                if (opts.some(t => t.includes('년') || t.includes('납'))) {
                    const rect = sel.getBoundingClientRect();
                    result.paymentTermListAfterCalc.push({id: sel.id, opts, height: Math.round(rect.height), y: Math.round(rect.y)});
                }
            });

            // visible 버튼들
            document.querySelectorAll('button').forEach(btn => {
                const rect = btn.getBoundingClientRect();
                const text = btn.textContent.trim();
                if (rect.height > 0 && text && text.length < 20) {
                    result.visibleButtons.push({id: btn.id, text, y: Math.round(rect.y)});
                }
            });

            return result;
        }""")
        print("\n결과 화면 보험기간/납입기간 요소:")
        print(json.dumps(recal_elements, ensure_ascii=False, indent=2))

        # 헤더 캡처 (초기 호출의 헤더)
        if all_requests:
            print(f"\n=== 초기 요청 헤더 ===")
            first_req = all_requests[0]
            print(json.dumps(first_req.get('headers', {}), ensure_ascii=False, indent=2))

        print(f"\n총 {len(all_requests)}개 요청 캡처됨")
        print("\n30초 대기 (브라우저에서 직접 확인)...")
        await page.wait_for_timeout(30000)
        await browser.close()

    with open("captured_yt01.json", "w", encoding="utf-8") as f:
        json.dump({
            "all_requests": all_requests,
            "page_state": page_state,
            "recal_elements": recal_elements,
        }, f, ensure_ascii=False, indent=2)
    print(f"\n저장 완료 → captured_yt01.json")


asyncio.run(main())
