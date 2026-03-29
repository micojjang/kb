"""
KB라이프 보험료 계산 API 파라미터 캡처
- 각 플랜(표준형, 해약환급금미지급형) 및 보험기간(80, 100) 조합별 요청 파라미터 수집
"""

import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_KC_01&productType=5"
CAPTURE_URL = "premium-calculate"

captured = []

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        # 네트워크 요청 캡처
        async def handle_request(request):
            if CAPTURE_URL in request.url and request.method == "POST":
                try:
                    body = request.post_data_json
                except:
                    body = request.post_data
                captured.append({
                    "url": request.url,
                    "method": request.method,
                    "payload": body
                })
                print(f"\n[캡처됨] {request.url}")
                print(json.dumps(body, ensure_ascii=False, indent=2))

        page.on("request", handle_request)

        await page.goto(TARGET_URL, wait_until="networkidle")
        print("페이지 로드 완료. 보험료 계산기에서 각 옵션 클릭해보세요.")
        print("(표준형/해약환급금미지급형, 보험기간 80/100 조합 모두)")
        print("완료되면 터미널에서 Ctrl+C 눌러주세요.\n")

        # 수동으로 클릭할 수 있게 대기
        await page.wait_for_timeout(120000)  # 2분 대기

        await browser.close()

    # 결과 저장
    with open("captured_requests.json", "w", encoding="utf-8") as f:
        json.dump(captured, f, ensure_ascii=False, indent=2)
    print(f"\n총 {len(captured)}개 요청 캡처됨 → captured_requests.json 저장")

asyncio.run(main())
