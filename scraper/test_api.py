import asyncio
import json
from playwright.async_api import async_playwright

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_KC_01&productType=5"
API_URL = "https://www.kblife.co.kr/api/insuranceplan/premium-calculate"

payload = {
    "productCode": "316100104",
    "birthday": "20010826",
    "genderCode": "1",
    "isVariable": "false",
    "isAnnuity": "false",
    "pcOnline": "true",
    "isReCal": "true",
    "entryAmount": 10000000,
    "paymentMethod": "3",
    "insuranceTerm": "80",
    "insuranceTermType": "2",
    "paymentTerm": "80",
    "paymentTermType": "2",
    "annuityStartAge": "80",
    "annuityGuaranteeTerm": None,
    "prmumCalMthdTpCd": "1",
    "prodCrncCd": "410"
}

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        print("페이지 로드 중...")
        await page.goto(TARGET_URL, wait_until="networkidle")

        cookies = await context.cookies()
        print(f"쿠키 {len(cookies)}개 수집")

        print("API 호출 중...")
        response = await page.evaluate("""
            async (payload) => {
                const res = await fetch('https://www.kblife.co.kr/api/insuranceplan/premium-calculate', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                return await res.text();
            }
        """, payload)

        result = json.loads(response)
        print(f"결과 IDs: {result}")

        # 각 ID로 상세 보험료 조회
        for plan_id in result.get("results", []):
            detail = await page.evaluate(f"""
                async () => {{
                    const res = await fetch('https://www.kblife.co.kr/api/insuranceplan/insuranceplans/{plan_id}');
                    return await res.text();
                }}
            """)
            data = json.loads(detail)
            print(f"\n[플랜 {plan_id}]")
            print(f"  상품명: {data.get('productName')} ({data.get('productShortName')})")
            print(f"  성별: {'남' if data.get('genderCode') == '1' else '여'}")
            print(f"  나이: {data.get('insuranceAge')}")
            print(f"  보험기간: {data.get('insuranceTerm')}")
            print(f"  월 보험료: {data.get('premium')}원")

        await browser.close()

asyncio.run(main())
