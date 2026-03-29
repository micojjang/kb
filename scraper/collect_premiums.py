"""
KB라이프 보험료 테이블 수집기
- 상품: KB 착한암보험 무배당
- 조합: 성별(2) x 나이(19~65) x 만기(80/100) x 가입금액(1000~5000만)
- 총 940회 API 호출 → 1880개 데이터 (표준형 + 해약환급금미지급형)
"""

import asyncio
import json
import csv
import random
from playwright.async_api import async_playwright

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 11.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
]

TARGET_URL = "https://www.kblife.co.kr/insurance-product/productDetails.do?linkCd=ON_PD_KC_01&productType=5"
API_URL = "https://www.kblife.co.kr/api/insuranceplan/premium-calculate"
OUTPUT_FILE = "../data/parsed/kb_cancer_premiums.csv"

PRODUCT_CODE = "316100104"
GENDERS = [("1", "남"), ("2", "여")]
AGES = list(range(19, 66))  # 19~65세
INSURANCE_TERMS = ["80", "100"]
ENTRY_AMOUNTS = [10000000, 20000000, 30000000, 40000000, 50000000]  # 1000~5000만


def age_to_birthday(age: int) -> str:
    birth_year = 2026 - age
    return f"{birth_year}0101"


async def reload_page(page):
    print("  → 세션 갱신 중...")
    for attempt in range(10):
        try:
            await page.goto(TARGET_URL, wait_until="networkidle")
            await asyncio.sleep(2)
            return
        except Exception as e:
            print(f"  → 네트워크 끊김, 30초 후 재시도... ({attempt+1}/10)")
            await asyncio.sleep(30)
    raise Exception("네트워크 복구 실패")


async def fetch_premium(page, gender_code: str, age: int, insurance_term: str, entry_amount: int, retry: int = 3) -> list[dict]:
    payload = {
        "productCode": PRODUCT_CODE,
        "birthday": age_to_birthday(age),
        "genderCode": gender_code,
        "isVariable": "false",
        "isAnnuity": "false",
        "pcOnline": "true",
        "isReCal": "true",
        "entryAmount": entry_amount,
        "paymentMethod": "3",
        "insuranceTerm": insurance_term,
        "insuranceTermType": "2",
        "paymentTerm": insurance_term,
        "paymentTermType": "2",
        "annuityStartAge": insurance_term,
        "annuityGuaranteeTerm": None,
        "prmumCalMthdTpCd": "1",
        "prodCrncCd": "410"
    }

    for attempt in range(retry):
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

        if not response or response.strip() == "" or response.strip().startswith("<"):
            wait = 30 * (attempt + 1)
            print(f"  → 차단됨 (시도 {attempt+1}/{retry}), {wait}초 대기 후 재시도...")
            await asyncio.sleep(wait)
            await reload_page(page)
            continue

        result = json.loads(response)
        plan_ids = result.get("results", [])

        records = []
        for plan_id in plan_ids:
            detail = await page.evaluate(f"""
                async () => {{
                    const res = await fetch('https://www.kblife.co.kr/api/insuranceplan/insuranceplans/{plan_id}');
                    return await res.text();
                }}
            """)
            data = json.loads(detail)
            records.append({
                "product_name": data.get("productName"),
                "plan_type": data.get("productShortName"),
                "gender": "남" if gender_code == "1" else "여",
                "age": age,
                "insurance_term": insurance_term,
                "entry_amount": entry_amount // 10000,
                "monthly_premium": data.get("premium"),
            })

        return records

    raise Exception("최대 재시도 초과")


def load_existing_records() -> tuple[list[dict], set]:
    """기존 CSV에서 이미 수집된 조합 로드"""
    if not __import__("os").path.exists(OUTPUT_FILE):
        return [], set()
    with open(OUTPUT_FILE, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        records = list(reader)
    # 이미 수집된 조합 키 생성 (gender, age, term, amount 기준)
    done_keys = set()
    for r in records:
        key = (r["gender"], r["age"], r["insurance_term"], r["entry_amount"])
        done_keys.add(key)
    return records, done_keys


async def main():
    all_records, done_keys = load_existing_records()
    if done_keys:
        print(f"기존 데이터 {len(all_records)}개 로드. 이어서 수집 시작.\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=random.choice(USER_AGENTS)
        )
        page = await context.new_page()

        print("페이지 로드 중...")
        await page.goto(TARGET_URL, wait_until="networkidle")
        print("준비 완료. 수집 시작.\n")

        total = len(GENDERS) * len(AGES) * len(INSURANCE_TERMS) * len(ENTRY_AMOUNTS)
        count = 0
        request_count = 0  # 컨텍스트 갱신 카운터

        async def refresh_context():
            nonlocal context, page
            print("  → 브라우저 컨텍스트 갱신 중...")
            await context.close()
            context = await browser.new_context(user_agent=random.choice(USER_AGENTS))
            page = await context.new_page()
            for attempt in range(10):
                try:
                    await page.goto(TARGET_URL, wait_until="networkidle")
                    await asyncio.sleep(2)
                    return
                except Exception as e:
                    print(f"  → 페이지 로드 실패, 30초 후 재시도... ({attempt+1}/10)")
                    await asyncio.sleep(30)
            raise Exception("컨텍스트 갱신 실패")

        for gender_code, gender_name in GENDERS:
            for age in AGES:
                for term in INSURANCE_TERMS:
                    for amount in ENTRY_AMOUNTS:
                        count += 1

                        # 이미 수집된 조합 건너뛰기
                        key = (gender_name, str(age), term, str(amount // 10000))
                        if key in done_keys:
                            print(f"[{count}/{total}] 건너뜀 - {gender_name} {age}세 {term}세만기 {amount//10000}만원")
                            continue

                        # 5번마다 컨텍스트 갱신
                        if request_count > 0 and request_count % 5 == 0:
                            await refresh_context()

                        try:
                            records = await fetch_premium(page, gender_code, age, term, amount)
                            all_records.extend(records)
                            request_count += 1
                            for r in records:
                                done_keys.add((r["gender"], str(r["age"]), r["insurance_term"], str(r["entry_amount"])))
                            print(f"[{count}/{total}] {gender_name} {age}세 {term}세만기 {amount//10000}만원 → {[r['monthly_premium'] for r in records]}원")
                        except Exception as e:
                            print(f"[{count}/{total}] 오류 - {gender_name} {age}세 {term}세만기 {amount//10000}만원: {e}")
                            if "fetch" in str(e).lower() or "network" in str(e).lower():
                                print("  → 네트워크 오류 감지, 컨텍스트 갱신 중...")
                                await refresh_context()

                        # 매 10개마다 중간 저장
                        if len(all_records) % 10 == 0 and all_records:
                            with open(OUTPUT_FILE, "w", newline="", encoding="utf-8-sig") as f:
                                writer = csv.DictWriter(f, fieldnames=all_records[0].keys())
                                writer.writeheader()
                                writer.writerows(all_records)
                            print(f"  → 중간 저장 완료 ({len(all_records)}개)")

                        await asyncio.sleep(random.uniform(14, 20))

        await browser.close()

    # 최종 저장
    if all_records:
        with open(OUTPUT_FILE, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=all_records[0].keys())
            writer.writeheader()
            writer.writerows(all_records)
        print(f"\n완료. 총 {len(all_records)}개 저장 → {OUTPUT_FILE}")

asyncio.run(main())
