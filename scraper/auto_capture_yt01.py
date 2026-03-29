"""
KB 딱좋은 e-건강보험 무배당(갱신형)(간편심사형 355) API 파라미터 자동 캡처
- Playwright로 페이지 자동 탐색
- 계산기 폼 요소 파악 후 다양한 옵션 조합으로 계산 버튼 클릭
- 캡처된 payload 출력 및 저장
"""

import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
CAPTURE_URL = "premium-calculate"

captured = []

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        async def handle_request(request):
            if CAPTURE_URL in request.url and request.method == "POST":
                try:
                    body = request.post_data_json
                except:
                    body = request.post_data
                captured.append({
                    "url": request.url,
                    "payload": body
                })
                print(f"\n[캡처 {len(captured)}] payload:")
                print(json.dumps(body, ensure_ascii=False, indent=2))

        page.on("request", handle_request)

        print(f"페이지 로드 중: {TARGET_URL}")
        await page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
        print("페이지 로드 완료")

        # 페이지 소스에서 embedded JS 변수 추출
        print("\n=== 페이지 내 보험료 계산 관련 JS 변수 탐색 ===")

        # 계산기 관련 DOM 요소 확인
        html_content = await page.content()

        # premium-calculate 또는 productCode 포함 구간 출력
        lines = html_content.split('\n')
        for i, line in enumerate(lines):
            if any(kw in line for kw in ['productCode', 'premium', 'insuranceTerm', 'entryAmount',
                                          'prmumCal', 'paymentTerm', 'genderCode', 'birthday',
                                          'prodCrnc', '355', 'planType', 'planCd']):
                start = max(0, i-1)
                end = min(len(lines), i+3)
                for j in range(start, end):
                    print(f"  L{j+1}: {lines[j].strip()[:200]}")
                print()

        # 계산기 섹션 찾기
        print("\n=== 보험료 계산기 입력 폼 요소 ===")

        # 라디오, 셀렉트, 인풋 요소 목록 추출
        form_elements = await page.evaluate("""() => {
            const result = {
                selects: [],
                radios: [],
                inputs: [],
                buttons: []
            };

            // select 요소
            document.querySelectorAll('select').forEach(el => {
                const options = Array.from(el.options).map(o => ({value: o.value, text: o.text.trim()}));
                result.selects.push({
                    id: el.id, name: el.name, className: el.className.substring(0,50),
                    options: options
                });
            });

            // radio 요소
            document.querySelectorAll('input[type="radio"]').forEach(el => {
                result.radios.push({
                    id: el.id, name: el.name, value: el.value,
                    label: el.closest('label') ? el.closest('label').textContent.trim().substring(0,50) : '',
                    checked: el.checked
                });
            });

            // text/number input
            document.querySelectorAll('input[type="text"], input[type="number"]').forEach(el => {
                result.inputs.push({
                    id: el.id, name: el.name, value: el.value,
                    placeholder: el.placeholder, className: el.className.substring(0,50)
                });
            });

            // button/submit
            document.querySelectorAll('button, input[type="button"], input[type="submit"], a.btn').forEach(el => {
                const text = el.textContent ? el.textContent.trim() : el.value;
                if (text && text.length < 30) {
                    result.buttons.push({tag: el.tagName, text: text, id: el.id, className: el.className.substring(0,50)});
                }
            });

            return result;
        }""")

        print(json.dumps(form_elements, ensure_ascii=False, indent=2))

        # JS 전역 변수에서 파라미터 추출 시도
        print("\n=== 전역 JS 변수 탐색 ===")
        js_vars = await page.evaluate("""() => {
            const vars = {};
            const keys = ['productCode', 'prodCode', 'PRODUCT_CODE', 'planList', 'termList',
                          'insuranceTermList', 'paymentTermList', 'entryAmountList'];
            for (const k of keys) {
                if (window[k] !== undefined) vars[k] = window[k];
            }
            return vars;
        }""")
        print(json.dumps(js_vars, ensure_ascii=False, indent=2))

        # 계산 버튼 클릭 시도
        print("\n=== 계산 버튼 클릭 시도 ===")

        # 계산 버튼 후보 찾기
        calc_btn = await page.query_selector_all("button:has-text('계산'), a:has-text('계산'), button:has-text('조회')")
        print(f"계산 버튼 후보: {len(calc_btn)}개")

        if calc_btn:
            for btn in calc_btn[:3]:
                txt = await btn.text_content()
                print(f"  버튼: '{txt.strip()}'")

            # 첫 번째 계산 버튼 클릭
            try:
                await calc_btn[0].click()
                await page.wait_for_timeout(3000)
                print("첫 번째 클릭 완료")
            except Exception as e:
                print(f"클릭 오류: {e}")

        await page.wait_for_timeout(5000)
        await browser.close()

    print(f"\n=== 총 {len(captured)}개 요청 캡처 ===")

    out_path = "captured_yt01.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(captured, f, ensure_ascii=False, indent=2)
    print(f"저장 완료 → {out_path}")

asyncio.run(main())
