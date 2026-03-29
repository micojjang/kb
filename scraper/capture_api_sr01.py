"""
KB 착한정기보험II 무배당 (ON_PD_SR_01) API 파라미터 캡처
- 브라우저가 열리면 보험료 계산기에서 여러 옵션 조합 클릭
- 보험기간 / 납입기간 / 가입금액 다르게 해서 각각 계산 버튼 눌러보기
- 캡처된 payload → captured_sr01.json 저장
"""

import json
import asyncio
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_SR_01&productType=5"
CAPTURE_URL = "premium-calculate"

captured = []

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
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

        await page.goto(TARGET_URL, wait_until="networkidle")
        print("=" * 60)
        print("페이지 열림. 보험료 계산기에서 아래 조합 클릭해주세요:")
        print("  - 보험기간 각 옵션마다 계산")
        print("  - 납입기간 각 옵션마다 계산")
        print("  - 가입금액 몇 가지 바꿔서 계산")
        print("  - 성별 남/여 각각 계산")
        print("완료 후 Ctrl+C 눌러주세요.")
        print("=" * 60)

        try:
            await page.wait_for_timeout(300000)  # 5분 대기
        except:
            pass

        await browser.close()

    with open("captured_sr01.json", "w", encoding="utf-8") as f:
        json.dump(captured, f, ensure_ascii=False, indent=2)
    print(f"\n총 {len(captured)}개 요청 캡처 → captured_sr01.json")

asyncio.run(main())
