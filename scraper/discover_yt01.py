"""
KB 딱좋은 e-건강보험(갱신형)(간편심사형 355) 파라미터 자동 발견 스크립트
- 계산기 팝업 열기
- productCode, 납입기간 옵션, 가입금액 옵션 자동 탐색
- API payload 캡처 → discovered_yt01.json 저장
"""

import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_YT_01&productType=5"
CAPTURE_URL = "premium-calculate"

captured = []


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, slow_mo=300)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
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

        # 1. 계산기 팝업 열기 버튼 찾기
        print("=== 계산기 버튼 탐색 ===")
        btn_info = await page.evaluate("""() => {
            const result = [];
            document.querySelectorAll('button, a').forEach(el => {
                const text = (el.textContent || el.innerText || '').trim();
                const id = el.id || '';
                const cls = (el.className || '').substring(0, 80);
                const onclick = (el.getAttribute('onclick') || '').substring(0, 100);
                const href = (el.getAttribute('href') || '').substring(0, 100);
                if (text.includes('계산') || text.includes('보험료') ||
                    id.includes('calc') || id.includes('premium') || id.includes('Calc') ||
                    onclick.includes('calc') || onclick.includes('premium') ||
                    cls.includes('calc') || cls.includes('premium')) {
                    const rect = el.getBoundingClientRect();
                    result.push({
                        tag: el.tagName,
                        text: text.substring(0, 50),
                        id: id,
                        className: cls,
                        onclick: onclick,
                        href: href,
                        visible: rect.width > 0 && rect.height > 0,
                        x: Math.round(rect.x),
                        y: Math.round(rect.y)
                    });
                }
            });
            return result;
        }""")
        print(json.dumps(btn_info, ensure_ascii=False, indent=2))

        # 2. 보험료 계산하기 버튼 클릭 (visible한 것만)
        print("\n=== 보험료 계산하기 버튼 클릭 시도 ===")
        calc_btns = await page.query_selector_all("button, a")
        clicked = False
        for btn in calc_btns:
            try:
                text = (await btn.text_content() or "").strip()
                is_visible = await btn.is_visible()
                if "보험료" in text and "계산" in text and is_visible:
                    print(f"클릭: '{text}'")
                    await btn.click()
                    await page.wait_for_timeout(2000)
                    clicked = True
                    break
            except Exception:
                continue

        if not clicked:
            # 스크롤 내리면서 찾기
            print("스크롤 내리면서 버튼 찾기...")
            for scroll_y in [500, 1000, 1500, 2000, 2500, 3000]:
                await page.evaluate(f"window.scrollTo(0, {scroll_y})")
                await page.wait_for_timeout(500)
                for btn in await page.query_selector_all("button, a"):
                    try:
                        text = (await btn.text_content() or "").strip()
                        is_visible = await btn.is_visible()
                        if ("계산" in text or "보험료" in text) and is_visible and len(text) < 30:
                            print(f"  스크롤 {scroll_y}px → 클릭: '{text}'")
                            await btn.click()
                            await page.wait_for_timeout(2000)
                            clicked = True
                            break
                    except Exception:
                        continue
                if clicked:
                    break

        # 3. 모달이 열렸는지 확인
        print("\n=== 모달/계산기 상태 확인 ===")
        modal_info = await page.evaluate("""() => {
            const modal = document.getElementById('premiumCalculatorPop');
            if (!modal) return {found: false};
            const style = window.getComputedStyle(modal);
            const rect = modal.getBoundingClientRect();
            return {
                found: true,
                display: style.display,
                visibility: style.visibility,
                opacity: style.opacity,
                width: rect.width,
                height: rect.height,
                className: modal.className
            };
        }""")
        print(json.dumps(modal_info, ensure_ascii=False, indent=2))

        # 4. 계산기 내부 폼 구조 파악 (모달 포함 모든 가능한 컨테이너)
        print("\n=== 계산기 폼 구조 파악 ===")
        form_info = await page.evaluate("""() => {
            const selectors = [
                '#premiumCalculatorPop',
                '.premium-calculator',
                '#popup_premiumCalculator',
                '[id*="calculat"]',
                '[class*="calculat"]'
            ];
            const result = {};
            for (const sel of selectors) {
                const el = document.querySelector(sel);
                if (!el) continue;
                const info = {
                    id: el.id,
                    display: window.getComputedStyle(el).display,
                    selects: [],
                    inputs: [],
                    radios: [],
                    lists: []
                };
                el.querySelectorAll('select').forEach(s => {
                    info.selects.push({
                        id: s.id, name: s.name,
                        options: Array.from(s.options).map(o => ({v: o.value, t: o.text.trim()}))
                    });
                });
                el.querySelectorAll('input').forEach(i => {
                    info.inputs.push({id: i.id, name: i.name, type: i.type, value: i.value, placeholder: i.placeholder});
                });
                el.querySelectorAll('input[type="radio"]').forEach(r => {
                    const lbl = r.closest('label');
                    info.radios.push({name: r.name, value: r.value, label: lbl ? lbl.textContent.trim() : '', checked: r.checked});
                });
                el.querySelectorAll('ul[id*="Term"], ul[id*="term"], ul[id*="Amount"], ul[id*="amount"], ul.panel').forEach(ul => {
                    info.lists.push({
                        id: ul.id,
                        items: Array.from(ul.querySelectorAll('li a')).map(a => ({
                            text: a.textContent.trim(),
                            index: a.getAttribute('index'),
                            href: (a.getAttribute('href') || '').substring(0, 50)
                        }))
                    });
                });
                result[sel] = info;
            }
            return result;
        }""")
        print(json.dumps(form_info, ensure_ascii=False, indent=2))

        # 5. 계산기 섹션 내 insuranceTerms 리스트 직접 탐색
        print("\n=== insuranceTerms / paymentTerms / entryAmount 직접 탐색 ===")
        term_info = await page.evaluate("""() => {
            const ids = ['insuranceTerms', 'paymentTerms', 'selectInsuranceTerm', 'selectPaymentTerm',
                         'insuranceTermsWrap', 'paymentTermsWrap'];
            const result = {};
            for (const id of ids) {
                const el = document.getElementById(id);
                if (!el) continue;
                result[id] = {
                    tagName: el.tagName,
                    innerHTML: el.innerHTML.substring(0, 500),
                    display: window.getComputedStyle(el).display
                };
            }
            // entryAmount 관련 요소
            ['entryAmount', 'amount', 'Amount'].forEach(kw => {
                document.querySelectorAll(`[id*="${kw}"], [name*="${kw}"]`).forEach(el => {
                    result[`${el.tagName}#${el.id || el.name}`] = {
                        type: el.type || el.tagName,
                        value: el.value,
                        innerHTML: el.innerHTML ? el.innerHTML.substring(0, 300) : ''
                    };
                });
            });
            return result;
        }""")
        print(json.dumps(term_info, ensure_ascii=False, indent=2))

        # 6. 직접 API 호출로 productCode 탐색 시도
        print("\n=== 직접 API 호출로 productCode 탐색 ===")
        # 후보 productCode 목록으로 시도
        candidates = [
            "317000101", "317000102", "317100101", "317100102",
            "318000101", "318000102", "318100101", "318100102",
            "315500101", "315500102", "316500101", "316500102",
            "319000101", "319000102", "320000101", "320000102",
        ]

        # 먼저 초기 API 호출 (productCode 없이 첫 번째 호출 파악)
        init_result = await page.evaluate("""async () => {
            try {
                const res = await fetch('/api/insuranceplan/premium-calculate', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({
                        productCode: '',
                        birthday: '19800101',
                        genderCode: '1',
                        isVariable: false,
                        isAnnuity: false,
                        pcOnline: true,
                        keywords: [],
                        prmumCalMthdTpCd: '1',
                        prodCrncCd: '410',
                        grade: ''
                    })
                });
                return await res.text();
            } catch(e) {
                return 'error: ' + e.message;
            }
        }""")
        print(f"빈 productCode 호출 결과: {init_result[:200]}")

        # JS 소스에서 productCode 패턴 탐색
        product_codes = await page.evaluate("""() => {
            const scripts = document.querySelectorAll('script:not([src])');
            const codes = new Set();
            const pattern = /productCode['"\\s]*[=:]['"\\s]*(['"])([0-9]{9,12})\\1/g;
            for (const s of scripts) {
                let m;
                while ((m = pattern.exec(s.textContent)) !== null) {
                    codes.add(m[2]);
                }
            }
            // data 속성에서도 탐색
            document.querySelectorAll('[data-product-code], [data-productcode]').forEach(el => {
                const v = el.dataset.productCode || el.dataset.productcode;
                if (v) codes.add(v);
            });
            return Array.from(codes);
        }""")
        print(f"JS에서 발견된 productCode 후보: {product_codes}")

        # linkCd 기반 API 조회
        link_result = await page.evaluate("""async () => {
            try {
                const res = await fetch('/api/insuranceplan/products?linkCd=ON_PD_YT_01', {
                    headers: {'Content-Type': 'application/json'}
                });
                return await res.text();
            } catch(e) {
                return 'error: ' + e.message;
            }
        }""")
        print(f"\nlinkCd API 결과: {link_result[:500]}")

        # 상품 목록 API 시도
        product_list_result = await page.evaluate("""async () => {
            const endpoints = [
                '/api/insuranceplan/products?productType=5&linkCd=ON_PD_YT_01',
                '/api/insuranceplan/productInfo?linkCd=ON_PD_YT_01',
                '/api/insurancePlan/premium-calculate/productCode?linkCd=ON_PD_YT_01',
            ];
            const results = {};
            for (const url of endpoints) {
                try {
                    const res = await fetch(url);
                    const text = await res.text();
                    results[url] = text.substring(0, 300);
                } catch(e) {
                    results[url] = 'error: ' + e.message;
                }
            }
            return results;
        }""")
        print(f"\n상품 API 탐색 결과:")
        print(json.dumps(product_list_result, ensure_ascii=False, indent=2))

        # 7. 계산기 JS 소스 전체에서 YT_01 관련 코드 추출
        print("\n=== 계산기 JS 소스에서 YT_01 관련 코드 추출 ===")
        calc_js = await page.evaluate("""() => {
            const results = [];
            // script 태그 내 productCode 또는 linkCd 관련 코드
            document.querySelectorAll('script:not([src])').forEach((s, i) => {
                const txt = s.textContent;
                if (txt.includes('ON_PD_YT') || txt.includes('productCode') && txt.includes('355')) {
                    // productCode 주변 50자씩 추출
                    const matches = [];
                    let idx = 0;
                    while ((idx = txt.indexOf('productCode', idx)) !== -1) {
                        matches.push(txt.substring(Math.max(0, idx-20), idx+60));
                        idx += 10;
                    }
                    if (matches.length > 0) {
                        results.push({script_idx: i, matches: matches.slice(0, 10)});
                    }
                }
            });
            return results;
        }""")
        print(json.dumps(calc_js, ensure_ascii=False, indent=2))

        print("\n5초 대기 후 종료...")
        await page.wait_for_timeout(5000)
        await browser.close()

    # 결과 저장
    out = {
        "captured_api_calls": captured,
        "btn_info": btn_info,
        "modal_info": modal_info,
        "form_info": form_info,
        "term_info": term_info,
        "product_codes_from_js": product_codes,
        "link_result": link_result[:500],
        "product_list_result": product_list_result,
        "calc_js": calc_js,
    }
    with open("discovered_yt01.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n저장 완료 → discovered_yt01.json (API 캡처: {len(captured)}개)")


asyncio.run(main())
