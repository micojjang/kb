"""
KB 딱좋은 e-건강보험(갱신형)(355) 계산기 폼 자동 조작
- JS 직접 클릭으로 visibility 제한 우회
- API payload 캡처 (productCode, paymentTerm 옵션 등)
"""

import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
CAPTURE_URL = "premium-calculate"

captured = []


async def js_click(page, selector):
    """JS로 직접 클릭 (visibility 무시)"""
    return await page.evaluate(f"""() => {{
        const el = document.querySelector('{selector}');
        if (el) {{ el.click(); return true; }}
        return false;
    }}""")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, slow_mo=200)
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
                captured.append({"url": request.url, "payload": body})
                print(f"\n[API 캡처 {len(captured)}]")
                print(json.dumps(body, ensure_ascii=False, indent=2))

        page.on("request", handle_request)

        print("페이지 로드 중...")
        await page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
        print("페이지 로드 완료\n")

        # 가입금액 옵션 수집
        amount_opts = await page.evaluate("""() => {
            const ul = document.getElementById('selectAmount');
            if (!ul) return [];
            return Array.from(ul.querySelectorAll('li a'))
                .map(a => ({text: a.textContent.trim(), index: a.getAttribute('index')}))
                .filter(o => o.text);
        }""")
        print(f"가입금액 옵션: {amount_opts}")

        # 보험기간 옵션 수집
        ins_opts = await page.evaluate("""() => {
            const ul = document.getElementById('insuranceTerms');
            if (!ul) return [];
            return Array.from(ul.querySelectorAll('li a'))
                .map(a => ({text: a.textContent.trim(), index: a.getAttribute('index')}))
                .filter(o => o.text);
        }""")
        print(f"보험기간 옵션: {ins_opts}")

        # 계산기 섹션 부모 요소들 확인
        section_info = await page.evaluate("""() => {
            const el = document.getElementById('selectInsuranceTerm');
            if (!el) return {found: false};
            const results = [];
            let cur = el;
            for (let i = 0; i < 8; i++) {
                if (!cur) break;
                const style = window.getComputedStyle(cur);
                const rect = cur.getBoundingClientRect();
                results.push({
                    tag: cur.tagName,
                    id: cur.id,
                    class: (cur.className || '').substring(0, 60),
                    display: style.display,
                    visibility: style.visibility,
                    height: Math.round(rect.height),
                    y: Math.round(rect.y)
                });
                cur = cur.parentElement;
            }
            return results;
        }""")
        print(f"\n#selectInsuranceTerm 부모 체인:")
        print(json.dumps(section_info, ensure_ascii=False, indent=2))

        # 보험기간 섹션이 숨겨진 경우 강제로 표시
        await page.evaluate("""() => {
            // 계산기 관련 모든 부모 요소를 visible로 만들기
            const el = document.getElementById('insuranceTermsWrap');
            if (!el) return;
            let cur = el;
            for (let i = 0; i < 10; i++) {
                if (!cur || cur.tagName === 'BODY') break;
                const style = window.getComputedStyle(cur);
                if (style.display === 'none') {
                    cur.style.display = 'block';
                    console.log('강제 display:block - ' + (cur.id || cur.className));
                }
                cur = cur.parentElement;
            }
        }""")

        # 생년월일 입력
        print("\n생년월일 입력 (19860101)...")
        await page.evaluate("""() => {
            const inputs = document.querySelectorAll('#birthday, input[placeholder*="생년월일"]');
            inputs.forEach(el => {
                el.value = '19860101';
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));
            });
        }""")

        # 성별 선택 (남자)
        print("성별 선택 (남자)...")
        await page.evaluate("""() => {
            const radios = document.querySelectorAll('input[name="genderCode"]');
            for (const r of radios) {
                if (r.value === '1') {
                    r.checked = true;
                    r.click();
                    r.dispatchEvent(new Event('change', {bubbles: true}));
                }
            }
        }""")
        await page.wait_for_timeout(500)

        # 보험기간별 납입기간 옵션 수집
        payment_by_term = {}

        for term_text, term_index in [("10년 만기", "0"), ("20년 만기", "1"), ("30년 만기", "2")]:
            print(f"\n=== {term_text} 납입기간 수집 ===")

            # 보험기간 드롭다운 열기 (JS 클릭)
            await page.evaluate("""() => {
                const a = document.getElementById('selectInsuranceTerm');
                if (a) a.click();
            }""")
            await page.wait_for_timeout(300)

            # 해당 보험기간 옵션 클릭
            clicked = await page.evaluate(f"""() => {{
                const ul = document.getElementById('insuranceTerms');
                if (!ul) return false;
                const items = ul.querySelectorAll('li a');
                for (const a of items) {{
                    if (a.getAttribute('index') === '{term_index}') {{
                        a.click();
                        return a.textContent.trim();
                    }}
                }}
                return false;
            }}""")
            print(f"  클릭: {clicked}")
            await page.wait_for_timeout(1500)

            # 납입기간 옵션 수집
            pay_opts = await page.evaluate("""() => {
                const ul = document.getElementById('paymentTerms');
                if (!ul) return [];
                return Array.from(ul.querySelectorAll('li a'))
                    .map(a => ({text: a.textContent.trim(), index: a.getAttribute('index')}))
                    .filter(o => o.text);
            }""")
            print(f"  납입기간 옵션: {pay_opts}")
            payment_by_term[term_text] = pay_opts

            if not pay_opts:
                # 드롭다운 열어서 확인
                await page.evaluate("""() => {
                    const a = document.getElementById('selectPaymentTerm');
                    if (a) a.click();
                }""")
                await page.wait_for_timeout(500)
                pay_opts2 = await page.evaluate("""() => {
                    const ul = document.getElementById('paymentTerms');
                    if (!ul) return [];
                    return Array.from(ul.querySelectorAll('li a'))
                        .map(a => ({text: a.textContent.trim(), index: a.getAttribute('index')}))
                        .filter(o => o.text);
                }""")
                print(f"  납입기간 옵션 (드롭다운 열고): {pay_opts2}")
                payment_by_term[term_text] = pay_opts2

        # 이제 실제 계산 실행 (API payload 캡처용)
        print("\n=== 실제 계산 실행 (API 캡처) ===")

        # 10년 만기 다시 선택
        await page.evaluate("""() => {
            const a = document.getElementById('selectInsuranceTerm'); if(a) a.click();
        }""")
        await page.wait_for_timeout(200)
        await page.evaluate("""() => {
            const ul = document.getElementById('insuranceTerms');
            if (!ul) return;
            const first = ul.querySelector('li a[index="0"]');
            if (first) first.click();
        }""")
        await page.wait_for_timeout(1000)

        # 납입기간 선택 (첫 번째)
        await page.evaluate("""() => {
            const a = document.getElementById('selectPaymentTerm'); if(a) a.click();
        }""")
        await page.wait_for_timeout(200)
        pay_selected = await page.evaluate("""() => {
            const ul = document.getElementById('paymentTerms');
            if (!ul) return false;
            const items = ul.querySelectorAll('li a');
            for (const a of items) {
                if (a.textContent.trim()) { a.click(); return a.textContent.trim(); }
            }
            return false;
        }""")
        print(f"납입기간 선택: {pay_selected}")
        await page.wait_for_timeout(500)

        # 가입금액 선택 (첫 번째)
        await page.evaluate("""() => {
            const a = document.getElementById('mainAmount2'); if(a) a.click();
        }""")
        await page.wait_for_timeout(200)
        amt_selected = await page.evaluate("""() => {
            const ul = document.getElementById('selectAmount');
            if (!ul) return false;
            const first = ul.querySelector('li a');
            if (first) { first.click(); return first.textContent.trim(); }
            return false;
        }""")
        print(f"가입금액 선택: {amt_selected}")
        await page.wait_for_timeout(500)

        # mainAmount 입력형 처리
        await page.evaluate("""() => {
            const el = document.getElementById('mainAmount');
            if (el && !el.value) {
                el.value = '200';
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
            }
        }""")

        # 계산 버튼 클릭
        print("계산 버튼 클릭...")
        await page.evaluate("""() => {
            const btn = document.getElementById('calculateResult');
            if (btn) btn.click();
        }""")
        await page.wait_for_timeout(5000)

        print(f"\n총 {len(captured)}개 API 캡처됨")

        # productCode 등 JS 상태 확인
        js_state = await page.evaluate("""() => {
            try {
                const result = {};
                if (window.view && window.view.current) result.viewCurrent = window.view.current;
                // 전역 변수에서 productCode 찾기
                for (const key of Object.keys(window)) {
                    if (typeof window[key] === 'object' && window[key] !== null) {
                        if ('productCode' in (window[key] || {})) {
                            result[key + '.productCode'] = window[key].productCode;
                        }
                    }
                }
                return result;
            } catch(e) { return {error: e.message}; }
        }""")
        print(f"\nJS 상태: {json.dumps(js_state, ensure_ascii=False, indent=2)[:500]}")

        print("\n5초 대기...")
        await page.wait_for_timeout(5000)
        await browser.close()

    result = {
        "captured_api_calls": captured,
        "amount_opts": amount_opts,
        "ins_opts": ins_opts,
        "payment_by_term": payment_by_term,
        "section_info": section_info,
    }
    with open("captured_yt01.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"\n저장 완료 → captured_yt01.json (API 캡처: {len(captured)}개)")


asyncio.run(main())
